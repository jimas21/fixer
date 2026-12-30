import AVFoundation
import Combine
import Photos
import PhotosUI
import SwiftUI
import UIKit

// MARK: - Recipes (sent by the computer; built from ComfyUI's own option lists)

struct CreateControl: Identifiable {
    let key: String
    let label: String
    let kind: String            // text, shape, int, float, menu, seed
    let options: [String]
    let min: Double, max: Double, step: Double
    let defaultNumber: Double?
    let defaultText: String?
    let advanced: Bool
    let help: String?
    let left: String?           // what the low end of a slider does
    let right: String?          // what the high end does
    var id: String { key }

    init?(_ d: [String: Any]) {
        guard let key = d["key"] as? String, let kind = d["kind"] as? String else { return nil }
        self.key = key
        self.kind = kind
        label = d["label"] as? String ?? key
        options = d["options"] as? [String] ?? []
        min = (d["min"] as? NSNumber)?.doubleValue ?? 0
        max = (d["max"] as? NSNumber)?.doubleValue ?? 1
        step = (d["step"] as? NSNumber)?.doubleValue ?? 1
        defaultNumber = (d["default"] as? NSNumber)?.doubleValue
        defaultText = d["default"] as? String
        advanced = d["advanced"] as? Bool ?? false
        help = d["help"] as? String
        left = d["left"] as? String
        right = d["right"] as? String
    }
}

struct PromptToggle: Identifiable, Hashable {
    let id: String
    let label: String
    var explicit = false                    // 11-19: an 18+ style tip: hidden and never used while 18+ is off
}
struct PromptToggleGroup: Identifiable { let name: String; let items: [PromptToggle]; var id: String { name } }

struct CreateRecipe: Identifiable {
    let id: String
    let name: String
    let kind: String
    let controls: [CreateControl]
    let toggles: [PromptToggleGroup]
    let model: String?          // the phone-side model id, when the computer sends it
    let note: String?
    let loraFamily: String?     // which LoRAs fit this model (sdxl, chroma, qwen21); nil from an older computer
    let adult: Bool             // 11-19: an 18+ model (Chroma, Juggernaut): only offered while 18+ is on
    let both: Bool              // 12-17: an everyday model that is also listed under 18+ (MOSS-Image, Kromoss, Krea 2)

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String else { return nil }
        self.id = id
        adult = d["adult"] as? Bool ?? false
        both = d["both"] as? Bool ?? false
        model = d["model"] as? String
        note = d["note"] as? String
        loraFamily = d["lora_family"] as? String
        name = d["name"] as? String ?? id
        kind = d["kind"] as? String ?? "image"
        controls = (d["controls"] as? [[String: Any]] ?? []).compactMap(CreateControl.init)
        toggles = (d["toggles"] as? [[String: Any]] ?? []).map { g in
            PromptToggleGroup(name: g["name"] as? String ?? "",
                              items: (g["items"] as? [[String: Any]] ?? []).compactMap { it in
                                  guard let id = it["id"] as? String else { return nil }
                                  return PromptToggle(id: id, label: it["label"] as? String ?? id,
                                                      explicit: it["explicit"] as? Bool ?? false)
                              })
        }
    }
}

enum CreateEvent {
    case status(String), progress(Double), preview(UIImage)
    /// A finished picture; `enhanced` is the prompt the computer wrote from the owner's words, when Enhance was on.
    /// 12-17: `words` is exactly what it was drawn from (the picture's one running description) and `how` the way a
    /// change was made: edit, redraw or fresh. Both empty from an older computer.
    /// `note`: a line the computer wrote about this picture ("Checked: the dog"), usually empty.
    case image(UIImage, seed: Int, enhanced: String?, words: String, how: String, note: String)
}

struct CreateResult: Identifiable {
    let id = UUID()
    let seed: Int
    var recipeID = ""
    var texts: [String: String] = [:]       // the form as it was: prompt, leave-out...
    var numbers: [String: Double] = [:]
    var menus: [String: String] = [:]
    var shape = "square"
    var toggles: [String] = []              // prompt helpers that were on
    var note: String?                       // "Revised: ..." for a revision
    var libraryID: UUID?                    // its copy in the Library
    var videoURL: URL?                      // set for a video: `image` is then its first frame
    var explicit: String?                   // a video's Explicit setting: off, on or auto
    var enhanced: String?                   // the prompt the computer wrote from my words (Enhance on)
    var loras: [LoraSetting] = []           // the add-ons it was made with (a redraw can reuse them)
    var words: String?                      // 12-17: the exact words it was drawn from: the next change starts from them
    var fromPhoto = false                   // it began as one of the owner's photos: a change never draws it from nothing
    var mode: String                        // the key of the mode it was made in
    var seconds: Int?                       // a video's length

    /// What this picture shows, in words: what it was drawn from, else what was typed.
    var drawnWords: String { [words, enhanced, texts["prompt"]].compactMap { $0 }.first { !$0.isEmpty } ?? "" }

    // 11-22 (memory): a result holds only its metadata — NO pixels. The picture and its thumbnail live in `MakeMedia`,
    // which keeps resident RAM bounded (two fixed-size caches) no matter how many pictures a session has, and faults the
    // rest from an ephemeral-encrypted on-disk scratch. See MakeMedia.swift. So copying a `CreateResult` is cheap, and
    // 700 pictures cost the same RAM as 70. The full-res `image` is decoded on demand; the roll and pickers use `thumb`.

    /// The full-resolution picture (viewer, compose preview, save/share, revise). Decoded on demand via `MakeMedia`.
    var image: UIImage { MakeMedia.shared.image(id) }
    /// A small thumbnail for the strips and still-picker — never forces a full-res decode.
    var thumb: UIImage { MakeMedia.shared.thumb(id) }

    init(image: UIImage, seed: Int, recipeID: String = "", texts: [String: String] = [:],
         numbers: [String: Double] = [:], menus: [String: String] = [:], shape: String = "square",
         toggles: [String] = [], note: String? = nil, libraryID: UUID? = nil, videoURL: URL? = nil,
         explicit: String? = nil, enhanced: String? = nil, loras: [LoraSetting] = [],
         words: String? = nil, fromPhoto: Bool = false, mode: String) {
        self.mode = mode
        self.seed = seed
        self.words = words; self.fromPhoto = fromPhoto
        self.recipeID = recipeID; self.texts = texts; self.numbers = numbers; self.menus = menus
        self.shape = shape; self.toggles = toggles; self.note = note; self.libraryID = libraryID
        self.videoURL = videoURL; self.explicit = explicit; self.enhanced = enhanced; self.loras = loras
        MakeMedia.shared.ingest(id, image)              // warms the caches and seals a scratch copy
    }
}

/// The place a Make job holds on the computer: one per mode, so a new one replaces only its own mode's.
enum MakeSlot {
    static func of(_ what: String, _ room: String) -> String { "make:\(what):\(room)" }
}

/// Pictures made on the Create screen: in memory only (never written to disk); "Clear everything" empties it.
@MainActor
final class CreateStore: ObservableObject {
    static let shared = CreateStore()
    /// This session's pictures and videos of the current mode.
    @Published private(set) var results: [CreateResult] = []
    private var every: [CreateResult] = [] { didSet { show() } }        // every mode's

    /// Deleted from the Library: this run's copies of them go too.
    func forget(libraryIDs gone: Set<UUID>) {
        let out = every.filter { r in r.libraryID.map { gone.contains($0) } ?? false }
        guard !out.isEmpty else { return }
        for r in out { MakeMedia.shared.drop(r.id) }
        let ids = Set(out.map(\.id))
        every.removeAll { ids.contains($0.id) }
    }

