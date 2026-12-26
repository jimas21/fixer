import SwiftUI

/// What the Options sheet sets, and which of it is away from normal (the dot on the header's circle). Without the
/// computer none of it applies, so nothing counts as changed.
enum ChatOptions {
    /// The answering model, when it has effort levels to choose from: then Effort stands where Think was.
    @MainActor static var levelled: InstalledModel? {
        guard Desktop.shared.isOn, let m = ChatModels.shared.answering, m.efforts.count > 1 else { return nil }
        return m
    }

    @MainActor static var effortChanged: Bool {
        guard let m = levelled else { return false }
        return ChatModels.shared.effort(m) != ChatModels.shared.normalEffort(m)
    }

    private static var enhance: Bool { UserDefaults.standard.object(forKey: "chat.enhance") as? Bool ?? true }

    @MainActor static var changed: [String] {
        guard Desktop.shared.isOn else { return [] }
        var names: [String] = []
        if effortChanged { names.append("Effort") }
        if levelled == nil && !Rules.shared.thinkMode { names.append("Think") }
        if Rules.shared.chatModelChoice != "auto" { names.append("Picture Model") }
        if !enhance { names.append("Enhance Prompt") }
        if UserDefaults.standard.bool(forKey: "make.check") { names.append("Match Prompt") }
        if UserDefaults.standard.bool(forKey: "make.faces") { names.append("Sharpen Faces") }
        return names
    }

    @MainActor static var anyChanged: Bool { !changed.isEmpty }

    /// Back to Normal.
    @MainActor static func reset() {
        guard Desktop.shared.isOn else { return }
        if levelled != nil { ChatModels.shared.setEffortNow(nil) }
        else if !Rules.shared.thinkMode { Rules.shared.thinkMode = true }
        if Rules.shared.chatModelChoice != "auto" { Rules.shared.pickChatModel("auto") }
        UserDefaults.standard.set(true, forKey: "chat.enhance")
        UserDefaults.standard.set(false, forKey: "make.check")
        UserDefaults.standard.set(false, forKey: "make.faces")
    }
}

/// Options: how the next answers and pictures are made, the computer, and this chat.
struct ChatOptionsSheet: View {
    @ObservedObject var chat: Chat
    /// Memory and Queue are sheets of the screen's own: this one closes first, since only one can be up.
    let onMemory: () -> Void
    let onQueue: () -> Void
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var chatModels = ChatModels.shared
    @ObservedObject private var voices = Voices.shared
    @AppStorage("chat.enhance") private var enhance = true
    @AppStorage("make.check") private var checkOn = false      // 12-17: the same two saved switches as Make's
    @AppStorage("make.faces") private var facesOn = false
    @Environment(\.dismiss) private var dismiss
    @State private var recipes: [CreateRecipe] = []
    @State private var tidy: TidyAsk? = nil
    @State private var renaming = false
    @State private var newName = ""
    @State private var deleting = false

    var body: some View {
        FxSheet("Options") {
            // The dialogs are attached to the content: the screen's own can't come up over a sheet.
            VStack(alignment: .leading, spacing: 0) {
                summary
                thinking
                speech
                pictureModel
                pictures
                more
                thisChat
            }
            .tidyFlow($tidy, chat: chat, onDone: { words in
                chat.notice = words
                dismiss()
            })
            .alert("Rename", isPresented: $renaming) {
                TextField("Name", text: $newName)
                Button("Cancel", role: .cancel) {}
                Button("Save") { rename() }
            }
            .confirmationDialog("Delete Chat?", isPresented: $deleting, titleVisibility: .visible) {
                Button("Delete Chat", role: .destructive) {
                    chat.deleteConversation(chat.conversation.id)
                    dismiss()
                }
                Button("Cancel", role: .cancel) {}
            }
        }
        .task(id: desktop.isOn) {
            guard desktop.isOn else { return }
            await chatModels.refresh()
            recipes = await desktop.imageRecipes()
        }
    }

    // MARK: - What is changed

    @ViewBuilder private var summary: some View {
        let names = ChatOptions.changed
        if !names.isEmpty {
            HStack(spacing: Space.tight) {
                FxDot(Fx.accent)
                Text(names.joined(separator: ", ")).font(FxFont.small).foregroundStyle(Fx.text2)
                Spacer(minLength: 0)
                Button { ChatOptions.reset() } label: {
                    Text("Back to Normal").font(FxFont.subBold).foregroundStyle(Fx.accentText).lineLimit(1)
                        .iconButton()
                }
                .buttonStyle(FxPressStyle())
            }
        }
    }

    // MARK: - Effort or Think

    @ViewBuilder private var thinking: some View {
        if desktop.isOn {
            if let m = ChatOptions.levelled {
                FxLabel("Effort", changed: ChatOptions.effortChanged, inset: 0)
                    .padding(.top, 10)
                    .padding(.bottom, Space.tight)
                FxSegmented("Effort", m.efforts.map { FxOption($0, ChatModels.effortLabel($0)) },
                            selection: effortBinding(m))
            } else {
                FxSheetRows {
                    FxToggleRow("Think", isOn: $rules.thinkMode, changed: !rules.thinkMode)
                }
            }
        }
    }

