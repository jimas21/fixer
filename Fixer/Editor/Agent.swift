import CoreGraphics
import Foundation
import UIKit

/// Where a run reports: the chat's own working line (on the phone) or one of its background jobs (computer work).
/// 11-17: a chat's computer work runs as a job, so the conversation stays usable while it runs.
struct JobContext {
    let id: UUID
    let conversation: UUID
    let slot: String
    let mask: CGImage?              // 12-24: the paint as it was when the job began (the chat's own is cleared then)
    let mode: AppMode               // the chat's mode: everything the job asks for names it
}

/// Carries out a Plan on the current photo, one action at a time, posting results into the chat.
@MainActor
enum Agent {
    /// Mask for the brain's targets: for each box, the person/object Vision finds there, or the box itself.
    /// Runs off the main thread (Vision and full-size mask work used to freeze the screen).
    static func mask(for targets: [Plan.Target], in photo: CGImage) async -> CGImage? {
        let boxes = targets.compactMap(\.box)
        guard !boxes.isEmpty else { return nil }
        return await Task.detached(priority: .userInitiated) { Agent.maskNow(boxes, in: photo) }.value
    }

    nonisolated private static func maskNow(_ boxes: [CGRect], in photo: CGImage) -> CGImage? {
        let size = CGSize(width: photo.width, height: photo.height)
        let found = Subjects.pieces(in: photo)                  // once per photo, not once per target
        var mask: CGImage?
        for rel in boxes {
            let box = CGRect(x: rel.minX * size.width, y: rel.minY * size.height,
                             width: rel.width * size.width, height: rel.height * size.height)
            let piece = Subjects.piece(from: found, photo: photo, matching: box) ?? ImageKit.rectMask(box, size: size)
            mask = ImageKit.union(mask, piece)
        }
        return mask
    }

    /// Everything a plan will touch, for "ask before changing a photo".
    static func preview(_ plan: Plan, in photo: CGImage) async -> CGImage? {
        var m: CGImage?
        for a in plan.actions {
            switch a {
            case .remove(let t), .cutout(let t), .redraw(_, let t):
                let piece = await mask(for: t, in: photo)
                m = ImageKit.union(m, piece)
            default: break
            }
        }
        return m
    }

    private static func progress(_ chat: Chat) -> @Sendable (Double) -> Void {
        { p in Task { @MainActor in chat.progress = p } }
    }

    /// Where status, progress and the computer's job id go: the chat's thinking line, or the job's own bubble.
    private struct Report: @unchecked Sendable {
        let status: @MainActor (String) -> Void
        let progress: @Sendable (Double) -> Void
        let queued: @Sendable (String) -> Void
        let preview: @Sendable (Data) -> Void
        let slot: String?
        let conversation: UUID?
    }

    private static func report(_ chat: Chat, _ job: JobContext?) -> Report {
        guard let job else {
            return Report(status: { chat.busy = $0 }, progress: progress(chat), queued: { _ in },
                          preview: { _ in }, slot: nil, conversation: nil)
        }
        return Report(status: { chat.updateJob(job.id, status: $0) },
                      progress: { p in Task { @MainActor in chat.updateJob(job.id, progress: p) } },
                      queued: { id in Task { @MainActor in chat.updateJob(job.id, pcID: id) } },
                      preview: { data in
                          Task { @MainActor in
                              if let ui = UIImage(data: data) { chat.updateJob(job.id, preview: ui) }
                          }
                      },
                      slot: job.slot, conversation: job.conversation)
    }

    /// Work done on the iPhone itself. Inside a background job it waits for the chat's thinking to finish and
    /// holds the next message meanwhile.
    private static func phone<T>(_ chat: Chat, _ job: JobContext?, _ work: () async throws -> T) async throws -> T {
        if job == nil { return try await work() }
        return try await chat.onPhone(work)
    }

    private static func needsDownload(_ m: CoreModel) -> Bool { !ModelStore.shared.isInstalled(m) }

    private static func noPhoto() -> ToolError { .model("Add a photo first.") }

