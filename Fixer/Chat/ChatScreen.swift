import AVKit
import PhotosUI
import QuickLook
import SwiftUI
import UniformTypeIdentifiers

/// The whole app: one full-height conversation, like any AI chat. Photos and results appear inside it. The photo
/// being worked on shows as a small thumbnail above the message box; tap any picture to open it full screen
/// (paint an area, remove, cut out, upscale, undo, save, share).
struct ChatScreen: View {
    @ObservedObject var chat: Chat
    @EnvironmentObject private var router: AppRouter
    @ObservedObject private var store = ModelStore.shared
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var rules = Rules.shared
    @State private var input = ""
    @State private var attachments: [UIImage] = []      // 12-23: up to ten photos for one message
    @State private var picks: [PhotosPickerItem] = []
    @State private var files: [FileToSend] = []         // 12-23: anything else to send along
    @State private var showFiles = false
    @State private var showMemory = false
    @State private var fileNote: String?
    @State private var viewer: ChatViewerStart?
    @State private var showHistory = false
    @State private var showPicker = false
    @State private var showQueue = false    // 11-17: what the computer is making and what waits
    @Environment(\.openURL) private var openURL       // 12-20: a video scan's find opens the video at that second
    @State private var cleared = 0          // bumped by "clear everything"
    @State private var showCamera = false
    @EnvironmentObject private var keyboard: KeyboardObserver
    @FocusState private var typing: Bool
    @State private var room: CGSize = .zero // 12-23: the list's visible size with the keyboard down (see messageList)
    @State private var composerTop: CGFloat = .infinity     // where the message box starts on screen
    @State private var endHidden = false    // the end of the conversation is below the message box
    @State private var scanJump = 0         // 12-20: bumped by the composer's scan pill: scroll to the scan's card

    var body: some View {
        NavigationStack {
            messageList
                .safeAreaInset(edge: .bottom, spacing: 0) {
                    VStack(spacing: 6) {
                        BrainStatusBar()
                        QuietComposer(chat: chat, input: $input, attachments: $attachments, files: $files, typing: $typing,
                                      onPhotos: { showPicker = true },
                                      onCamera: { showCamera = true },
                                      onFiles: { showFiles = true },
                                      onMemory: { showMemory = true },
                                      onQueue: { showQueue = true },
                                      onScan: {
                                          // this chat's scan: go to its card; another chat's: what the computer is doing
                                          if chat.scanLive?.conversation == chat.conversation.id { scanJump += 1 }
                                          else { showQueue = true }
                                      },
                                      onOpenPhoto: {
                                          if let last = chat.messages.last(where: { $0.image != nil }) {
                                              viewer = ChatViewerStart(id: last.id)
                                          }
                                      },
                                      onSend: send)
                    }
                    .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minY } action: { composerTop = $0 }
                }
                .tabBarClearance()
                .background(Fx.canvas.ignoresSafeArea())
            .navigationTitle(chat.conversation.title == "New chat" ? "Fixer" : chat.conversation.title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbarBackground(.hidden, for: .navigationBar)
            .toolbar {
                ToolbarItem(placement: .principal) {
                    AnswerSourceTitle(title: chat.conversation.title == "New chat" ? "Fixer" : chat.conversation.title)
                }
                ToolbarItem(placement: .topBarLeading) {
                    Button { showHistory = true } label: { Image(systemName: "clock.arrow.circlepath") }
                        .buttonStyle(GlassCircleButtonStyle())
                        .accessibilityLabel("History")
                }
                ToolbarItem(placement: .topBarTrailing) {
                    TidyMenu(chat: chat, onClear: { router.clearedCount += 1 }) { TidyCircleLabel() }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { chat.newChat() } label: { Image(systemName: "square.and.pencil") }
                        .buttonStyle(GlassCircleButtonStyle())
                        .accessibilityLabel("New chat")
                }
            }
            .sheet(isPresented: $showHistory) {
                HistorySheet(chat: chat, onCleared: { router.clearedCount += 1 })
            }
            .sheet(isPresented: $showQueue) { NavigationStack { QueueScreen(inSheet: true, chat: chat) } }
            .sheet(item: $chat.scanChoice) { choice in                // 12-20: "Let me pick the videos"
                ScanPicker(choice: choice) { urls in chat.watchChosen(urls) }
            }
            .photosPicker(isPresented: $showPicker, selection: $picks,
                          maxSelectionCount: max(1, QuietComposer.maxPhotos - attachments.count),
                          selectionBehavior: .ordered, matching: .images)
            .modifier(FilePicking(shown: $showFiles, note: $fileNote, picked: { bring($0) }, memory: $showMemory))
            .fullScreenCover(isPresented: $showCamera) {
                CameraPicker { image in
                    showCamera = false
                    if let image { add([image]); focusSoon() }       // next: say what to change
                }
                .ignoresSafeArea()
            }
            .onChange(of: router.clearedCount) { _, _ in
                input = ""; attachments = []; files = []; picks = []; viewer = nil; cleared += 1
            }
            .sensoryFeedback(.success, trigger: chat.doneCount)
            .sensoryFeedback(.error, trigger: chat.errorCount)
            .sensoryFeedback(.impact, trigger: chat.sendCount)
            .overlay(alignment: .top) { toast }
            .fullScreenCover(item: $viewer) { start in ChatMediaViewer(chat: chat, router: router, start: start.id) }
            .onChange(of: picks) { _, items in
                guard !items.isEmpty else { return }
                let generation = cleared
                Task {
                    var loaded: [UIImage] = []
                    for item in items {
                        if let data = try? await item.loadTransferable(type: Data.self), let ui = UIImage(data: data) {
                            loaded.append(ui)
                        }
                    }
                    if generation == cleared, !loaded.isEmpty {     // not if "clear everything" ran meanwhile
                        add(loaded)
                        focusSoon()                              // next: say what to change
                    }
                    picks = []
                }
            }
            .confirmationDialog("Make a video?",
                                isPresented: Binding(get: { chat.pendingPlan != nil }, set: { if !$0 { chat.pendingPlan = nil } }),
                                titleVisibility: .visible) {
                Button("Make video") { if let p = chat.pendingPlan { chat.pendingPlan = nil; chat.run(p) } }
                Button("Cancel", role: .cancel) { chat.pendingPlan = nil }
            } message: {
                Text("About 2–3 minutes on your computer.")
            }
        }
    }

