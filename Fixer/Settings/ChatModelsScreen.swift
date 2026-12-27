import SwiftUI

/// Settings > Modes > Chat Models: the models on the computer. Which mode uses which is chosen on the Modes page.
struct ChatModelsPage: View {
    @ObservedObject private var chatModels = ChatModels.shared

    var body: some View {
        FxPage("Chat Models") {
            if chatModels.old {
                FxErrorRow("Update Fixer on the computer.")
            } else {
                if let failed = chatModels.failed {
                    FxErrorRow(failed) {
                        FxButton("Try Again", kind: .small) { Task { await chatModels.refresh() } }
                    }
                }
                FxGroup {
                    if chatModels.models.isEmpty { FxRow("None", tint: Fx.text3) }
                    ForEach(chatModels.models) { m in
                        FxLinkRow(m.name, value: String(format: "%.1f GB", m.sizeGB)) { ChatModelPage(id: m.id) }
                    }
                }
            }
        }
        .task { await chatModels.refresh() }
        .refreshable { await chatModels.refresh() }
    }
}

/// One chat model's settings: the developer's values beside the ones in use.
struct ChatModelPage: View {
    let id: String
    var roleplay = false                    // only the Roleplay block, in a sheet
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
        Knob(key: "top_p", label: "Word Variety", step: 0.01, start: 1),
        Knob(key: "top_k", label: "Words Considered", step: 1, start: 0),
        Knob(key: "min_p", label: "Unlikely Words", step: 0.005, start: 0),
        Knob(key: "presence_penalty", label: "New Topics", step: 0.05, start: 0),
        Knob(key: "frequency_penalty", label: "Common Repeats", step: 0.05, start: 0),
        Knob(key: "repetition_penalty", label: "Repetition", step: 0.01, start: 1),
        Knob(key: "penalty_last_n", label: "Repeat Range", step: 64, start: 64),
    ]
    private static let memory = Knob(key: "context", label: "Conversation Memory", step: 4096, start: 16384)
    private static let whole: Set<String> = ["top_k", "penalty_last_n", "context"]

    var body: some View {
        FxPage(roleplay ? "Roleplay Settings" : chatModels.model(id)?.name ?? settings?.name ?? "Chat Model",
               leading: roleplay ? .close : .back) {
            if roleplay {
                if let s = settings { numbers("Roleplay", "roleplay", Self.sampling, s) }
                else { FxLoading().padding(.top, Space.gap) }
            } else if let s = settings {
                if s.efforts.count > 1 { effortSection(s) }
                numbers("Thinking", "thinking", Self.sampling, s)
                if s.current.notThinking != nil { numbers("Not Thinking", "not_thinking", Self.sampling, s) }
                if s.current.roleplay != nil { numbers("Roleplay", "roleplay", Self.sampling, s) }
                numbers("Memory", "start", [Self.memory], s)
                if !s.startRows.isEmpty { startSection(s) }
            } else {
                FxLoading().padding(.top, Space.gap)
            }
            if !roleplay { FxGroup {
                if settings != nil {
                    FxButtonRow("Reset") { reset() }
                }
                FxButtonRow("Remove from Computer", tint: Fx.danger) { askingToRemove = true }
                    .disabled(chatModels.model(id) == nil)
            } }
        }
        .task { await load() }
        .onDisappear {
            let left = draft
            edits += 1                                  // the waiting send stands down: this one takes its place
            if !left.isEmpty { Task { await send(left) } }
        }
        .confirmationDialog("Remove \(chatModels.model(id)?.name ?? "this model") from the computer?",
                            isPresented: $askingToRemove, titleVisibility: .visible) {
            Button("Remove from Computer", role: .destructive) { remove() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(chatModels.model(id)?.removeWarning ?? "")
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private func effortSection(_ s: ChatModelSettings) -> some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            FxLabel("Effort", beside: s.developer.effort.isEmpty
                        ? nil : "Recommended: \(ChatModels.effortLabel(s.developer.effort))")
            FxSegmented("Effort", s.efforts.map { FxOption($0, ChatModels.effortLabel($0)) },
                        selection: Binding(get: { chosenEffort(s) }, set: { setEffort($0) }))
        }
        .padding(.top, Space.gap)
    }

    private func numbers(_ title: String, _ block: String, _ knobs: [Knob], _ s: ChatModelSettings) -> some View {
        let column = knobs.contains { recommended(block, $0.key, s) != nil }
        return FxGroup(title, beside: column ? "Recommended" : nil) {
            ForEach(knobs, id: \.key) { k in row(block, k, s, column: column) }
        }
    }

    /// What the computer starts the model with. Shown only.
    private func startSection(_ s: ChatModelSettings) -> some View {
        let column = s.startRows.contains { $0.recommended != nil }
        return FxGroup("Start", beside: column ? "Recommended" : nil) {
            ForEach(s.startRows) { r in
                FxRow(r.label, value: r.set) {
                    if column { FxRecommended(r.recommended ?? "") }
                }
            }
        }
    }

    /// The maker's own value; nil when none is stated.
    private func recommended(_ block: String, _ key: String, _ s: ChatModelSettings) -> Double? {
        block == "start" ? s.recommendedContext : value(s.developer, block, key)
    }

    /// The value in use. With thinking off the computer goes by Creativity in Responses until this one is set here.
    private func inUse(_ block: String, _ key: String, _ s: ChatModelSettings) -> Double? {
        if block == "not_thinking", key == "temperature", !s.changed.contains("not_thinking.temperature") {
            return rules.temperature
        }
        return value(s.current, block, key)
    }

    private func chosenEffort(_ s: ChatModelSettings) -> String {
        if let m = chatModels.model(id), let level = chatModels.effort(m) { return level }
        return s.current.effort
    }

    @ViewBuilder private func row(_ block: String, _ knob: Knob, _ s: ChatModelSettings, column: Bool) -> some View {
        if let range = s.ranges[knob.key] {
            let path = block + "." + knob.key
            let now = draft[path] ?? inUse(block, knob.key, s)
            let makers = recommended(block, knob.key, s).map { show($0, knob.key) } ?? ""
            let moved = Binding<Double>(get: { clamp(now ?? knob.start, range) },
                                        set: { move(path, stepped(clamp($0, range), range, knob.step), from: now) })
            let undo: (() -> Void)? = s.changed.contains(path) ? { restore(block, knob.key) } : nil
            FxNumberRow(knob.label, value: moved, in: range, step: knob.step, recommended: column ? makers : nil,
                        show: { now == nil ? "Not Set" : show($0, knob.key) }, onReset: undo)
        }
    }

    private func value(_ v: ModelValues, _ block: String, _ key: String) -> Double? {
        switch block {
        case "thinking": return v.thinking[key]
        case "not_thinking": return v.notThinking?[key]
        case "roleplay": return v.roleplay?[key]
        default: return v.context > 0 ? v.context : nil
        }
    }

    private func clamp(_ v: Double, _ range: ClosedRange<Double>) -> Double {
        Swift.min(Swift.max(v, range.lowerBound), range.upperBound)
    }

    /// The last step ends at the top of the range, also when the steps don't meet it.
    private func stepped(_ v: Double, _ range: ClosedRange<Double>, _ step: Double) -> Double {
        range.upperBound - v < step * 0.99 ? range.upperBound : v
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
