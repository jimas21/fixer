import SwiftUI
import UIKit

/// The message bar. At rest one capsule: +, the words, the microphone, and Voice where Send comes once there is
/// something to send. With words, photos, files or something to say about the chat's work it grows: the strip, the files,
/// the words across the full width, then + at the left and Stop and Send side by side at the right. Messages waiting
/// their turn sit above it.
/// 12-20: that Stop never stops a video scan (the scan's card has its own two buttons).
struct QuietComposer: View {
    @ObservedObject var chat: Chat
    @Binding var input: String
    /// Each edit on the computer takes two extra photos; more are combined in steps.
    static let maxPhotos = 10
    @Binding var attachments: [UIImage]
    @Binding var files: [FileToSend]
    var typing: FocusState<Bool>.Binding
    @Binding var plusOpen: Bool
    let onPhotos: () -> Void
    let onScan: () -> Void
    let onQueue: () -> Void
    let onOpenPhoto: () -> Void
    let onVoice: () -> Void
    let onSend: () -> Void

    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var clip = ClipboardWatch.shared
    @ObservedObject private var speaker = Speaker.shared
    @ObservedObject private var voices = Voices.shared
    @State private var stopTick = 0
    @StateObject private var dictation = Dictation()
    /// The pencil took a waiting message back into the bar: the place it had in the line.
    @State private var editingPlace: Int? = nil

    private var typed: Bool { !input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty || !files.isEmpty }
    private var minePending: Bool { chat.jobs.contains { $0.conversation == chat.conversation.id } }
    private var elsewhere: Int {
        chat.jobs.filter { $0.conversation != chat.conversation.id && Modes.belongs($0.mode, to: Modes.shared.room) }.count
    }
    /// Something of this chat runs: Stop stands beside Send.
    private var running: Bool { chat.busy != nil || minePending || chat.phoneWork || speaker.showsStop }
    /// Voice stands in Send's place while there is nothing to send.
    private var showsVoice: Bool { !typed && !running && !dictation.isListening && voices.here && desktop.linkState == .on }
    /// 12-23: only what goes with THIS message: a photo just added, or the open one with an area painted on it. A picture
    /// the chat made is not carried over; saying "make it night" still finds it.
    private var painted: UIImage? { attachments.isEmpty && chat.mask != nil ? chat.photo : nil }
    /// 12-20: a video scan runs beside the chat, and its card scrolls away as the conversation goes on: one small
    /// pill says it is still running (tap: this chat's card, or the queue for a scan in another chat).
    private var scanPill: String? {
        guard let live = chat.scanLive, Modes.belongs(live.mode, to: Modes.shared.room) else { return nil }
        if live.conversation != chat.conversation.id { return "Scan in Another Chat" }
        if live.videos.count > 1 { return "Scanning video \(min(live.current + 1, live.videos.count)) of \(live.videos.count)" }
        return "Scanning Video"
    }
    /// 12-23: a copied picture can be pasted: the message box itself only takes words. Offered while typing.
    private var showPaste: Bool { clip.hasPicture && attachments.count < Self.maxPhotos && typing.wrappedValue }
    private var showStrip: Bool { !attachments.isEmpty || painted != nil || showPaste || elsewhere > 0 || scanPill != nil }
    private var tall: Bool { !input.isEmpty || !files.isEmpty || showStrip }

    var body: some View {
        VStack(spacing: Space.half) {
            if !chat.waitingHere.isEmpty {
                WaitingPanel(chat: chat, canEdit: !typed, onEdit: edit)
            }
            bar
        }
        .onChange(of: typed) { _, now in
            if !now { editingPlace = nil }
        }
        .onChange(of: chat.conversation.id) { _, _ in
            editingPlace = nil
            dictation.cancel()
        }
        .onChange(of: input) { _, now in dictation.boxChanged(now) }
        .onDisappear { dictation.cancel() }         // another screen, or the chat locked
        .task(id: desktop.isOn) {
            guard desktop.isOn else { return }
            await ChatModels.shared.refresh()
        }
        .sensoryFeedback(.impact(weight: .light), trigger: stopTick)
    }

    private var shape: RoundedRectangle {
        RoundedRectangle(cornerRadius: tall ? Radius.barTall : Radius.bar, style: .continuous)
    }

    /// One stack for both shapes, so the field stays the same view and the keyboard never drops: the buttons lie over
    /// its lower edge, beside the words at rest and under them when the bar is tall.
    private var bar: some View {
        VStack(alignment: .leading, spacing: 0) {
            if showStrip { strip }
            if !files.isEmpty { fileList }
            field
        }
        .overlay(alignment: .bottom) { buttons }
        .padding(5)
        .frame(minHeight: Size.bar)
        .background(shape.fill(Fx.field))
        .overlay(shape.strokeBorder(tall ? Fx.controlStroke : Fx.hairline, lineWidth: 1).allowsHitTesting(false))
        .fxAnimation(Motion.base, value: showStrip)
    }