    /// A short message that hides itself (saved to Photos, can't save, and so on).
    @ViewBuilder private var toast: some View {
        if let text = chat.notice {
            Text(text)
                .font(.subheadline)
                .padding(.horizontal, 14).padding(.vertical, 10)
                .background(.regularMaterial, in: Capsule())
                .padding(.top, 8)
                .transition(.move(edge: .top).combined(with: .opacity))
                .task(id: text) {
                    try? await Task.sleep(nanoseconds: 3_000_000_000)
                    withAnimation { chat.notice = nil }
                }
                .onTapGesture { chat.notice = nil }
        }
    }

    // MARK: messages

    /// Where the newest turn starts: my last message (everything after it belongs to it).
    private var turnStart: Int { chat.messages.lastIndex { $0.role == .me } ?? 0 }

    /// 12-23 (the owner: the chat "auto scrolls and moves constantly"): the list never follows a reply. Sending puts
    /// my message at the top once, and the answer, job cards and scan finds are written into the space below it. That
    /// space is there from the start (the newest turn is at least one screen tall), so nothing moves as it fills. A
    /// longer answer runs on below, and the round arrow goes to its end. Do not add scrolling on text, message
    /// count, jobs or status, nor a size-change scroll anchor: each of those was a source of the jumping.
    private var messageList: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    if chat.messages.isEmpty {
                        emptyState
                    }
                    ForEach(chat.messages.prefix(turnStart)) { row($0) }
                    newestTurn
                        .frame(minHeight: chat.messages.isEmpty ? 0 : room.height, alignment: .top)
                        .id("turn")
                }
                .padding()
            }
            .defaultScrollAnchor(.bottom, for: .initialOffset)      // a conversation opens at its end
            .onScrollGeometryChange(for: CGSize.self) { g in
                CGSize(width: g.containerSize.width,
                       height: max(0, g.containerSize.height - g.contentInsets.top - g.contentInsets.bottom))
            } action: { _, now in
                // The tallest at this width: the keyboard coming and going must not resize the turn under the reader.
                room = CGSize(width: now.width, height: now.width == room.width ? max(room.height, now.height) : now.height)
            }
            .scrollDismissesKeyboard(.interactively)
            .simultaneousGesture(TapGesture().onEnded { typing = false })
            .onChange(of: chat.messages.last { $0.role == .me }?.id) { _, mine in
                if mine != nil { proxy.scrollTo("turn", anchor: .top) }
            }
            .onChange(of: scanJump) { _, _ in proxy.scrollTo("scan", anchor: .top) }
            .onChange(of: keyboard.visible) { _, up in
                // I tapped the message box while looking at the end: keep the end above the keyboard (once, and never
                // while a reply is being written).
                guard up, !endHidden, chat.busy == nil else { return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
                    guard endHidden, chat.busy == nil else { return }
                    withAnimation { proxy.scrollTo("bottom", anchor: .bottom) }
                }
            }
            .overlay(alignment: .bottom) {
                if endHidden, !chat.messages.isEmpty {
                    Button { withAnimation { proxy.scrollTo("turn", anchor: .bottom) } } label: {
                        Image(systemName: "arrow.down")
                    }
                    .buttonStyle(GlassCircleButtonStyle())
                    .accessibilityLabel("Go to the end")
                    .padding(.bottom, 10)
                }
            }
            .id(chat.conversation.id)               // another conversation is a fresh list, opened at its end
        }
    }

    /// My last message and everything after it. Not lazy, so its height is real and never an estimate.
    private var newestTurn: some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(chat.messages.suffix(from: turnStart)) { row($0) }
            if let live = chat.scanLive, live.conversation == chat.conversation.id, !anchoredHere(live) {
                // Its message is gone or further up. The card changes height as it works, and above the reader that
                // would push the text around, so it comes along to the newest turn, below the words.
                scanCard(live)
            }
            if let busy = chat.busy {
                // 11-17: Stop here ends the thinking only; the computer's pictures and videos are the job
                // bubbles' own (each has its own Stop), so a chat reply no longer stops them.
                WorkingRow(text: busy, progress: chat.progress ?? store.progress.values.first,
                           showLine: desktop.isOn ? { showQueue = true } : nil)
                    .id("working")
            }
            ForEach(chat.jobs.filter { $0.conversation == chat.conversation.id }) { job in
                JobCard(job: job, stop: { chat.cancelJob(job.id) }, showLine: { showQueue = true })
                    .id(job.id)
            }
            Color.clear.frame(height: 1).id("bottom")
                .onGeometryChange(for: Bool.self) { [composerTop] g in
                    g.frame(in: .global).minY > composerTop + 8
                } action: { endHidden = $0 }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private func row(_ m: Message) -> some View {
        // The reply being written shows its progress instead of an empty bubble.
        if m.id == chat.messages.last?.id, m.role == .fixer, m.text.isEmpty, m.image == nil, m.video == nil, m.memo == nil,
           chat.busy != nil {
            EmptyView()
        } else {
            MessageView(message: m, conversation: chat.conversation.id,
                        onOpenPhoto: { viewer = ChatViewerStart(id: m.id) },
                        onOpenVideo: { viewer = ChatViewerStart(id: m.id) },
                        onRetry: { chat.retry(m.id) },
                        onOpenQueue: { showQueue = true },
                        skillOpen: m.id == chat.messages.last(where: { $0.skill != nil })?.id,
                        canAnswer: chat.canSend && desktop.isOn,
                        onSkill: { chat.answerSkill(m.id, yes: $0) })
                .id(m.id)
        }
        // 12-20: a video scan's live card sits under the message that started it. The scan runs beside
        // the chat, so newer messages (mine, the replies, its pictures) go below the card.
        if let live = chat.scanLive, live.conversation == chat.conversation.id, live.anchor == m.id, anchoredHere(live) {
            scanCard(live)
        }
    }

    /// The message that started the scan is part of the newest turn.
    private func anchoredHere(_ live: ScanLive) -> Bool {
        chat.messages.suffix(from: turnStart).contains { $0.id == live.anchor }
    }

    /// The live card of a running video scan. Its two buttons act on the scan only, never on a chat reply.
    private func scanCard(_ live: ScanLive) -> some View {
        ScanCard(live: live, onFinish: { chat.finishScan() }, onStop: { chat.stopScan() },
                 onOpenLink: { if let u = URL(string: $0) { openURL(u) } },
                 onJudge: { key, ok in chat.judgeSuspect(key, ok: ok) },
                 onSkip: { chat.skipScanVideo() })
            .id("scan")
    }

    private var emptyState: some View {
        VStack(spacing: 16) {
            Image(systemName: "wand.and.stars").font(.system(size: 36)).foregroundStyle(.secondary)
            Text("What would you like to do?").font(.headline)
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 12), GridItem(.flexible(), spacing: 12)], spacing: 12) {
                startTile("Make a picture", "photo.badge.plus", "Describe it and Fixer draws it") {
                    input = "Make a picture of "; focusSoon()
                }
                startTile("Edit a photo", "wand.and.stars", "Pick a photo, then say what to change") {
                    showPicker = true
                }
                startTile("Ask anything", "bubble.left", "Questions, ideas, answers") {
                    focusSoon()
                }
                startTile("Make with full control", "paintbrush.pointed", "Choose the model and every setting") {
                    router.tab = .make
                }
            }
        }
        .padding(.top, 40)
    }

    /// Focus the message field once the tap (or the photo picker closing) has finished; set in the same moment it
    /// was dropped and the keyboard never came up.
    private func focusSoon() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { typing = true }
    }

    private func startTile(_ title: String, _ icon: String, _ note: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(alignment: .leading, spacing: 6) {
                Image(systemName: icon).font(.title3)
                Text(title).font(.subheadline.weight(.semibold)).multilineTextAlignment(.leading)
                Text(note).font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.leading)
            }
            .frame(maxWidth: .infinity, minHeight: 96, alignment: .topLeading)
            .padding(12)
            .background(Color(.secondarySystemBackground))
            .clipShape(RoundedRectangle(cornerRadius: 14))
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
    }

    // MARK: input

    /// Adds photos to the message being written, in order, up to the most one message can hold.
    private func add(_ photos: [UIImage]) {
        attachments = Array((attachments + photos).prefix(QuietComposer.maxPhotos))
    }

    /// Files picked in the Files app: pictures join the photos, everything else goes along as it is.
    private func bring(_ urls: [URL]) {
        let generation = cleared
        let used = files.reduce(0) { $0 + $1.data.count }
        Task {
            let got = await Task.detached(priority: .userInitiated) { () -> (files: [FileToSend], left: [String]) in
                var out: [FileToSend] = [], left: [String] = [], size = used
                for url in urls.prefix(10) {
                    let open = url.startAccessingSecurityScopedResource()
                    defer { if open { url.stopAccessingSecurityScopedResource() } }
                    let length = (try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0
                    guard size + length <= 25_000_000, let data = try? Data(contentsOf: url), size + data.count <= 25_000_000 else {
                        left.append(url.lastPathComponent)
                        continue
                    }
                    size += data.count
                    out.append(FileToSend(name: url.lastPathComponent, data: data))
                }
                return (out, left)
            }.value
            guard generation == cleared else { return }          // "clear everything" ran meanwhile
            for f in got.files {
                if attachments.count < QuietComposer.maxPhotos, let picture = UIImage(data: f.data) { add([picture]) }
                else if files.count < 10 { files.append(f) }
            }
            if !got.left.isEmpty {
                fileNote = "Not added: \(got.left.joined(separator: ", ")). One message can carry 25 MB of files."
            }
            focusSoon()
        }
    }

    private func send() {
        let text = input
        let photos = attachments
        let along = files
        files = []
        input = ""
        attachments = []
        typing = false                  // the keyboard makes room for the answer
        chat.send(text, attachments: photos, files: along)
    }
}

