import SwiftUI

/// What an update would change, with the new check result, before he takes it.
struct SkillUpdateSheet: View {
    let name: String
    @Environment(\.dismiss) private var dismiss
    @State private var card: SkillDetail?
    @State private var diff: [String] = []
    @State private var edited = false
    @State private var note: String?
    @State private var working = false

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 4) {
                    if let note { Text(note).font(.footnote).foregroundStyle(.secondary) }
                    if let card {
                        Text(verbatim: card.says).font(.subheadline.weight(.semibold))
                        if !card.whyNot.isEmpty {
                            Text(verbatim: card.whyNot).font(.footnote).foregroundStyle(Fx.danger)
                        }
                        ForEach(card.findings.filter { $0.serious }) { f in
                            Text(verbatim: "\(f.file) line \(f.line): \(f.kind)\n\(f.text)")
                                .font(.caption.monospaced()).foregroundStyle(Fx.danger)
                        }
                        if edited {
                            Text("You or Fixer changed your copy. Replace puts the new one over it.")
                                .font(.footnote).foregroundStyle(.orange)
                        }
                        // The + and - at the start of a line say what the colour says.
                        ForEach(Array(diff.enumerated()), id: \.offset) { _, line in
                            Text(verbatim: line.isEmpty ? " " : line)
                                .font(.caption.monospaced())
                                .foregroundStyle(line.hasPrefix("+") ? Color.green : line.hasPrefix("-") ? Fx.danger : Fx.secondaryText)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    } else if note == nil {
                        ProgressView()
                    }
                }
                .padding(16)
            }
            .navigationTitle("Update")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) { Button("Done") { dismiss() } }
            }
            .safeAreaInset(edge: .bottom) { buttons }
            .task { await load() }
        }
    }

    @ViewBuilder private var buttons: some View {
        if let card {
            HStack(spacing: 12) {
                Button(edited ? "Keep mine" : "Skip this version") { skip(card) }
                    .buttonStyle(.bordered)
                if card.canGet {
                    Button(edited ? "Replace" : "Update") { apply(card) }
                        .buttonStyle(.borderedProminent)
                }
            }
            .controlSize(.large)
            .disabled(working)
            .frame(maxWidth: .infinity)
            .padding(.vertical, 8)
            .background(.bar)
        }
    }

    private func load() async {
        do {
            let f = try await Desktop.shared.skillOp("skills_update", ["action": "preview", "name": name])
            card = SkillDetail(f["skill"] as? [String: Any] ?? [:])
            diff = (f["diff"] as? String ?? "").components(separatedBy: "\n")
            edited = f["edited"] as? Bool ?? false
        } catch {
            card = nil
            note = Skills.words(error)
        }
    }

    private func apply(_ c: SkillDetail) {
        working = true
        Task {
            do {
                let f = try await Desktop.shared.skillOp("skills_update", ["action": "apply", "name": name,
                                                                           "digest": c.digest, "replace_edited": edited])
                if f["installed"] != nil {
                    dismiss()
                } else {
                    note = "It changed again while you were reading, so nothing was updated. This is the newest."
                    await load()
                }
            } catch {
                note = Skills.words(error)
            }
            working = false
        }
    }

    private func skip(_ c: SkillDetail) {
        working = true
        Task {
            do {
                _ = try await Desktop.shared.skillOp("skills_update", ["action": "skip", "name": name, "digest": c.digest])
                dismiss()
            } catch {
                note = Skills.words(error)
            }
            working = false
        }
    }
}
