import QuickLook
import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// "Enhanced prompt": the words the computer's chat model wrote from the owner's, folded away under a picture.
struct EnhancedPromptNote: View {
    let text: String
    var body: some View {
        DisclosureGroup {
            Text(text)
                .font(FxFont.small)
                .foregroundStyle(Fx.text2)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        } label: {
            HStack(spacing: 6) {
                FxIcon("sparkles", .s)
                Text("Enhanced Prompt").font(FxFont.small)
            }
            .foregroundStyle(Fx.text3)
            .frame(minHeight: 28)
        }
        .tint(Fx.text3)
    }
}

/// 12-27: what drew a character's photo, shown only when the owner long-presses it and taps "About This Photo", so the
/// character still reads as a real person in the chat. The picture recipe by its own name, its step count, whether it
/// drew explicit, and the chat model answering as the character.
struct PhotoAboutSheet: View {
    let about: PhotoAbout
    @Environment(\.dismiss) private var dismiss

    private var pictureLine: String {
        var s = about.picture ?? "Auto"
        if let steps = about.steps { s += " · \(steps) steps" }
        if about.explicit == true { s += " · explicit" }
        return s
    }

    var body: some View {
        FxSheetStack {
            VStack(alignment: .leading, spacing: 18) {
                row("Picture", pictureLine, "photo")
                if let model = about.model, !model.isEmpty { row("Chat model", model, "cpu") }
            }
            .padding(20)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .safeAreaInset(edge: .top, spacing: 0) {
                FxHeader("About This Photo", leading: .close, onLeading: { dismiss() }) { EmptyView() }
            }
            .background(Fx.canvas.ignoresSafeArea())
            .toolbar(.hidden, for: .navigationBar)
        }
        .presentationDetents([.medium])
    }

    private func row(_ title: String, _ value: String, _ icon: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                FxIcon(icon, .s)
                Text(title).font(FxFont.small)
            }
            .foregroundStyle(Fx.text3)
            Text(value).font(FxFont.body).foregroundStyle(Fx.text).textSelection(.enabled)
        }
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
        HStack(spacing: Space.tight) {
            if let url {
                Button { opened = url } label: { words(icon) }
                    .buttonStyle(FxPressStyle())
                ShareLink(item: url) {
                    FxIcon("square.and.arrow.up").foregroundStyle(Fx.text2).iconButton()
                }
                .accessibilityLabel("Share \(title)")
            } else {
                words("lock").accessibilityValue("Locked")
            }
        }
        .padding(.leading, Space.compact)
        .padding(.trailing, 4)
        .frame(minHeight: Size.row)
        .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.card))
        .quickLookPreview($opened)
        .task(id: name) { await resolve() }
        .onChange(of: phase) { _, now in if now == .active { Task { await resolve() } } }
    }

    private func words(_ symbol: String) -> some View {
        HStack(spacing: 10) {
            FxIcon(symbol).foregroundStyle(Fx.text2)
            Text(title).font(FxFont.sub).foregroundStyle(Fx.text).multilineTextAlignment(.leading).lineLimit(2)
            Spacer(minLength: 0)
        }
        .padding(.vertical, 8)
        .contentShape(Rectangle())
    }

    private func resolve() async {
        if let url, FileManager.default.fileExists(atPath: url.path) { return }
        let (file, shown, conv) = (name, title, conversation)
        url = await Task.detached(priority: .userInitiated) { History.namedFile(file, as: shown, in: conv) }.value
    }
}

/// A take of a voice being made: heard here, picked in words.
private struct ChatTake: View {
    let message: UUID
    let file: String
    let take: VoiceTake
    let conversation: UUID
    @ObservedObject private var speaker = Speaker.shared

    private var playing: Bool { speaker.now == .take(message) }