/// The Files picker, and what it says when something is too big.
private struct FilePicking: ViewModifier {
    @Binding var shown: Bool
    @Binding var note: String?
    let picked: ([URL]) -> Void
    @Binding var memory: Bool             // the memory page, over the chat

    func body(content: Content) -> some View {
        content
            .sheet(isPresented: $memory) {
                NavigationStack {
                    MemoryScreen().toolbar { ToolbarItem(placement: .topBarLeading) { Button("Done") { memory = false } } }
                }
            }
            .fileImporter(isPresented: $shown, allowedContentTypes: [.item], allowsMultipleSelection: true) { result in
                if case .success(let urls) = result { picked(urls) }
            }
            .alert("Files", isPresented: Binding(get: { note != nil }, set: { if !$0 { note = nil } })) {
                Button("OK") { note = nil }
            } message: {
                Text(note ?? "")
            }
    }
}

/// Which message the viewer opens on.
struct ChatViewerStart: Identifiable { let id: UUID }

/// The chat's side of the shared viewer: every picture and video in the conversation, newest last. Any picture can be
/// changed, painted, cut out, upscaled or animated; the work runs in the conversation, so the viewer closes.
struct ChatMediaViewer: View {
    @ObservedObject var chat: Chat
    let router: AppRouter
    @State private var current: UUID

