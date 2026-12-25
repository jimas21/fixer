import SwiftUI
import UIKit

/// The chat's one soft rounded composer. Top line (only when there is something to show): the working photo as a
/// small thumbnail. Then the field across the whole width. Bottom row: +, the model, small Think and Enhance buttons
/// while they are on, and at the far right one round button that is Send, and Stop while this chat's work runs.
/// 12-20: that Stop never stops a video scan (the scan's card has its own two buttons).
struct QuietComposer: View {
    @ObservedObject var chat: Chat
    @Binding var input: String
    /// Each edit on the computer takes two extra photos; more are combined in steps.
    static let maxPhotos = 10
    @Binding var attachments: [UIImage]
    @Binding var files: [FileToSend]
    var typing: FocusState<Bool>.Binding
    let onPhotos: () -> Void
    let onCamera: () -> Void
    let onFiles: () -> Void
    let onMemory: () -> Void
    let onQueue: () -> Void
    let onScan: () -> Void
    let onOpenPhoto: () -> Void
    let onSend: () -> Void

    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var clip = ClipboardWatch.shared
    @ObservedObject private var chatModels = ChatModels.shared
    @AppStorage("chat.enhance") private var chatEnhance = true
    @State private var stopTick = 0

    private var typed: Bool { !input.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !attachments.isEmpty || !files.isEmpty }
    private var minePending: Bool { chat.jobs.contains { $0.conversation == chat.conversation.id } }
    private var elsewhere: Int { chat.jobs.filter { $0.conversation != chat.conversation.id }.count }
    private var showThink: Bool { desktop.isOn && rules.thinkMode }
    /// The answering model, when it has effort levels to choose from: then the effort menu stands where Think was.
    private var effortModel: InstalledModel? {
        guard desktop.isOn, let m = chatModels.answering, m.efforts.count > 1 else { return nil }
        return m
    }
    private var showEnhance: Bool { desktop.isOn && chatEnhance }
    /// 12-23: only what goes with THIS message: a photo just added, or the open one with an area painted on it. A picture
    /// the chat made is not carried over; saying "make it night" still finds it.
    private var workingImage: UIImage? { attachments.first ?? (chat.mask != nil ? chat.photo : nil) }
    /// 12-20: a video scan runs beside the chat, and its card scrolls away as the conversation goes on: one small
    /// pill says it is still running (tap: this chat's card, or the queue for a scan in another chat).
    private var scanPill: String? {
        guard let live = chat.scanLive else { return nil }
        if live.conversation != chat.conversation.id { return "Video scan in another chat" }
        if live.videos.count > 1 { return "Scanning video \(min(live.current + 1, live.videos.count)) of \(live.videos.count)" }
        return "Scanning a video"
    }
    /// 12-23: a copied picture can be pasted: the message box itself only takes words. Offered while typing.
    private var showPaste: Bool { clip.hasPicture && attachments.count < Self.maxPhotos && typing.wrappedValue }
    private var showTopLine: Bool { workingImage != nil || elsewhere > 0 || scanPill != nil || showPaste }

    /// The one button's job, by the rule in the plan: thinking -> Stop; text typed -> Send; only computer work -> Stop.
    private enum ButtonMode { case send, stop, idle }
    private var mode: ButtonMode {
        if chat.busy != nil { return .stop }
        if typed { return chat.canSend ? .send : .idle }
        if minePending || chat.phoneWork { return .stop }
        return .idle
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if showTopLine {
                topLine
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if !files.isEmpty { fileLine }
            field
            if desktop.isOn && !chatModels.slots.isEmpty {
                SlotChip(onError: { chat.notice = $0 })     // its own line: nothing below moves off the screen
            }
            controls
        }
        .padding(.top, 6).padding(.horizontal, 6).padding(.bottom, 6)
        .glass(radius: Fx.composerRadius, tint: Fx.glass)
        .padding(.horizontal, 16)                       // the same side margins as the tab bar below it
        .padding(.bottom, 8)
        .fxAnimation(Motion.pop, value: showTopLine)
        .task(id: desktop.isOn) {
            guard desktop.isOn else { return }
            await chatModels.refresh()
        }
        .sensoryFeedback(.impact(weight: .light), trigger: stopTick)
    }

    // MARK: top line