    /// Bumped by each new one of the current mode.
    @Published private(set) var madeCount = 0
    private var moves: AnyCancellable?
    /// "1 picture blocked by your content filter": shown on the Make screen after a run.
    @Published var blockedNote: String?
    /// A revision in progress ("Revising…"), a message about the last one, and the result it added (the viewer moves to it).
    /// What runs is kept and told per mode: one mode's run never replaces or stops another's.
    private struct Run {
        var token: UUID                 // 11-17: a replaced (older) task never clears the newer one's status
        var line: String
        var progress = 0.0
        var task: Task<Void, Never>?
        var baseID: UUID?
        var preview: UIImage?
    }
    @Published private var changes: [String: Run] = [:]
    var reviseStatus: String? { changes[Modes.shared.room]?.line }
    @Published var reviseNote: String?
    @Published var revisedResultID: UUID?
    /// The change being made: which picture, the computer's live preview of the new one, and how far along it is.
    var reviseBaseID: UUID? { changes[Modes.shared.room]?.baseID }
    var revisePreview: UIImage? { changes[Modes.shared.room]?.preview }
    var reviseProgress: Double { changes[Modes.shared.room]?.progress ?? 0 }
    /// Bumped by `clear()`, so a run that was still going when Clear everything ran adds nothing afterwards.
    private(set) var epoch = 0
    /// A video being made (from the Video form, or "Animate" in the viewer): status, progress and a message.
    @Published private var videos: [String: Run] = [:]
    var videoStatus: String? { videos[Modes.shared.room]?.line }
    var videoProgress: Double { videos[Modes.shared.room]?.progress ?? 0 }
    @Published var videoNote: String?
    private var lastChange = ""             // the last change asked for: asking it again gets a new try, not the same picture
    /// 11-22: the recipe the Make form shows now (kept by the screen). A picture filed from the job inbox has no recipe of
    /// its own, so a change on it uses this one.
    var fallbackRecipeID = ""
    var videoRunning: Bool { videoStatus != nil }

    init() {
        // Finished work the computer kept while Fixer was closed is filed here.
        JobInbox.shared.toMake = { [weak self] kind, words, said, frames in
            Task { await self?.adopt(kind: kind, words: words, said: said, frames: frames) }
        }
        moves = Modes.shared.moved.sink { [weak self] _ in
            guard let self else { return }
            self.show()
            self.blockedNote = nil
            self.reviseNote = nil
            self.videoNote = nil
            self.revisedResultID = nil
        }
    }

    /// Every mode's.
    var count: Int { every.count }

    private func show() { results = every.filter { Modes.belongs($0.mode, to: Modes.shared.room) } }

    func here(_ home: AppMode) -> Bool { home.room == Modes.shared.room }

    func keep(_ made: CreateResult, showing: Bool = false) {
        every.append(made)
        guard Modes.belongs(made.mode, to: Modes.shared.room) else { return }       // it waits in its own mode
        madeCount += 1
        if showing { revisedResultID = made.id }
    }

    func clear() {
        epoch += 1
        for run in changes.values { run.task?.cancel() }
        for run in videos.values { run.task?.cancel() }
        for r in every { if let u = r.videoURL { try? FileManager.default.removeItem(at: u) } }
        MakeMedia.shared.clearAll()                      // forget cached bitmaps and wipe the encrypted scratch
        every = []; blockedNote = nil; reviseNote = nil; revisedResultID = nil
        changes = [:]; videos = [:]
        videoNote = nil
    }
    func noteBlocked(_ what: String = "picture") { blockedNote = "1 \(what) blocked by your content filter." }
    /// 11-17: stops this screen's own changes and video on the computer (by place), not everything there.
    func cancelRevise() { cancelChange(); cancelVideo() }
    func cancelChange() {
        let room = Modes.shared.room
        changes[room]?.task?.cancel()
        Desktop.shared.cancel(slot: MakeSlot.of("change", room))
    }
    func cancelVideo() {
        let room = Modes.shared.room
        videos[room]?.task?.cancel()
        Desktop.shared.cancel(slot: MakeSlot.of("video", room))
    }

    /// Makes a video on the computer, from words and/or a start photo, checks it with the content filter and adds it to
    /// this session's results and the Library. One at a time. Used by the Video form and by "Animate" in the viewer.
    func startVideo(prompt: String, start: UIImage?, explicit: String, parent: UUID?, action: String,
                   style: String? = nil, loras: [LoraSetting] = [], seconds: Int = 5) {
        // 11-17: a new video from here replaces the unfinished one (the computer drops the old one itself).
        var cg: CGImage?
        if let start {
            cg = ImageKit.cgImage(start)
            if cg == nil { videoNote = "Couldn't read that photo."; return }
        }
        let typed = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        let sent = typed.isEmpty && cg != nil ? "natural, gentle motion" : typed
        guard !sent.isEmpty else { videoNote = "Say what the video should show."; return }
        let myEpoch = epoch
        let filter = cg == nil ? Rules.shared.newFilter : Rules.shared.editFilter
        let startPhoto = cg
        let mine = UUID()
        let home = Modes.shared.current
        videos[home.room]?.task?.cancel()
        videos[home.room] = Run(token: mine, line: "Starting…")
        videoNote = nil
        blockedNote = nil
        let work: Task<Void, Never> = Task {
            do {
                let data = try await Desktop.shared.video(
                    prompt: sent, start: startPhoto, explicit: explicit, mode: home, slot: MakeSlot.of("video", home.room), style: style,
                    loras: loras, seconds: seconds,
                    status: { msg in Task { @MainActor in
                        if myEpoch == self.epoch, self.videos[home.room]?.token == mine { self.videos[home.room]?.line = msg } } },
                    progress: { v in Task { @MainActor in
                        if myEpoch == self.epoch, self.videos[home.room]?.token == mine { self.videos[home.room]?.progress = v } } })
                if await ContentGate.blocksVideo(data, filter) {
                    if myEpoch == epoch, here(home) { noteBlocked("video"); videoNote = blockedNote }
                } else if myEpoch == epoch, !Task.isCancelled {
                    await addVideo(data, words: typed, explicit: explicit, parent: parent, action: action, epoch: myEpoch,
                                   home: home)
                }
            } catch is CancellationError {
            } catch PCError.stopped(_) {
            } catch {
                if myEpoch == epoch, videos[home.room]?.token == mine, here(home) { videoNote = error.localizedDescription }
            }
            if myEpoch == epoch, videos[home.room]?.token == mine { videos[home.room] = nil }
        }
        videos[home.room]?.task = work
    }

    /// Finished work the computer held while Fixer was closed, filed into Make (11-17).
    func adopt(kind: String, words: String, said: String?, frames: [[String: Any]]) async {
        let home = Modes.shared.mode(in: said ?? Modes.defaultRoom)
        if kind == "song" || kind == "album" || kind == "artwork" {                                         // 11-20
            SongStore.shared.adopt(words: words, mode: home.room, frames: frames)
            return
        }
        let myEpoch = epoch
        let filter = (kind == "edit" || kind == "change" || kind == "upscale") ? Rules.shared.editFilter : Rules.shared.newFilter
        for fr in frames {
            guard let b64 = fr["v"] as? String, let data = Data(base64Encoded: b64) else { continue }
            switch fr["t"] as? String {
            case "image":
                guard let ui = UIImage(data: data), let cg = ui.cgImage else { continue }
                let fresh = fr["how"] as? String == "fresh"          // a change that was drawn anew is a new picture
                if await ContentGate.blocks(cg, fresh ? Rules.shared.newFilter : filter) {
                    if myEpoch == epoch, here(home) { noteBlocked() }; continue
                }
                guard myEpoch == epoch else { return }
                let drawn = (fr["words"] as? String).flatMap { $0.isEmpty ? nil : $0 }
                let info = Made(source: .make, action: (kind == "edit" || kind == "change") ? "edit" : "make",
                                words: words.isEmpty ? nil : words)
                var meta = info.meta(kind: .picture, conversation: nil, mode: home.room)
                meta.enhanced = drawn == words ? nil : drawn
                let id = LibraryStore.shared.add(picture: ui, meta: meta)
                keep(CreateResult(image: ui, seed: (fr["seed"] as? NSNumber)?.intValue ?? 0,
                                  recipeID: (fr["recipe"] as? String) ?? "",
                                  texts: ["prompt": words], libraryID: id, words: drawn,
                                  fromPhoto: (kind == "edit" || kind == "change") && !fresh, mode: home.room))
            case "video":
                if await ContentGate.blocksVideo(data, filter) {
                    if myEpoch == epoch, here(home) { noteBlocked("video") }
                    continue
                }
                await addVideo(data, words: words, explicit: "auto", parent: nil, action: "video", epoch: myEpoch, home: home)
            default: break
            }
        }
    }