    init(chat: Chat, router: AppRouter, start: UUID) {
        self.chat = chat
        self.router = router
        _current = State(initialValue: start)
    }

    private var items: [MediaItem] {
        let conv = chat.conversation.id
        return chat.messages.compactMap { m -> MediaItem? in
            if let file = m.image {
                return MediaItem(id: m.id, kind: .picture, source: .chat(conv: conv, file: file), libraryID: m.libraryID,
                                 enhanced: m.enhanced)
            }
            if let video = m.video {
                // The viewer makes the playable copy itself when the page appears (and again after the app was away).
                return MediaItem(id: m.id, kind: .video, source: .chatClip(conv: conv, file: video),
                                 libraryID: m.libraryID)
            }
            return nil
        }
    }

    private var actions: MediaActions {
        var a = MediaActions()
        a.closesAfterAction = true
        a.undo = { [chat] in chat.undo() }
        a.canUndo = !chat.undoStack.isEmpty
        a.change = { [chat] item, words, mask, _ in chat.apply(.redraw(words, []), to: item.id, mask: mask) }
        a.moreLike = { [chat] item, strong in
            chat.apply(.redraw(strong ? Plan.moreStrong : Plan.moreSubtle, []), to: item.id)
        }
        a.remove = { [chat] item, mask in chat.apply(.remove([]), to: item.id, mask: mask) }
        a.cutOut = { [chat] item, mask in chat.apply(.cutout([]), to: item.id, mask: mask) }
        a.upscale = { [chat] item in chat.apply(.upscale, to: item.id) }
        a.animate = { [chat] item, words in chat.apply(.video(words, fromPhoto: true), to: item.id) }
        a.makeAnother = { [chat, router] item in
            // The Library copy knows the model, words and seed. It can only be read while the Library is open.
            if let lid = item.libraryID, let entry = LibraryStore.shared.entries.first(where: { $0.id == lid }) {
                router.makeAgain = entry.meta
                router.tab = .make
            } else {
                chat.notice = "Unlock the Library once, then try again."
            }
        }
        return a
    }

    var body: some View {
        MediaViewer(items: items, current: $current, actions: actions,
                    busy: chat.busy ?? (chat.phoneWork ? "Drawing on this iPhone…" : nil))
    }
}

/// "Enhanced prompt": the words the computer's chat model wrote from the owner's, shown small under a picture.
struct EnhancedPromptNote: View {
    let text: String
    var body: some View {
        DisclosureGroup {
            Text(text)
                .font(.footnote)
                .foregroundStyle(.secondary)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        } label: {
            Label("Enhanced prompt", systemImage: "sparkles")
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
        .padding(.horizontal, 10)
        .frame(maxWidth: 260)
    }
}

/// A video in the conversation. Its file is sealed, so the player gets a decrypted temporary copy; those copies are
/// deleted when the app goes to the background. The copy is made when the row appears and made again when the app
/// becomes active (or the file is gone), and a clip that can't be read right now shows a plain placeholder.
/// 12-20: a file in the chat (a video scan's report): a Share button over a temporary decrypted copy, made when the
/// row appears and again when the app comes back (the copy is removed when the Library locks).
private struct ChatFile: View {
    let name: String
    let title: String
    let conversation: UUID
    @Environment(\.scenePhase) private var phase
    @State private var url: URL?
    @State private var opened: URL?         // shown in iOS's own viewer

    private var icon: String {
        switch (title as NSString).pathExtension.lowercased() {
        case "zip": return "doc.zipper"
        case "pdf", "docx", "doc", "txt", "md", "rtf": return "doc.text"
        case "xlsx", "xls", "csv", "tsv": return "tablecells"
        case "mp3", "m4a", "wav", "aac", "flac": return "waveform"
        case "mp4", "mov", "webm", "mkv": return "film"
        default: return "doc"
        }
    }

