import AVFoundation
import Photos
import SwiftUI
import UIKit

// MARK: - What the viewer shows

/// One picture or video the viewer can page through, wherever it lives (a chat, the Library, this session's Make
/// results). The id is the host's own id for it (a chat message, a Library item, a Make result).
struct MediaItem: Identifiable {
    enum Kind { case picture, video }
    enum Source {
        case chat(conv: UUID, file: String)
        case library(UUID)
        case memory(UIImage)
        case sessionPicture(UUID)       // 11-22: a Make result; its pixels are faulted from MakeMedia on demand
        case sessionClip(UUID, URL)     // a Make video: sealed, its playable copy is made at the URL when it is shown
        case chatClip(conv: UUID, file: String)     // a sealed chat video: its playable copy is made when it is shown
    }
    let id: UUID
    var kind: Kind
    var source: Source
    var libraryID: UUID? = nil          // its sealed copy in the Library, when it has one (Protect works on it)
    var recipeID: String? = nil         // the Make model that drew it, when known
    var note: String? = nil             // a line shown under the picture ("Revised: ...")
    var enhanced: String? = nil         // 11-17: the prompt the computer wrote from the owner's words, when Enhance was on
}

/// How a "Change" should be made when the picture has a Make model behind it.
struct MediaChange {
    var mode = "auto"                   // auto: what the change needs. edit: keep the rest. redraw: its own model.
    var strength: Double?               // how much a painted spot may change (nil = the computer's choice)
}

/// What a host lets the owner do with an item. A nil closure hides its button.
struct MediaActions {
    var change: (@MainActor (MediaItem, String, CGImage?, MediaChange) -> Void)?
    var remove: (@MainActor (MediaItem, CGImage?) -> Void)?
    var cutOut: (@MainActor (MediaItem, CGImage?) -> Void)?
    var upscale: (@MainActor (MediaItem) -> Void)?
    var animate: (@MainActor (MediaItem, String) -> Void)?
    var makeAnother: (@MainActor (MediaItem) -> Void)?
    var moreLike: (@MainActor (MediaItem, Bool) -> Void)?   // 12-17: variations of this picture; true = strong
    var toChat: (@MainActor (MediaItem) -> Void)?
    var toMake: (@MainActor (MediaItem) -> Void)?   // 12-29: open this picture in Make, as a photo to edit or build on
    var delete: (@MainActor (MediaItem) -> Void)?
    var undo: (@MainActor () -> Void)?              // goes back one change (chat only)
    var canUndo = false
    var cancel: (@MainActor () -> Void)?            // stops the work the host is busy with
    var closesAfterAction = false                    // the chat shows progress in the conversation, so the viewer closes
    /// Compare's own controls under a picture. With it there is no row of chips: no Copy, no Save.
    var judge: (@MainActor (MediaItem) -> AnyView)?
}

/// Opens pictures and videos for the pager, one at a time as they come on screen. Videos from the Library are
/// decrypted into a temporary copy, removed when the viewer closes.
@MainActor
final class MediaLoader: ObservableObject {
    @Published private(set) var images: [UUID: UIImage] = [:]
    @Published private(set) var videos: [UUID: URL] = [:]
    @Published private(set) var failed: Set<UUID> = []
    @Published private(set) var clipRound = 0       // bumped when chat videos were made playable again
    private var temp: Set<UUID> = []
    private var clips: [URL] = []     // playable copies of this session's videos: gone when the viewer closes