    private func addVideo(_ data: Data, words: String, explicit: String, parent: UUID?, action: String, epoch myEpoch: Int,
                          home: AppMode) async {
        // Plain only while it is read here; it is kept sealed, and made playable again when it is opened.
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("make-\(UUID().uuidString).mp4")
        do { try data.write(to: url, options: [.atomic, .completeFileProtection]) }
        catch {
            if here(home) { videoNote = "Couldn't keep the video." }
            return
        }
        let frame = await Self.firstFrame(url)
        let length = try? await AVURLAsset(url: url).load(.duration)
        try? FileManager.default.removeItem(at: url)
        guard myEpoch == epoch else { return }                      // Clear everything ran meanwhile
        var info = Made(source: .make, action: action, words: words.isEmpty ? nil : words)
        info.model = Rules.shared.pcVideoID
        info.explicitVideo = explicit
        info.parent = parent
        let libraryID = LibraryStore.shared.addVideo(data, meta: info.meta(kind: .video, conversation: nil, mode: home.room),
                                                     source: nil)
        var made = CreateResult(image: frame, seed: 0, texts: ["prompt": words], note: action == "animate" ? "Animated" : nil,
                                libraryID: libraryID, videoURL: url, explicit: explicit, mode: home.room)
        made.seconds = length.flatMap { $0.seconds.isFinite ? Int($0.seconds.rounded()) : nil }
        let id = made.id
        let stored = await Task.detached(priority: .userInitiated) { MakeMedia.shared.keepClip(id, data) }.value
        guard myEpoch == epoch else { MakeMedia.shared.drop(id); return }
        guard stored else {
            if here(home) { videoNote = "Couldn't keep the video." }
            return
        }
        keep(made, showing: true)
    }

    private static func firstFrame(_ url: URL) async -> UIImage {
        let gen = AVAssetImageGenerator(asset: AVURLAsset(url: url))
        gen.appliesPreferredTrackTransform = true
        gen.maximumSize = CGSize(width: 800, height: 800)
        if let cg = try? await gen.image(at: .zero).image { return UIImage(cgImage: cg) }
        return UIGraphicsImageRenderer(size: CGSize(width: 16, height: 9)).image { c in
            UIColor.black.setFill(); c.fill(CGRect(x: 0, y: 0, width: 16, height: 9))
        }
    }

    /// Changes a picture from this session and adds the result next to the original. With a painted spot the picture's
    /// own model redraws only that spot. 12-17: otherwise the computer merges the change into the picture's one running
    /// description (what it replaces goes, the rest stays) and "auto" edits it in place, or draws it again when the
    /// camera moves; "edit" always keeps the rest and "redraw" always uses the picture's own model. `explicit` is the
    /// Explicit add-on switch to use for a Qwen-Image 2.1 edit (nil = the switch the picture was made with).
    func revise(baseID: UUID, change: String, mode requested: String, mask: CGImage?, strength: Double?,
                editor: String = "auto", explicit: String? = nil, useLoras: Bool = true) {
        guard let base = results.first(where: { $0.id == baseID }) else { return }
        // 11-22: only ever change the real picture; if its full copy is gone, say so rather than send a thumbnail.
        guard let full = MakeMedia.shared.fullImage(baseID), let cg = full.cgImage else {
            reviseNote = "That picture is no longer available to change."
            return
        }
        guard let jpeg = Desktop.jpeg(cg, longest: 1536, quality: 0.92) else { return }
        // 11-22: a picture the computer finished while Fixer was closed has no recipe of its own; use the form's (or the
        // newest picture's) so the change can still run.
        let recipeToUse = !base.recipeID.isEmpty ? base.recipeID
            : !fallbackRecipeID.isEmpty ? fallbackRecipeID
            : results.last(where: { !$0.recipeID.isEmpty })?.recipeID ?? ""
        let change = change.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !change.isEmpty else { return }
        // An edited photo has only its instruction, not a description: the computer then describes what it sees.
        let original = base.fromPhoto && (base.words ?? "").isEmpty ? "" : base.drawnWords
        let mode = mask != nil ? "paint" : requested
        let vary = mode == "vary-subtle" || mode == "vary-strong"
        var values: [String: Any] = ["image": jpeg, "count": 1, "shape": base.shape, "loras": [[String: Any]]()]
        if mode == "paint" {
            guard let mask, ImageKit.maskBounds(mask) != nil, let data = Desktop.png(mask) else { return }
            for (k, v) in base.texts where k != "prompt" { values[k] = v }
            for (k, v) in base.menus { values[k] = v }
            for (k, v) in base.numbers where k != "count" { values[k] = v }
            values["toggles"] = base.toggles
            values["prompt"] = original
            values["change"] = change
            values["mask"] = data
            values["image_mode"] = "paint"
            if let strength { values["strength"] = strength }
        } else if vary {
            // 12-17 "More like this": the picture's own model draws over it with a new seed and the same words. Subtle
            // keeps nearly everything; strong keeps the layout and lets the rest move. Two at a time, to choose from.
            for (k, v) in base.texts where k != "prompt" { values[k] = v }
            for (k, v) in base.menus { values[k] = v }
            for (k, v) in base.numbers where k != "count" { values[k] = v }
            values["toggles"] = base.toggles
            values["prompt"] = base.drawnWords
            values["image_mode"] = "start"
            values["strength"] = mode == "vary-subtle" ? 0.35 : 0.6
            values["count"] = 2
            values["loras"] = base.loras.map { l -> [String: Any] in
                var d: [String: Any] = ["name": l.name, "strength": l.strength]
                if let t = l.triggers { d["triggers"] = t }
                return d
            }
        } else {
            for (k, v) in base.texts where k != "prompt" { values[k] = v }   // keep "Leave out" and the like
            for (k, v) in base.menus { values[k] = v }
            for (k, v) in base.numbers where k != "count" { values[k] = v }
            values["toggles"] = base.toggles
            values["prompt"] = change
            values["base_prompt"] = original
            values["image_mode"] = "edit"
            values["refine"] = mode                                          // auto, edit or redraw
            values["from_photo"] = base.fromPhoto
            values["editor"] = editor
            values["explicit"] = explicit ?? base.menus["explicit"] ?? "Auto"
            // The same seed keeps a fresh drawing close; asking the same change again means "another try", so not then.
            let asked = "\(baseID)|\(mode)|\(change)"
            if base.seed != 0, asked != lastChange { values["seed"] = base.seed }
            lastChange = asked
            if useLoras {                                                     // the picture's own add-ons again
                values["loras"] = base.loras.map { l -> [String: Any] in
                    var d: [String: Any] = ["name": l.name, "strength": l.strength]
                    if let t = l.triggers { d["triggers"] = t }
                    return d
                }
            }
        }
        let payload = values
        let spot = mask
        let origForSpot: CGImage? = mask != nil ? cg : nil      // the untouched pixels outside a painted spot
        let myEpoch = epoch
        // 11-17: a new change from here replaces the unfinished one (the computer drops the old one itself).
        let mine = UUID()
        let home = Modes.shared.mode(in: base.mode)
        changes[home.room]?.task?.cancel()
        changes[home.room] = Run(token: mine, line: vary ? "Making more like it…" : "Changing it…", baseID: baseID)
        reviseNote = nil
        let work: Task<Void, Never> = Task {
            do {
                try await Desktop.shared.create(recipe: recipeToUse, values: payload, mode: home, slot: MakeSlot.of("change", home.room)) { event in
                    Task { @MainActor in
                        switch event {
                        case .status(let st):
                            if myEpoch == self.epoch, self.changes[home.room]?.token == mine { self.changes[home.room]?.line = st }
                        case .progress(let v):
                            if myEpoch == self.epoch, self.changes[home.room]?.token == mine { self.changes[home.room]?.progress = v }
                        case .preview(let ui):
                            if myEpoch == self.epoch, self.changes[home.room]?.token == mine { self.changes[home.room]?.preview = ui }
                        case .image(var ui, let seed, _, let sentWords, let how, _):
                            // The next change, "Make another" and the words shown all start from this description.
                            let described = !sentWords.isEmpty ? sentWords
                                : vary ? base.drawnWords
                                : (original.isEmpty ? change : "\(original). \(change)")
                            var texts = base.texts
                            texts["prompt"] = described
                            if let spot, let patch = ui.cgImage, let orig = origForSpot {
                                // Keep every pixel outside the spot exactly as it was (the copy sent was compressed).
                                let wide = ImageKit.softened(spot, grow: 56, feather: 4)
                                if let kept = ImageKit.blend(base: orig, patch: patch, mask: wide) {
                                    ui = UIImage(cgImage: kept)
                                }
                            }
                            if let cg = ui.cgImage, await ContentGate.blocks(cg, how == "fresh" ? Rules.shared.newFilter
                                                                                             : Rules.shared.editFilter) {
                                if myEpoch == self.epoch, self.here(home) { self.reviseNote = "1 picture blocked by your content filter." }
                                return
                            }
                            guard myEpoch == self.epoch else { return }          // Clear everything ran meanwhile
                            var meta = Made(source: .make, action: "change", words: change, model: recipeToUse,
                                            recipeID: recipeToUse, choice: recipeToUse, seed: seed,
                                            parent: base.libraryID).meta(kind: .picture, conversation: nil, mode: home.room)
                            meta.texts = texts
                            meta.numbers = base.numbers
                            meta.menus = base.menus
                            meta.shape = base.shape
                            meta.toggles = base.toggles
                            meta.loras = base.loras
                            meta.imageMode = how.isEmpty ? mode : how
                            meta.enhanced = described
                            let libraryID = LibraryStore.shared.add(picture: ui, meta: meta)
                            let made = CreateResult(image: ui, seed: seed, recipeID: recipeToUse, texts: texts,
                                                    numbers: base.numbers, menus: base.menus, shape: base.shape,
                                                    toggles: base.toggles, note: vary ? "More like this" : "Changed: \(change)",
                                                    libraryID: libraryID,
                                                    loras: base.loras, words: described,
                                                    fromPhoto: base.fromPhoto && how != "fresh", mode: home.room)
                            self.keep(made, showing: true)
                        }
                    }
                }
            } catch is CancellationError {
            } catch PCError.stopped(_) {
            } catch {
                if myEpoch == epoch, changes[home.room]?.token == mine, here(home) { reviseNote = error.localizedDescription }
            }
            if myEpoch == epoch, changes[home.room]?.token == mine { changes[home.room] = nil }
        }
        changes[home.room]?.task = work
    }

}

