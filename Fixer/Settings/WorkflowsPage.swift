import SwiftUI

/// Settings > Pictures > Saved Workflows: the computer's switch and its list, as it says them.
struct WorkflowsPage: View {
    @ObservedObject private var modes = Modes.shared
    @State private var on = Desktop.workflowsOn
    @State private var items: [PCWorkflows.Item] = []
    @State private var changes = 0              // an answer to anything but the latest request is dropped

    var body: some View {
        FxPage("Saved Workflows") {
            FxGroup {
                FxToggleRow("Saved Workflows", isOn: Binding(get: { on }, set: { turn($0) }))
            }
            if on, !items.isEmpty {
                FxGroup("Workflows") {
                    ForEach(items) { item in
                        FxRow(item.name, value: item.state)
                    }
                }
            }
        }
        .task(id: modes.current) { await load() }          // the list goes by the mode's 18+
    }

    private func load() async {
        changes += 1
        let mine = changes
        items = []
        guard let state = try? await Desktop.shared.workflows("list"), mine == changes else { return }
        on = state.on
        items = state.items
    }

    private func turn(_ value: Bool) {
        changes += 1
        let mine = changes
        on = value
        Task {
            do {
                let state = try await Desktop.shared.workflows("set", on: value)
                guard mine == changes else { return }
                on = state.on
                items = state.items
            } catch {
                if mine == changes { on = Desktop.workflowsOn }
            }
        }
    }
}