    /// What the Library records about a result. When the computer drew it, the recipe and seed it reported come along
    /// (otherwise they are nil: the iPhone's own models don't report either).
    /// `pc` is true only when the computer itself drew the result (not when the iPhone took over after it couldn't be
    /// reached); `info` is what it reported for that picture.
    private static func made(_ action: String, words: String?, pc: Bool, info: PCImageInfo? = nil, rules: Rules) -> Made {
        let desktop = Desktop.shared
        var m = Made(action: action, words: words)
        m.did = action
        m.change = words
        m.choice = rules.chatModelChoice
        if pc, action == "make" || action == "edit" || action == "remove" {
            let got = info ?? PCImageInfo(seed: desktop.lastImageSeed, recipe: desktop.lastImageRecipe,
                                          enhanced: desktop.lastImageEnhanced)
            m.recipeID = got.recipe
            m.seed = got.seed
            // The picture's running description: what the computer says it was drawn from, else what it wrote.
            m.enhanced = (got.words?.isEmpty == false) ? got.words : got.enhanced
            m.model = got.recipe ?? rules.pcImageID
            m.origin = got.origin
            m.tool = got.tool
        } else if action == "make" || action == "edit" {
            m.model = rules.generatorID
        }
        return m
    }

    /// Holds what the computer reported for one action's picture; stays nil when the iPhone drew it instead.
    private final class Produced: @unchecked Sendable { var info: PCImageInfo? }

    private static func track(_ s: Generator.Settings, _ got: Produced) -> Generator.Settings {
        var s = s
        s.produced = { got.info = $0 }
        return s
    }

    /// A switch kept in Settings storage by the screens' own toggles ("Enhance my prompt"); `d` until it is first set.
    private static func flag(_ key: String, _ d: Bool) -> Bool {
        UserDefaults.standard.object(forKey: key) as? Bool ?? d
    }

    /// What a run put into the chat, as it shows there, for a model that asked to see it (12-24).
    struct Shown {
        var pictures: [(image: CGImage, fresh: Bool)] = []     // fresh = made from words: the new-picture filter's
        var video = false
    }

