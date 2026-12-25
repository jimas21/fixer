import SwiftUI

/// Settings → Chat model, with the computer in use: the slots, which one answers, and the models on the computer.
struct ChatModelsScreen: View {
    @ObservedObject private var chatModels = ChatModels.shared
    @State private var notice: String?

    var body: some View {
        List {
            if chatModels.old {
                Text("Update Fixer on your computer to choose chat models here.")
                    .font(.footnote).foregroundStyle(.secondary)
            } else {
                if let failed = chatModels.failed { Text(failed).font(.footnote).foregroundStyle(.secondary) }
                slotSection
                modelSection
            }
        }
        .navigationTitle("Chat models")
        .task { await chatModels.refresh() }
        .refreshable { await chatModels.refresh() }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private var slotSection: some View {
        Section {
            // By place, not name, so renaming a slot doesn't close its page.
            ForEach(Array(chatModels.slots.enumerated()), id: \.offset) { _, slot in
                slotRow(slot)
            }
            if !chatModels.slots.isEmpty && chatModels.slots.count < chatModels.max {
                Button("Add a slot") { add() }
            }
        } header: {
            Text("Slots")
        } footer: {
            Text("The ticked slot answers in the chat.")
        }
    }

    private func slotRow(_ slot: ChatSlot) -> some View {
        let model = chatModels.model(slot.model)
        return HStack(spacing: 12) {
            Button { use(slot.name) } label: {
                Image(systemName: slot.name == chatModels.active ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .frame(minWidth: 32, minHeight: 44)
            }
            .buttonStyle(.borderless)
            .disabled(model == nil)
            .accessibilityLabel("Use \(slot.name) in the chat")
            NavigationLink { ChatSlotPage(name: slot.name) } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(slot.name)
                    if let model {
                        Text(model.name).font(.footnote).foregroundStyle(.secondary)
                    } else if slot.model == nil {
                        Text("No model").font(.footnote).foregroundStyle(.secondary)
                    } else {
                        Text("Its model isn't on your computer").font(.footnote).foregroundStyle(.orange)
                    }
                }
            }
        }
    }

    private var modelSection: some View {
        Section {
            ForEach(chatModels.models) { m in
                NavigationLink { ChatModelPage(id: m.id) } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(m.name)
                        Text(detail(m)).font(.footnote).foregroundStyle(.secondary)
                    }
                }
            }
        } header: {
            Text("On your computer")
        } footer: {
            Text("A model file put on your computer shows up here.")
        }
    }

    private func detail(_ m: InstalledModel) -> String {
        let size = String(format: "%.1f GB", m.sizeGB)
        return m.slots.isEmpty ? size : "\(size) · \(m.slots.joined(separator: ", "))"
    }

    private func use(_ name: String) {
        Task {
            do { try await chatModels.use(name) }
            catch { notice = error.localizedDescription }
        }
    }

    private func add() {
        var name = "New slot"
        var n = 2
        while chatModels.slots.contains(where: { $0.name.lowercased() == name.lowercased() }) {
            name = "New slot \(n)"
            n += 1
        }
        let next = chatModels.slots + [ChatSlot(name: name, model: chatModels.activeSlot?.model)]
        let active = chatModels.active
        Task {
            do { try await chatModels.save(next, active: active) }
            catch { notice = error.localizedDescription }
        }
    }
}

/// One slot: its name, its model, its place in the list.
struct ChatSlotPage: View {
    @State var name: String
    @ObservedObject private var chatModels = ChatModels.shared
    @State private var typed = ""
    @State private var notice: String?
    @Environment(\.dismiss) private var dismiss