    var body: some View {
        HStack(spacing: Space.compact) {
            FxRoundButton(playing ? "stop.fill" : "play.fill", playing ? .stop : .play,
                          label: playing ? "Stop" : "Play Take \(take.number)") {
                if playing {
                    speaker.stop()
                } else {
                    speaker.play(message, file: file, in: conversation, rate: take.rate)
                }
            }
            Text("Take \(take.number)").font(FxFont.sub).foregroundStyle(Fx.text)
            Spacer(minLength: 0)
            Text(Duration.seconds(take.seconds).formatted(.time(pattern: .minuteSecond)))
                .font(FxFont.sub)
                .monospacedDigit()
                .foregroundStyle(Fx.text3)
        }
        .padding(.leading, 4)
        .padding(.trailing, 16)
        .frame(minHeight: Size.row)
        .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.card))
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
                RoundedRectangle(cornerRadius: Radius.inner, style: .continuous)
                    .fill(Fx.tile)
                    .frame(width: 260, height: 146)
                    .overlay {
                        HStack(spacing: 6) {
                            FxIcon("lock", .s)
                            Text("Video unavailable").font(FxFont.small)
                        }
                        .foregroundStyle(Fx.text2)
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

/// A picture in the chat, at the size it is shown. Its place has the right shape at once; the picture is read and decoded
/// off the main thread. Copy and Share take the full picture.
struct ChatPicture: View {
    let name: String
    let conversation: UUID
    let aspect: Double?
    let tallest: CGFloat
    let open: () -> Void
    @State private var small: UIImage?
    @State private var missing = false

    private var shown: UIImage? { small ?? History.cachedPreview(name, in: conversation) }

    var body: some View {
        if !missing, let ratio = aspect ?? History.aspect(name, in: conversation) {
            Button(action: open) {
                face
                    .aspectRatio(CGFloat(ratio), contentMode: .fit)
                    .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
                    .frame(maxWidth: tallest * CGFloat(ratio))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Open picture")
            .contextMenu {
                Button { copyWhole(name, conversation) } label: { Label("Copy Picture", systemImage: "doc.on.doc") }
                if let shown {
                    ShareLink(item: ChatPictureFile(name: name, conversation: conversation),
                              preview: SharePreview("Photo", image: Image(uiImage: shown)))
                }
            }
            .task(id: name) { await load() }
            .onDisappear { small = nil }            // the cache keeps what fits; a long chat must not hold them all
        }
    }

    @ViewBuilder private var face: some View {
        if let shown { Image(uiImage: shown).resizable() } else { Fx.tile }
    }

    private func load() async {
        let (file, conv) = (name, conversation)
        let ui = await Task.detached(priority: .userInitiated) { History.preview(file, in: conv) }.value
        guard !Task.isCancelled else { return }
        small = ui
        missing = ui == nil
    }
}

/// Photos 2 and up of a message.
private struct ChatTile: View {
    let name: String
    let conversation: UUID
    let number: Int
    @State private var small: UIImage?

    var body: some View {
        ZStack {
            Fx.tile
            if let ui = small ?? History.cachedPreview(name, in: conversation, side: 480) {
                Image(uiImage: ui).resizable().scaledToFill()
            }
        }
        .frame(width: 80, height: 80)
        .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
        .overlay(alignment: .bottomLeading) { PhotoNumber(number) }
        .contextMenu {
            Button { copyWhole(name, conversation) } label: { Label("Copy Picture", systemImage: "doc.on.doc") }
        }
        .accessibilityLabel("Photo \(number)")
        .task(id: name) {
            let (file, conv) = (name, conversation)
            small = await Task.detached(priority: .userInitiated) { History.preview(file, in: conv, side: 480) }.value
        }
        .onDisappear { small = nil }
    }
}

@MainActor private func copyWhole(_ name: String, _ conversation: UUID) {
    Task { if let picture = await History.whole(name, in: conversation) { Clip.copy(picture) } }
}

/// The full picture for the share sheet, read only when it is really shared.
struct ChatPictureFile: Transferable {
    let name: String
    let conversation: UUID
    static var transferRepresentation: some TransferRepresentation {
        DataRepresentation(exportedContentType: .png) { (item: ChatPictureFile) -> Data in
            guard let ui = History.image(item.name, in: item.conversation),
                  let data = ImageKit.upright(ui, maxSide: .greatestFiniteMagnitude).pngData()
            else { throw CocoaError(.fileReadNoPermission) }
            return data
        }
    }
}

/// What the quiet line under an answer acts on: the whole answer, when it came in several messages.
struct QuietInfo: Equatable {
    var words: String           // as written, with its formatting marks
    var picture: String?        // the file of its last picture
    var writer: String?         // the model's name
}

/// Speak or Stop, in a message's menu. Nothing when the computer can't speak.
struct SpeakItem: View {
    let message: UUID
    let words: String
    let speak: (String) -> Void
    @ObservedObject private var speaker = Speaker.shared
    @ObservedObject private var voices = Voices.shared
    @ObservedObject private var desktop = Desktop.shared

    var body: some View {
        if voices.here, desktop.isOn {
            if speaker.now == .reply(message) {
                Button { speaker.stop() } label: { Label("Stop", systemImage: "stop") }
            } else {
                Button { speak(words) } label: { Label("Speak", systemImage: "speaker.wave.2") }
            }
        }
    }
}

/// Copy, more, and the model's name, under an answer.
private struct QuietLine: View {
    let info: QuietInfo
    let message: UUID
    let conversation: UUID
    let onSpeak: (String) -> Void
    @State private var selecting = false        // the words on a page of their own, to select any part

    private var words: String { ReplyText.plain(info.words) }

    var body: some View {
        HStack(spacing: 0) {
            if !info.words.isEmpty {
                Button { Clip.copy(words) } label: { mark("doc.on.doc") }
                    .buttonStyle(FxPressStyle())
                    .accessibilityLabel("Copy")
            }
            Menu {
                if !info.words.isEmpty {
                    Button { Clip.copy(words) } label: { Label("Copy", systemImage: "doc.on.doc") }
                    Button { selecting = true } label: { Label("Select Text", systemImage: "selection.pin.in.out") }
                    SpeakItem(message: message, words: info.words, speak: onSpeak)
                    ShareLink(item: words) { Label("Share", systemImage: "square.and.arrow.up") }
                }
                if let name = info.picture {
                    Button {
                        copyWhole(name, conversation)
                    } label: {
                        Label("Copy Picture", systemImage: "photo.on.rectangle")
                    }
                }
            } label: {
                mark("ellipsis")
            }
            .accessibilityLabel("More")
            if let writer = info.writer { Text(writer).lineLimit(1) }
        }
        .font(FxFont.tiny)
        .foregroundStyle(Fx.text4)
        .padding(.leading, -12)
        .frame(minHeight: 28)
        .sheet(isPresented: $selecting) { SelectTextSheet(text: words) }
    }

    private func mark(_ icon: String) -> some View {
        FxIcon(icon, .s)
            .foregroundStyle(Fx.text4)
            .frame(width: 40, height: 28)
            .contentShape(FxTallShape(by: 8))
    }
}

/// What the computer recorded as read for this answer. Only the computer fills it, so it is drawn as no reply's words can
/// be: an icon and small print, outside the reply.
private struct ReadLine: View {
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 6) {
            FxIcon("doc.text.magnifyingglass", .s)
            Text(verbatim: text)
                .font(FxFont.tiny)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .foregroundStyle(Fx.text3)
        .accessibilityElement(children: .combine)
    }
}

struct MessageView: View {
    let message: Message
    @State private var showingAbout = false     // 12-27: the model and recipe behind a character's photo, on a long press
    let conversation: UUID
    var worked = true                       // the first message of an answer carries its "Worked for" line
    var quiet: QuietInfo? = nil             // the last one carries the quiet line
    var live: LiveWork? = nil               // this message is being worked on
    var job: Chat.Job? = nil                // a picture or video it asked for is being made
    var busy: String? = nil
    var progress: Double? = nil
    var showQueue: (() -> Void)? = nil      // on the working line, when there is a computer
    let onOpenPhoto: () -> Void
    var onOpenVideo: () -> Void = {}
    var onRetry: () -> Void = {}
    var onOpenQueue: () -> Void = {}
    var skillOpen = false               // 12-24: the newest skill question in the chat: its buttons show
    var canAnswer = false
    var onSkill: (Bool) -> Void = { _ in }
    var onSpeak: (String) -> Void = { _ in }
    var workOpen = false                // the open question of work that goes on by itself
    var onWork: (Bool) -> Void = { _ in }
    @State private var selecting = false        // the words on a page of their own, to select any part

    /// The words as they read, without the ** and # of the formatting.
    private var words: String { message.role == .fixer ? ReplyText.plain(message.text) : message.text }
    /// The message as drawn: the computer's written skill question is left out where its card stands for it.
    private var shownText: String { message.skill == nil ? message.text : SkillAsk.without(message.text) }

    @ViewBuilder private var wordsMenu: some View {
        Button { Clip.copy(words) } label: { Label("Copy", systemImage: "doc.on.doc") }
        Button { selecting = true } label: { Label("Select Text", systemImage: "selection.pin.in.out") }
        if message.role == .fixer, message.error != true {
            SpeakItem(message: message.id, words: shownText, speak: onSpeak)
        }
        ShareLink(item: words) { Label("Share", systemImage: "square.and.arrow.up") }
        if message.about != nil {
            Button { showingAbout = true } label: { Label("About This Photo", systemImage: "info.circle") }
        }
    }

    var body: some View {
        Group {
            if message.role == .me { mine } else { answer }
        }
        .sheet(isPresented: $selecting) { SelectTextSheet(text: words) }
        .sheet(isPresented: $showingAbout) { if let about = message.about { PhotoAboutSheet(about: about) } }
    }

    // MARK: my message

    private var mine: some View {
        VStack(alignment: .trailing, spacing: 6) {
            media
            files
            if !message.text.isEmpty {
                Text(message.text)
                    .font(FxFont.body)
                    .foregroundStyle(Fx.text)
                    .padding(.horizontal, 16)
                    .padding(.vertical, Space.compact)
                    .background(RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous).fill(Fx.bubbleMe))
                    .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous))
                    .contextMenu { wordsMenu }
                    .frame(maxWidth: 318, alignment: .trailing)
            }
            Text(message.date.formatted(date: .omitted, time: .shortened))
                .font(FxFont.tiny)
                .foregroundStyle(Fx.text4)
        }
        .frame(maxWidth: .infinity, alignment: .trailing)
        .padding(.bottom, Space.turn - Space.compact)       // the list itself leaves 12
    }

    // MARK: Fixer's answer: no bubble, the whole width

    private var answer: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            workLine
            media
            originLine
            reply
            if let read = message.read { ReadLine(text: read) }
            files
            notes
            if let ask = message.skill {
                SkillAskCard(ask: ask, open: skillOpen && Date().timeIntervalSince(message.date) < SkillAsk.lasts,
                             canAnswer: canAnswer, onAnswer: onSkill)
            }
            if let work = message.work {
                WorkAnswer(card: work, conversation: conversation, open: workOpen, canAnswer: canAnswer, onAnswer: onWork)
            }
            if let quiet { QuietLine(info: quiet, message: message.id, conversation: conversation, onSpeak: onSpeak) }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private var workLine: some View {
        if let live {
            WorkLine(steps: message.steps ?? [], thought: message.thought, since: live.started,
                     running: running(live), status: busy.map { WorkStep.timed($0).words },
                     answered: !message.text.isEmpty, progress: progress, showQueue: showQueue)
        } else if let job {
            WorkLine(steps: message.steps ?? [], thought: message.thought, since: job.started,
                     before: message.workSeconds ?? 0, running: RunningWork(title: job.title, since: job.started),
                     showQueue: showQueue)
        } else if worked, message.workSeconds != nil || !(message.thought ?? "").isEmpty || message.steps != nil {
            WorkLine(steps: message.steps ?? [], thought: message.thought,
                     seconds: message.workSeconds ?? message.thoughtSeconds ?? stepSeconds, stopped: message.stopped == true)
        }
    }

    /// An answer collected after a restart has no time of its own: its steps' together.
    private var stepSeconds: Double {
        var all = 0.0
        for step in message.steps ?? [] { all += step.seconds ?? 0 }
        return all
    }

    private func running(_ now: LiveWork) -> RunningWork? {
        if let step = now.step {
            return RunningWork(title: step.runningTitle, detail: step.detail, since: now.stepStarted)
        }
        guard let busy, message.steps?.contains(where: \.isOpen) != true else { return nil }     // that step's own row says it
        return RunningWork(title: WorkStep.timed(busy).words, since: now.stepStarted)
    }

    @ViewBuilder private var reply: some View {
        if !shownText.isEmpty {
            if message.error == true {
                FxErrorRow(message.text) {
                    if message.retry != nil { FxButton("Retry", kind: .small, action: onRetry) }
                    if message.queueLink == true { FxButton("Show Queue", kind: .quiet, action: onOpenQueue) }
                }
                .contextMenu { wordsMenu }
            } else {
                ReplyText(text: shownText)
                    // 12-23: press and hold for Copy. Per-paragraph text selection took that same press and could
                    // only ever copy one paragraph.
                    .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous))
                    .contextMenu { wordsMenu }
            }
        }
    }

    // MARK: pictures, videos, files, notes

    @ViewBuilder private var media: some View {
        if let name = message.image {
            ChatPicture(name: name, conversation: conversation, aspect: message.aspect,
                        tallest: message.role == .me ? 300 : 420, open: onOpenPhoto)
                .id(name)
            others
        }
        if let name = message.video {
            ChatVideo(name: name, conversation: conversation, onFull: onOpenVideo)
        }
    }

    /// Under a picture: what made or edited it, or the page it was found on.
    @ViewBuilder private var originLine: some View {
        if message.found == true {
            if let link = message.link, let url = URL(string: link), let site = url.host() {
                Link(destination: url) {
                    Text(verbatim: "Source: " + site).lineLimit(1).contentShape(FxTallShape(by: 8))
                }
                .font(FxFont.tiny)
                .tint(Fx.accentText)
            }
        } else if message.image != nil, let line = Made.line(message.origin, message.tool) {
            Text(verbatim: line).font(FxFont.tiny).foregroundStyle(Fx.text4).lineLimit(1)
        }
    }

    @ViewBuilder private var others: some View {
        if let others = message.others, !others.isEmpty {
            LazyVGrid(columns: Array(repeating: GridItem(.fixed(80), spacing: 6), count: 3), spacing: 6) {   // the rest, numbered
                ForEach(Array(others.enumerated()), id: \.element) { i, name in
                    ChatTile(name: name, conversation: conversation, number: i + 2)
                }
            }
            .frame(width: 252)
        }
    }

    @ViewBuilder private var files: some View {
        ForEach(message.sent ?? [], id: \.file) { f in
            ChatFile(name: f.file, title: f.name, conversation: conversation)
        }
        if let name = message.file {
            if let take = message.take {
                ChatTake(message: message.id, file: name, take: take, conversation: conversation)
            } else {
                ChatFile(name: name, title: message.fileName ?? "report.zip", conversation: conversation)
            }
        }
    }

    @ViewBuilder private var notes: some View {
        if message.image != nil, let enhanced = message.enhanced, !enhanced.isEmpty { EnhancedPromptNote(text: enhanced) }
        if let memo = message.memo { MemoryNote(id: memo, action: message.memoAction ?? "add") }
    }
}