    @discardableResult
    static func run(_ plan: Plan, chat: Chat, job: JobContext? = nil) async throws -> Shown {
        var shown = Shown()
        let rules = Rules.shared
        let pc = Desktop.shared.isOn
        let r = report(chat, job)
        // Asked for at each step: the chat may go up while the job runs.
        func homeNow() -> AppMode { job.map { chat.home(of: $0) } ?? Modes.shared.current }
        // 11-17: the photo and the painted area as they were when this started; the owner may add another photo
        // or paint again while the computer works.
        var photoNow = chat.cgImage
        let paintedNow = job == nil ? chat.mask : job?.mask
        // 12-23: the photos added beside the working one (photo 2 is the first of them), and which edit this is
        let beside = chat.otherPhotos
        var edits = 0
        var infoNow = chat.photoInfo               // 12-17: the working picture's description, kept through the plan
        // `creative`: a make or redraw the owner asked for (the chat model's explicit call applies, and the prompt may be
        // enhanced); removing an object is neither. `enhance` only reaches the computer: the phone never rewrites.
        let settings = { (prompt: String, remote: Bool, creative: Bool, enhance: Bool) -> Generator.Settings in
            let home = homeNow()
            var s = Generator.Settings(prompt: prompt, steps: rules.steps, guidance: rules.guidance, strength: rules.editStrength)
            s.status = { msg in Task { @MainActor in r.status(msg) } }
            s.remote = remote
            s.slot = r.slot
            s.mode = home
            s.queued = r.queued
            s.preview = r.preview
            if creative {
                s.explicit = home.adult ? plan.explicit : false   // 11-19: off this session = never
                s.enhance = enhance && remote
            }
            return s
        }
        for action in plan.actions {
            try Task.checkCancellation()
            switch action {
            case .remove(let targets):
                guard let photo = photoNow else { throw noPhoto() }
                var spot = paintedNow                       // my paint wins over a guessed box
                if spot == nil { spot = await mask(for: targets, in: photo) }
                guard let m = spot else { throw ToolError.noMask }
                var out: CGImage?
                let got = Produced()
                if pc {
                    // On the computer, the photo editor repaints the area from an instruction, which handles big and
                    // textured areas far better than the phone's remover. The mask is grown so shadows and
                    // edges go too; only the masked area of the result is pasted back.
                    r.status("Removing…")
                    let what = names(targets) ?? "the object in the marked area"
                    let prompt = "Remove \(what) completely. Fill the space with the surrounding background so it looks natural, as if \(what) was never there. Keep everything else exactly the same."
                    let grown = ImageKit.softened(m, grow: max(6, CGFloat(photo.width) / 120), feather: 0)
                    var removing = settings(prompt, true, false, false)
                    removing.change = infoNow               // 12-24: the picture's description goes with the spot
                    do {
                        out = try await Generator.shared.redraw(photo, mask: grown, track(removing, got),
                                                                filter: rules.editFilter, progress: r.progress)
                    } catch let e as PCError where e.isUnreachable {
                        r.status("Your computer isn't reachable. Using this iPhone…")
                    }
                }
                if out == nil {
                    out = try await phone(chat, job) { () async throws -> CGImage in
                        r.status(needsDownload(.remover) ? "Downloading the remove tool…" : "Removing…")
                        return try await Remover.remove(photo, mask: m)
                    }
                }
                let done = out!
                var removed = made("remove", words: names(targets), pc: got.info != nil, info: got.info, rules: rules)
                removed.enhanced = infoNow.words.isEmpty ? nil : infoNow.words     // the next change still knows the picture
                removed.fromPhoto = infoNow.fromPhoto
                removed.maker = infoNow.maker
                let said = "Removed \(names(targets) ?? "the selected area")."
                chat.commit(done, caption: said, made: removed, into: job?.conversation)
                shown.pictures.append((image: done, fresh: false))
                photoNow = done

            case .cutout(let targets):
                guard let photo = photoNow else { throw noPhoto() }
                r.status("Cutting out…")
                let boxes = targets.compactMap(\.box)
                var picked: CGImage?
                var by: (origin: String?, tool: String?) = (nil, nil)
                // A painted area is used as painted; otherwise the computer's cut-out model does the edges.
                if pc, paintedNow == nil || !boxes.isEmpty {
                    do {
                        let got = try await Desktop.shared.cutoutMask(photo, boxes: boxes, labels: targets.map(\.label),
                                                                      mode: homeNow(), slot: r.slot, queued: r.queued,
                                                                      status: { msg in Task { @MainActor in r.status(msg) } })
                        picked = got.mask
                        by = (got.origin, got.tool)
                    } catch let e as PCError where e.isUnreachable {
                        r.status("Your computer isn't reachable. Using this iPhone…")
                    }
                }
                if picked == nil { picked = await mask(for: targets, in: photo) ?? paintedNow }
                let out = try await Task.detached(priority: .userInitiated) { [picked] () throws -> CGImage in
                    let m = try picked ?? Subjects.allSubjects(in: photo)
                    guard let out = Subjects.cutOut(photo, mask: m) else { throw ToolError.model("Cut-out failed.") }
                    return out
                }.value
                var cut = made("cutout", words: names(targets), pc: false, rules: rules)
                cut.enhanced = infoNow.words.isEmpty ? nil : infoNow.words
                cut.fromPhoto = infoNow.fromPhoto
                cut.maker = infoNow.maker
                cut.origin = by.origin
                cut.tool = by.tool
                chat.commit(out, caption: "Cut out \(names(targets) ?? "the subject").", made: cut, into: job?.conversation)
                shown.pictures.append((image: out, fresh: false))
                photoNow = out

            case .upscale:
                guard let photo = photoNow else { throw noPhoto() }
                var out: CGImage?
                var note = ""
                var by: (origin: String?, tool: String?) = (nil, nil)
                if pc {
                    r.status("Upscaling…")
                    do {
                        let got = try await Desktop.shared.upscale(photo, mode: homeNow(), slot: r.slot, queued: r.queued,
                                                               status: { msg in Task { @MainActor in r.status(msg) } },
                                                               progress: r.progress)
                        out = got.image
                        note = got.note
                        by = (got.origin, got.tool)
                    } catch let e as PCError where e.isUnreachable {
                        r.status("Your computer isn't reachable. Using this iPhone…")
                    }
                }
                if out == nil {
                    out = try await phone(chat, job) { () async throws -> CGImage in
                        r.status(needsDownload(.upscaler) ? "Downloading the upscaler…" : "Upscaling…")
                        return try await Upscaler.upscale(photo, progress: r.progress)
                    }
                }
                let done = out!
                var bigger = made("upscale", words: nil, pc: false, rules: rules)
                bigger.enhanced = infoNow.words.isEmpty ? nil : infoNow.words
                bigger.fromPhoto = infoNow.fromPhoto
                bigger.maker = infoNow.maker
                bigger.origin = by.origin
                bigger.tool = by.tool
                chat.commit(done, caption: "Upscaled to \(done.width)×\(done.height)." + (note.isEmpty ? "" : " " + note),
                            made: bigger, into: job?.conversation)
                shown.pictures.append((image: done, fresh: false))
                photoNow = done

            case .redraw(let prompt, let targets):
                guard let photo = photoNow else { throw noPhoto() }
                // The photos this edit takes from: two at most in one pass, so they are photos 2 and 3 to the editor.
                let named = (plan.photos.indices.contains(edits) ? plan.photos[edits] : [])
                    .filter { beside.indices.contains($0 - 2) }.prefix(2)
                edits += 1
                let others = named.compactMap { ImageKit.cgImage(beside[$0 - 2]) }
                let words = named.isEmpty ? prompt : renumbered(prompt, Array(named))
                // Combining photos works on the whole picture: a spot edit would only send the spot.
                // My paint wins over a box the model guessed.
                let boxed = others.isEmpty && paintedNow == nil ? await mask(for: targets, in: photo) : nil
                let m = others.isEmpty ? paintedNow ?? boxed : nil
                let text = words.isEmpty ? "high quality photo" : words
                let got = Produced()
                // 12-17: a change to the whole picture goes with its description, so the computer can merge the change
                // into it, keep the person, and turn the camera when that is what was asked. "More like this" is the same
                // road with no change. A painted or boxed area stays a spot edit; its description only tells the computer
                // what the spot is part of.
                let more = m == nil ? Plan.moreStrength(text) : nil
                let whole = m == nil
                let base = infoNow
                let out = try await generate(chat, job: job, r: r, pc: pc, label: more == nil ? "Editing…" : "Making more like it…") { remote in
                    var s = settings(text, remote, true, whole ? false : flag("make.enhanceEdits", false))
                    if remote {
                        s.change = base
                        s.vary = more
                        s.others = others
                    }
                    return try await Generator.shared.redraw(photo, mask: m, track(s, got),
                                                             filter: rules.editFilter, progress: r.progress)
                }
                var edited = made("edit", words: more == nil ? text : "More like this", pc: got.info != nil, info: got.info,
                                  rules: rules)
                if got.info?.words?.isEmpty != false {            // the computer sent no description: keep the one we had
                    edited.enhanced = base.words.isEmpty ? nil : base.words
                }
                edited.fromPhoto = base.fromPhoto && got.info?.how != "fresh"
                edited.maker = got.info?.how == "fresh" ? got.info?.recipe : base.maker
                edited.did = more == nil ? "edit" : "more"
                edited.change = more == nil && !prompt.isEmpty ? prompt : nil
                let place = names(targets) ?? (m == nil ? "the photo" : "the selected area")
                let anew = got.info?.anew ?? false                 // drawn, not edited: the line under it says so
                let said = more == nil ? "Edited \(place)." : "More like it."
                chat.commit(out, caption: anew ? "" : said, made: edited, into: job?.conversation)
                shown.pictures.append((image: out, fresh: false))
                infoNow = PCChange(words: edited.enhanced ?? "", fromPhoto: edited.fromPhoto ?? true, maker: edited.maker)
                photoNow = out

            case .search:
                break                                   // handled by the chat before the plan runs

            case .queueCancel, .queueMove, .stopAll, .freeMemory:
                break                                   // handled by `control` before any picture work, never reached here

            case .make(let prompt):
                let got = Produced()
                // 12-28: the add-on stack / settings / model family the chat chose, as Sendable pieces (built here, not
                // captured from the plan inside the closure). Applied only on the computer; this iPhone has no add-ons.
                let stackLoras: [Generator.AddOn] = (plan.makeStack?.loras ?? []).compactMap { d in
                    (d["file"] as? String).map { Generator.AddOn(file: $0, strength: (d["strength"] as? Double) ?? 1.0) }
                }
                let stackModel = plan.makeStack?.model
                let stackDoll = plan.makeStack?.doll
                let stackCfg = plan.makeStack?.cfg, stackSteps = plan.makeStack?.steps, stackShift = plan.makeStack?.shift
                let out = try await generate(chat, job: job, r: r, pc: pc, label: "Creating image…") { remote in
                    var s = settings(prompt, remote, true, flag("chat.enhance", true))
                    if remote {
                        s.addOns = stackLoras
                        s.modelFamily = stackModel
                        s.doll = stackDoll
                        s.cfgOverride = stackCfg
                        s.stepsOverride = stackSteps
                        s.shiftOverride = stackShift
                    }
                    return try await Generator.shared.make(track(s, got), filter: rules.newFilter, progress: r.progress)
                }
                // No caption of its own: the words it was made from are kept in the picture's details (Library / viewer).
                var drawn = made("make", words: prompt, pc: got.info != nil, info: got.info, rules: rules)
                if drawn.enhanced?.isEmpty != false { drawn.enhanced = prompt }
                drawn.fromPhoto = false
                drawn.maker = got.info?.recipe
                chat.commit(out, caption: "", made: drawn, into: job?.conversation)
                shown.pictures.append((image: out, fresh: true))
                infoNow = PCChange(words: drawn.enhanced ?? prompt, fromPhoto: false, maker: drawn.maker)
                photoNow = out

            case .video(let prompt, let fromPhoto):
                guard pc else { throw ToolError.model("Creating videos needs Fixer Desktop on your computer.") }
                let start = fromPhoto ? photoNow : nil
                if fromPhoto, start == nil { throw noPhoto() }
                r.status("Creating video…")
                // The chat model's own call when it made one; otherwise the computer decides from the words.
                // 11-19: always "off" while Explicit is off this session.
                let home = homeNow()
                let explicitWord = !home.adult ? "off" : (plan.explicit.map { $0 ? "on" : "off" } ?? "auto")
                let data = try await Desktop.shared.video(prompt: prompt.isEmpty ? "natural, gentle motion" : prompt,
                                                          start: start, explicit: explicitWord, mode: home, slot: r.slot, queued: r.queued,
                                                          status: { msg in Task { @MainActor in r.status(msg) } },
                                                          progress: r.progress)
                let f = fromPhoto ? rules.editFilter : rules.newFilter
                if await ContentGate.blocksVideo(data, f) { throw ToolError.blocked }
                var info = Made(action: fromPhoto ? "animate" : "video", words: prompt.isEmpty ? nil : prompt)
                info.model = rules.pcVideoID
                info.explicitVideo = explicitWord
                info.did = info.action
                info.change = info.words
                chat.commitVideo(data, made: info, into: job?.conversation)
                shown.video = true

            case .workflow(let w):
                // Only the computer has the workflow: this iPhone never stands in for it.
                guard pc else { throw ToolError.model("Workflows need Fixer Desktop on your computer.") }
                let start = w.photo ? photoNow : nil
                if w.photo, start == nil { throw noPhoto() }
                r.status("Running \(w.title)…")
                let f = w.photo ? rules.editFilter : rules.newFilter
                let words = w.prompt.isEmpty ? nil : w.prompt
                var kept = 0
                var blocked = 0
                try await Desktop.shared.workflow(w, start: start, mode: homeNow(), slot: r.slot, queued: r.queued,
                                                  status: { msg in Task { @MainActor in r.status(msg) } },
                                                  progress: r.progress, preview: r.preview, result: { got in
                    if let cg = got.image {
                        if await ContentGate.blocks(cg, f) { blocked += 1; return }
                        var info = Made(action: w.photo ? "edit" : "make", words: words)
                        info.did = "workflow"
                        info.change = words
                        info.enhanced = got.words?.isEmpty == false ? got.words : nil
                        info.fromPhoto = w.photo
                        info.origin = got.origin
                        info.tool = got.tool
                        info.seed = got.seed
                        chat.commit(cg, caption: got.caption, made: info, into: job?.conversation)
                        shown.pictures.append((image: cg, fresh: !w.photo))
                        infoNow = PCChange(words: info.enhanced ?? "", fromPhoto: w.photo)
                        photoNow = cg
                        kept += 1
                    } else if let data = got.video {
                        if await ContentGate.blocksVideo(data, f) { blocked += 1; return }
                        var info = Made(action: w.photo ? "animate" : "video", words: words)
                        info.did = "workflow"
                        info.change = words
                        info.origin = got.origin
                        info.tool = got.tool
                        info.seed = got.seed
                        chat.commitVideo(data, made: info, into: job?.conversation)
                        shown.video = true
                        kept += 1
                    }
                })
                if kept == 0, blocked > 0 { throw ToolError.blocked }
            }
            if job == nil { chat.progress = nil }
        }
        return shown
    }