    private func effortBinding(_ m: InstalledModel) -> Binding<String> {
        Binding(get: { chatModels.effort(m) ?? "" }, set: { chatModels.setEffortNow($0) })
    }

    // MARK: - Speech

    @ViewBuilder private var speech: some View {
        if desktop.isOn, voices.here {
            FxSheetRows {
                FxToggleRow("Speak Replies", isOn: Binding(get: { voices.on }, set: { speakReplies($0) }))
            }
        }
    }

    private func speakReplies(_ on: Bool) {
        if !on { Speaker.shared.stop() }
        Task {
            do { try await voices.turn(on: on) } catch { chat.notice = error.localizedDescription }
        }
    }

    // MARK: - Pictures

    /// 11-19: 18+ models only while 18+ is on.
    private var shownRecipes: [CreateRecipe] { recipes.filter { rules.explicitNow || !$0.adult } }

    private var phoneModelName: String {
        let slot = ModelSlot.phoneImage
        return slot.builtIn.first { $0.id == slot.current }?.name ?? ModelEntry.displayName(slot.current)
    }

    @ViewBuilder private var pictureModel: some View {
        if desktop.isOn {
            FxLabel("Picture Model", changed: rules.chatModelChoice != "auto", inset: 0)
                .padding(.top, 10)
                .padding(.bottom, Space.tight)
            FlowRows {
                FxWrapChip("Auto", on: rules.chatModelChoice == "auto") { pickPictureModel("auto") }
                ForEach(shownRecipes) { recipe in
                    FxWrapChip(recipe.name, on: rules.chatModelChoice == recipe.id, adult: recipe.adult) {
                        pickPictureModel(recipe.id)
                    }
                }
            }
        } else {
            FxSheetRows {
                FxRow("Picture Model", value: phoneModelName)
            }
        }
    }

    private func pickPictureModel(_ id: String) {
        if rules.chatModelChoice != id { rules.pickChatModel(id) }
    }

    @ViewBuilder private var pictures: some View {
        if desktop.isOn {
            FxSheetRows("Pictures") {
                FxToggleRow("Enhance Prompt", isOn: $enhance, changed: !enhance)
                FxToggleRow("Match Prompt", isOn: $checkOn, changed: checkOn)
                FxToggleRow("Sharpen Faces", isOn: $facesOn, changed: facesOn)
            }
        }
    }

    // MARK: - More

    private var more: some View {
        FxSheetRows("More") {
            FxButtonRow("Memory", icon: "bookmark", chevron: true) {
                dismiss()
                onMemory()
            }
            if desktop.isOn {
                FxButtonRow("Queue", icon: "list.bullet", value: chat.jobs.isEmpty ? nil : "\(chat.jobs.count)",
                            chevron: true) {
                    dismiss()
                    onQueue()
                }
                FxButtonRow("Free Up Computer", icon: "memorychip") { tidy = .free }
            }
        }
    }

    // MARK: - This chat

    private var thisChat: some View {
        VStack(alignment: .leading, spacing: 0) {
            FxLabel("This Chat", inset: 0)
                .padding(.top, 10)
                .padding(.bottom, Space.tight)
            HStack(spacing: Space.tight) {
                Button {
                    newName = chat.conversation.title
                    renaming = true
                } label: {
                    tile("Rename", "pencil")
                }
                .buttonStyle(FxPressStyle())
                .disabled(chat.shownOnly)          // a name typed here would be written into a lower mode's chat
                ShareLink(item: transcript) { tile("Share", "square.and.arrow.up") }
                    .buttonStyle(FxPressStyle())
                Button { archive() } label: { tile("Archive", "archivebox") }
                    .buttonStyle(FxPressStyle())
            }
            FxSheetRows {
                FxButtonRow("Delete Chat", icon: "trash", tint: Fx.danger) { deleting = true }
            }
        }
        .disabled(chat.conversation.messages.isEmpty)      // a new chat has nothing to name or keep
    }

    private func tile(_ title: String, _ icon: String) -> some View {
        VStack(spacing: 3) {
            FxIcon(icon)
            Text(title).font(FxFont.small).lineLimit(1)
        }
        .foregroundStyle(Fx.text)
        .frame(maxWidth: .infinity, minHeight: 56)
        .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.tile))
        .contentShape(Rectangle())
        .fxDimWhenOff()
    }

    /// The chat as plain words.
    private var transcript: String {
        let lines: [String] = chat.conversation.messages.compactMap { m -> String? in
            guard m.error != true else { return nil }
            let words = ReplyText.plain(m.text)
            guard !words.isEmpty else { return nil }
            return (m.role == .me ? "Me: " : "Fixer: ") + words
        }
        return lines.joined(separator: "\n\n")
    }

    private func rename() {
        let name = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, !chat.shownOnly else { return }
        chat.change(chat.conversation.id) {
            $0.title = name
            $0.named = true
        }
    }

    private func archive() {
        chat.change(chat.conversation.id) { $0.archived = true }
        chat.newChat()
        dismiss()
    }
}