/// A reply drawn as formatted text (11-17: replies arrived as one wall with the ** showing): paragraphs with space
/// between them, headings, bullet and numbered lists with hanging indents, quotes, code blocks, tables, and **bold**,
/// *italics*, `code` and links inside lines. Works while the reply is still streaming in.
struct ReplyText: View {
    let text: String

    enum Block: Hashable {
        case heading(String, Int), paragraph(String), bullet(String, Int), numbered(String, String, Int)
        case quote(String), code(String), table([[String]]), rule
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            ForEach(Array(Self.blocks(text).enumerated()), id: \.offset) { _, block in
                view(block)
            }
        }
        .font(FxFont.body)
        .foregroundStyle(Fx.text)
        .tint(Fx.accentText)
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder private func view(_ block: Block) -> some View {
        switch block {
        case .heading(let s, let level):
            Text(Self.inline(s)).font(level <= 1 ? FxFont.large : level == 2 ? FxFont.title : FxFont.subBold)
                .padding(.top, 4)
        case .paragraph(let s):
            Text(Self.inline(s))
        case .bullet(let s, let depth):
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(depth == 0 ? "•" : "◦").foregroundStyle(Fx.text3)
                Text(Self.inline(s))
            }
            .padding(.leading, CGFloat(depth) * 16)
        case .numbered(let n, let s, let depth):
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(n + ".").monospacedDigit().foregroundStyle(Fx.text3)
                Text(Self.inline(s))
            }
            .padding(.leading, CGFloat(depth) * 16)
        case .quote(let s):
            Text(Self.inline(s)).foregroundStyle(Fx.text2)
                .padding(.leading, Space.compact)
                .overlay(alignment: .leading) { Rectangle().fill(Fx.switchOff).frame(width: 3) }
        case .code(let s):
            code(s)
        case .table(let rows):
            table(rows)
        case .rule:
            Rectangle().fill(Fx.hairline).frame(height: 1)
        }
    }

    private func code(_ s: String) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            Text(s).font(FxFont.code).padding(Space.compact).padding(.trailing, 40)
        }
        .frame(minHeight: Size.touch)
        .background(Fx.tile)
        .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
        .overlay(alignment: .topTrailing) {
            Button { Clip.copy(s) } label: {
                FxIcon("doc.on.doc", .s).foregroundStyle(Fx.text2).iconButton()
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel("Copy code")
        }
    }

    private func table(_ rows: [[String]]) -> some View {
        let columns = rows.map(\.count).max() ?? 0
        return ScrollView(.horizontal, showsIndicators: false) {
            Grid(alignment: .leading, horizontalSpacing: 0, verticalSpacing: 0) {
                ForEach(rows.indices, id: \.self) { r in
                    if r > 0 {
                        Rectangle().fill(Fx.hairline).frame(height: 1).gridCellUnsizedAxes(.horizontal)
                    }
                    GridRow {
                        ForEach(0..<columns, id: \.self) { c in
                            cell(c < rows[r].count ? rows[r][c] : "", head: r == 0, first: c == 0)
                        }
                    }
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).strokeBorder(Fx.hairline, lineWidth: 1))
        }
    }

    private func cell(_ s: String, head: Bool, first: Bool) -> some View {
        Text(Self.inline(s))
            .font(first || head ? FxFont.subBold : FxFont.sub)
            .padding(.horizontal, Space.compact)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            .background(head ? Fx.tableHead : Fx.tableBody)
    }

    /// 12-23: remembered per line. While a reply is written every line above the last is unchanged, and formatting them all
    /// again for each new word is what made long replies drag.
    nonisolated static func inline(_ s: String) -> AttributedString {
        let key = s as NSString
        if let hit = formatted.object(forKey: key) { return hit.text }
        let opts = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        let made = (try? AttributedString(markdown: s, options: opts)) ?? AttributedString(s)
        formatted.setObject(Formatted(made), forKey: key)
        return made
    }

    private final class Formatted: @unchecked Sendable {
        let text: AttributedString
        init(_ text: AttributedString) { self.text = text }
    }
    nonisolated(unsafe) private static let formatted: NSCache<NSString, Formatted> = {
        let c = NSCache<NSString, Formatted>()
        c.countLimit = 1500
        return c
    }()

    nonisolated(unsafe) private static let plainWords: NSCache<NSString, NSString> = {
        let c = NSCache<NSString, NSString>()
        c.countLimit = 200
        return c
    }()

    /// The reply as plain words, for copying: what is on screen, without the formatting marks.
    nonisolated static func plain(_ text: String) -> String {
        let key = text as NSString
        if let hit = plainWords.object(forKey: key) { return hit as String }
        let made = bareWords(text)
        plainWords.setObject(made as NSString, forKey: key)
        return made
    }

    private nonisolated static func bareWords(_ text: String) -> String {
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
            case .table(let rows): line = rows.map { row in row.map(bare).joined(separator: " | ") }.joined(separator: "\n")
            case .rule: continue
            }
            if !out.isEmpty { out += item && lastWasItem ? "\n" : "\n\n" }
            out += line
            lastWasItem = item
        }
        return out
    }

    nonisolated static func blocks(_ text: String) -> [Block] {
        var out: [Block] = []
        var para: [String] = []
        var code: [String]? = nil
        var table: [[String]] = []
        func flush() {
            if !para.isEmpty { out.append(.paragraph(para.joined(separator: "\n"))); para = [] }
        }
        func flushTable() {
            if !table.isEmpty { out.append(.table(table)); table = [] }
        }
        for raw in text.components(separatedBy: "\n") {
            let line = raw.replacingOccurrences(of: "\t", with: "    ")
            let t = line.trimmingCharacters(in: .whitespaces)
            if code == nil, t.count > 1, t.hasPrefix("|"), t.hasSuffix("|") {
                flush()
                let cells = t.dropFirst().dropLast().split(separator: "|", omittingEmptySubsequences: false)
                    .map { $0.trimmingCharacters(in: .whitespaces) }
                // the |---|:--:| line under the head is not a row
                let divider = cells.allSatisfy { cell in !cell.isEmpty && cell.allSatisfy { "-:".contains($0) } }
                if !divider { table.append(cells) }
                continue
            }
            flushTable()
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
        flushTable()
        flush()
        return out
    }
}