    func load(_ item: MediaItem) async {
        guard images[item.id] == nil, videos[item.id] == nil else { return }
        switch item.source {
        case .memory(let ui):
            images[item.id] = await Self.ready(ui)
        case .sessionPicture(let rid):
            // Decrypt + decode AND force-decode (preparingForDisplay) off the main thread, so the image handed to the
            // view is draw-ready and the pager never decodes a full-res bitmap mid-swipe. Only the on-screen result is
            // faulted, so a big session never decodes them all.
            // 11-22: the real full picture only. If it is gone (cache evicted and scratch not written), say so rather
            // than showing a thumbnail that Save or Share would then hand out as the picture.
            let loaded = await Task.detached(priority: .userInitiated) { () -> UIImage? in
                guard let ui = MakeMedia.shared.fullImage(rid) else { return nil }
                return ui.preparingForDisplay() ?? ui
            }.value
            if let loaded { images[item.id] = loaded } else { failed.insert(item.id) }
        case .chat(let conv, let file):
            if let ui = await History.whole(file, in: conv) { images[item.id] = await Self.ready(ui) } else { failed.insert(item.id) }
        case .sessionClip(let rid, let url):
            let ok = await Task.detached(priority: .userInitiated) { MakeMedia.shared.clip(rid, at: url) }.value
            if ok { clips.append(url); videos[item.id] = url } else { failed.insert(item.id) }
        case .chatClip(let conv, let file):
            // Decrypted off the main thread (a clip can be large); the copy is removed when the Library locks.
            let url = await Task.detached(priority: .userInitiated) { History.playableVideo(file, in: conv) }.value
            if let url { videos[item.id] = url } else { failed.insert(item.id) }
        case .library(let lid):
            if item.kind == .picture {
                if let ui = await LibraryStore.shared.image(lid) { images[item.id] = await Self.ready(ui) } else { failed.insert(item.id) }
            } else if let url = await LibraryStore.shared.videoURL(lid) {
                temp.insert(lid)
                videos[item.id] = url
            } else {
                failed.insert(item.id)
            }
        }
    }

    /// A chat video's playable copy is deleted when the app goes to the background (the Library locks). When the
    /// app is back, makes it again for every chat video whose file is gone; `clipRound` rebuilds the players.
    func refreshClips(_ items: [MediaItem]) async {
        var again: [MediaItem] = []
        for item in items {
            switch item.source {
            case .chatClip, .sessionClip, .library: break
            case .chat, .memory, .sessionPicture: continue
            }
            guard let url = videos[item.id], !FileManager.default.fileExists(atPath: url.path) else { continue }
            videos[item.id] = nil
            failed.remove(item.id)
            again.append(item)
        }
        guard !again.isEmpty else { return }
        clipRound += 1
        for item in again { await load(item) }
    }

    /// Force-decode the bitmap off the main thread so the pager doesn't hitch decoding it on the first draw.
    private static func ready(_ ui: UIImage) async -> UIImage {
        await ui.byPreparingForDisplay() ?? ui
    }

    /// 11-22: keep only the pictures near what's on screen. Swiping used to leave every viewed full-res bitmap decoded
    /// in RAM until the viewer closed — unbounded memory, and more plaintext resident than needed. Callers pass a small
    /// window (the current item and a couple on each side, which covers the pager's own mounted pages).
    func prune(keep: Set<UUID>) {
        for id in images.keys where !keep.contains(id) { images.removeValue(forKey: id) }
        failed = failed.intersection(keep)
    }

    func cleanUp() {
        for id in temp { LibraryStore.shared.removeTempVideo(id) }
        temp = []
        for url in clips { try? FileManager.default.removeItem(at: url) }
        clips = []
    }
}

// MARK: - The viewer