// MARK: - The screen

/// Make pictures with full control: a recipe, your exact words (no chat model in between), shape, how many, LoRAs,
/// and every ComfyUI setting under Advanced as menus and sliders.
struct CreateScreen: View {
    @ObservedObject var chat: Chat
    @ObservedObject var store = CreateStore.shared
    @ObservedObject var desktop = Desktop.shared
    @ObservedObject var rules = Rules.shared
    @EnvironmentObject var router: AppRouter

    @State var recipes: [CreateRecipe] = []
    @State var loraFiles: [String] = []
    @State var recipeID = ""
    @State var texts: [String: String] = [:]
    @State var numbers: [String: Double] = [:]
    @State var menus: [String: String] = [:]
    @State var shape = "square"
    @State var fixedSeed: Int?
    @State var loras: [LoraPick] = []
    @State var videoLoras: [LoraPick] = []          // the add-ons switched on for videos (pictures keep their own)
    @State var loraLibrary: [LoraEntry] = []        // every LoRA on the computer, with the model family each fits
    @State var videoLoraFamily = "wan22"
    @State var showLoraBrowser = false
    @State var loraSearch = ""                          // the Add-ons page's search box
    @State var showLoraManager = false                 // 12-19: Manage add-ons (remove many at once)
    @AppStorage("make.useOriginalLoras") var useOriginalLoras = true   // a redraw reuses the picture's own add-ons
    @State var loading = true
    @State var failed: String?
    @State var running: Task<Void, Never>?
    @State var runToken: UUID?                 // 11-17: which run is the current one (a replaced run doesn't clear it)
    @State var showQueue = false               // 11-17: what the computer is making and what waits
    @State var status: String?
    @State var progress: Double = 0
    @State var preview: UIImage?
    @State var viewing: CreateResult?
    @State var photo: UIImage?                 // a photo to edit, start from, or use as a reference
    @AppStorage("make.editor") var editor = "auto"   // which editor changes a photo (11-17)
    @AppStorage("make.explicitAddon") var explicitAddon = "Auto"   // 11-17: Qwen-Image 2.1 add-on for photo edits
    @AppStorage("make.videoSeconds") var videoSeconds = 5            // 11-18: video length: 5, 10, 20 or 30 s
    @AppStorage("make.enhance") var enhanceNew = true             // 11-17: Enhance my prompt, new pictures
    @AppStorage("make.enhanceEdits") var enhanceEdits = false      // ... and changes to a photo or picture
    @AppStorage("make.check") var checkOn = false                  // 12-17: check a new picture against the words, fix one miss
    @AppStorage("make.faces") var facesOn = false                  // 12-17: redraw faces too small to come out well
    @State var morePhotos: [UIImage] = []      // photos 2 and 3 for an edit that combines photos
    @State var morePick: PhotosPickerItem?
    @State var photoPicks: [PhotosPickerItem] = []   // 11-18: pick several at once to combine them into one scene
    @State var showLibraryPhotos = false             // 12-29: pick source pictures from Fixer's own Library
    @State var photoMode = "edit"              // edit, start, reference
    @State var strength = 0.6                  // "start": how much of the photo gets redrawn
    @State var chosen: Set<String> = []        // the model's style tips switched on
    @State var showModels = false
    @State var savedMacros: [Desktop.Macro] = []       // 11-21: saved macros, shown in the in-Make "Macros" card
    @State var macroRoles: [Desktop.Role] = []         // needed to turn a saved macro's role add-ons into files
    @State var showMacroManager = false                // 11-22: the full macro manager (use/edit/delete/suggest/new) as a sheet, opened from the Macros row
    @State var macroModelKept: String?                 // 11-22: a loaded macro's model that 18+ coming on must not swap away
    @State var appliedMacroID: String?                 // 11-22: the macro loaded into the form now (nil = none), so "Update this macro" can overwrite it
    @State var mode = "picture"                // picture or video
    @State var videoPrompt = ""
    @State var videoPhoto: UIImage?            // the photo a video starts from ("Animate this photo")
    @State var videoPhotoID: UUID?             // its copy in the Library
    @State var videoPhotoPick: PhotosPickerItem?
    @State var showVideoPhotos = false         // the Photos picker for a video's start photo (opened from the Photo tile's menu)
    @State var workingID: UUID?                // the picture the change bar works on (nil = the newest)
    @State var changeText = ""
    /// auto: whatever the change needs. edit: keep the rest. redraw: the picture's own model again. A saved choice.
    @AppStorage("make.changeMode") var changeMode = "auto"

    // Make's compose sheet (11-18): recipes, quick picks and what has the keyboard.
    @ObservedObject var recipeStore = MakeRecipeStore.shared
    @EnvironmentObject var keyboard: KeyboardObserver
    var makeExplicit: Bool { rules.explicitNow }      // 11-19: this session's Explicit switch (off each time Fixer opens)
    @FocusState var focus: MakeField?
    @State var target = MakeTarget.new                 // new: the form makes a picture. change: it changes the one on the canvas
    @State var stylePrefix = ""                        // a recipe's opening words, shown and editable
    @State var styleSuffix = ""                        // ... and its closing words (in the drawer)
    @State var videoPrefix = ""
    @State var videoSuffix = ""
    @State var applied: AppliedStyle?                  // the recipe in use, with what it set
    @State var styleNote: String?                      // "That recipe's model isn't on your computer"
    @State var removingLora: LoraEntry?                // the add-on a swipe/long-press asked to delete (confirm first)
    @State var expandedLora: String?                   // the add-on whose options dropdown is open (one at a time)
    @State var loraExtra: [String: String] = [:]       // extra activation words the user typed per add-on file
    @State var quickTick = 0                          // bumped when a quick pick is tapped (for its haptic)
    @State var quickExpanded: Set<String> = []        // open quick-pick sections (lives here: the card's offset in composeStack shifts)
    @State var quickSheet: QuickGroup?                 // 11-19: the group open in the "see all" sheet
    @State var sheetAdult = false                      // 11-20: that sheet shows only its row's side (everyday or 18+)
    @State var tipSheet: PromptToggleGroup?            // 11-19: the style-tip group open in it
    @State var startTick = 0
    @State var stopTick = 0
    @State var noteDismissed: String?
    @State var askMacroName = false                    // "Save as macro": the name prompt
    @State var macroName = "My macro"
    @State var macroResult: String?                    // its outcome: "Saved as a macro" or why not
    @State var offTriggersRaw = SecretPrefs.string("make.offTriggers") ?? ""   // trigger words switched off (one per line, lowercased)
    @State var doll: String?                           // 12-29: the saved person (a library doll) this make draws as, or nil for anyone
    @State var dollName: String?                       // their name, shown on the Person row
    @State var dollFaceless = false                    // the picked person has no face yet: the first picture sets it
    @State var dollCapturePending = false              // set when a make of a faceless person starts; the first picture is kept as their face

