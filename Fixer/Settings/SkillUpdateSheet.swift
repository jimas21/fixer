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
        FxSheetStack {
            FxPage("Update", leading: .close) {
                content
            }
            .safeAreaInset(edge: .bottom, spacing: 0) { buttons }
            .task { await load() }
        }
    }

    @ViewBuilder private var content: some View {
        if let note { Text(note).font(FxFont.small).foregroundStyle(Fx.text3).padding(.bottom, Space.compact) }
        if let card {
            summary(card)
            changes
        } else if note == nil {
            FxLoading()
        }
    }

    private func summary(_ card: SkillDetail) -> some View {
        FxCard {
            VStack(alignment: .leading, spacing: Space.tight) {
                Text(verbatim: card.says).font(FxFont.subBold).foregroundStyle(Fx.text)
                if !card.whyNot.isEmpty {
                    Text(verbatim: card.whyNot).font(FxFont.small).foregroundStyle(Fx.danger)
                }
                ForEach(card.findings.filter { $0.serious }) { f in
                    Text(verbatim: "\(f.file) line \(f.line): \(f.kind)\n\(f.text)")
                        .font(FxFont.code).foregroundStyle(Fx.danger)
                }
                if edited {
                    Text("Your Copy Was Changed").font(FxFont.small).foregroundStyle(Fx.pending)
                }
            }
        }
    }

    /// The + and - at the start of a line say what the colour says.
    private var changes: some View {
        LazyVStack(alignment: .leading, spacing: 4) {
            ForEach(Array(diff.enumerated()), id: \.offset) { _, line in
                Text(verbatim: line.isEmpty ? " " : line)
                    .font(FxFont.code)
                    .foregroundStyle(line.hasPrefix("+") ? Fx.online : line.hasPrefix("-") ? Fx.danger : Fx.text2)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .padding(.top, Space.gap)
    }

    @ViewBuilder private var buttons: some View {
        if let card {
            FxDock {
                HStack(spacing: Space.compact) {
                    FxButton(edited ? "Keep Mine" : "Skip", kind: .quiet) { skip(card) }
                    if card.canGet {
                        FxButton(edited ? "Replace" : "Update", wide: true) { apply(card) }
                    }
                }
                .disabled(working)
            }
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
                    note = "Changed Again. Nothing Updated."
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