    // MARK: strip

    private var strip: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Space.compact) {
                ForEach(Array(attachments.enumerated()), id: \.offset) { i, image in
                    attachment(i, image)
                }
                if !attachments.isEmpty && attachments.count < Self.maxPhotos { addTile }
                if let painted { paintedPhoto(painted) }
                pills
            }
            .padding(.horizontal, 6)
            .padding(.top, Space.tight)
            .padding(.bottom, Space.half)
        }
    }

    private func attachment(_ i: Int, _ image: UIImage) -> some View {
        ComposerThumb(image: image, ringed: false, label: "Photo to send", removeLabel: "Remove the photo",
                      canRemove: true,
                      open: { typing.wrappedValue = true },
                      remove: { if attachments.indices.contains(i) { attachments.remove(at: i) } })
            .overlay(alignment: .bottomLeading) { if attachments.count > 1 { PhotoNumber(i + 1) } }
    }

    private var addTile: some View {
        Button(action: onPhotos) {
            FxIcon("plus")
                .foregroundStyle(Fx.text2)
                .frame(width: Size.thumb, height: Size.thumb)
                .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.tile))
                .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel("Add another photo")
    }

    private func paintedPhoto(_ image: UIImage) -> some View {
        HStack(spacing: Space.compact) {
            ComposerThumb(image: image, ringed: true, label: "This photo", removeLabel: "Put this photo away",
                          canRemove: chat.busy == nil, open: onOpenPhoto, remove: { chat.closePhoto() })
            Text("Area Painted").font(FxFont.small).foregroundStyle(Fx.text2).lineLimit(1)
        }
    }

    @ViewBuilder private var pills: some View {
        if showPaste {
            PastePictureButton { picture in
                if attachments.count < Self.maxPhotos { attachments.append(ImageKit.upright(picture)) }
                typing.wrappedValue = true
            }
            .tint(Fx.primaryFill)
            .frame(minHeight: Size.touch)
        }
        if let scan = scanPill {
            pill(scan, working: true, action: onScan)
                .accessibilityHint("Shows the video scan")
        }
        if elsewhere > 0 {
            pill("\(elsewhere) in Other Chats", working: false, action: onQueue)
                .accessibilityHint("Opens what's running on your computer")
        }
    }

    private func pill(_ title: String, working: Bool, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if working { FxSpinner() }
                Text(title).font(FxFont.small).lineLimit(1)
            }
            .foregroundStyle(Fx.text2)
            .padding(.horizontal, 11)
            .frame(minHeight: Size.wrapChip)
            .background(Capsule().fill(Fx.tile))
            .contentShape(FxTallShape(by: 5))
        }
        .buttonStyle(FxPressStyle())
    }

    // MARK: files

    /// The files that go with this message; the x leaves one out. More than three scroll.
    @ViewBuilder private var fileList: some View {
        if files.count > 3 {
            ScrollView { fileRows }.frame(height: 150)
        } else {
            fileRows
        }
    }

    private var fileRows: some View {
        VStack(spacing: Space.half) {
            ForEach(files) { file in fileRow(file) }
        }
        .padding(.horizontal, 6)
        .padding(.top, Space.half)
    }

    private func fileRow(_ file: FileToSend) -> some View {
        HStack(spacing: 10) {
            FxIcon("doc", .s).foregroundStyle(Fx.text2)
            Text(file.name)
                .font(FxFont.sub)
                .foregroundStyle(Fx.text)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
            Button { files.removeAll { $0.id == file.id } } label: {
                FxIcon("xmark", .s)
                    .foregroundStyle(Fx.text2)
                    .frame(width: Size.touch, height: 40)
                    .contentShape(FxTallShape(by: 2))
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel("Remove \(file.name)")
        }
        .padding(.leading, 10)
        .frame(minHeight: 40)
        .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.tile))
    }

    // MARK: words and buttons

    private var prompt: String {
        if chat.inRole { return "Message" }
        return chat.goesNow ? "Ask Fixer anything" : "Queue a message"
    }

    private var field: some View {
        TextField(prompt, text: $input, prompt: Text(prompt).foregroundStyle(Fx.text4), axis: .vertical)
            .lineLimit(1...6)
            .font(FxFont.body)
            .foregroundStyle(Fx.text)
            .tint(Fx.accentText)
            .submitLabel(.return)
            .focused(typing)
            .padding(.horizontal, tall ? 10 : 2)
            .padding(.vertical, tall ? 8 : 11)
            .frame(maxWidth: .infinity, minHeight: Size.touch, alignment: .leading)
            .background {
                // Behind the field, so a tap on the padding focuses it without getting in the way of the cursor.
                Color.clear
                    .contentShape(Rectangle())
                    .onTapGesture { typing.wrappedValue = true }
                    .accessibilityHidden(true)
            }
            .padding(.leading, tall ? 0 : Size.touch + Space.tight)
            .padding(.trailing, tall ? 0 : (running ? 3 : 2) * (Size.touch + Space.tight))
            .padding(.bottom, tall ? Size.touch : 0)
    }

    private var buttons: some View {
        HStack(spacing: Space.tight) {
            FxRoundButton(plusOpen ? "xmark" : "plus", .plus, label: plusOpen ? "Close" : "Add") {
                typing.wrappedValue = false                 // the menu comes up where the keyboard was
                plusOpen.toggle()
            }
            Spacer(minLength: 0)
            dictateButton
            if running {
                FxStopButton {
                    stopTick += 1
                    let onlySpeaking = speaker.showsStop && chat.busy == nil
                    speaker.stop()
                    if !onlySpeaking { chat.stopHere() }        // a picture being made has a second press
                }
            }
            if showsVoice {
                FxRoundButton("waveform", .send, label: "Voice") {
                    dictation.cancel()
                    typing.wrappedValue = false
                    plusOpen = false
                    onVoice()
                }
            } else {
                FxRoundButton("arrow.up", .send, label: "Send", enabled: typed, action: send)
            }
        }
    }

    /// Left of Stop and Send, so neither moves for it.
    private var dictateButton: some View {
        let listening = dictation.isListening
        return FxRoundButton(listening ? "stop.fill" : "mic.fill", listening ? .listening : .plus,
                             label: listening ? "Stop Dictation" : "Dictate") {
            if dictation.isListening {
                dictation.stop()
            } else {
                dictation.start(into: $input) { [chat] line in chat.notice = line }
            }
        }
    }

    // MARK: sending

    /// Goes now when Fixer can answer it now; otherwise it waits in line. An edited waiting message goes back to its
    /// old place while others still wait.
    private func send() {
        dictation.cancel()          // late words must not land in the emptied box
        let backInLine = editingPlace != nil && !chat.waitingHere.isEmpty
        if chat.goesNow && !backInLine {
            editingPlace = nil
            onSend()
        } else {
            chat.enqueue(input, photos: attachments, files: files, at: editingPlace)
            input = ""
            attachments = []
            files = []
            editingPlace = nil
        }
    }

    private func edit(_ id: UUID) {
        guard let taken = chat.takeWaiting(id) else { return }
        dictation.cancel()
        input = taken.message.text
        attachments = taken.message.photos
        files = taken.message.files
        editingPlace = taken.index
        typing.wrappedValue = true
    }
}