    @ObservedObject var modes = Modes.shared
    @ObservedObject var lock = AppLock.shared
    @State var forms: [String: MakeForm] = [:]        // the other modes' forms, in memory only
    @State var formRoom = Modes.shared.room           // the mode the form belongs to
    @State var makePage: MakePage?                     // the page in the sheet (MakePages.swift)
    @State var modeMenuOpen = false
    @State var makeToast: FxToast?                     // the quiet line under the header
    @State var toastOpensModes = false                 // its action: "Modes" (else "Undo")
    @State var tidyAsk: TidyAsk?                       // Free Up Computer, from Options
    @State var optionsQueue = false                    // the Queue, opened from inside Options
    @State var queueCount: Int?                        // what is running or waiting, for Options

    struct LoraPick: Identifiable { let id = UUID(); var name: String; var strength: Double }

    var recipe: CreateRecipe? { recipes.first { $0.id == recipeID } }

    /// The photo or photos Make works on, from the picker or pasted: the first is the base, the rest are combined with it.
    func takePhotos(_ imgs: [UIImage], addToLibrary: Bool = true) {
        if let first = imgs.first {
            photo = first
            morePhotos = Array(imgs.dropFirst().prefix(2))
            if !morePhotos.isEmpty {
                if photoMode == "start" { photoMode = "edit" }   // combining photos needs the editor
            } else if makeExplicit {
                // 11-21: with 18+ on, a single uploaded photo is worked by the current picture model —
                // its own add-ons (LoRAs), prompt and settings — by redrawing from it, so the model's
                // LoRAs show and actually apply. The Qwen editor only loads qwen-edit LoRAs, so it would
                // hide every chroma/SDXL add-on. An editor is still one tap away in "Model for this photo".
                photoMode = "start"
            }
            if addToLibrary {       // a picture opened from the Library is already there; don't add a duplicate
                LibraryStore.shared.add(picture: first, meta: Made(source: .added, action: "added")
                    .meta(kind: .picture, conversation: nil, mode: formRoom))
            }
        }
    }

    var body: some View {
        NavigationStack {
            screenModes
        }
    }