/// The one full-screen viewer: swipe between pictures and videos, pinch or double-tap to zoom, paint a spot and say
/// what to change, remove, cut out, upscale, animate, make another, save, protect. The host decides which of those
/// exist (chat, Make or Library) by what it puts in `actions`.
struct MediaViewer: View {
    let items: [MediaItem]
    @Binding var current: UUID
    let actions: MediaActions
    var busy: String?                   // the host's work in progress ("Revising…")
    var note: String?                   // the host's message ("1 picture blocked…")

    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var phase
    @ObservedObject private var library = LibraryStore.shared
    @ObservedObject private var lock = AppLock.shared
    @ObservedObject private var modes = Modes.shared
    @StateObject private var loader = MediaLoader()
    @State private var painting = false
    @State private var erasing = false
    @State private var brush: CGFloat = 40
    @State private var strokes: [Stroke] = []
    @State private var paintOverlay: UIImage?
    @State private var words = ""
    @AppStorage("make.changeMode") private var changeMode = "auto"     // 12-17: the same saved choice as Make's
    @State private var amount: Double?
    @State private var localNote: String?
    @State private var confirmDelete = false
    @State private var askAnimate = false
    @State private var animateWords = ""
    @State private var askMore = false
    @FocusState private var typing: Bool

    private var item: MediaItem? { items.first { $0.id == current } }
    private var image: UIImage? { item.flatMap { loader.images[$0.id] } }

    /// Keep decoded pictures only within ±2 of the current page (comfortably covers the pager's own mounted pages, so
    /// nothing visible blanks). Pages swiped back to beyond the window are rebuilt and reloaded by their `.task`.
    private func pruneAround(_ id: UUID) {
        guard let i = items.firstIndex(where: { $0.id == id }) else { return }
        let lo = max(0, i - 2), hi = min(items.count - 1, i + 2)
        loader.prune(keep: Set(items[lo...hi].map(\.id)))
    }