    /// The files that go with this message; tap one to leave it out.
    private var fileLine: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(files) { f in
                    Button { files.removeAll { $0.id == f.id } } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "doc")
                            Text(f.name).lineLimit(1).frame(maxWidth: 170)
                            Image(systemName: "xmark").font(.caption2.weight(.bold))
                        }
                        .font(.footnote)
                        .padding(.horizontal, 10)
                        .frame(minHeight: 34)
                        .background(Fx.tile, in: Capsule())
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Remove \(f.name)")
                }
            }
            .padding(.horizontal, 4)
        }
    }

    private var topLine: some View {
        HStack(spacing: 10) {
            if !attachments.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                  HStack(spacing: 10) {
                    ForEach(Array(attachments.enumerated()), id: \.offset) { i, image in
                    ComposerPhotoChip(image: image, ringed: false, isAttachment: true, canPutAway: true,
                                      open: { typing.wrappedValue = true },
                                      remove: { if attachments.indices.contains(i) { attachments.remove(at: i) } })
                        .overlay(alignment: .bottomLeading) { if attachments.count > 1 { PhotoNumber(i + 1) } }
                        .padding(.trailing, 6)
                    }
                  }
                  .padding(.vertical, 8)
                }
                if attachments.count < Self.maxPhotos {
                    Button(action: onPhotos) {
                        Image(systemName: "photo.badge.plus").font(.system(size: 17)).foregroundStyle(Fx.secondaryText).iconButton()
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel("Add another photo")
                }
            } else if let image = workingImage {
                ComposerPhotoChip(image: image, ringed: true, isAttachment: false, canPutAway: chat.busy == nil,
                                  open: onOpenPhoto, remove: { chat.closePhoto() })
                Text("Area painted")
                    .font(.footnote)
                    .foregroundStyle(Fx.secondaryText)
                    .lineLimit(1)
            }
            if showPaste {
                PastePictureButton { picture in
                    if attachments.count < Self.maxPhotos { attachments.append(ImageKit.upright(picture)) }
                    typing.wrappedValue = true
                }
                .frame(minHeight: 44)
            }
            if elsewhere > 0 {
                Button(action: onQueue) {
                    PillLabel(title: "\(elsewhere) from other chats", systemImage: "list.number", style: .quiet)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Working on \(elsewhere) \(elsewhere == 1 ? "thing" : "things") from another chat")
                .accessibilityHint("Opens what's running on your computer")
            }
            if let scan = scanPill {
                Button(action: onScan) {
                    PillLabel(title: scan, systemImage: "eye", style: .quiet)
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityHint("Shows the video scan")
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 4)                        // lines up with the words and the + button
        .frame(minHeight: 48)
    }

    // MARK: field

    /// The words get the whole width of the box.
    private var field: some View {
        TextField(attachments.count > 1 ? "Say what goes where: “the hat from 2 on 1”" : workingImage != nil ? "Say what to change" : "Message Fixer",
                  text: $input, axis: .vertical)
            .lineLimit(1...6)
            .font(.body)
            .submitLabel(.return)
            .focused(typing)
            .padding(.horizontal, 4)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .background {
                // Behind the field, so a tap on the padding focuses it without getting in the way of the cursor.
                Color.clear
                    .contentShape(Rectangle())
                    .onTapGesture { typing.wrappedValue = true }
                    .accessibilityHidden(true)
            }
    }

    // MARK: controls

    private var controls: some View {
        HStack(spacing: 0) {
            ComposerPlusMenu(onPhotos: onPhotos, onCamera: onCamera, onFiles: onFiles, onMemory: onMemory, onQueue: onQueue)
            ModelChip()
            if desktop.isOn { AdultChip() }
            if let m = effortModel {
                EffortPill(model: m)
            } else if showThink {
                StatePill(systemImage: "brain",
                          label: "Think is on. Tap to turn it off") { rules.thinkMode = false }
                    .transition(.scale(scale: 0.9).combined(with: .opacity))
            }
            if showEnhance {
                StatePill(systemImage: "sparkles",
                          label: "Enhance my prompt is on. Tap to turn it off") { chatEnhance = false }
                    .transition(.scale(scale: 0.9).combined(with: .opacity))
            }
            Spacer(minLength: 0)
            SendStopButton(isStop: mode == .stop, enabled: mode != .idle, action: primary)
        }
        .fxAnimation(Motion.pop, value: showThink)
        .fxAnimation(Motion.pop, value: showEnhance)
    }

    private func primary() {
        switch mode {
        case .send:
            onSend()
        case .stop:
            stopTick += 1
            if chat.busy != nil { chat.stop() }
            else if minePending { chat.stopThisChat() }
            else { chat.stop() }
        case .idle:
            break
        }
    }
}

/// The number I call a photo by when a message has several.
struct PhotoNumber: View {
    let n: Int
    init(_ n: Int) { self.n = n }

    var body: some View {
        Text("\(n)")
            .font(.caption2.weight(.bold)).foregroundStyle(.white)
            .frame(minWidth: 18, minHeight: 18)
            .background(Color.black.opacity(0.65), in: Circle())
            .padding(3)
            .allowsHitTesting(false)
            .accessibilityHidden(true)
    }
}

/// The working photo (or the one about to be sent) as a 48 pt thumbnail, with a small x to put it away.
struct ComposerPhotoChip: View {
    let image: UIImage
    let ringed: Bool
    let isAttachment: Bool
    let canPutAway: Bool
    let open: () -> Void
    let remove: () -> Void

    var body: some View {
        Button(action: open) {
            Image(uiImage: image)
                .resizable()
                .scaledToFill()
                .frame(width: 48, height: 48)
                .clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay {
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .strokeBorder(Fx.accent, lineWidth: ringed ? 2 : 0)
                }
                .frame(minWidth: 48, minHeight: 48)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(isAttachment ? "Photo to send" : "This photo")
        .accessibilityHint(isAttachment ? "Opens the message box" : "Opens this photo to paint or save")
        .overlay(alignment: .topTrailing) {
            Button(action: remove) {
                ZStack(alignment: .bottomLeading) {
                    Color.clear
                    Circle()
                        .fill(Fx.chipX)
                        .frame(width: 20, height: 20)
                        .overlay(Image(systemName: "xmark").font(.system(size: 10, weight: .bold)).foregroundStyle(.white))
                }
                .frame(width: 44, height: 44)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .opacity(canPutAway ? 1 : 0.45)
            .disabled(!canPutAway)
            .offset(x: 34, y: -34)
            .accessibilityLabel(isAttachment ? "Remove the photo" : "Put this photo away")
        }
    }
}

/// A small round Think / Enhance button: shown only while it is on; tap turns it off.
struct StatePill: View {
    let systemImage: String
    let label: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack {
                Circle().fill(Fx.onTint).frame(width: 36, height: 36)
                Image(systemName: systemImage)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(Fx.accentSoftText)
            }
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
    }
}

/// The capsule with the active slot's name: tap it to have another slot's model answer.
struct SlotChip: View {
    let onError: (String) -> Void
    @ObservedObject private var chatModels = ChatModels.shared

    private func title(_ slot: ChatSlot) -> String {
        if let m = chatModels.model(slot.model) { return "\(slot.name) · \(m.name)" }
        return slot.model == nil ? "\(slot.name) · no model" : "\(slot.name) · not on your computer"
    }

    private func use(_ name: String) {
        Task {
            do { try await chatModels.use(name) }
            catch { onError(error.localizedDescription) }
        }
    }

    var body: some View {
        Menu {
            ForEach(chatModels.slots) { slot in
                Button { use(slot.name) } label: {
                    if slot.name == chatModels.active { Label(title(slot), systemImage: "checkmark") }
                    else { Text(title(slot)) }
                }
                .disabled(chatModels.model(slot.model) == nil)
            }
        } label: {
            HugUpTo(limit: 130) {
                HStack(spacing: 3) {
                    Text(chatModels.active).font(.subheadline).lineLimit(1).truncationMode(.tail)
                    Image(systemName: "chevron.down").font(.system(size: 11, weight: .bold)).foregroundStyle(Fx.secondaryText)
                }
                .foregroundStyle(.primary)
                .padding(.horizontal, 12)
                .frame(minHeight: 36)
                .background(Capsule().fill(Fx.tile))
            }
            .padding(.horizontal, 4)
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .accessibilityLabel("Chat model: \(chatModels.active)")
    }
}

/// One model's effort levels, the chosen one ticked.
struct EffortChoices: View {
    let model: InstalledModel
    @ObservedObject private var chatModels = ChatModels.shared

    var body: some View {
        ForEach(model.efforts, id: \.self) { level in
            Button { chatModels.setEffort(level, for: model.id) } label: {
                if level == chatModels.effort(model) { Label(ChatModels.effortLabel(level), systemImage: "checkmark") }
                else { Text(ChatModels.effortLabel(level)) }
            }
        }
    }
}

/// Where the Think button was: always there for a model with several levels, lit above its lowest.
struct EffortPill: View {
    let model: InstalledModel
    @ObservedObject private var chatModels = ChatModels.shared
    @ObservedObject private var rules = Rules.shared

    var body: some View {
        let level = chatModels.effort(model) ?? ""
        let lowest = level == model.efforts.first
        Menu {
            EffortChoices(model: model)
        } label: {
            ZStack {
                Circle().fill(lowest ? Fx.tile : Fx.onTint).frame(width: 36, height: 36)
                Image(systemName: "brain")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(lowest ? Fx.secondaryText : Fx.accentSoftText)
            }
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
        }
        .accessibilityLabel("Effort: \(ChatModels.effortLabel(level))")
    }
}

/// 11-19: this session's Explicit switch (off each time Fixer opens unless "Always explicit" is on in Settings).
/// Off: just a quiet flame. On: a warm "flame 18+" capsule in the colours of Make's explicit chips. One tap flips it.
struct AdultChip: View {
    @ObservedObject private var rules = Rules.shared
    var onBar = false                                    // over Make's picture: a solid fill so it reads on any image

    var body: some View {
        let on = rules.explicitNow
        Button { rules.explicitNow.toggle() } label: {
            HStack(spacing: 3) {
                Image(systemName: on ? "flame.fill" : "flame")
                    .font(.system(size: on ? 13 : 16, weight: on ? .semibold : .regular))
                if on {
                    Text("18+")
                        .font(.caption.weight(.bold))
                        .monospacedDigit()
                        .lineLimit(1)
                        .fixedSize()                               // never wrap "18+" onto a second row
                        .transition(.opacity.combined(with: .scale(scale: 0.8, anchor: .leading)))
                }
            }
                .foregroundStyle(on ? Fx.explicitText : Fx.secondaryText)
                .padding(.horizontal, on ? (onBar ? 14 : 9) : 0)
                .frame(minWidth: onBar ? 44 : 30, minHeight: onBar ? 44 : 30)   // in Make: as tall as its round buttons
                .background {
                    if on { Capsule().fill(Fx.explicitFill) }
                    else if onBar { Circle().fill(Fx.bar) }
                }
                .overlay {
                    if on { Capsule().strokeBorder(Fx.explicitStroke, lineWidth: 1) }
                    else if onBar { Circle().strokeBorder(Fx.hairline, lineWidth: 0.5) }
                }
                .padding(.horizontal, 4)
                .frame(minWidth: 44, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .fxAnimation(Motion.pop, value: on)
        .sensoryFeedback(.selection, trigger: on)
        .accessibilityLabel("18 plus")
        .accessibilityValue(on ? "On" : "Off")
        .accessibilityHint("For this session only, unless Always explicit is on in Settings")
    }
}

/// The + menu: add a photo, take one, Think, Enhance my prompt, Queue.
struct ComposerPlusMenu: View {
    let onPhotos: () -> Void
    let onCamera: () -> Void
    let onFiles: () -> Void
    let onMemory: () -> Void
    let onQueue: () -> Void
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @AppStorage("chat.enhance") private var chatEnhance = true
    @AppStorage("make.check") private var checkOn = false      // 12-17: the same two saved switches as Make's tiles
    @AppStorage("make.faces") private var facesOn = false
    @ObservedObject private var chatModels = ChatModels.shared

    var body: some View {
        Menu {
            Button { onPhotos() } label: { Label("Photos", systemImage: "photo.on.rectangle") }
            if UIImagePickerController.isSourceTypeAvailable(.camera) {
                Button { onCamera() } label: { Label("Camera", systemImage: "camera") }
            }
            if desktop.isOn {
                Button { onFiles() } label: { Label("Files", systemImage: "folder") }
                if let m = chatModels.answering, m.efforts.count > 1 {
                    Menu {
                        EffortChoices(model: m)
                    } label: {
                        Label("Effort: \(ChatModels.effortLabel(chatModels.effort(m) ?? ""))", systemImage: "brain")
                    }
                } else {
                    Toggle(isOn: $rules.thinkMode) { Label("Think", systemImage: "brain") }
                }
                Toggle(isOn: $chatEnhance) { Label("Enhance my prompt", systemImage: "sparkles") }
                Toggle(isOn: $checkOn) { Label("Check pictures against my words", systemImage: "checkmark.seal") }
                Toggle(isOn: $facesOn) { Label("Sharpen small faces", systemImage: "face.smiling") }
                Divider()
                Button { onMemory() } label: { Label("Memory", systemImage: "bookmark") }
                Button { onQueue() } label: { Label("Queue", systemImage: "list.number") }
            }
        } label: {
            ZStack {
                Circle().fill(Fx.tile).frame(width: 36, height: 36)
                Image(systemName: "plus")
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(.primary)
            }
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
        }
        .accessibilityLabel("Add a photo and more")
    }
}

/// The one round button. Send is a white circle with an arrow; Stop is the same circle with a square. One frame
/// both ways, so nothing shifts when it changes.
struct SendStopButton: View {
    let isStop: Bool
    let enabled: Bool
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack {
                Circle().fill(Fx.solid).frame(width: 36, height: 36)
                Image(systemName: isStop ? "stop.fill" : "arrow.up")
                    .font(.system(size: isStop ? 13 : 16, weight: .bold))
                    .foregroundStyle(Fx.onSolid)
                    .contentTransition(.symbolEffect(.replace))
            }
            .frame(width: 44, height: 44)
            .contentShape(Rectangle())
            .opacity(enabled ? 1 : 0.4)
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
        .accessibilityLabel(isStop ? "Stop" : "Send")
        .accessibilityHint(isStop ? "Stops what this chat is doing" : "")
    }
}
