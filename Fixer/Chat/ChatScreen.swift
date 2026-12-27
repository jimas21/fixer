import AVKit
import PhotosUI
import QuickLook
import SwiftUI
import UniformTypeIdentifiers

/// Everything a row shows. Equal facts look the same.
private struct RowFacts: Equatable, @unchecked Sendable {
    let message: Message
    let conversation: UUID
    let worked: Bool
    let quiet: QuietInfo?
    let live: LiveWork?
    let job: Chat.Job?
    let busy: String?
    let progress: Double?
    let hasQueue: Bool
    let skillOpen: Bool
    let canAnswer: Bool
    let workOpen: Bool
}

/// A row that is drawn again only when its facts change. MessageView takes closures, which never compare equal, so every
/// bubble was drawn again for each new word and each key typed.
private struct SteadyRow: View, Equatable {
    let facts: RowFacts
    let draw: (RowFacts) -> MessageView

    nonisolated static func == (a: SteadyRow, b: SteadyRow) -> Bool { a.facts == b.facts }

    var body: some View { draw(facts) }
}

/// The whole app: one full-height conversation, like any AI chat. Photos and results appear inside it. The photo
/// being worked on shows as a small thumbnail above the message box; tap any picture to open it full screen
/// (paint an area, remove, cut out, upscale, undo, save, share).
struct ChatScreen: View {
    @ObservedObject var chat: Chat
    var onBack: (() -> Void)? = nil         // the Roleplay tab's chat: back to the characters
    @EnvironmentObject private var router: AppRouter
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var lock = AppLock.shared
    @ObservedObject private var chatModels = ChatModels.shared     // the header's "changed" dot follows Options
    @ObservedObject private var store = ModelStore.shared
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var rules = Rules.shared        // `desktop.isOn` goes by its switch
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
    @State private var screenBottom: CGFloat = 0            // the screen's lower safe edge, for the + menu's place
    @State private var modeOpen = false
    @State private var roleOpen: RoleTag?   // the character whose page is open
    @State private var plusOpen = false
    @State private var showScanner = false
    @State private var showDrawing = false
    @State private var showScanVideo = false
    @State private var showOptions = false
    @State private var showVoice = false
    @State private var voiceEnded = 0       // bumped when voice mode closes: the chat shows its end
    @State private var afterOptions: AfterOptions?          // what Options asked for, opened once it has closed

    private enum AfterOptions { case memory, queue }
    private struct Draft { var input = "", attachments: [UIImage] = [], files: [FileToSend] = [] }
    @State private var drafts: [String: Draft] = [:]         // what is typed in the other modes stays there
    @State private var draftRoom = Modes.shared.room          // the mode the words in the bar belong to
    @State private var shutDraft: (room: String, draft: Draft)?     // what was typed when Fixer locked
    /// The bar of a chat shown in a higher mode, as it was when it went up, and its mode.
    @State private var below: (room: String, draft: Draft, movedUp: Int)?

    /// This chat was open when Fixer locked: its messages wait for Face ID.
    private var hidden: Bool { lock.hiddenChat == chat.conversation.id }

    var body: some View {
        NavigationStack {
            walled
                .navigationDestination(isPresented: $showHistory) {
                    HistoryScreen(chat: chat, close: { showHistory = false })
                }
        }
    }