    /// The screen itself, with the handlers that keep the form in step with the store and the pickers.
    var screenBase: some View {
            ZStack {
                Fx.canvas.ignoresSafeArea()
                if !desktop.isPaired {
                    unpairedCard
                        .safeAreaInset(edge: .top, spacing: 0) { makeHeader }
                } else {
                    makeComposeStage
                }
            }
            .tabBarClearance(fade: false)
            .modeMenu(isPresented: $modeMenuOpen)
            .modifier(macroAlerts(active: makePage == nil))
            .toolbar(.hidden, for: .navigationBar)
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Done") { Self.hideKeyboard() }
                }
            }
            .onChange(of: store.revisedResultID) { _, id in if let id { workingID = id } }
            .onChange(of: store.madeCount) { _, _ in
                if store.reviseStatus == nil { workingID = nil }                  // a new picture: work on it
            }
            // 11-18: no automatic jump to "Change this" after a Create; the sheet stays on New.
            .onChange(of: working?.id) { _, _ in
                if working == nil || working?.videoURL != nil { target = .new }
            }
            .onChange(of: morePick) { _, item in
                let home = formRoom                 // a photo still loading belongs to the mode it was picked in
                Task {
                    if let data = try? await item?.loadTransferable(type: Data.self), let ui = UIImage(data: data),
                       home == formRoom, morePhotos.count < 2 {
                        morePhotos.append(ImageKit.upright(ui))
                    }
                    morePick = nil
                }
            }
            .onChange(of: photoPicks) { _, items in
                // 11-18: one or several photos at once. The first is the base on the canvas; the rest (up to two) are
                // the photos to combine with it, so "put the shirt from photo 2 on photo 1" works straight away. With
                // more than one, the editor must keep the extras, so never leave it on "start".
                guard !items.isEmpty else { return }
                let picks = Array(items.prefix(3))
                let home = formRoom
                Task {
                    var imgs: [UIImage] = []
                    for it in picks {
                        if let data = try? await it.loadTransferable(type: Data.self), let ui = UIImage(data: data) {
                            imgs.append(ImageKit.upright(ui))
                        }
                    }
                    photoPicks = []
                    guard home == formRoom else { return }
                    takePhotos(imgs)
                }
            }
            .onChange(of: videoPhotoPick) { _, item in
                let home = formRoom
                Task {
                    if let data = try? await item?.loadTransferable(type: Data.self), let ui = UIImage(data: data),
                       home == formRoom {
                        let up = ImageKit.upright(ui)
                        videoPhoto = up
                        videoPhotoID = LibraryStore.shared.add(picture: up, meta: Made(source: .added, action: "added")
                            .meta(kind: .picture, conversation: nil, mode: formRoom))
                    }
                    videoPhotoPick = nil
                }
            }
            .sheet(isPresented: $showLibraryPhotos) {
                MakeLibraryPicker(maxCount: 3) { loadLibraryPhotos($0) }
            }
            .onChange(of: modes.current) { old, now in modeChanged(from: old, to: now) }
            .onChange(of: recipeID) { _, id in
                store.fallbackRecipeID = id                      // a picture with no recipe of its own is changed with this one
                alignModelToExplicit(turnedOn: false)            // e.g. Make again, 18+ off
            }
    }

    /// The second half of the screen's handlers (loading, sheets, clear everything, haptics), kept apart so no single
    /// modifier chain gets long enough to slow the compiler down.
    var screenEffects: some View {
        screenBase
            .task { await load(); applyMakeAgain(); applyPendingMacro() }
            .onAppear {
                if editor == "flux" || editor == "klein" { editor = "auto" }   // that editor is gone (klein: 12-17)
                applyMakeAgain(); applyPendingMacro(); Desktop.shared.warmUpMake()
                Task { await recipeStore.refresh() }                 // every time Make opens: edits on the computer show at once
            }
            .onChange(of: desktop.isPaired) { _, paired in
                if paired { Task { await load(); applyMakeAgain(); applyPendingMacro(); await recipeStore.refresh() } }
            }
            .onChange(of: startTick) { _, _ in noteDismissed = nil }
            .onChange(of: rawNote) { _, n in if n == nil { noteDismissed = nil } }
            .sheet(isPresented: $showQueue) { FxSheetStack { QueueScreen(inSheet: true, chat: chat) } }
            .sheet(isPresented: $showModels) { MakeModelSheet(recipes: shownRecipes, chosen: modelChoice) }
            // One sheet for every page of Make; what a page opens is attached inside that page (MakePages.swift).
            .sheet(item: $makePage) { page in makePageView(page) }
            .onChange(of: router.clearedCount) { _, _ in
                forms = [:]
                workingID = nil; changeText = ""
                makePage = nil
                running?.cancel(); running = nil; runToken = nil
                photo = nil; morePhotos = []; preview = nil; status = nil; viewing = nil
                videoPhoto = nil; videoPhotoID = nil
                texts["prompt"] = ""; videoPrompt = ""
                stylePrefix = ""; styleSuffix = ""; videoPrefix = ""; videoSuffix = ""
                applied = nil; target = .new; appliedMacroID = nil
                recipeStore.clear()
                if desktop.isPaired { Task { await recipeStore.refresh() } }   // the styles hold nothing private: bring them back
            }
            .fullScreenCover(item: $viewing) { r in
                MakeMediaViewer(startID: r.id, chat: chat, router: router, onTweak: { res in fill(from: res) })
            }
            .onChange(of: router.makeAgain) { _, meta in
                if meta != nil { applyMakeAgain() }
            }
            .onChange(of: router.openInMake) { _, open in
                if open != nil { applyOpenInMake() }
            }
            .onChange(of: router.useMacro) { _, m in
                // "Use in Make" closes the page it was tapped in first, then the macro is loaded.
                if m != nil { showMacroManager = false; makePage = nil; applyPendingMacro() }
            }
            .sensoryFeedback(.impact, trigger: startTick)
            .sensoryFeedback(.impact(weight: .light), trigger: stopTick)
            .sensoryFeedback(.success, trigger: store.madeCount)
            .sensoryFeedback(.selection, trigger: applied?.id)
            .sensoryFeedback(.selection, trigger: quickTick)
    }

    /// What follows the app's mode, and the other screens' requests. Nothing here ever changes the mode back.
    var screenModes: some View {
        screenEffects
            .onAppear { modeChanged(from: modes.current, to: modes.current); takeSongRequest() }
            .onChange(of: lock.sessionHidden) { _, shut in
                if shut { makePage = nil; showQueue = false; viewing = nil; quickSheet = nil; tipSheet = nil; Self.hideKeyboard() }
            }
            .onChange(of: router.songRequest) { _, _ in takeSongRequest() }
            .onChange(of: showMacroManager) { _, open in
                if open { showMacroManager = false; makePage = .macros }
            }
            .onChange(of: modes.switched) { _, now in showSwitched(now) }
    }

    /// Edit and Remake / Start New Song: the song form takes the request itself.
    private func takeSongRequest() {
        guard router.songRequest != nil else { return }
        makePage = nil
        mode = "song"
    }

    /// Fixer switched into an 18+ mode by itself: one line with Undo. It goes when the mode is picked by hand.
    private func showSwitched(_ now: Modes.Switched?) {
        guard let now else {
            if makeToast?.action == "Undo" { makeToast = nil }
            return
        }
        let title = modes.list.first { $0.name == now.to }?.title ?? now.to
        toastOpensModes = false
        makeToast = FxToast("Switched to \(title)", action: "Undo")
    }

    func toastAction() {
        if toastOpensModes { router.openSettings(.modes) } else { modes.undoSwitch() }
    }

    /// Something that needs 18+ was tapped. True: the mode is 18+ now. False: there is no 18+ mode, and a line says so.
    func needAdultMode() -> Bool {
        let before = form                     // as it was before the tap: the mode it leaves keeps that
        let was = Modes.shared.room
        if Modes.shared.needAdult() {
            if Modes.shared.room != was, was == formRoom { forms[was] = before }
            return true
        }
        toastOpensModes = true
        makeToast = FxToast("No 18+ Mode", action: "Modes")
        return false
    }

    /// Whether a saved picture or video was made with something only an 18+ mode has.
    private func itemNeedsAdult(recipeID id: String?, loras used: [LoraSetting], video: String?) -> Bool {
        let names = Set(used.map(\.name))
        return recipes.contains { $0.id == id && $0.adult }
            || loraLibrary.contains { $0.explicit && names.contains($0.file) }
            || video == "on"
    }

    /// 18+ for an item before it goes into the form. True: the mode was switched just now.
    private func switchForItem(_ needs: Bool) -> Bool {
        guard needs, !makeExplicit else { return false }
        return needAdultMode()
    }

    /// "Make another" from the Library or chat: applied once the models have loaded, so the model and seed restore.
    func applyMakeAgain() {
        guard let meta = router.makeAgain, !loading else { return }
        router.makeAgain = nil
        fill(from: meta)
    }

    /// 12-29: open a picture from the Library in Make, as a photo to edit or build on — the same as picking it from
    /// the photo library, but it is already in the Library so it isn't added again.
    func applyOpenInMake() {
        guard let open = router.openInMake, !loading else { return }
        router.openInMake = nil
        guard !open.images.isEmpty else { return }
        if mode == "video" { mode = "picture" }
        target = .new
        makePage = nil
        takePhotos(open.images, addToLibrary: false)
    }

    /// 12-29: load pictures chosen from Fixer's own Library (by id) and bring them into Make as photos to work on.
    /// They are already in the Library, so takePhotos must not add them again.
    func loadLibraryPhotos(_ ids: [UUID]) {
        guard !ids.isEmpty else { return }
        Task {
            var imgs: [UIImage] = []
            for id in ids.prefix(3) {
                if let ui = await LibraryStore.shared.image(id) { imgs.append(ImageKit.upright(ui)) }
            }
            guard !imgs.isEmpty else { return }
            takePhotos(imgs, addToLibrary: false)
        }
    }

    /// Back into the form exactly as that picture was made, same seed: change words, redo.
    func fill(from res: CreateResult) {
        let turned = switchForItem(itemNeedsAdult(recipeID: res.recipeID, loras: res.loras,
                                                  video: res.videoURL != nil ? res.explicit : nil))
        // The mode coming on would swap an everyday model for an 18+ one: the item's model stays.
        defer { if turned { macroModelKept = recipeID } }
        if res.videoURL != nil {
            mode = "video"
            target = .new
            videoPrompt = res.texts["prompt"] ?? ""
            videoPrefix = ""; videoSuffix = ""; applied = nil
            if let e = res.explicit { rules.explicitVideo = e }
            videoPhoto = nil; videoPhotoID = nil
            return
        }
        mode = "picture"
        target = .new
        stylePrefix = ""; styleSuffix = ""; applied = nil
        // Its own settings and seed come back only on its own model. Without it, the form's model keeps its own.
        if recipes.contains(where: { $0.id == res.recipeID }) {
            recipeID = res.recipeID
            texts = res.texts
            numbers = res.numbers
            menus = res.menus
            fixedSeed = res.seed
        } else {
            resetSettings()
            numbers = res.numbers.filter { $0.key == "count" }
        }
        texts["prompt"] = res.drawnWords        // 12-17: the exact words it was drawn from, so the same seed redraws it
        shape = res.shape
        chosen = Set(res.toggles)
        restoreLoras(res.loras)
        photo = nil
        morePhotos = []
    }

    /// Puts a picture's add-ons (and the extra activation words it was made with) back into the form.
    func restoreLoras(_ list: [LoraSetting]) {
        loras = list.map { LoraPick(name: $0.name, strength: $0.strength) }
        var extras: [String: String] = [:]               // saved words minus the add-on's own
        for l in list {
            guard let saved = l.triggers else { continue }
            let own = loraLibrary.first { $0.file == l.name }?.triggers ?? []
            let more = saved.filter { !own.contains($0) }
            if !more.isEmpty { extras[l.name] = more.joined(separator: ", ") }
        }
        loraExtra = extras
    }

    /// The same, from a Library item (a Make picture keeps its whole form; a chat picture keeps its words and seed).
    func fill(from meta: LibraryMeta) {
        let turned = switchForItem(itemNeedsAdult(recipeID: meta.recipeID, loras: meta.loras ?? [],
                                                  video: meta.kind == .video ? meta.explicitVideo : nil))
        defer { if turned { macroModelKept = recipeID } }
        if meta.kind == .video {
            mode = "video"
            target = .new
            videoPrompt = meta.words ?? ""
            videoPrefix = ""; videoSuffix = ""; applied = nil
            if let e = meta.explicitVideo { rules.explicitVideo = e }
            videoPhoto = nil; videoPhotoID = nil
            return
        }
        mode = "picture"
        target = .new
        stylePrefix = ""; styleSuffix = ""; applied = nil
        let id = meta.recipeID.flatMap { rid in recipes.contains(where: { $0.id == rid }) ? rid : nil }
            ?? recipes.first(where: { $0.model != nil && $0.model == meta.model })?.id
        // Its own settings and seed come back only on its own model (as above).
        if let id {
            recipeID = id
            texts = meta.texts ?? ["prompt": meta.words ?? ""]
            numbers = meta.numbers ?? [:]
            menus = meta.menus ?? [:]
            fixedSeed = meta.seed
        } else {
            resetSettings()
            texts = meta.texts?.filter { $0.key == "prompt" } ?? [:]
            numbers = (meta.numbers ?? [:]).filter { $0.key == "count" }
        }
        if texts["prompt"] == nil { texts["prompt"] = meta.words ?? "" }
        if let drawn = meta.enhanced, !drawn.isEmpty { texts["prompt"] = drawn }       // 12-17: the exact words
        shape = meta.shape ?? "square"
        chosen = Set(meta.toggles ?? [])
        restoreLoras(meta.loras ?? [])
        photo = nil
        morePhotos = []
    }

    static func hideKeyboard() {
        UIApplication.shared.sendAction(#selector(UIResponder.resignFirstResponder), to: nil, from: nil, for: nil)
    }

    /// The picture being worked on, right under the form (11-17: changes were buried in the full-screen viewer and
    /// "send to chat" switched engines). Flip through this session's pictures with the arrows, say what to change,
    /// watch it form live; each version lands in the results. Nothing leaves Make.
    var working: CreateResult? {
        if let workingID, let r = store.results.first(where: { $0.id == workingID }) { return r }
        return store.results.last
    }

    func applyChange(_ w: CreateResult) {
        let words = changeText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty, w.videoURL == nil else { return }
        Self.hideKeyboard()
        store.revise(baseID: w.id, change: words, mode: changeMode, mask: nil, strength: nil, editor: editor,
                     explicit: changeMode != "redraw" && editor == "qwen21" ? addonValue : nil,
                     useLoras: useOriginalLoras)
        changeText = ""
    }

    /// With a photo, any model can work on it (11-17: an uploaded photo leaves the choice of model to the user): an editor keeps
    /// the rest of the photo; a picture model redraws it from the photo ("Start from it", with the strength slider).
    var photoModelChoice: Binding<String> {
        Binding(get: { photoMode == "start" ? "recipe:" + recipeID : editor },
                set: { v in
                    if v.hasPrefix("recipe:") {
                        modelChoice.wrappedValue = String(v.dropFirst("recipe:".count))
                        photoMode = "start"
                    } else {
                        editor = v
                        if photoMode == "start" { photoMode = "edit" }
                    }
                })
    }

    /// Whether the computer has Qwen-Image 2.1 (the editor choice and its Explicit add-on only show then).
    var hasQwen21: Bool { recipes.contains { $0.id == "qwen21" } }

    /// 12-19: MOSS-Image's own editor (offered when MOSS-Image is on the computer).
    var hasMossEdit: Bool { recipes.contains { $0.id == "moss" } }

    /// 11-19: Qwen-Image 2.1 is an everyday model, always safe, so the computer no longer offers its add-on menu.
    var qwen21HasAddon: Bool {
        recipes.first { $0.id == "qwen21" }?.controls.contains { $0.key == "explicit" } ?? false
    }

    /// Which Enhance switch the prompt box shows: a photo being edited or used as a reference follows the changes
    /// switch (off unless turned on); everything else follows the new-pictures switch (on unless turned off).
    var exactWords: Bool { fixedSeed != nil && photo == nil }

    var promptEnhance: Binding<Bool> {
        photo != nil && photoMode != "start" ? $enhanceEdits : $enhanceNew
    }

    /// The choices the computer offers for the Explicit add-on (just Off when its file isn't on the computer).
    var addonOptions: [String] {
        let o = recipes.first { $0.id == "qwen21" }?.controls.first { $0.key == "explicit" }?.options ?? []
        return o.isEmpty ? ["Auto", "On", "Off"] : o
    }

    /// The saved switch, kept to what the computer offers right now.
    var addonValue: String { addonOptions.contains(explicitAddon) ? explicitAddon : (addonOptions.first ?? "Off") }

    var editorHelp: String {
        switch editor {
        case "qwen": "Best at following you: poses, clothes, backgrounds, and combining up to 3 photos. About 20-40 s."
        case "qwen-explicit": "The same editor trained on explicit content: nudity and adult changes come out as asked."
        case "qwen21": "The new Qwen-Image 2.1: the same model as its pictures, so it starts at once after one. An everyday model: always safe."
        case "moss": "MOSS-Image's own editor: the model family of MOSS-Image and Kromoss pictures, so a change keeps their look. Up to 4 photos."
        default: "Rapid-AIO for every picture. Up to 3 photos."
        }
    }

    var photoHelp: String {
        switch photoMode {
        case "start": "Redraws your photo with the recipe above. Low: barely touched. High: only the rough layout stays."
        case "reference": "A new picture in the shape below that borrows the person, outfit, object or style from your photos."
        default: "Say what to change: a pose (\"make her sit on the bed\"), clothes, the background, the light. Everything you don't mention stays."
        }
    }

    /// 11-19: the form shows at once from the last list this phone saw (prompt, quick picks, settings all usable),
    /// and the computer's fresh list replaces it when it arrives. Only a phone that has never seen a list waits.
    func load() async {
        guard Desktop.shared.isPaired else { loading = false; return }
        failed = nil
        if recipes.isEmpty, let c = Desktop.shared.cachedRecipes() {
            apply(c)
        }
        loading = recipes.isEmpty
        do {
            apply(try await Desktop.shared.createRecipes())
        } catch {
            if recipes.isEmpty { failed = "Can’t Reach Computer" }
        }
        loading = false
        if let g = try? await Desktop.shared.macrosGet() {     // 11-21: fill the in-Make Macros card
            savedMacros = g.macros; macroRoles = g.roles
        }
    }

    /// 11-22: re-read saved macros after the macro manager sheet closes, so the Macros row's count stays right
    /// when the owner added, edited or deleted one in there.
    func refreshMacros() async {
        if let g = try? await Desktop.shared.macrosGet() {
            savedMacros = g.macros; macroRoles = g.roles
        }
    }

    /// 11-22: a quick action at the top clears every setting except the add-ons, for a new prompt: wipe
    /// the words, quick-picks, style and settings for a fresh prompt, but KEEP the add-ons (LoRAs) and the pictures
    /// made this session. The trash item ("Clear everything") still resets the whole session.
    func clearForNewPrompt() {
        texts["prompt"] = ""
        texts["negative"] = nil
        fixedSeed = nil                          // 12-17: new words, so not the last picture's seed (or "exact words")
        videoPrompt = ""
        chosen.removeAll()
        applied = nil
        stylePrefix = ""; styleSuffix = ""
        let keepCount = numbers["count"]
        numbers = keepCount.map { ["count": $0] } ?? [:]
        menus = [:]
        photo = nil; morePhotos = []
        target = .new
        appliedMacroID = nil
        // add-ons (loras / videoLoras) and this session's pictures are kept on purpose
    }

    private func apply(_ r: (recipes: [CreateRecipe], loras: [String], library: [LoraEntry], videoFamily: String)) {
        recipes = r.recipes
        loraFiles = r.loras
        loraLibrary = r.library
        videoLoraFamily = r.videoFamily
        if recipe == nil { swapModel(to: shownRecipes.first?.id ?? "") }
        alignModelToExplicit(turnedOn: false)
        if editor == "qwen21", !hasQwen21 { editor = "auto" }      // this computer doesn't have it
        if editor == "moss", !hasMossEdit { editor = "auto" }
    }

    func generate(_ r: CreateRecipe) {
        var values: [String: Any] = ["shape": shape]
        // Only what was changed is sent: the computer fills the rest from the model's own recipe.
        for c in r.controls {
            switch c.kind {
            case "text": if let t = texts[c.key] { values[c.key] = t }
            case "menu": if let m = menus[c.key] { values[c.key] = m }
            case "int": if let n = numbers[c.key] { values[c.key] = Int(n) }
            case "float": if let n = numbers[c.key] { values[c.key] = n }
            default: break
            }
        }
        if let s = fixedSeed { values["seed"] = s }
        // The prompt the model gets: the recipe's opening words, the owner's words, its closing words.
        let assembled = assembledPrompt
        values["prompt"] = assembled
        if let applied, applied.kind == "picture" { values["style"] = applied.id }
        var explicitOverride: String?              // the photo editor's add-on switch, when it replaces the recipe's own
        // "Enhance my prompt": a photo being edited or used as a reference follows the changes switch.
        // 12-17: with a picture's seed in the form its exact words are there too: they are drawn as they stand.
        let enhanceOn = !exactWords && ((photo != nil && photoMode != "start") ? enhanceEdits : enhanceNew)
        if enhanceOn { values["enhance"] = true }
        // 12-17: the look afterwards, for new pictures only. Each is a saved switch on the form (the tiles under Model).
        if photo == nil {
            if checkOn { values["check"] = true }
            if facesOn { values["faces"] = true }
            if let doll { values["doll"] = doll }      // 12-29: draw as this saved person (the computer locks it from the key the request carries)
        }
        if let photo, let cg = ImageKit.cgImage(photo), let jpeg = Desktop.jpeg(cg, longest: 1536, quality: 0.92) {
            values["image"] = jpeg
            values["image_mode"] = photoMode
            values["strength"] = strength
            values["editor"] = editor
            if editor == "qwen21", photoMode != "start" {
                explicitOverride = addonValue
                values["explicit"] = addonValue
            }
            if photoMode != "start" {
                values["images"] = morePhotos.compactMap { ui in
                    ImageKit.cgImage(ui).flatMap { Desktop.jpeg($0, longest: 1536, quality: 0.92) }
                }
            }
        }
        let picked = activeLoras                    // only the add-ons that fit what is being made
        values["loras"] = picked.map { p -> [String: Any] in
            var d: [String: Any] = ["name": p.name, "strength": p.strength]
            if let t = loraSendTriggers(p.name) { d["triggers"] = t }
            return d
        }
        let known = Set(r.toggles.flatMap(\.items).map(\.id))
        values["toggles"] = chosen.filter { known.contains($0) }.sorted()
        preview = nil
        progress = 0
        status = "Starting…"
        startTick += 1
        store.blockedNote = nil
        let hasPhoto = photo != nil
        let epoch = store.epoch
        // The form as it is now, so the Library and "Make again" get exactly what made the picture.
        var textsNow = texts
        textsNow["prompt"] = assembled
        let formTexts = textsNow
        let formNumbers = numbers, formShape = shape
        var menusNow = menus
        if let explicitOverride { menusNow["explicit"] = explicitOverride }   // so a later change copies the same switch
        let formMenus = menusNow
        let formToggles = Array(chosen).sorted()
        let formLoras = picked.map { LoraSetting(name: $0.name, strength: $0.strength, triggers: loraSendTriggers($0.name)) }
        let formMode = hasPhoto ? photoMode : nil
        let formStrength = hasPhoto && photoMode == "start" ? strength : nil
        let home = modes.current
        running?.cancel()                                  // 11-17: a new Create replaces the one in progress
        let mine = UUID()
        runToken = mine
        dollCapturePending = doll != nil && dollFaceless   // 12-29: the first picture of a faceless person is kept as their face
        let dollID = doll
        running = Task {
            do {
                try await Desktop.shared.create(recipe: r.id, values: values, mode: home, slot: MakeSlot.of("create", home.room)) { event in
                    Task { @MainActor in
                        switch event {
                        case .status(let s): if runToken == mine { status = s }
                        case .progress(let p): if runToken == mine { progress = p }
                        case .preview(let ui): if runToken == mine { preview = ui }
                        case .image(let ui, let seed, let enhanced, let sentWords, _, let sentNote):
                            if runToken == mine { preview = nil }
                            let f = hasPhoto ? Rules.shared.editFilter : Rules.shared.newFilter
                            if let cg = ui.cgImage, await ContentGate.blocks(cg, f) {
                                if epoch == store.epoch, store.here(home) { store.noteBlocked() }   // not shown, not kept
                                return
                            }
                            guard epoch == store.epoch else { return }          // Clear everything ran meanwhile
                            var meta = Made(source: .make, action: hasPhoto ? "edit" : "make",
                                            words: formTexts["prompt"], model: r.model ?? r.id, recipeID: r.id,
                                            choice: r.id, seed: seed).meta(kind: .picture, conversation: nil, mode: home.room)
                            meta.texts = formTexts
                            meta.numbers = formNumbers
                            meta.menus = formMenus
                            meta.shape = formShape
                            meta.toggles = formToggles
                            meta.loras = formLoras
                            meta.imageMode = formMode
                            meta.strength = formStrength
                            meta.enhanced = enhanced
                            let libraryID = LibraryStore.shared.add(picture: ui, meta: meta)
                            store.keep(CreateResult(image: ui, seed: seed, recipeID: r.id, texts: formTexts,
                                                              numbers: formNumbers, menus: formMenus, shape: formShape,
                                                              toggles: formToggles, note: sentNote.isEmpty ? nil : sentNote,
                                                              libraryID: libraryID, enhanced: enhanced,
                                                              loras: formLoras,
                                                              words: formMode == "edit" || formMode == "reference"
                                                                  ? nil : (sentWords.isEmpty ? enhanced : sentWords),
                                                              fromPhoto: hasPhoto, mode: home.room))
                            if let dollID { captureDollFace(dollID, ui) }   // 12-29: first picture of a faceless person -> their face
                        }
                    }
                }
            } catch is CancellationError {
            } catch PCError.stopped(_) {
            } catch {
                if runToken == mine {
                    status = error.localizedDescription
                    try? await Task.sleep(nanoseconds: 2_500_000_000)
                }
            }
            if runToken == mine {
                running = nil
            } else {                        // its form is waiting in another mode
                for r in Array(forms.keys) where forms[r]?.runToken == mine {
                    forms[r]?.running = nil
                    forms[r]?.status = nil
                }
            }
        }
    }
}

