import SwiftUI

/// One skill: the check's result, what it needs, and all of its instructions. Get is his yes.
struct SkillCardScreen: View {
    var found: String? = nil            // its id in the catalogue
    var mine: String? = nil             // or the name of one he has: read as saved, nothing fetched

    @ObservedObject private var skills = Skills.shared
    @Environment(\.dismiss) private var dismiss
    @State private var card: SkillDetail?
    @State private var lines: [String] = []
    @State private var whole = false
    @State private var status = ""
    @State private var failed: String?
    @State private var working = false
    @State private var asking = false
    @State private var updating = false
    @State private var notice: String?

    private var row: SkillRow? {
        if let mine { return skills.rows.first { $0.name == mine } }
        return skills.rows.first { !$0.ref.isEmpty && $0.ref == card?.ref }
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 12) {
                if let card {
                    facts(card)
                    check(card)
                    if let row { controls(row) }
                    text(card)
                } else if let failed {
                    Text(failed).font(.footnote).foregroundStyle(.secondary)
                } else {
                    HStack(spacing: 8) {
                        ProgressView()
                        Text(verbatim: status.isEmpty ? "Reading…" : status).font(.footnote).foregroundStyle(.secondary)
                    }
                }
            }
            .padding(16)
        }
        .navigationTitle(row?.title ?? card?.name ?? "Skill")
        .navigationBarTitleDisplayMode(.inline)
        .safeAreaInset(edge: .bottom) { getButton }
        .task {
            if card == nil { await load() }
            if !skills.loaded { await skills.refresh() }
        }
        .sheet(isPresented: $updating, onDismiss: { Task { await load(); await skills.refresh() } }) {
            if let row { SkillUpdateSheet(name: row.name) }
        }
        .confirmationDialog("Remove this skill from your computer?", isPresented: $asking, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { remove() }
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private func box<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 6) { content() }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(14)
            .background(RoundedRectangle(cornerRadius: Fx.cardRadius, style: .continuous).fill(Fx.tile))
    }

    private func facts(_ c: SkillDetail) -> some View {
        box {
            Text(verbatim: c.name).font(.headline)
            if !c.author.isEmpty { Text(verbatim: "By " + c.author).font(.footnote).foregroundStyle(.secondary) }
            if !c.source.isEmpty {
                Text(verbatim: "From " + c.source + " · " + FoundSkill.trustLabel(c.trust))
                    .font(.footnote).foregroundStyle(.secondary)
            }
            Text(verbatim: "Licence: " + (c.licence.isEmpty ? "not stated" : c.licence))
                .font(.footnote).foregroundStyle(.secondary)
            Text(verbatim: "\(c.fileCount) file\(c.fileCount == 1 ? "" : "s"), "
                 + ByteCountFormatter.string(fromByteCount: Int64(c.bytes), countStyle: .file))
                .font(.footnote).foregroundStyle(.secondary)
            if c.url.hasPrefix("https://github.com/"), let url = URL(string: c.url) {
                Link("Open the source page", destination: url).font(.footnote)
            }
            if !c.description.isEmpty {
                Text("The line Fixer always sees").font(.footnote.weight(.semibold)).padding(.top, 4)
                Text(verbatim: c.description).font(.footnote)
            }
        }
    }

    private func check(_ c: SkillDetail) -> some View {
        box {
            Text(verbatim: c.says).font(.subheadline.weight(.semibold))
            if !c.whyNot.isEmpty { Text(verbatim: c.whyNot).font(.footnote).foregroundStyle(Fx.danger) }
            ForEach(c.findings) { f in
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: "\(f.file) line \(f.line): \(f.kind)")
                        .font(.caption2).foregroundStyle(f.serious ? Fx.danger : Fx.secondaryText)
                    Text(verbatim: f.text).font(.caption.monospaced())
                }
            }
            if !c.needs.isEmpty {
                Text("Needs things Fixer doesn't have").font(.footnote.weight(.semibold)).foregroundStyle(.orange)
                Text(verbatim: c.needs.joined(separator: "\n")).font(.footnote)
            }
            if !c.unsaved.isEmpty {
                Text(verbatim: "Not saved: " + c.unsaved.joined(separator: ", ")).font(.footnote).foregroundStyle(.secondary)
            }
            if !c.sites.isEmpty {
                Text(verbatim: "Websites it names: " + c.sites.joined(separator: ", ")).font(.footnote)
            }
        }
    }

    private func controls(_ row: SkillRow) -> some View {
        box {
            Toggle("Switched on", isOn: Binding(get: { row.on }, set: { set(row.name, $0) }))
            if let mark = row.mark { Text(mark).font(.footnote).foregroundStyle(.secondary) }
            if row.origin == "community", row.state == "update" || row.state == "edited" {
                Button("Update") { updating = true }
            }
            Button("Remove", role: .destructive) { asking = true }
        }
    }

    /// The whole instruction text, as plain text: nothing in it is a link or formatting.
    @ViewBuilder private func text(_ c: SkillDetail) -> some View {
        HStack {
            Text("Its instructions").font(.headline)
            Spacer()
            Button("Copy text") { Clip.copy(c.text) }.font(.footnote)
        }
        let first = 40
        LazyVStack(alignment: .leading, spacing: 2) {
            ForEach(Array((whole ? lines : Array(lines.prefix(first))).enumerated()), id: \.offset) { _, line in
                Text(verbatim: line.isEmpty ? " " : line)
                    .font(.caption.monospaced())
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        if !whole && lines.count > first {
            Button("Show all \(lines.count) lines") { whole = true }.font(.footnote)
        }
    }

    @ViewBuilder private var getButton: some View {
        if found != nil, let card, !card.installed, card.canGet {
            Button { add(card) } label: {
                Text(working ? "Adding…" : "Get").font(.headline).frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
            .disabled(working)
            .padding(.horizontal, 16)
            .padding(.vertical, 8)
            .background(.bar)
        } else if found != nil, card?.installed == true {
            Text("Added").font(.footnote).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 8)
                .background(.bar)
        }
    }

    private func show(_ d: SkillDetail) {
        card = d
        lines = d.text.components(separatedBy: "\n")
    }

    private func load() async {
        let payload: [String: Any] = found.map { ["id": $0] } ?? ["name": mine ?? ""]
        do {
            let f = try await Desktop.shared.skillOp("skills_inspect", payload, status: { status = $0 })
            show(SkillDetail(f["skill"] as? [String: Any] ?? [:]))
            failed = nil
        } catch {
            if card == nil { failed = Skills.words(error) }
        }
    }

    private func add(_ c: SkillDetail) {
        working = true
        Task {
            do {
                let f = try await Desktop.shared.skillOp("skills_get",
                                                         ["id": c.ref, "commit": c.commit, "digest": c.digest])
                if let changed = f["changed"] as? [String: Any] {
                    whole = false
                    show(SkillDetail(changed))
                    notice = "It changed since you opened it, so nothing was added. This is the new text."
                } else if f["installed"] != nil {
                    card?.installed = true
                    await skills.refresh()
                }
            } catch {
                notice = Skills.words(error)
            }
            working = false
        }
    }

    private func set(_ name: String, _ on: Bool) {
        Task {
            do { try await skills.set(name, on: on) }
            catch { notice = Skills.words(error) }
        }
    }

    private func remove() {
        guard let name = row?.name else { return }
        Task {
            do {
                try await skills.remove(name)
                if mine != nil { dismiss() } else { card?.installed = false }
            } catch {
                notice = Skills.words(error)
            }
        }
    }
}