    private var screen: some View {
        Group {
            if hidden {
                FxEmpty("Chat Locked", icon: "lock", button: "Unlock") { Task { await AppLock.shared.unlock() } }
            } else {
                messageList
            }
        }
        .safeAreaInset(edge: .top, spacing: 0) { header }
        .safeAreaInset(edge: .bottom, spacing: 0) { dock }
        .tabBarClearance(fade: false)
        .background(Fx.canvas.ignoresSafeArea())
        .toolbar(.hidden, for: .navigationBar)
        .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).maxY } action: { screenBottom = $0 }
        .modeMenu(isPresented: $modeOpen)
        .plusMenu(isPresented: $plusOpen, bottom: plusBottom,
                  onCamera: { showCamera = true },
                  onScanDocument: { showScanner = true },
                  onPhotos: { showPicker = true },
                  onFiles: { showFiles = true },
                  onDrawing: { showDrawing = true },
                  onPaste: { image in add([image]); ClipboardWatch.shared.used(); focusSoon() },
                  onScanVideo: { showScanVideo = true })
    }

    private var plusBottom: CGFloat { composerTop.isFinite ? max(0, screenBottom - composerTop) + 8 : 80 }

    private var sheets: some View {
        screen
            .sheet(isPresented: $showQueue) { FxSheetStack { QueueScreen(inSheet: true, chat: chat) } }
            .sheet(item: $roleOpen) { tag in FxSheetStack { RolePage(chat: chat, id: tag.id) } }
            .sheet(isPresented: $showMemory) { FxSheetStack { MemoryScreen(leading: .close) } }
            .sheet(isPresented: $showScanVideo) { ScanVideoSheet { words in deliver(words) } }
            .sheet(isPresented: $showOptions, onDismiss: openAfterOptions) {
                ChatOptionsSheet(chat: chat, onMemory: { afterOptions = .memory }, onQueue: { afterOptions = .queue })
            }
            .sheet(item: scanChoice) { choice in                // 12-20: "Let me pick the videos"
                ScanPicker(choice: choice) { urls in chat.watchChosen(urls) }
            }
    }

    /// Two screens share the chat: only the Chat tab's asks.
    private var scanChoice: Binding<ScanChoice?> {
        Binding<ScanChoice?>(get: { onBack == nil ? chat.scanChoice : nil }, set: { if onBack == nil { chat.scanChoice = $0 } })
    }

    private var pickers: some View {
        sheets
            .photosPicker(isPresented: $showPicker, selection: $picks,
                          maxSelectionCount: max(1, QuietComposer.maxPhotos - attachments.count),
                          selectionBehavior: .ordered, matching: .images)
            .modifier(FilePicking(shown: $showFiles, note: $fileNote, picked: { bring($0) }))
            .fullScreenCover(isPresented: $showCamera) {
                CameraPicker { image in
                    showCamera = false
                    if let image { add([image]); focusSoon() }       // next: say what to change
                }
                .ignoresSafeArea()
            }
            .fullScreenCover(isPresented: $showScanner) {
                DocumentScanner { pages in
                    showScanner = false
                    if !pages.isEmpty { add(pages); focusSoon() }
                }
                .ignoresSafeArea()
            }
            .fullScreenCover(isPresented: $showDrawing) {
                DrawingPad { drawing in
                    showDrawing = false
                    if let drawing { add([drawing]); focusSoon() }
                }
            }
            .fullScreenCover(item: $viewer) { start in ChatMediaViewer(chat: chat, router: router, start: start.id) }
    }

    private var watched: some View {
        pickers
            .fullScreenCover(isPresented: $showVoice, onDismiss: { voiceEnded += 1 }) {
                VoiceScreen(chat: chat, send: { deliver($0) }, close: { showVoice = false })
            }
            .onChange(of: router.clearedCount) { _, _ in
                input = ""; attachments = []; files = []; picks = []; viewer = nil; plusOpen = false; cleared += 1
                drafts = [:]; shutDraft = nil; below = nil
            }
            .onChange(of: hidden) { _, now in
                if now { closeAll() }
            }
            .sensoryFeedback(.success, trigger: chat.doneCount)
            .sensoryFeedback(.error, trigger: chat.errorCount)
            .sensoryFeedback(.impact, trigger: chat.sendCount)
            .onChange(of: picks) { _, items in loadPicked(items) }
    }

    private func closeAll() {
        viewer = nil; plusOpen = false; showOptions = false; showVoice = false; typing = false; roleOpen = nil
    }

    private func loadPicked(_ items: [PhotosPickerItem]) {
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

    /// What is typed stays in its mode, and none of it shows while Fixer is locked.
    private var walled: some View {
        watched
            .onChange(of: modes.room) { _, now in follow(now) }
            .onChange(of: chat.sentBack) { _, _ in giveBack() }        // the shown chat was left without a mode change
            .onChange(of: router.tab) { _, tab in noteTab(tab) }
            .onChange(of: lock.sessionHidden) { _, shut in cover(shut) }
    }

    private func noteTab(_ tab: RootTab) {
        let inChat: Bool = tab == .chat || tab == .roleplay
        Speaker.shared.chatOnScreen = inChat
    }

    private func follow(_ now: String) {
        if below?.movedUp != chat.movedUp { below = nil }   // it moved up with a send: the bar is the higher mode's
        // Up with the open chat: the bar stays the chat's own. This mode's stored draft waits for it.
        if chat.wentUp, modes.mode(in: now).level > modes.mode(in: draftRoom).level {
            if below == nil { below = (room: draftRoom, draft: bar, movedUp: chat.movedUp) }
        } else {
            giveBack()
            drafts[draftRoom] = bar
            fill(drafts.removeValue(forKey: now) ?? Draft())
            picks = []
            cleared += 1                               // photos still loading were for the other mode
        }
        draftRoom = now
        viewer = nil
        plusOpen = false
        showOptions = false
        roleOpen = nil
    }

    private func cover(_ shut: Bool) {
        if shut {
            shutDraft = (room: draftRoom, draft: bar)
            fill(Draft())
            showMemory = false
        } else if let kept = shutDraft {
            shutDraft = nil
            guard kept.room == draftRoom else {
                drafts[kept.room] = merged(drafts[kept.room] ?? Draft(), kept.draft)
                return
            }
            input = [kept.draft.input, input].filter { !$0.isEmpty }.joined(separator: "\n")
            attachments = Array((kept.draft.attachments + attachments).prefix(QuietComposer.maxPhotos))
            files = kept.draft.files + files
        }
    }

    private var bar: Draft { Draft(input: input, attachments: attachments, files: files) }

    private func fill(_ draft: Draft) {
        input = draft.input
        attachments = draft.attachments
        files = draft.files
    }

    private func merged(_ first: Draft, _ then: Draft) -> Draft {
        Draft(input: [first.input, then.input].filter { !$0.isEmpty }.joined(separator: "\n"),
              attachments: Array((first.attachments + then.attachments).prefix(QuietComposer.maxPhotos)),
              files: first.files + then.files)
    }

    /// A chat shown higher is left with nothing sent: its mode gets its bar back exactly. A bar changed up there stays up
    /// there, after that mode's own draft (in the chat's mode, should that have become the more sensitive one).
    private func giveBack() {
        guard let kept = below else { return }
        below = nil
        guard kept.movedUp == chat.movedUp else { return }
        let now = bar
        var own = kept.draft
        if now.input != own.input || now.files != own.files
            || !now.attachments.elementsEqual(own.attachments, by: { $0 === $1 }) {
            if modes.mode(in: kept.room).level > modes.mode(in: draftRoom).level { own = now }
            else { drafts[draftRoom] = merged(drafts[draftRoom] ?? Draft(), now) }
        }
        drafts[kept.room] = own
        fill(drafts.removeValue(forKey: draftRoom) ?? Draft())
        picks = []
        cleared += 1
    }

    private func openAfterOptions() {
        let next = afterOptions
        afterOptions = nil
        if next == .memory { showMemory = true }
        if next == .queue { showQueue = true }
    }

    // MARK: header and bar

    private var subtitle: String {
        let title = hidden ? "Chat" : chat.conversation.title
        return desktop.linkState == .on ? title : title + " · Not Connected"
    }

    private var header: some View {
        let switched = modes.switched
        return headerRow
            .onReceive(Desktop.notesRemoved) { n in chat.notice = n == 1 ? "1 Note Removed" : "\(n) Notes Removed" }
        .fxToast(noticeToast)
        .fxToast(switchToast, onAction: {
            // the line clears itself before its action runs: put back what it undoes
            if let switched { modes.switched = switched }
            modes.undoSwitch()
        })
    }

    private var shownRole: RoleTag? { hidden ? nil : chat.conversation.role }

    @ViewBuilder private var headerRow: some View {
        if let onBack {
            RoleHeader(tag: shownRole, away: desktop.linkState != .on,
                       onBack: { typing = false; onBack() }, onOpen: { roleOpen = $0 })
        } else {
            ModeHeader(subtitle: subtitle, menuOpen: $modeOpen) { headerButtons }
        }
    }

    @ViewBuilder private var headerButtons: some View {
        FxCircleButton("clock.arrow.circlepath", label: "History") { typing = false; showHistory = true }
        FxCircleButton("square.and.pencil", label: "New Chat") { chat.newChat() }
        FxCircleButton("ellipsis", label: "Options", changed: ChatOptions.anyChanged) { typing = false; showOptions = true }
            .disabled(hidden)
    }

    /// A short line that hides itself (saved to Photos, can't save, and so on).
    private var noticeToast: Binding<FxToast?> {
        Binding(get: { chat.notice.map { FxToast($0) } }, set: { if $0 == nil { chat.notice = nil } })
    }

    private var switchToast: Binding<FxToast?> {
        Binding<FxToast?>(get: {
            guard let now = modes.switched else { return nil }
            let title = modes.list.first { $0.name == now.to }?.title ?? now.to
            return FxToast("Switched to \(title)", action: "Undo")
        }, set: { if $0 == nil { modes.switched = nil } })
    }

    @ViewBuilder private var dock: some View {
        if !hidden {
            FxDock {
                composer
            }
            .opacity(draftRoom == modes.room ? 1 : 0)       // another mode's words are never shown, not for a frame
            .onGeometryChange(for: CGFloat.self) { $0.frame(in: .global).minY } action: { composerTop = $0 }
        }
    }

    private var composer: some View {
        QuietComposer(chat: chat, input: $input, attachments: $attachments, files: $files, typing: $typing,
                      plusOpen: $plusOpen,
                      onPhotos: { showPicker = true },
                      onScan: {
                          // this chat's scan: go to its card; another chat's: what the computer is doing
                          if chat.scanLive?.conversation == chat.conversation.id { scanJump += 1 }
                          else { showQueue = true }
                      },
                      onQueue: { showQueue = true },
                      onOpenPhoto: {
                          if let last = chat.messages.last(where: { $0.image != nil }) {
                              viewer = ChatViewerStart(id: last.id)
                          }
                      },
                      onVoice: { showVoice = true },
                      onSend: send)
    }

    // MARK: messages

    /// Where the newest turn starts: my last message (everything after it belongs to it).
    private var turnStart: Int { chat.messages.lastIndex { $0.role == .me } ?? 0 }

    /// 12-23: the chat must not scroll or move on its own: the list never follows a reply. Sending puts
    /// my message at the top once, and the answer, job cards and scan finds are written into the space below it. That
    /// space is there from the start (the newest turn is at least one screen tall), so nothing moves as it fills. A
    /// longer answer runs on below, and the round arrow goes to its end. Do not add scrolling on text, message
    /// count, jobs or status, nor a size-change scroll anchor: each of those was a source of the jumping.
    private var messageList: some View {
        let marks = answerMarks
        return ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    if chat.messages.isEmpty, chat.conversation.role == nil {
                        emptyState
                    }
                    ForEach(chat.messages.prefix(turnStart)) { row($0, marks) }
                    newestTurn(marks)
                        .frame(minHeight: chat.messages.isEmpty ? 0 : room.height, alignment: .top)
                        .id("turn")
                }
                .padding(.horizontal, Space.page)
                .padding(.bottom, Space.page)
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
            .onChange(of: voiceEnded) { _, _ in proxy.scrollTo("turn", anchor: .bottom) }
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
                    FxCircleButton("arrow.down", label: "Go to the End") {
                        withAnimation { proxy.scrollTo("turn", anchor: .bottom) }
                    }
                    .padding(.bottom, 26)
                }
            }
            .id(chat.conversation.id)               // another conversation is a fresh list, opened at its end
        }
    }

    /// My last message and everything after it. Not lazy, so its height is real and never an estimate.
    private func newestTurn(_ marks: Marks) -> some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            ForEach(chat.messages.suffix(from: turnStart)) { row($0, marks) }
            if let live = chat.scanLive, live.conversation == chat.conversation.id, !anchoredHere(live) {
                // Its message is gone or further up. The card changes height as it works, and above the reader that
                // would push the text around, so it comes along to the newest turn, below the words.
                scanCard(live)
            }
            if let busy = chat.busy, chat.live == nil {
                // 11-17: Stop here ends the thinking only; the computer's pictures and videos are the job
                // cards' own (each has its own Stop), so a chat reply no longer stops them.
                BusyLine(text: busy, progress: downloadProgress, showQueue: openQueue)
                    .id("working")
            }
            ForEach(chat.jobs.filter { $0.conversation == chat.conversation.id }) { job in
                if job.photo != nil {
                    if chat.pace == nil {               // after the words it was sent with
                        RolePhotoPlace(stop: { chat.cancelJob(job.id) }).id(job.id)
                    }
                } else if job.kind == "work" {
                    WorkJobCard(job: job, pause: { chat.pauseWork(job.id, $0) }, stop: { chat.cancelJob(job.id) },
                                showLine: { showQueue = true })
                        .id(job.id)
                } else {
                    JobCard(job: job, stop: { chat.cancelJob(job.id) }, showLine: { showQueue = true })
                        .id(job.id)
                }
            }
            videoQuestion
            Color.clear.frame(height: 1).id("bottom")
                .onGeometryChange(for: Bool.self) { [composerTop] g in
                    g.frame(in: .global).minY > composerTop + 8
                } action: { endHidden = $0 }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private var downloadProgress: Double? { chat.progress ?? store.progress.values.first }

    private var openQueue: (() -> Void)? {
        if !desktop.isOn { return nil }
        return { showQueue = true }
    }

    /// The question before a video, in the chat that asked.
    @ViewBuilder private var videoQuestion: some View {
        if chat.pendingPlan != nil, chat.pendingPlanChat == chat.conversation.id {
            FxAskCard("Make a video?", value: "About 3 min") {
                FxButton("Not Now", kind: .text) { chat.pendingPlan = nil }
                FxButton("Make Video") { makeVideo() }
            }
        }
    }

    private func makeVideo() {
        guard let plan = chat.pendingPlan, chat.maySend() else { return }
        let answer = chat.pendingPlanAnswer
        chat.pendingPlan = nil
        chat.run(plan, answer: answer)
    }

    /// Fixer's messages in a row read as one answer: the first that has one carries the "Worked for" line, the last the
    /// quiet line.
    private struct Marks {
        var worked: Set<UUID> = []
        var quiet: [UUID: QuietInfo] = [:]
        var skill: UUID?                // the newest skill question in the chat
        var work: UUID?                 // the open question of work that goes on by itself
    }

    private var answerMarks: Marks {
        var marks = Marks()
        var group: [Message] = []
        let writing: UUID? = chat.busy != nil ? chat.messages.last?.id : nil
        func close() {
            if let first = group.first(where: { $0.workSeconds != nil || !($0.thought ?? "").isEmpty || $0.steps != nil }) {
                marks.worked.insert(first.id)
            }
            // an answer that went on after its picture has steps of its own
            for m in group where m.steps?.contains(where: { $0.key != nil }) == true { marks.worked.insert(m.id) }
            if let last = group.last, last.id != writing, let info = quietInfo(group) { marks.quiet[last.id] = info }
            group = []
        }
        for m in chat.messages {
            if m.role == .fixer, m.error != true, m.person != true { group.append(m) } else { close() }
        }
        close()
        marks.skill = chat.messages.last(where: { $0.skill != nil })?.id
        // Open until my answer, a newer question or the report came after it.
        if let at = chat.messages.lastIndex(where: { $0.work != nil }), let ask = chat.messages[at].work?.ask, let yes = ask.yes,
           !chat.messages[at...].contains(where: { $0.role == .me && ($0.text == yes || $0.text == ask.no) }) {
            marks.work = chat.messages[at].id
        }
        return marks
    }

    private func quietInfo(_ group: [Message]) -> QuietInfo? {
        let spoken = group.filter { !$0.text.isEmpty && $0.text != "…" && $0.scan != true }
        let words = spoken.map { $0.skill == nil ? $0.text : SkillAsk.without($0.text) }.joined(separator: "\n\n")
        let picture = group.last(where: { $0.image != nil })?.image
        if words.isEmpty, picture == nil { return nil }
        var writer = group.compactMap(\.writer).last
        if writer == nil, group.contains(where: { $0.onPhone == true }) {
            // the phone model of older builds: the one chosen then, or the one they started with
            writer = UserDefaults.standard.string(forKey: "rules.brainID").map { ModelEntry.displayName($0) } ?? "Qwen3-VL 4B Uncensored"
        }
        return QuietInfo(words: words, picture: picture, writer: writer)
    }

    @ViewBuilder private func row(_ m: Message, _ marks: Marks) -> some View {
        if m.role == .fixer, m.person == true, m.error != true {
            RoleMessage(message: m, conversation: chat.conversation.id,
                        shown: chat.pace?.message == m.id ? chat.pace?.shown : nil,
                        writing: chat.live?.message == m.id,
                        onOpenPhoto: { viewer = ChatViewerStart(id: m.id) },
                        onSpeak: { words in
                            Speaker.shared.say(words, message: m.id) { line in chat.notice = line }
                        })
                .id(m.id)
        } else {
            plainRow(m, marks)
        }
    }

    @ViewBuilder private func plainRow(_ m: Message, _ marks: Marks) -> some View {
        let now: LiveWork? = chat.live?.message == m.id ? chat.live : nil
        let job: Chat.Job? = chat.jobs.first { $0.answer == m.id }
        let working = now != nil || job != nil
        let facts = RowFacts(message: m, conversation: chat.conversation.id, worked: marks.worked.contains(m.id),
                             quiet: marks.quiet[m.id], live: now, job: job,
                             busy: now != nil ? chat.busy : nil,
                             progress: now != nil ? downloadProgress : nil,
                             hasQueue: working && desktop.isOn,
                             skillOpen: m.id == marks.skill && Date().timeIntervalSince(m.date) < SkillAsk.lasts,
                             canAnswer: (m.skill != nil || m.work != nil) && chat.canSend && desktop.isOn,
                             workOpen: m.id == marks.work)
        SteadyRow(facts: facts) { f in
            MessageView(message: f.message, conversation: f.conversation, worked: f.worked, quiet: f.quiet, live: f.live,
                        job: f.job, busy: f.busy, progress: f.progress,
                        showQueue: f.hasQueue ? openQueue : nil,
                        onOpenPhoto: { viewer = ChatViewerStart(id: f.message.id) },
                        onOpenVideo: { viewer = ChatViewerStart(id: f.message.id) },
                        onRetry: { chat.retry(f.message.id) },
                        onOpenQueue: { showQueue = true },
                        skillOpen: f.skillOpen, canAnswer: f.canAnswer,
                        onSkill: { chat.answerSkill(f.message.id, yes: $0) },
                        onSpeak: { words in
                            Speaker.shared.say(words, message: f.message.id) { line in chat.notice = line }
                        },
                        workOpen: f.workOpen, onWork: { chat.answerWork(f.message.id, yes: $0) })
        }
        .equatable()
        .id(m.id)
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
        VStack(spacing: 0) {
            Text("What would you like to do?")
                .font(FxFont.large)
                .foregroundStyle(Fx.text)
                .multilineTextAlignment(.center)
                .padding(.top, 34)
                .padding(.bottom, 18)
            starter("Make a picture", "photo") {
                input = "Make a picture of "; focusSoon()
            }
            starter("Edit a photo", "wand.and.stars") { showPicker = true }
            starter("Ask anything", "bubble.left") { focusSoon() }
            starter("Make with full control", "slider.horizontal.3") { router.tab = .make }
        }
        .frame(maxWidth: .infinity)
    }

    /// Focus the message field once the tap (or the photo picker closing) has finished; set in the same moment it
    /// was dropped and the keyboard never came up.
    private func focusSoon() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { typing = true }
    }

    private func starter(_ title: String, _ icon: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            FxPlainRow(title) {
                FxIcon(icon)
            } trailing: {
                FxIcon("chevron.right", .s).foregroundStyle(Fx.offDot)
            }
        }
        .buttonStyle(FxPressStyle())
    }

    // MARK: input

    /// Adds photos to the message being written, in order, up to the most one message can hold.
    /// They are turned upright here, off the main thread, so Send has nothing left to redraw.
    private func add(_ photos: [UIImage]) {
        let generation = cleared
        Task {
            let ready = await Task.detached(priority: .userInitiated) { photos.map { ImageKit.upright($0) } }.value
            guard generation == cleared else { return }
            attachments = Array((attachments + ready).prefix(QuietComposer.maxPhotos))
        }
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
            var pictures: [UIImage] = []
            for f in got.files {
                if attachments.count + pictures.count < QuietComposer.maxPhotos, let picture = UIImage(data: f.data) {
                    pictures.append(picture)
                } else if files.count < 10 {
                    files.append(f)
                }
            }
            if !pictures.isEmpty { add(pictures) }
            if !got.left.isEmpty {
                fileNote = "Not added: \(got.left.joined(separator: ", ")). One message can carry 25 MB of files."
            }
            focusSoon()
        }
    }

    private func send() {
        guard chat.maySend() else { return }        // the bar is untouched: `giveBack` sorts it out
        below = nil                                 // its words are sent from here
        let text = input
        let photos = attachments
        let along = files
        files = []
        input = ""
        attachments = []
        typing = false                  // the keyboard makes room for the answer
        chat.send(text, attachments: photos, files: along)
    }

    /// Words made somewhere else (Scan Video, voice mode): sent now, or in line while Fixer is busy.
    private func deliver(_ words: String) {
        guard chat.maySend() else { return }
        if chat.goesNow { chat.send(words, attachments: []) }
        else { chat.enqueue(words, photos: [], files: []) }
    }
}

/// The Files picker, and what it says when something is too big.
private struct FilePicking: ViewModifier {
    @Binding var shown: Bool
    @Binding var note: String?
    let picked: ([URL]) -> Void

    func body(content: Content) -> some View {
        content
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
                                 note: Made.line(m.origin, m.tool), enhanced: m.photo == nil ? m.enhanced : nil)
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
                chat.notice = "Library Locked"
            }
        }
        return a
    }

    var body: some View {
        MediaViewer(items: items, current: $current, actions: actions,
                    busy: chat.busy ?? (chat.phoneWork ? "Drawing on this iPhone…" : nil))
    }
}

/// Work with no answer of its own yet (looking at a finished picture, drawing on this iPhone).
private struct BusyLine: View {
    let text: String
    let progress: Double?
    let showQueue: (() -> Void)?
    @State private var since = Date()

    var body: some View {
        WorkLine(since: since, running: RunningWork(title: text, since: since), progress: progress, showQueue: showQueue)
    }
}