    private var index: Int? { chatModels.slots.firstIndex { $0.name == name } }
    private var newName: String { typed.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var nameIsUsable: Bool {
        let n = newName
        return !n.isEmpty && n.count <= 24 && n != name
            && !chatModels.slots.contains { $0.name != name && $0.name.lowercased() == n.lowercased() }
    }

    var body: some View {
        List {
            if let i = index {
                let slot = chatModels.slots[i]
                Section("Name") {
                    TextField("Name", text: $typed)
                    Button("Save") { rename(i) }
                        .disabled(!nameIsUsable)
                }
                Section("Model") {
                    ForEach(chatModels.models) { m in
                        Button { assign(m.id, to: i) } label: {
                            HStack {
                                Text(m.name).foregroundStyle(.primary)
                                Spacer()
                                if slot.model == m.id { Image(systemName: "checkmark").foregroundStyle(Color.accentColor) }
                            }
                            .contentShape(Rectangle())
                        }
                    }
                }
                Section {
                    if let id = slot.model, chatModels.model(id) != nil {
                        NavigationLink("Settings for this model") { ChatModelPage(id: id) }
                    }
                    Button("Use in the chat") { use() }
                        .disabled(chatModels.model(slot.model) == nil || chatModels.active == name)
                    Button("Move up") { move(i, by: -1) }
                        .disabled(i == 0)
                    Button("Move down") { move(i, by: 1) }
                        .disabled(i == chatModels.slots.count - 1)
                }
                Section {
                    Button("Remove slot", role: .destructive) { remove(i) }
                        .disabled(chatModels.slots.count <= 1)
                }
            }
        }
        .navigationTitle(name)
        .onAppear { typed = name }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private func save(_ next: [ChatSlot], active: String, then done: @escaping () -> Void = {}) {
        Task {
            do {
                try await chatModels.save(next, active: active)
                done()
            } catch {
                notice = error.localizedDescription
            }
        }
    }

    private func rename(_ i: Int) {
        let n = newName
        var next = chatModels.slots
        next[i].name = n
        save(next, active: chatModels.active == name ? n : chatModels.active) { name = n }
    }

    private func assign(_ id: String, to i: Int) {
        var next = chatModels.slots
        next[i].model = id
        save(next, active: chatModels.active)
    }

    private func use() {
        let slot = name
        Task {
            do { try await chatModels.use(slot) }
            catch { notice = error.localizedDescription }
        }
    }

    private func move(_ i: Int, by step: Int) {
        var next = chatModels.slots
        next.swapAt(i, i + step)
        save(next, active: chatModels.active)
    }

    private func remove(_ i: Int) {
        var next = chatModels.slots
        next.remove(at: i)
        guard let first = next.first else { return }
        save(next, active: chatModels.active == name ? first.name : chatModels.active) { dismiss() }
    }
}

/// One chat model's settings: the developer's values beside the ones in use.
struct ChatModelPage: View {
    let id: String
    @ObservedObject private var chatModels = ChatModels.shared
    @ObservedObject private var rules = Rules.shared
    @State private var settings: ChatModelSettings?
    @State private var draft: [String: Double] = [:]    // "thinking.top_k": moved, not yet confirmed by the computer
    @State private var edits = 0
    @State private var askingToRemove = false
    @State private var notice: String?
    @Environment(\.dismiss) private var dismiss

    private struct Knob {
        let key: String
        let label: String
        let step: Double
        let start: Double          // where the slider sits while nothing is set
    }

    private static let sampling: [Knob] = [
        Knob(key: "temperature", label: "Creativity", step: 0.05, start: 1),
        Knob(key: "top_p", label: "Word variety", step: 0.01, start: 1),
        Knob(key: "top_k", label: "Words considered", step: 1, start: 0),
        Knob(key: "min_p", label: "Skip unlikely words", step: 0.005, start: 0),
        Knob(key: "presence_penalty", label: "Bring up new things", step: 0.05, start: 0),
        Knob(key: "frequency_penalty", label: "Avoid common repeats", step: 0.05, start: 0),
        Knob(key: "repetition_penalty", label: "Avoid repeating itself", step: 0.01, start: 1),
        Knob(key: "penalty_last_n", label: "How far back repeats count", step: 64, start: 64),
    ]
    private static let memory = Knob(key: "context", label: "Conversation memory", step: 4096, start: 16384)
    private static let whole: Set<String> = ["top_k", "penalty_last_n", "context"]

    var body: some View {
        List {
            if let s = settings {
                if s.efforts.count > 1 { effortSection(s) }
                Section("When it thinks") {
                    ForEach(Self.sampling, id: \.key) { k in row("thinking", k, s) }
                }
                if s.current.notThinking != nil {
                    Section {
                        ForEach(Self.sampling, id: \.key) { k in row("not_thinking", k, s) }
                    } header: {
                        Text("When it doesn't think")
                    } footer: {
                        Text("Until you change Creativity here, the one in Settings › Responses is used.")
                    }
                }
                Section {
                    row("start", Self.memory, s)
                } header: {
                    Text("Memory")
                } footer: {
                    Text("Changing this restarts the model, so the next answer takes longer to start.")
                }
                Section {
                    Button("Reset to the developer's settings") { reset() }
                }
            } else {
                HStack { ProgressView(); Text("Reading your computer…").foregroundStyle(.secondary) }
            }
            Section {
                Button("Remove from computer", role: .destructive) { askingToRemove = true }
                    .disabled(chatModels.model(id) == nil)
            }
        }
        .navigationTitle(chatModels.model(id)?.name ?? settings?.name ?? "Chat model")
        .task { await load() }
        .onDisappear {
            let left = draft
            edits += 1                                  // the waiting send stands down: this one takes its place
            if !left.isEmpty { Task { await send(left) } }
        }
        .confirmationDialog("Remove \(chatModels.model(id)?.name ?? "this model") from your computer?",
                            isPresented: $askingToRemove, titleVisibility: .visible) {
            Button("Remove from computer", role: .destructive) { remove() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(chatModels.model(id)?.removeWarning ?? "")
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private func effortSection(_ s: ChatModelSettings) -> some View {
        Section {
            Picker("Effort", selection: Binding(get: { chosenEffort(s) }, set: { setEffort($0) })) {
                ForEach(s.efforts, id: \.self) { level in
                    Text(ChatModels.effortLabel(level)).tag(level)
                }
            }
        } footer: {
            Text("Developer's: \(ChatModels.effortLabel(s.developer.effort))")
        }
    }

    private func chosenEffort(_ s: ChatModelSettings) -> String {
        if let m = chatModels.model(id), let level = chatModels.effort(m) { return level }
        return s.current.effort
    }

    @ViewBuilder private func row(_ block: String, _ knob: Knob, _ s: ChatModelSettings) -> some View {
        if let range = s.ranges[knob.key] {
            let path = block + "." + knob.key
            let now = draft[path] ?? value(s.current, block, knob.key)
            VStack(alignment: .leading, spacing: 4) {
                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(knob.label)
                        Text(knob.key).font(.caption2).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text(now.map { show($0, knob.key) } ?? "Not set")
                        .monospacedDigit().foregroundStyle(.secondary)
                    if s.changed.contains(path) {
                        Button { restore(block, knob.key) } label: {
                            Image(systemName: "arrow.uturn.backward").frame(minWidth: 32, minHeight: 32)
                        }
                        .buttonStyle(.borderless)
                        .accessibilityLabel("Back to the developer's \(knob.label)")
                    }
                }
                Slider(value: Binding(get: { clamp(now ?? knob.start, range) },
                                      set: { move(path, clamp($0, range), from: now) }),
                       in: range, step: knob.step)
                    .accessibilityLabel(knob.label)
                Text("Developer's: \(value(s.developer, block, knob.key).map { show($0, knob.key) } ?? "not set")")
                    .font(.caption).foregroundStyle(.secondary)
            }
        }
    }

    private func value(_ v: ModelValues, _ block: String, _ key: String) -> Double? {
        switch block {
        case "thinking": return v.thinking[key]
        case "not_thinking": return v.notThinking?[key]
        default: return v.context > 0 ? v.context : nil
        }
    }

    private func clamp(_ v: Double, _ range: ClosedRange<Double>) -> Double {
        Swift.min(Swift.max(v, range.lowerBound), range.upperBound)
    }

    private func show(_ v: Double, _ key: String) -> String {
        if Self.whole.contains(key) { return String(Int(v.rounded())) }
        return ((v * 1000).rounded() / 1000).formatted()
    }

    /// A slider moved: send everything moved once it has rested for a moment.
    private func move(_ path: String, _ v: Double, from now: Double?) {
        let rounded = (v * 1000).rounded() / 1000
        guard rounded != now else { return }
        draft[path] = rounded
        edits += 1
        let mine = edits
        Task {
            try? await Task.sleep(nanoseconds: 700_000_000)
            if mine == edits { await send(draft) }
        }
    }

    private func send(_ sent: [String: Double]) async {
        guard !sent.isEmpty else { return }
        var values: [String: Any] = [:]
        for (path, v) in sent {
            let parts = path.split(separator: ".").map(String.init)
            guard parts.count == 2 else { continue }
            var block = values[parts[0]] as? [String: Any] ?? [:]
            if Self.whole.contains(parts[1]) { block[parts[1]] = Int(v.rounded()) } else { block[parts[1]] = v }
            values[parts[0]] = block
        }
        do {
            settings = try await Desktop.shared.modelSettings("set", id, values: values)
            for (path, v) in sent where draft[path] == v { draft[path] = nil }
        } catch {
            draft = [:]
            notice = error.localizedDescription
        }
    }

    private func change(_ values: [String: Any]) {
        Task {
            do { settings = try await Desktop.shared.modelSettings("set", id, values: values) }
            catch { notice = error.localizedDescription }
        }
    }

    private func setEffort(_ level: String) {
        chatModels.setEffort(level, for: id)
        change(["effort": level])
    }

    private func restore(_ block: String, _ key: String) {
        draft[block + "." + key] = nil
        let one: [String: Any] = [key: NSNull()]
        change([block: one])
    }

    private func reset() {
        draft = [:]
        edits += 1
        Task {
            do {
                let back = try await Desktop.shared.modelSettings("reset", id)
                settings = back
                if back.efforts.contains(back.developer.effort) { chatModels.setEffort(back.developer.effort, for: id) }
            } catch {
                notice = error.localizedDescription
            }
        }
    }

    private func remove() {
        Task {
            do {
                _ = try await Desktop.shared.removeModel(id)
                await chatModels.refresh()
                dismiss()
            } catch {
                notice = error.localizedDescription
            }
        }
    }

    private func load() async {
        do { settings = try await Desktop.shared.modelSettings("get", id) }
        catch { notice = error.localizedDescription }
    }
}