    /// "the hat from photo 5" -> "the hat from photo 2": the editor numbers only the photos it is given in this pass.
    private static func renumbered(_ words: String, _ named: [Int]) -> String {
        guard let find = try? NSRegularExpression(pattern: #"\b(photo|image|picture|pic)\s*#?(\d+)\b"#, options: .caseInsensitive) else { return words }
        var out = words
        for hit in find.matches(in: words, range: NSRange(words.startIndex..., in: words)).reversed() {
            guard let r = Range(hit.range(at: 2), in: out), let n = Int(out[r]), let k = named.firstIndex(of: n) else { continue }
            out.replaceSubrange(r, with: String(k + 2))
        }
        return out
    }

    /// The brain's line actions (11-17): run at once, before any picture work in the same reply. Says something only
    /// when it didn't work, or when the brain said nothing.
    static func control(_ actions: [Plan.Action], chat: Chat, said: Bool) async {
        let desktop = Desktop.shared
        for a in actions {
            do {
                switch a {
                case .queueCancel(let ids):
                    let n = try await desktop.cancelJobs(ids)
                    if n == 0 { chat.say("Nothing to stop there: it had already finished or gone.") }
                case .queueMove(let id, let to):
                    let k = try await desktop.moveJob(id, to: to)
                    if !said { chat.say("Moved it to place \(k) in line.") }
                case .stopAll:
                    let n = try await desktop.stopAllNow()
                    if !said { chat.say(n == 0 ? "Nothing was running." : "Stopped everything on your computer.") }
                case .freeMemory:
                    if try await desktop.freeMemory() == nil { chat.say("Your computer needs the newer Fixer Desktop for that.") }
                    else if !said { chat.say("Freed your computer's memory.") }
                default: break
                }
            } catch {
                chat.say(Desktop.isOldComputer(error) ? "Your computer needs the newer Fixer Desktop for that."
                                                      : error.localizedDescription)
            }
        }
    }

    /// A short title for the job bubble and the line.
    static func title(_ plan: Plan) -> String {
        for a in plan.actions {
            switch a {
            case .make: return "Making a picture"
            case .redraw: return "Changing the photo"
            case .remove: return "Removing"
            case .cutout: return "Cutting out"
            case .upscale: return "Sharpening and enlarging"
            case .video(_, let fromPhoto): return fromPhoto ? "Animating the photo" : "Making a video"
            case .workflow(let w): return "Running " + w.title
            default: continue
            }
        }
        return "Working"
    }

    /// Image work runs on the computer when Fixer Desktop is on; if it can't be reached, on this iPhone instead.
    private static func generate(_ chat: Chat, job: JobContext?, r: Report, pc: Bool, label: String,
                                 _ work: (_ remote: Bool) async throws -> CGImage) async throws -> CGImage {
        if pc {
            r.status(label)
            do { return try await work(true) }
            catch let e as PCError where e.isUnreachable {
                r.status("Your computer isn't reachable. Using this iPhone…")
            }
        }
        return try await phone(chat, job) { () async throws -> CGImage in
            r.status(needsDownload(.generator) ? "Downloading image model (1 GB)…" : label)
            try await ModelStore.shared.ensure(.generator)
            r.status(label)
            return try await work(false)
        }
    }

    private static func names(_ targets: [Plan.Target]) -> String? {
        let labels = targets.map(\.label).filter { !$0.isEmpty }
        guard !labels.isEmpty else { return nil }
        return labels.count == 1 ? labels[0] : labels.dropLast().joined(separator: ", ") + " and " + labels.last!
    }
}