    var body: some View {
        Group {
            if let url {
                HStack(spacing: 8) {
                    Button { opened = url } label: { Label(title, systemImage: icon).lineLimit(2) }
                        .buttonStyle(.bordered)
                    ShareLink(item: url) { Image(systemName: "square.and.arrow.up") }
                        .buttonStyle(.bordered)
                        .accessibilityLabel("Share \(title)")
                }
                .frame(minHeight: 44)
            } else {
                Label(title + " (locked)", systemImage: "lock.fill")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
        .quickLookPreview($opened)
        .task(id: name) { await resolve() }
        .onChange(of: phase) { _, now in if now == .active { Task { await resolve() } } }
    }

    private func resolve() async {
        if let url, FileManager.default.fileExists(atPath: url.path) { return }
        let (file, shown, conv) = (name, title, conversation)
        url = await Task.detached(priority: .userInitiated) { History.namedFile(file, as: shown, in: conv) }.value
    }
}

/// Under a picture or clip that was found: what it is, and the page it came from.
private struct FoundNote: View {
    let title: String
    let link: String?

    var body: some View {
        if let link, let url = URL(string: link) {
            Link(destination: url) {
                Text("\(title) · \(url.host() ?? link)").lineLimit(2).multilineTextAlignment(.leading)
            }
            .font(.footnote)
            .frame(maxWidth: 260, alignment: .leading)
        } else if !title.isEmpty {
            Text(title).font(.footnote).foregroundStyle(.secondary).lineLimit(2).frame(maxWidth: 260, alignment: .leading)
        }
    }
}

private struct ChatVideo: View {
    let name: String
    let conversation: UUID
    var onFull: () -> Void
    @Environment(\.scenePhase) private var phase
    @State private var url: URL?
    @State private var round = 0            // a new player is built whenever the copy was made again

    var body: some View {
        Group {
            if let url {
                InlineVideo(url: url, onFull: onFull).id(round)
            } else {
                RoundedRectangle(cornerRadius: 12)
                    .fill(Color.black.opacity(0.85))
                    .frame(width: 260, height: 146)
                    .overlay {
                        Label("Video unavailable", systemImage: "lock.fill")
                            .font(.footnote).foregroundStyle(.white.opacity(0.7))
                    }
            }
        }
        .task(id: name) { await resolve() }
        .onChange(of: phase) { _, now in if now == .active { Task { await resolve() } } }
    }

    private func resolve() async {
        if let url, FileManager.default.fileExists(atPath: url.path) { return }
        let (file, conv) = (name, conversation)
        let fresh = await Task.detached(priority: .userInitiated) { History.playableVideo(file, in: conv) }.value
        if fresh != nil || url != nil { round += 1 }
        url = fresh
    }
}

struct MessageView: View {
    let message: Message
    let conversation: UUID
    let onOpenPhoto: () -> Void
    var onOpenVideo: () -> Void = {}
    var onRetry: () -> Void = {}
    var onOpenQueue: () -> Void = {}
    var skillOpen = false               // 12-24: the newest skill question in the chat: its buttons show
    var canAnswer = false
    var onSkill: (Bool) -> Void = { _ in }
    @State private var selecting = false        // the words on a page of their own, to select any part

    /// The words as they read, without the ** and # of the formatting.
    private var words: String { message.role == .fixer ? ReplyText.plain(message.text) : message.text }
    /// The message as drawn: the computer's written skill question is left out where its card stands for it.
    private var shownText: String { message.skill == nil ? message.text : SkillAsk.without(message.text) }

    @ViewBuilder private var wordsMenu: some View {
        Button { Clip.copy(words) } label: { Label("Copy", systemImage: "doc.on.doc") }
        Button { selecting = true } label: { Label("Select text", systemImage: "selection.pin.in.out") }
        ShareLink(item: words) { Label("Share", systemImage: "square.and.arrow.up") }
    }

    var body: some View {
        HStack {
            if message.role == .me { Spacer(minLength: 40) }
            VStack(alignment: message.role == .me ? .trailing : .leading, spacing: 6) {
                if let name = message.image, let ui = message.found == true ? History.preview(name, in: conversation)
                                                                             : History.image(name, in: conversation) {
                    Button(action: onOpenPhoto) {
                        Image(uiImage: ui)
                            .resizable()
                            .scaledToFit()
                            .frame(maxWidth: 260, maxHeight: 300)
                            .clipShape(RoundedRectangle(cornerRadius: Fx.bubbleRadius, style: .continuous))
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Open picture")
                    .contextMenu {
                        Button { Clip.copy(History.image(name, in: conversation) ?? ui) } label: { Label("Copy picture", systemImage: "doc.on.doc") }
                        ShareLink(item: Image(uiImage: ui), preview: SharePreview("Photo", image: Image(uiImage: ui)))
                    }
                    if let others = message.others, !others.isEmpty {
                        LazyVGrid(columns: Array(repeating: GridItem(.fixed(80), spacing: 6), count: 3), spacing: 6) {   // the rest, numbered
                            ForEach(Array(others.enumerated()), id: \.element) { i, name in
                                if let more = History.image(name, in: conversation) {
                                    Image(uiImage: more).resizable().scaledToFill()
                                        .frame(width: 80, height: 80)
                                        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
                                        .overlay(alignment: .bottomLeading) { PhotoNumber(i + 2) }
                                        .contextMenu {
                                            Button { Clip.copy(more) } label: { Label("Copy picture", systemImage: "doc.on.doc") }
                                        }
                                        .accessibilityLabel("Photo \(i + 2)")
                                }
                            }
                        }
                    }
                    if let enhanced = message.enhanced, !enhanced.isEmpty { EnhancedPromptNote(text: enhanced) }
                }
                if let name = message.video {
                    ChatVideo(name: name, conversation: conversation, onFull: onOpenVideo)
                }
                if let memo = message.memo { MemoryNote(id: memo, action: message.memoAction ?? "add") }
                if message.found == true { FoundNote(title: message.source ?? "", link: message.link) }
                ForEach(message.sent ?? [], id: \.file) { f in
                    ChatFile(name: f.file, title: f.name, conversation: conversation)
                }
                if let name = message.file {
                    ChatFile(name: name, title: message.fileName ?? "report.zip", conversation: conversation)
                }
                if let thought = message.thought, !thought.isEmpty {
                    DisclosureGroup {
                        Text(thought)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } label: {
                        Label(message.text.isEmpty ? "Thinking…" : "Thought for \(Int((message.thoughtSeconds ?? 0).rounded())) s",
                              systemImage: "brain")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                    .padding(.horizontal, 10)
                }
                if !shownText.isEmpty {
                    if message.error == true {
                        VStack(alignment: .leading, spacing: 8) {
                            Label(message.text, systemImage: "exclamationmark.triangle.fill")
                                .font(.subheadline)
                                .foregroundStyle(.red)
                            if message.retry != nil {
                                Button("Retry", action: onRetry)
                                    .buttonStyle(.bordered)
                                    .tint(.red)
                                    .frame(minHeight: 44)
                            }
                            if message.queueLink == true {
                                Button("See what's running", action: onOpenQueue)
                                    .buttonStyle(.bordered)
                                    .frame(minHeight: 44)
                            }
                        }
                        .padding(10)
                        .background(Color.red.opacity(0.12))
                        .clipShape(RoundedRectangle(cornerRadius: Fx.bubbleRadius, style: .continuous))
                        .contextMenu { wordsMenu }
                    } else {
                        Group {
                            if message.role == .fixer { ReplyText(text: shownText) } else { Text(shownText) }
                        }
                            .padding(10)
                            .padding(.horizontal, 4)
                            .background(message.role == .me ? Fx.bubbleMe : Fx.bubbleFixer)
                            .clipShape(RoundedRectangle(cornerRadius: Fx.bubbleRadius, style: .continuous))
                            // 12-23: press and hold for Copy. Per-paragraph text selection took that same press and could
                            // only ever copy one paragraph.
                            .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: Fx.bubbleRadius, style: .continuous))
                            .contextMenu { wordsMenu }
                    }
                }
                if let ask = message.skill {
                    SkillAskCard(ask: ask, open: skillOpen && Date().timeIntervalSince(message.date) < SkillAsk.lasts,
                                 canAnswer: canAnswer, onAnswer: onSkill)
                }
                // which model on the computer wrote it
                if message.role == .fixer, message.error != true, !message.text.isEmpty, let writer = message.writer {
                    Text(writer).font(.caption2).foregroundStyle(.secondary).padding(.horizontal, 14)
                }
            }
            if message.role == .fixer { Spacer(minLength: 40) }
        }
        .sheet(isPresented: $selecting) { SelectTextSheet(text: words) }
    }
}

/// A reply drawn as formatted text (11-17: replies arrived as one wall with the ** showing): paragraphs with space
/// between them, headings, bullet and numbered lists with hanging indents, quotes, code blocks, and **bold**,
/// *italics*, `code` and links inside lines. Works while the reply is still streaming in.
struct ReplyText: View {
    let text: String

    enum Block: Hashable {
        case heading(String, Int), paragraph(String), bullet(String, Int), numbered(String, String, Int)
        case quote(String), code(String), rule
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(Self.blocks(text).enumerated()), id: \.offset) { _, block in
                view(block)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private func view(_ block: Block) -> some View {
        switch block {
        case .heading(let s, let level):
            Text(Self.inline(s)).font(level <= 1 ? .title3.bold() : level == 2 ? .headline : .subheadline.bold())
                .padding(.top, 4)
        case .paragraph(let s):
            Text(Self.inline(s))
        case .bullet(let s, let depth):
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(depth == 0 ? "•" : "◦").foregroundStyle(.secondary)
                Text(Self.inline(s))
            }
            .padding(.leading, CGFloat(depth) * 16)
        case .numbered(let n, let s, let depth):
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(n + ".").monospacedDigit().foregroundStyle(.secondary)
                Text(Self.inline(s))
            }
            .padding(.leading, CGFloat(depth) * 16)
        case .quote(let s):
            Text(Self.inline(s)).foregroundStyle(.secondary).italic()
                .padding(.leading, 10)
                .overlay(alignment: .leading) { Rectangle().fill(Color.secondary.opacity(0.4)).frame(width: 3) }
        case .code(let s):
            ScrollView(.horizontal, showsIndicators: false) {
                Text(s).font(.system(.footnote, design: .monospaced)).padding(8).padding(.trailing, 40)
            }
            .frame(minHeight: 44)
            .background(Color(.tertiarySystemBackground))
            .clipShape(RoundedRectangle(cornerRadius: 8))
            .overlay(alignment: .topTrailing) {
                Button { Clip.copy(s) } label: {
                    Image(systemName: "doc.on.doc").font(.footnote).foregroundStyle(.secondary).iconButton()
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Copy this code")
            }
        case .rule:
            Divider()
        }
    }

    /// 12-23: remembered per line. While a reply is written every line above the last is unchanged, and formatting them all
    /// again for each new word is what made long replies drag.
    static func inline(_ s: String) -> AttributedString {
        let key = s as NSString
        if let hit = formatted.object(forKey: key) { return hit.text }
        let opts = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        let made = (try? AttributedString(markdown: s, options: opts)) ?? AttributedString(s)
        formatted.setObject(Formatted(made), forKey: key)
        return made
    }

    private final class Formatted {
        let text: AttributedString
        init(_ text: AttributedString) { self.text = text }
    }
    private static let formatted: NSCache<NSString, Formatted> = {
        let c = NSCache<NSString, Formatted>()
        c.countLimit = 1500
        return c
    }()

    /// The reply as plain words, for copying: what is on screen, without the formatting marks.
    static func plain(_ text: String) -> String {
        func bare(_ s: String) -> String { String(inline(s).characters) }
        func pad(_ depth: Int) -> String { String(repeating: "  ", count: depth) }
        var out = "", lastWasItem = false
        for block in blocks(text) {
            var line = "", item = false
            switch block {
            case .heading(let s, _), .paragraph(let s), .quote(let s): line = bare(s)
            case .bullet(let s, let depth): line = pad(depth) + "• " + bare(s); item = true
            case .numbered(let n, let s, let depth): line = pad(depth) + n + ". " + bare(s); item = true
            case .code(let s): line = s
            case .rule: continue
            }
            if !out.isEmpty { out += item && lastWasItem ? "\n" : "\n\n" }
            out += line
            lastWasItem = item
        }
        return out
    }

    static func blocks(_ text: String) -> [Block] {
        var out: [Block] = []
        var para: [String] = []
        var code: [String]? = nil
        func flush() {
            if !para.isEmpty { out.append(.paragraph(para.joined(separator: "\n"))); para = [] }
        }
        for raw in text.components(separatedBy: "\n") {
            let line = raw.replacingOccurrences(of: "\t", with: "    ")
            let t = line.trimmingCharacters(in: .whitespaces)
            if t.hasPrefix("```") {
                if let c = code { out.append(.code(c.joined(separator: "\n"))); code = nil } else { flush(); code = [] }
                continue
            }
            if code != nil { code?.append(line); continue }
            let depth = min(3, (line.prefix { $0 == " " }.count) / 2)
            if t.isEmpty { flush(); continue }
            if t.hasPrefix("#") {
                let level = t.prefix { $0 == "#" }.count
                let body = t.dropFirst(level).trimmingCharacters(in: .whitespaces)
                if !body.isEmpty, level <= 6 { flush(); out.append(.heading(body, level)); continue }
            }
            if t == "---" || t == "***" || t == "___" { flush(); out.append(.rule); continue }
            if t.hasPrefix("> ") { flush(); out.append(.quote(String(t.dropFirst(2)))); continue }
            if let first = t.first, "-*•+".contains(first), t.dropFirst().first == " " {
                flush(); out.append(.bullet(t.dropFirst(2).trimmingCharacters(in: .whitespaces), depth)); continue
            }
            let digits = t.prefix { $0.isNumber }
            if !digits.isEmpty, digits.count <= 3 {
                let rest = t.dropFirst(digits.count)
                if let m = rest.first, m == "." || m == ")", rest.dropFirst().first == " " {
                    flush()
                    out.append(.numbered(String(digits), rest.dropFirst(2).trimmingCharacters(in: .whitespaces), depth))
                    continue
                }
            }
            para.append(t)
        }
        if let c = code { out.append(.code(c.joined(separator: "\n"))) }   // still streaming: show it anyway
        flush()
        return out
    }
}

struct HistorySheet: View {
    @ObservedObject var chat: Chat
    var onCleared: () -> Void = {}
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var library = LibraryStore.shared
    @State private var items: [Conversation] = []
    @State private var lockedCount = 0          // conversations that stay sealed until the owner unlocks
    @State private var lockedNote: String?

    var body: some View {
        NavigationStack {
            List {
                if items.isEmpty, lockedCount == 0 {
                    Text("No saved conversations yet.").foregroundStyle(.secondary)
                }
                if lockedCount > 0, library.state != .unlocked {
                    lockedRow
                }
                if let lockedNote {
                    Text(lockedNote).font(.footnote).foregroundStyle(.red)
                }
                ForEach(items) { c in
                    Button {
                        Task { await openConversation(c) }
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(c.title).lineLimit(1)
                            Text(c.updated.formatted(date: .abbreviated, time: .shortened)).font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                }
                .onDelete { idx in
                    for i in idx { chat.deleteConversation(items[i].id) }
                    items.remove(atOffsets: idx)
                }
                TidyFreeSection()
                TidyEraseSection(chat: chat, onClear: onCleared, onFinished: { dismiss() })
            }
            .navigationTitle("History")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("New chat") { chat.newChat(); dismiss() } }
                ToolbarItem(placement: .topBarTrailing) { Button("Done") { dismiss() } }
            }
            .onAppear { chat.save(); reload() }
            .task { await askIfLocked() }
            .onChange(of: library.state) { _, now in if now != .unlocking { reload() } }
        }
    }

    private func reload() {
        items = History.list()
        lockedCount = History.lockedCount
    }

    /// Sealed conversations need the owner: asked once when the sheet opens (Cancel leaves the Unlock row).
    private func askIfLocked() async {
        // automatic: a Face ID prompt the owner cancelled isn't raised again each time History opens (the row's
        // Unlock button still asks).
        if History.lockedCount > 0, library.state != .unlocked { await library.unlock(automatic: true); reload() }
    }

    private func unlockAndReload() async {
        await library.unlock()
        reload()
    }

    /// Opens a saved conversation. Its pictures and videos may be sealed too (the conversation can be readable
    /// because it was written this run); the owner is asked before it opens so nothing shows up blank.
    private func openConversation(_ c: Conversation) async {
        lockedNote = nil
        if History.hasLockedFiles(c.id), library.state != .unlocked { await library.unlock() }
        if History.hasLockedFiles(c.id) {
            lockedNote = "Unlock with Face ID or your passcode to open this conversation."
            reload()
            return
        }
        chat.open(History.load(c.id) ?? c)          // the saved copy, with any results that arrived while it was locked
        dismiss()
    }

    private var lockedRow: some View {
        HStack(spacing: 12) {
            Image(systemName: "lock.fill").font(.title3).foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 2) {
                Text("\(lockedCount) \(lockedCount == 1 ? "conversation is" : "conversations are") locked")
                if case .unavailable(let why) = library.state {
                    Text(why).font(.footnote).foregroundStyle(.secondary)
                } else {
                    Text("Unlock with Face ID or your passcode to see \(lockedCount == 1 ? "it" : "them").")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            Spacer()
            if library.state == .unlocking {
                ProgressView()
            } else if case .unavailable = library.state {
                EmptyView()
            } else {
                Button("Unlock") { Task { await unlockAndReload() } }
                    .buttonStyle(.borderedProminent)
                    .frame(minHeight: 44)
            }
        }
    }
}

struct ToolChip: View {
    let title: String
    let icon: String
    let on: Bool
    let action: () -> Void
    var body: some View {
        Button(action: action) {
            Label(title, systemImage: icon)
                .font(.subheadline)
                .padding(.horizontal, 12).padding(.vertical, 7)
                .background(on ? Color.accentColor.opacity(0.3) : Color(.secondarySystemBackground))
                .clipShape(Capsule())
        }
        .buttonStyle(.plain)
    }
}

/// Download/loading state of the on-device chat model, when it isn't simply ready.
struct BrainStatusBar: View {
    @ObservedObject private var brain = Brain.shared
    var body: some View {
        switch brain.state {
        case .downloading(let p):
            VStack(alignment: .leading, spacing: 4) {
                Text("Downloading chat model… \(Int(p * 100))%").font(.footnote)
                ProgressView(value: p)
            }.padding(.horizontal).padding(.vertical, 6)
        case .loading:
            HStack { ProgressView(); Text("Loading chat model…").font(.footnote) }.padding(6)
        case .failed(let msg):
            Text("The chat model couldn't load: \(msg)").font(.footnote).foregroundStyle(.red).padding(6)
        default:
            EmptyView()
        }
    }
}

extension View {
    /// Icon-only buttons get a 44 pt tap area.
    func iconButton() -> some View {
        self.frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
    }
}

/// 11-19: the chat's title with a small light beside it showing where the NEXT answer comes from: steady accent =
/// the computer; a slow, soft pulse = this iPhone while the computer starts (it takes over once ready); dim = this
/// iPhone (no computer). Same rule as `Chat.send` (`Desktop.answerSource`), re-checked every 30 s because the
/// computer's readiness goes stale on its own.
struct AnswerSourceTitle: View {
    let title: String
    @ObservedObject private var desktop = Desktop.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var pulse = false

    var body: some View {
        TimelineView(.periodic(from: .now, by: 30)) { _ in
            let source = desktop.answerSource
            VStack(spacing: 1) {
                Text(title).font(.headline).lineLimit(1)
                HStack(spacing: 5) {
                    Circle()
                        .fill(color(source))
                        .frame(width: 7, height: 7)
                        .shadow(color: source == .computer ? Fx.accent.opacity(0.7) : .clear, radius: 3)
                        .opacity(source == .iPhoneWarming && pulse ? 0.35 : 1)
                    Text(caption(source)).font(.caption2).foregroundStyle(Fx.secondaryText).lineLimit(1)
                }
            }
            .onAppear { startPulse(source) }
            .onChange(of: source) { _, now in startPulse(now) }
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(title)
            .accessibilityValue(spoken(source))
        }
    }

    private func color(_ s: Desktop.AnswerSource) -> Color {
        switch s {
        case .computer: Fx.accent
        case .iPhoneWarming: Fx.accentSoftText
        case .iPhone: Fx.secondaryText.opacity(0.6)
        }
    }

    private func caption(_ s: Desktop.AnswerSource) -> String {
        switch s {
        case .computer: "on computer"
        case .iPhoneWarming: "on iPhone · computer starting"
        case .iPhone: "on iPhone"
        }
    }

    private func spoken(_ s: Desktop.AnswerSource) -> String {
        switch s {
        case .computer: "Answering on your computer"
        case .iPhoneWarming: "Answering on this iPhone while your computer starts"
        case .iPhone: "Answering on this iPhone"
        }
    }

    private func startPulse(_ s: Desktop.AnswerSource) {
        guard s == .iPhoneWarming, !reduceMotion else {
            withTransaction(Transaction(animation: nil)) { pulse = false }   // ends the repeating pulse cleanly
            return
        }
        withAnimation(.easeInOut(duration: 1.4).repeatForever(autoreverses: true)) { pulse = true }
    }
}