/// The number I call a photo by when a message has several.
struct PhotoNumber: View {
    let n: Int
    init(_ n: Int) { self.n = n }

    var body: some View {
        Text("\(n)")
            .font(FxFont.microBold).foregroundStyle(Fx.overText)
            .frame(minWidth: 18, minHeight: 18)
            .background(Fx.scrim, in: Circle())
            .padding(3)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }
}

/// A photo in the bar's strip (48 pt), with a small x to put it away.
private struct ComposerThumb: View {
    @State private var small: UIImage?          // a 48 pt thumb must not draw a 12 MP photo
    let image: UIImage
    let ringed: Bool
    let label: String
    let removeLabel: String
    let canRemove: Bool
    let open: () -> Void
    let remove: () -> Void

    var body: some View {
        Button(action: open) {
            ZStack {
                Fx.tile
                if let small { Image(uiImage: small).resizable().scaledToFill() }
            }
            .frame(width: Size.thumb, height: Size.thumb)
            .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
            .overlay {
                RoundedRectangle(cornerRadius: Radius.inner, style: .continuous)
                    .strokeBorder(Fx.accent, lineWidth: ringed ? 2 : 0)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel(label)
        .overlay(alignment: .topTrailing) { cross }
        .task(id: ObjectIdentifier(image)) {
            let k = min(1, 320 / max(image.size.width, image.size.height, 1))
            small = await image.byPreparingThumbnail(ofSize: CGSize(width: max(1, image.size.width * k),
                                                                    height: max(1, image.size.height * k)))
        }
    }

    /// The 20 pt badge sits on the corner; its 44 pt tap area reaches outwards, off the photo.
    private var cross: some View {
        Button(action: remove) {
            ZStack(alignment: .bottomLeading) {
                Color.clear
                Circle()
                    .fill(Fx.switchOff)
                    .frame(width: 20, height: 20)
                    .overlay(FxIcon("xmark", .xs).foregroundStyle(Fx.text))
            }
            .frame(width: Size.touch, height: Size.touch)
            .contentShape(Rectangle())
            .fxDimWhenOff()
        }
        .buttonStyle(FxPressStyle())
        .disabled(!canRemove)
        .offset(x: 31, y: -31)
        .accessibilityLabel(removeLabel)
    }
}
