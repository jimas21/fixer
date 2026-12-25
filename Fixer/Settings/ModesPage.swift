import SwiftUI

/// Settings > Modes: one card per mode. Every change goes through `Modes`.
struct ModesPage: View {
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var chatModels = ChatModels.shared
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @State private var renaming: String?         // the mode's name
    @State private var typed = ""
    @State private var removing: String?
    @State private var notice: String?

    private var offOptions: [FxOption<Int>] { Modes.offChoices.map { FxOption($0, Modes.offTitle($0)) } }

    private var removingTitle: String {
        removing.map { Modes.oldTitles[$0.lowercased()] ?? $0 } ?? "this mode"
    }
    private var askingName: Binding<Bool> {
        Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })
    }
    private var askingToRemove: Binding<Bool> {
        Binding(get: { removing != nil }, set: { if !$0 { removing = nil } })
    }

    var body: some View {
        FxPage("Modes") {
            ForEach(modes.list) { mode in card(mode) }
            if modes.canAdd {
                FxButton("Add Mode", icon: "plus", wide: true) { run { _ = try await modes.add() } }
                    .padding(.top, Space.compact)
            }
            FxGroup {
                FxChoiceRow("Turn Off 18+", options: offOptions, selection: $modes.offAfter)
                if desktop.isOn {
                    FxLinkRow("Chat Models", value: chatModels.models.isEmpty ? nil : "\(chatModels.models.count)") {
                        ChatModelsPage()
                    }
                }
            }
        }
        .task { if desktop.isOn { await chatModels.refresh() } }
        .refreshable { await chatModels.refresh() }
        .alert("Rename Mode", isPresented: askingName) {
            TextField("Name", text: $typed)
            Button("Save") { rename() }
            Button("Cancel", role: .cancel) {}
        }
        .confirmationDialog("Remove \(removingTitle)?", isPresented: askingToRemove,
                            titleVisibility: .visible) {
            if let name = removing {
                Button("Remove", role: .destructive) { run { try await modes.remove(name) } }
            }
            Button("Cancel", role: .cancel) {}
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private func card(_ mode: AppMode) -> some View {
        FxGroup {
            nameRow(mode)
            modelRow(mode)
            FxToggleRow("18+", isOn: Binding(get: { mode.adult }, set: { modes.setAdult($0, for: mode.name) }), adult: true)
            effortRow(mode)
        }
    }

    /// A mode can't be picked while the computer is on and its model is missing.
    private func usable(_ mode: AppMode) -> Bool {
        modes.isLocal || !desktop.isOn || !mode.modelName.isEmpty
    }

    private func nameRow(_ mode: AppMode) -> some View {
        let current = modes.current.name == mode.name
        return HStack(spacing: Space.tight) {
            Button { modes.choose(mode.name) } label: {
                HStack(spacing: Space.gap) {
                    FxIcon("bubble.left").foregroundStyle(mode.adult ? Fx.adult : Fx.text2)
                    Text(mode.title).font(FxFont.title).foregroundStyle(mode.adult ? Fx.adult : Fx.text).lineLimit(1)
                    Spacer(minLength: 0)
                    if current { FxIcon("checkmark").foregroundStyle(Fx.accent) }
                }
                .frame(maxWidth: .infinity, minHeight: Size.row)
                .contentShape(Rectangle())
            }
            .buttonStyle(FxPressStyle())
            .disabled(!usable(mode))
            .accessibilityAddTraits(current ? .isSelected : [])
            if !modes.isLocal { options(mode) }
        }
    }

    private func options(_ mode: AppMode) -> some View {
        let index = modes.list.firstIndex { $0.name == mode.name } ?? 0
        return Menu {
            Button { modes.choose(mode.name) } label: { Label("Use", systemImage: "checkmark") }
                .disabled(!usable(mode) || modes.current.name == mode.name)
            Button {
                typed = mode.name
                renaming = mode.name
            } label: { Label("Rename", systemImage: "pencil") }
            Button { run { try await modes.move(mode.name, by: -1) } } label: { Label("Move Up", systemImage: "chevron.up") }
                .disabled(index == 0)
            Button { run { try await modes.move(mode.name, by: 1) } } label: { Label("Move Down", systemImage: "chevron.down") }
                .disabled(index >= modes.list.count - 1)
            Button(role: .destructive) { removing = mode.name } label: { Label("Remove", systemImage: "trash") }
                .disabled(modes.list.count <= 1)
        } label: {
            FxIcon("ellipsis").foregroundStyle(Fx.text2).iconButton()
        }
        .accessibilityLabel("\(mode.title) Options")
    }

    /// The computer's model for this mode; with the phone's own two modes, the iPhone's chat model.
    @ViewBuilder private func modelRow(_ mode: AppMode) -> some View {
        if modes.isLocal {
            FxLinkRow("Model", value: ModelSlot.phoneChat.currentName) { ModelPicker(slot: .phoneChat) }
        } else {
            NavigationLink {
                ModeModelPage(name: mode.name)
            } label: {
                FxRow("Model", value: mode.modelName.isEmpty ? (mode.modelID == nil ? "None" : nil) : mode.modelName,
                      chevron: true) {
                    if mode.modelName.isEmpty && mode.modelID != nil {
                        Text("Missing").font(FxFont.body).foregroundStyle(Fx.pending)
                    }
                }
            }
            .buttonStyle(FxPressStyle())
        }
    }

    /// The model's normal level. No row for a model without levels.
    @ViewBuilder private func effortRow(_ mode: AppMode) -> some View {
        if !modes.isLocal, let model = chatModels.model(mode.modelID), model.efforts.count > 1 {
            FxChoiceRow("Effort", options: model.efforts.map { FxOption($0, ChatModels.effortLabel($0)) },
                        selection: effort(model))
        }
    }

    private func effort(_ model: InstalledModel) -> Binding<String> {
        Binding(get: { chatModels.normalEffort(model) ?? "" }, set: { level in
            chatModels.setEffort(level, for: model.id)
            run { _ = try await Desktop.shared.modelSettings("set", model.id, values: ["effort": level]) }
        })
    }

    private func rename() {
        guard let name = renaming else { return }
        let new = typed
        renaming = nil
        run { try await modes.rename(name, to: new) }
    }

    private func run(_ change: @escaping @MainActor () async throws -> Void) {
        Task {
            do { try await change() }
            catch { notice = error.localizedDescription }
        }
    }
}

/// The models on the computer, with a tick on the mode's one.
private struct ModeModelPage: View {
    let name: String
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var chatModels = ChatModels.shared
    @State private var notice: String?
    @Environment(\.dismiss) private var dismiss

    private var chosen: String? { modes.list.first { $0.name == name }?.modelID }

    var body: some View {
        FxPage("Model") {
            FxGroup {
                if chatModels.models.isEmpty {
                    FxRow("None", tint: Fx.text3)
                }
                ForEach(chatModels.models) { m in
                    FxPickRow(m.name, on: chosen == m.id) { pick(m.id) }
                }
            }
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private func pick(_ id: String) {
        Task {
            do {
                try await modes.setModel(id, for: name)
                dismiss()
            } catch {
                notice = error.localizedDescription
            }
        }
    }
}