/// The models to choose from in Make. (No Auto here: choices are explicit.)
struct MakeModelSheet: View {
    let recipes: [CreateRecipe]
    @Binding var chosen: String
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        // 12-17: a both-modes model sits under 18+ while 18+ is on, and with the everyday ones otherwise.
        let on = Rules.shared.explicitNow
        let everyday = recipes.filter { !$0.adult && !($0.both && on) }
        let adult = recipes.filter { $0.adult || ($0.both && on) }
        FxSheet("Model") {
            FxSheetRows { ForEach(everyday) { r in row(r) } }
            if !adult.isEmpty {
                FxSheetRows("18+") { ForEach(adult) { r in row(r) } }
            }
        }
    }

    private func row(_ r: CreateRecipe) -> some View {
        FxPickRow(r.name, on: chosen == r.id) { chosen = r.id; dismiss() }
            .accessibilityHint(r.note ?? "")
    }
}

// MARK: - The viewer for this session's results

/// Make's side of the shared viewer: everything made in Make this session, newest first (the same order as the grid).
/// Changes run here and land in the same list, and the viewer moves to the new one.
struct MakeMediaViewer: View {
    let chat: Chat
    let router: AppRouter
    let onTweak: (CreateResult) -> Void
    @ObservedObject private var store = CreateStore.shared
    @Environment(\.dismiss) private var dismiss
    @State private var current: UUID
    @State private var note: String?
    @AppStorage("make.videoSeconds") private var videoSeconds = 5     // 11-18: same choice as the Make sheet's
    @AppStorage("make.editor") private var editor = "auto"

