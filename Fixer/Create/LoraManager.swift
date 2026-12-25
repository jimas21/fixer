import SwiftUI

/// 12-19 (the owner: "build a much more easy way for me to rapidly remove Lora"): every add-on on the computer in one
/// list, grouped by the model it fits, with sizes. Tap rows (or "Select all" on a group) and remove the lot with one
/// button and one confirmation; the computer removes them in a single request. 18+ add-ons stay hidden while 18+ is
/// off, like everywhere else.
struct LoraManager: View {
    /// True when shown as a sheet (it then has its own Done button).
    var asSheet = false
    /// Called with the library left after a removal, so the screen that opened this can drop removed picks.
    var onChanged: (([LoraEntry]) -> Void)? = nil

    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var rules = Rules.shared
    @State private var all: [LoraEntry] = []
    @State private var picked: Set<String> = []
    @State private var loading = true
    @State private var working = false
    @State private var asking = false
    @State private var note: String?

    struct AddonGroup: Identifiable {
        let id: String
        let title: String
        let rows: [LoraEntry]
    }

    private var shown: [LoraEntry] { all.filter { rules.explicitNow || !$0.explicit } }

    private var groups: [AddonGroup] {
        let known = LoraEntry.families
        var out: [AddonGroup] = []
        for f in known {
            let rows = shown.filter { $0.family == f }
                .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
            if !rows.isEmpty { out.append(AddonGroup(id: f, title: LoraEntry.familyName(f), rows: rows)) }
        }
        let other = shown.filter { !known.contains($0.family) }
        if !other.isEmpty { out.append(AddonGroup(id: "other", title: "Fits no model on your computer", rows: other)) }
        return out
    }

    private var pickedSize: Double { shown.filter { picked.contains($0.file) }.reduce(0) { $0 + $1.size } }
    private var totalSize: Double { shown.reduce(0) { $0 + $1.size } }

    var body: some View {
        List {
            if loading {
                ProgressView("Asking your computer…")
            } else if shown.isEmpty {
                Text("No add-ons on your computer.").foregroundStyle(.secondary)
            } else {
                Text("\(shown.count) add-ons · \(LoraEntry.sizeText(totalSize)). Tap to select, then remove them all at once.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            ForEach(groups) { g in
                Section {
                    ForEach(g.rows) { e in row(e) }
                } header: {
                    header(g)
                }
            }
            if let note {
                Text(note).font(.footnote).foregroundStyle(.secondary)
            }
            if !rules.explicitNow, all.contains(where: \.explicit) {
                Text("18+ add-ons are hidden while 18+ is off.").font(.footnote).foregroundStyle(.secondary)
            }
        }
        .navigationTitle("Manage add-ons")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if asSheet {
                ToolbarItem(placement: .cancellationAction) { Button("Done") { dismiss() } }
            }
        }
        .safeAreaInset(edge: .bottom) {
            if !picked.isEmpty {
                Button(role: .destructive) { asking = true } label: {
                    Text(working ? "Removing…" : "Remove \(picked.count) · \(LoraEntry.sizeText(pickedSize))")
                        .font(.body.weight(.semibold))
                        .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(.borderedProminent)
                .tint(.red)
                .disabled(working)
                .padding(.horizontal)
                .padding(.vertical, 8)
                .background(.bar)
            }
        }
        .confirmationDialog(picked.count == 1 ? "Remove 1 add-on from your computer?"
                                              : "Remove \(picked.count) add-ons from your computer?",
                            isPresented: $asking, titleVisibility: .visible) {
            Button("Remove from computer", role: .destructive) { remove() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Frees \(LoraEntry.sizeText(pickedSize)) on the computer. Adding one again later downloads it again.")
        }
        .task { await load() }
        .onChange(of: rules.explicitNow) { _, _ in
            picked = picked.filter { f in shown.contains { $0.file == f } }   // nothing hidden stays selected
        }
    }

    private func header(_ g: AddonGroup) -> some View {
        let ids = Set(g.rows.map(\.file))
        let allPicked = ids.isSubset(of: picked)
        return HStack {
            Text("\(g.title) · \(g.rows.count)")
            Spacer()
            Button(allPicked ? "Clear" : "Select all") {
                if allPicked { picked.subtract(ids) } else { picked.formUnion(ids) }
            }
            .font(.caption.weight(.semibold))
            .textCase(nil)
            .disabled(working)
        }
    }

    private func row(_ e: LoraEntry) -> some View {
        let on = picked.contains(e.file)
        return Button {
            if on { picked.remove(e.file) } else { picked.insert(e.file) }
        } label: {
            HStack(spacing: 12) {
                Image(systemName: on ? "checkmark.circle.fill" : "circle")
                    .font(.title3)
                    .foregroundStyle(on ? Color.red : Color.secondary)
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 4) {
                        Text(e.name).lineLimit(1)
                        if e.explicit {
                            Image(systemName: "flame.fill").font(.caption2).foregroundStyle(Fx.explicitText)
                        }
                    }
                    Text(LoraEntry.sizeText(e.size)).font(.caption).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(working)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func load() async {
        loading = true
        defer { loading = false }
        do {
            all = try await Desktop.shared.loraList().loras
        } catch {
            note = error.localizedDescription
        }
    }

    private func remove() {
        let files = Array(picked)
        working = true
        Task {
            defer { working = false }
            do {
                let r = try await Desktop.shared.loraRemove(files: files)
                all = r.loras
                picked = []
                note = String(format: "Removed %d, freed %.1f GB.", files.count, r.freedGB)
                onChanged?(r.loras)
            } catch {
                note = error.localizedDescription
                if let fresh = try? await Desktop.shared.loraList() { all = fresh.loras }
            }
        }
    }
}