    var body: some View {
        ZStack(alignment: .topTrailing) {
            Fx.black.ignoresSafeArea()
            if painting, let image {
                BrushCanvas(image: image, maskOverlay: paintOverlay, painting: busy == nil, erasing: erasing,
                            brushSize: brush, strokes: $strokes)
            } else {
                TabView(selection: $current) {
                    ForEach(items) { page($0).tag($0.id) }
                }
                .tabViewStyle(.page(indexDisplayMode: items.count > 1 ? .automatic : .never))
                .ignoresSafeArea()
            }
            FxButton("Done") { dismiss() }
                .padding(.trailing, Space.page).padding(.top, 4)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { bottomBar }
        .environment(\.colorScheme, .dark)
        // What was locked away does not stay on screen.
        .onChange(of: lock.hiddenChat) { _, hidden in if hidden != nil { dismiss() } }
        .onChange(of: lock.sessionHidden) { _, hidden in if hidden { dismiss() } }
        .onChange(of: modes.room) { _, _ in dismiss() }         // another mode's picture does not stay on screen
        .onChange(of: library.state) { old, now in if old == .unlocked, now != .unlocked { dismiss() } }
        .onChange(of: strokes) { _, s in
            paintOverlay = image.flatMap { BrushMask.tint(s, size: CGSize(width: $0.size.width * $0.scale,
                                                                         height: $0.size.height * $0.scale)) }
        }
        .onChange(of: current) { _, _ in
            strokes = []; painting = false; words = ""; localNote = nil
            pruneAround(current)
        }
        .onChange(of: items.isEmpty) { _, empty in if empty { dismiss() } }
        .onChange(of: phase) { _, now in
            if now == .active { Task { await loader.refreshClips(items) } }     // temp copies went with the lock
        }
        .onDisappear { loader.cleanUp() }
        .confirmationDialog(deleteTitle, isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { deleteCurrent() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This can’t be undone.")
        }
        .sheet(isPresented: $askAnimate) { animateSheet }
    }

    // MARK: pages

    private func failedMessage(_ it: MediaItem) -> String {
        switch it.source {
        case .sessionPicture, .sessionClip: return "No Longer Available"
        default: break
        }
        return "Couldn’t Open"
    }

    @ViewBuilder private func page(_ it: MediaItem) -> some View {
        Group {
            if it.kind == .picture, let ui = loader.images[it.id] {
                ZoomableImage(image: ui).ignoresSafeArea()
            } else if it.kind == .video, let url = loader.videos[it.id] {
                VideoPage(url: url, active: it.id == current).id(loader.clipRound)
            } else if loader.failed.contains(it.id) {
                Text(failedMessage(it)).font(FxFont.body).foregroundStyle(Fx.overText)
            } else {
                FxSpinner()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task { await loader.load(it) }
    }

    // MARK: bottom bar

    private var bottomBar: some View {
        VStack(spacing: 10) {
            if let caption = item?.note {
                Text(caption).font(FxFont.small).foregroundStyle(Fx.overText).lineLimit(2)
            }
            if let enhanced = item?.enhanced, !enhanced.isEmpty, !painting { promptUsed(enhanced) }
            if busy != nil || (localNote ?? note) != nil { status }
            if painting { paintControls }
            if let judge = actions.judge {
                if let item { judge(item) }
            } else {
                chips
            }
        }
        .padding(.vertical, 12).padding(.horizontal, Space.page)
        .frame(maxWidth: .infinity)
        .background(Fx.over)
    }

    private func promptUsed(_ words: String) -> some View {
        DisclosureGroup {
            ScrollView {
                Text(words).font(FxFont.small).foregroundStyle(Fx.overText).textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            .frame(maxHeight: 140)
        } label: {
            Text("Prompt Used").font(FxFont.small).foregroundStyle(Fx.overText)
        }
        .tint(Fx.overText)
    }

    private var status: some View {
        HStack(spacing: Space.tight) {
            if let busy {
                FxSpinner()
                Text(busy).font(FxFont.small).foregroundStyle(Fx.overText)
                if let cancel = actions.cancel {
                    FxStopButton { cancel() }
                }
            } else if let text = localNote ?? note {
                Text(text).font(FxFont.small).foregroundStyle(Fx.overText)
            }
        }
    }

    private var paintControls: some View {
        VStack(spacing: 10) {
            brushLine
            if actions.change != nil, item?.recipeID != nil, strokes.isEmpty {
                FxSegmented("How", [FxOption("auto", "Auto"), FxOption("edit", "Keep Rest"), FxOption("redraw", "Redraw")],
                            selection: $changeMode)
            }
            // 12-27: a spot is repainted by Rapid-AIO whatever drew the picture, so "how much" applies to each.
            if item?.recipeID != nil, !strokes.isEmpty, actions.change != nil { amountLine }
            wordsLine
        }
    }

    private var brushLine: some View {
        HStack(spacing: Space.gap) {
            FxSegmented("Brush", [FxOption(false, "Paint"), FxOption(true, "Erase")], selection: $erasing)
                .frame(width: 150)
            Slider(value: $brush, in: 12...120)
                .tint(Fx.accent)
                .accessibilityLabel("Brush Size")
            FxCircleButton("xmark", label: "Clear Painting", overPicture: true) { strokes = [] }
                .disabled(strokes.isEmpty)
        }
    }

    private var amountLine: some View {
        HStack(spacing: Space.gap) {
            Text("Change").font(FxFont.small).foregroundStyle(Fx.text2)
            Slider(value: Binding(get: { amount ?? 0.9 }, set: { amount = $0 }), in: 0.3...1.0, step: 0.05)
                .tint(Fx.accent)
                .accessibilityLabel("Change")
            Text(amount.map { "\(Int($0 * 100))%" } ?? "Auto").font(FxFont.small).monospacedDigit()
                .foregroundStyle(Fx.text2).frame(minWidth: 40)
        }
    }

    private var wordsLine: some View {
        HStack(spacing: Space.tight) {
            TextField("Describe the change", text: $words,
                      prompt: Text("Describe the change").foregroundStyle(Fx.text4))
                .font(FxFont.body)
                .foregroundStyle(Fx.text)
                .tint(Fx.accentText)
                .focused($typing)
                .submitLabel(.send)
                .onSubmit { submit() }
                .padding(.leading, Space.compact)
            FxRoundButton("arrow.up", .send, label: "Make the Change", enabled: busy == nil) { submit() }
        }
        .padding(5)
        .background(Capsule().fill(Fx.tile))
    }

    private var chips: some View {
        FxChipRow {
            if let item {
                if item.kind == .picture { pictureChips(item) }
                sharedChips(item)
            }
        }
        .disabled(busy != nil)
        .confirmationDialog("More Like This", isPresented: $askMore, titleVisibility: .visible) {
            Button("Subtle") { more(strong: false) }
            Button("Strong") { more(strong: true) }
            Button("Cancel", role: .cancel) {}
        }
    }

    @ViewBuilder private func pictureChips(_ item: MediaItem) -> some View {
        if actions.change != nil {
            FxChip(painting ? "Cancel" : "Change", on: painting) { togglePainting() }
        }
        if let undo = actions.undo, actions.canUndo {
            FxChip("Undo") { undo(); finish() }
        }
        if actions.remove != nil {
            FxChip("Remove") { removeTapped(item) }
        }
        if let cutOut = actions.cutOut {
            FxChip("Cut Out") { cutOut(item, currentMask()); finish() }
        }
        if let upscale = actions.upscale {
            FxChip("Upscale") { upscale(item); finish() }
        }
        if actions.animate != nil {
            FxChip("Animate") { animateWords = ""; askAnimate = true }
        }
        if let toChat = actions.toChat {
            FxChip("To Chat") { toChat(item); finish() }
        }
        if actions.moreLike != nil {
            FxChip("More Like This") { askMore = true }
                .accessibilityHint("Makes two variations of this picture")
        }
    }

    @ViewBuilder private func sharedChips(_ item: MediaItem) -> some View {
        if let again = actions.makeAnother {
            FxChip("Make Another") { again(item); finish() }
        }
        if let toMake = actions.toMake, item.kind == .picture {
            FxChip("Open in Make") { toMake(item); finish() }
        }
        if let image, item.kind == .picture {
            FxChip("Copy") { Clip.copy(image); localNote = "Copied" }
        }
        FxChip("Save") { save() }
        if let lid = item.libraryID {
            let kept = isProtected(lid)
            FxChip(kept ? "Unprotect" : "Protect", on: kept) {
                if !library.setProtected(lid, !kept) { localNote = "Library Locked" }
            }
        }
        if actions.delete != nil {
            FxButton("Delete", kind: .dangerText) { confirmDelete = true }
        }
    }

    private func more(strong: Bool) {
        guard let item, let like = actions.moreLike else { return }
        like(item, strong)
        finish()
    }

    private var animateSheet: some View {
        FxSheet("Animate", done: "Cancel") {
            FxSheetRows {
                FxFieldRow("Movement (Optional)", text: $animateWords, lines: 1...4)
            }
            FxButton("Make Video", wide: true) {
                askAnimate = false
                if let item { actions.animate?(item, animateWords.trimmingCharacters(in: .whitespacesAndNewlines)) }
                finish()
            }
            .padding(.top, Space.compact)
        }
    }

    // MARK: actions

    private func togglePainting() {
        painting.toggle()
        if !painting { strokes = [] }
        localNote = nil
    }

    private func removeTapped(_ item: MediaItem) {
        if painting, let mask = currentMask() {
            actions.remove?(item, mask)
            finish()
        } else {
            painting = true
            localNote = "Paint an area first"
        }
    }

    private func submit() {
        guard let item, busy == nil else { return }
        let text = words.trimmingCharacters(in: .whitespacesAndNewlines)
        let mask = currentMask()
        if text.isEmpty {
            guard let mask, let remove = actions.remove else {
                localNote = actions.remove == nil ? "Describe the change" : "Paint an area first"
                return
            }
            remove(item, mask)
        } else if let change = actions.change {
            change(item, text, mask, MediaChange(mode: changeMode, strength: mask == nil ? nil : amount))
        }
        finish()
    }

    /// After an action: the paint is spent; the chat closes the viewer so its progress shows in the conversation.
    private func finish() {
        typing = false
        words = ""
        strokes = []
        painting = false
        localNote = nil
        if actions.closesAfterAction { dismiss() }
    }

    /// The painted spot as a mask the size of the picture, or nil when nothing (visible) is painted.
    private func currentMask() -> CGImage? {
        guard !strokes.isEmpty, let image,
              let m = BrushMask.render(strokes, size: CGSize(width: image.size.width * image.scale,
                                                             height: image.size.height * image.scale)),
              ImageKit.maskBounds(m) != nil else { return nil }
        return m
    }

    private func isProtected(_ id: UUID) -> Bool {
        library.entries.first { $0.id == id }?.isProtected
            ?? FileManager.default.fileExists(atPath: LibraryVault.file(id, "protected").path)
    }

    private var deleteTitle: String {
        if let lid = item?.libraryID, isProtected(lid) { return "Delete Protected Item?" }
        return "Delete Item?"
    }

    private func deleteCurrent() {
        guard let item, let i = items.firstIndex(where: { $0.id == item.id }) else { return }
        if items.count <= 1 {
            actions.delete?(item)
            dismiss()
        } else {
            current = items[i == items.count - 1 ? i - 1 : i + 1].id      // move off it before it goes
            actions.delete?(item)
        }
    }

    private func save() {
        guard let item else { return }
        let picture = loader.images[item.id]
        let video = loader.videos[item.id]
        PHPhotoLibrary.requestAuthorization(for: .addOnly) { status in
            guard status == .authorized || status == .limited else {
                Task { @MainActor in localNote = "Allow Photos Access in iOS Settings" }
                return
            }
            PHPhotoLibrary.shared().performChanges({
                if let picture, let data = picture.pngData() {
                    PHAssetCreationRequest.forAsset().addResource(with: .photo, data: data, options: nil)
                } else if let video {
                    PHAssetCreationRequest.forAsset().addResource(with: .video, fileURL: video, options: nil)
                }
            }) { ok, _ in Task { @MainActor in localNote = ok ? "Saved" : "Couldn’t Save" } }
        }
    }
}

// MARK: - A video page

/// Keeps one video player and its looper and time observer, so the page can be torn down cleanly.
@MainActor
final class VideoHolder: ObservableObject {
    let player = AVQueuePlayer()
    @Published var position: Double = 0
    @Published var duration: Double = 1
    @Published var playing = false
    private var looper: AVPlayerLooper?
    private var observer: Any?
    private var started = false

    func start(_ url: URL) async {
        guard !started else { return }
        started = true
        looper = AVPlayerLooper(player: player, templateItem: AVPlayerItem(url: url))
        if let d = try? await AVURLAsset(url: url).load(.duration).seconds, d.isFinite, d > 0 { duration = d }
        observer = player.addPeriodicTimeObserver(forInterval: CMTime(seconds: 0.1, preferredTimescale: 600),
                                                  queue: .main) { [weak self] t in
            MainActor.assumeIsolated { self?.position = t.seconds }
        }
    }

    func play() { player.play(); playing = true }
    func pause() { player.pause(); playing = false }
    func seek(_ seconds: Double) {
        player.seek(to: CMTime(seconds: seconds, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
    }

    func stop() {
        player.pause()
        playing = false
        if let observer { player.removeTimeObserver(observer) }
        observer = nil
        started = false
        looper = nil
    }
}

/// One video in the pager: loops, pinch to zoom, tap to pause, scrub with the slider. Plays only while it is the
/// page on screen.
struct VideoPage: View {
    let url: URL
    let active: Bool
    @StateObject private var holder = VideoHolder()
    @State private var scrubbing = false
    @State private var scrubTo: Double = 0

    var body: some View {
        ZStack(alignment: .bottom) {
            ZoomableVideo(player: holder.player)
                .ignoresSafeArea()
                .onTapGesture { if holder.playing { holder.pause() } else { holder.play() } }
            HStack(spacing: 10) {
                Button { if holder.playing { holder.pause() } else { holder.play() } } label: {
                    FxIcon(holder.playing ? "pause.fill" : "play.fill").foregroundStyle(Fx.overText).iconButton()
                }
                .accessibilityLabel(holder.playing ? "Pause" : "Play")
                Slider(value: Binding(get: { scrubbing ? scrubTo : holder.position },
                                      set: { scrubTo = $0; holder.seek($0) }),
                       in: 0...max(0.1, holder.duration),
                       onEditingChanged: { scrubbing = $0 })
                    .tint(Fx.overText)
            }
            .padding(.horizontal, 12)
            .background(Fx.scrim)
        }
        .task(id: url) {
            await holder.start(url)
            if active { holder.play() }
        }
        .onChange(of: active) { _, on in if on { holder.play() } else { holder.pause() } }
        .onDisappear { holder.stop() }
    }
}

// MARK: - Zoomable picture

/// A picture you can pinch to zoom (up to 8x), drag around while zoomed, and double-tap to zoom in or back out.
struct ZoomableImage: UIViewRepresentable {
    let image: UIImage

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = UIScrollView()
        scroll.delegate = context.coordinator
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 8
        scroll.bouncesZoom = true
        scroll.showsHorizontalScrollIndicator = false
        scroll.showsVerticalScrollIndicator = false
        scroll.backgroundColor = .black
        scroll.contentInsetAdjustmentBehavior = .never
        scroll.isScrollEnabled = false            // 11-21: no panning until zoomed, so the gallery pager snaps cleanly
        let view = UIImageView(image: image)
        view.contentMode = .scaleAspectFit
        view.translatesAutoresizingMaskIntoConstraints = false
        scroll.addSubview(view)
        NSLayoutConstraint.activate([
            view.widthAnchor.constraint(equalTo: scroll.frameLayoutGuide.widthAnchor),
            view.heightAnchor.constraint(equalTo: scroll.frameLayoutGuide.heightAnchor),
            view.leadingAnchor.constraint(equalTo: scroll.contentLayoutGuide.leadingAnchor),
            view.trailingAnchor.constraint(equalTo: scroll.contentLayoutGuide.trailingAnchor),
            view.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor),
            view.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor),
        ])
        context.coordinator.imageView = view
        let doubleTap = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.doubleTapped(_:)))
        doubleTap.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(doubleTap)
        return scroll
    }

    func updateUIView(_ scroll: UIScrollView, context: Context) {
        if context.coordinator.imageView?.image !== image {
            context.coordinator.imageView?.image = image
            scroll.setZoomScale(1, animated: false)
            scroll.isScrollEnabled = false        // back to a fresh image at 1x: let the pager own the swipe again
        }
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator: NSObject, UIScrollViewDelegate {
        weak var imageView: UIImageView?

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { imageView }

        // 11-21: allow panning only while zoomed in; at 1x the TabView pager gets the swipe and snaps cleanly.
        func scrollViewDidZoom(_ scrollView: UIScrollView) {
            scrollView.isScrollEnabled = scrollView.zoomScale > scrollView.minimumZoomScale
        }

        @objc func doubleTapped(_ gesture: UITapGestureRecognizer) {
            guard let scroll = gesture.view as? UIScrollView, let imageView else { return }
            if scroll.zoomScale > 1.01 {
                scroll.setZoomScale(1, animated: true)
            } else {
                let point = gesture.location(in: imageView)
                let size = CGSize(width: scroll.bounds.width / 3, height: scroll.bounds.height / 3)
                scroll.zoom(to: CGRect(x: point.x - size.width / 2, y: point.y - size.height / 2,
                                       width: size.width, height: size.height), animated: true)
            }
        }
    }
}
