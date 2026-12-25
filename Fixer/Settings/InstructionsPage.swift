import SwiftUI

/// One text Fixer's models are given, as the computer uses it.
struct InstructionText: Identifiable, Hashable {
    let group: String
    let title: String
    let note: String
    let text: String
    var id: String { group + "/" + title }
}

/// Every instruction Fixer is given (12-23), read live from where the computer uses it, so nothing is hidden or out of date.
struct InstructionsPage: View {
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @State private var texts: [InstructionText] = []
    @State private var problem: String?
    @State private var loading = false
    @State private var search = ""

    private var all: [InstructionText] {
        [InstructionText(group: "Chat", title: "Your custom instructions", note: "Sent with every message. You can change these.",
                         text: rules.instructions)] + (texts.isEmpty ? onPhone : texts)
    }
    /// Without the computer: what this iPhone's own model is given.
    private var onPhone: [InstructionText] {
        [InstructionText(group: "This iPhone's own model", title: "Basic instructions", note: "", text: Brain.baseInstructions),
         InstructionText(group: "This iPhone's own model", title: "Photo tools", note: "", text: Brain.photoTools)]
    }
    private var shown: [InstructionText] {
        let q = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return q.isEmpty ? all : all.filter { ($0.title + " " + $0.text).localizedCaseInsensitiveContains(q) }
    }
    private var groups: [String] {
        var out: [String] = []
        for t in shown where !out.contains(t.group) { out.append(t.group) }
        return out
    }

    var body: some View {
        List {
            if loading { HStack { ProgressView(); Text("Asking your computer…").foregroundStyle(.secondary) } }
            if let problem { Text(problem).foregroundStyle(.secondary) }
            ForEach(groups, id: \.self) { group in
                Section(group) {
                    ForEach(shown.filter { $0.group == group }) { t in
                        NavigationLink {
                            if t.title == "Your custom instructions" { InstructionsEditor() } else { InstructionDetail(item: t) }
                        } label: {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(t.title)
                                if !t.note.isEmpty { Text(t.note).font(.footnote).foregroundStyle(.secondary) }
                            }
                        }
                    }
                }
            }
        }
        .searchable(text: $search, prompt: "Search the instructions")
        .navigationTitle("All instructions")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
        .refreshable { await load() }
    }

    private func load() async {
        guard desktop.isOn else { problem = "Your computer is off in Settings, so this shows only what this iPhone uses."; return }
        loading = texts.isEmpty
        defer { loading = false }
        do {
            texts = try await desktop.instructionTexts()
            problem = nil
        } catch {
            problem = "Your computer couldn't be asked, so this shows only what this iPhone uses. Pull down to try again."
        }
    }
}

private struct InstructionDetail: View {
    let item: InstructionText

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 12) {
                if !item.note.isEmpty { Text(item.note).font(.footnote).foregroundStyle(.secondary) }
                Text(item.text).font(.callout).textSelection(.enabled)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding()
        }
        .navigationTitle(item.title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button { Clip.copy(item.text) } label: { Image(systemName: "doc.on.doc") }.accessibilityLabel("Copy")
            }
        }
    }
}