    init(startID: UUID, chat: Chat, router: AppRouter, onTweak: @escaping (CreateResult) -> Void) {
        self.chat = chat
        self.router = router
        self.onTweak = onTweak
        _current = State(initialValue: startID)
    }

    private var items: [MediaItem] {
        // 11-21: oldest -> newest, so the newest sits on the right (a left-to-right timeline).
        store.results.map {
            if let url = $0.videoURL {
                return MediaItem(id: $0.id, kind: .video, source: .sessionClip($0.id, url), libraryID: $0.libraryID, note: $0.note)
            }
            return MediaItem(id: $0.id, kind: .picture, source: .sessionPicture($0.id), libraryID: $0.libraryID,
                             recipeID: $0.recipeID, note: $0.note, enhanced: $0.drawnWords)
        }
    }

    private var actions: MediaActions {
        var a = MediaActions()
        a.change = { item, words, mask, how in
            store.revise(baseID: item.id, change: words, mode: how.mode, mask: mask, strength: how.strength,
                         editor: editor)
        }
        a.moreLike = { item, strong in
            store.revise(baseID: item.id, change: "More like this", mode: strong ? "vary-strong" : "vary-subtle",
                         mask: nil, strength: nil)
        }
        a.cancel = { store.cancelRevise() }
        a.animate = { item, words in
            guard case .sessionPicture(let rid) = item.source else { return }
            guard let start = MakeMedia.shared.fullImage(rid) else {
                store.videoNote = "That picture is no longer available to animate."
                return
            }
            store.startVideo(prompt: words, start: start, explicit: Rules.shared.videoExplicitNow,
                             parent: item.libraryID, action: "animate", seconds: videoSeconds)
        }
        // No "send to chat" (11-17): work made in Make stays in Make; the chat would switch models to pick it up.
        a.makeAnother = { item in
            if let r = store.results.first(where: { $0.id == item.id }) { onTweak(r) }
            dismiss()
        }
        return a
    }

    var body: some View {
        MediaViewer(items: items, current: $current, actions: actions, busy: store.reviseStatus ?? store.videoStatus,
                    note: store.reviseNote ?? store.videoNote ?? note)
            .onChange(of: store.revisedResultID) { _, id in if let id { current = id } }
            .onChange(of: current) { _, _ in note = nil; store.reviseNote = nil; store.videoNote = nil }
    }
}
