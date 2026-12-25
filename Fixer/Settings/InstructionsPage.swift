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

    private static let mine = "Custom Instructions"

    private var all: [InstructionText] {
        [InstructionText(group: "Chat", title: Self.mine, note: "", text: rules.instructions)]
            + (texts.isEmpty ? onPhone : texts)
    }
    /// Without the computer: what this iPhone's own model is given.
    private var onPhone: [InstructionText] {
        [InstructionText(group: "This iPhone", title: "Basic Instructions", note: "", text: Brain.baseInstructions),
         InstructionText(group: "This iPhone", title: "Photo Tools", note: "", text: Brain.photoTools)]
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
        FxPage("All Instructions") {
            FxSearch("Search Instructions", text: $search)
            if loading { FxLoading().padding(.top, Space.gap) }
            if let problem {
                FxErrorRow(problem) {
                    if desktop.isOn {
                        FxButton("Try Again", kind: .small) { Task { await load() } }
                    }
                }
            }
            ForEach(groups, id: \.self) { group in
                FxGroup(group) {
                    ForEach(shown.filter { $0.group == group }) { t in row(t) }
                }
            }
        }
        .task { await load() }
        .refreshable { await load() }
    }

    private func row(_ t: InstructionText) -> some View {
        FxLinkRow(t.title) {
            if t.group == "Chat" && t.title == Self.mine {
                InstructionsEditor()
            } else {
                InstructionDetail(item: t)
            }
        }
    }

    private func load() async {
        guard desktop.isOn else { problem = "Computer off. Showing this iPhone’s instructions."; return }
        loading = texts.isEmpty
        defer { loading = false }
        do {
            texts = try await desktop.instructionTexts()
            problem = nil
        } catch {
            problem = "Can’t reach the computer."
        }
    }
}

private struct InstructionDetail: View {
    let item: InstructionText

    var body: some View {
        FxPage(item.title, trailing: {
            FxCircleButton("doc.on.doc", label: "Copy") { Clip.copy(item.text) }
        }, content: {
            if !item.note.isEmpty {
                Text(item.note).font(FxFont.small).foregroundStyle(Fx.text3).padding(.bottom, Space.compact)
            }
            Text(item.text)
                .font(FxFont.body)
                .foregroundStyle(Fx.text)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        })
    }
}
