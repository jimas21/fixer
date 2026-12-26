import SwiftUI

/// 12-19: removing add-ons has to be easy and fast: every add-on on the computer in one
/// list, grouped by the model it fits, with sizes. Tap rows (or "Select all" on a group) and remove the lot with one
/// button and one confirmation; the computer removes them in a single request. 18+ add-ons are on a page of their own,
/// behind the "18+" row, which is only there while 18+ is on.
struct LoraManager: View {
    /// True when shown as a sheet (it then has a close circle).
    var asSheet = false
    /// The page of the 18+ add-ons.
    var adultOnly = false
    /// Called with the library left after a removal, so the screen that opened this can drop removed picks.
    var onChanged: (([LoraEntry]) -> Void)? = nil

    @Environment(\.fxInSheet) private var inSheet
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var modes = Modes.shared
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

    /// A sheet is Make's own and follows its 18+; Settings never names an 18+ add-on in the ordinary mode.
    private var adultAllowed: Bool { inSheet ? rules.explicitNow : modes.settingsShowAdult }
    private var shown: [LoraEntry] { all.filter { $0.explicit == adultOnly && (adultAllowed || !$0.explicit) } }
    private var hasAdult: Bool { !adultOnly && adultAllowed && all.contains { $0.explicit } }

    private var groups: [AddonGroup] {
        let known = LoraEntry.families
        var out: [AddonGroup] = []
        for f in known {
            let rows = shown.filter { $0.family == f }
                .sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
            if !rows.isEmpty { out.append(AddonGroup(id: f, title: LoraEntry.familyName(f), rows: rows)) }
        }
        let other = shown.filter { !known.contains($0.family) }
        if !other.isEmpty { out.append(AddonGroup(id: "other", title: "No Matching Model", rows: other)) }
        return out
    }

    private var pickedSize: Double { shown.filter { picked.contains($0.file) }.reduce(0) { $0 + $1.size } }

    var body: some View {
        FxPage(adultOnly ? "Add-ons · 18+" : "Add-ons", leading: !adultOnly && (asSheet || inSheet) ? .close : .back) {
            content
        }
        .overlay(alignment: .bottom) { removeButton }
        .confirmationDialog(picked.count == 1 ? "Remove 1 Add-on?" : "Remove \(picked.count) Add-ons?",
                            isPresented: $asking, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { remove() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Adding one again downloads it again.")
        }
        .task { await load() }
        .onChange(of: adultAllowed) { _, on in
            if adultOnly, !on { asking = false; dismiss() }
            picked = picked.filter { f in shown.contains { $0.file == f } }   // nothing hidden stays selected
        }
    }

    @ViewBuilder private var content: some View {
        if loading {
            FxLoading().frame(maxWidth: .infinity)
        } else if shown.isEmpty, note == nil, !hasAdult {
            FxEmpty("No Add-ons", icon: "shippingbox")
        }
        if let note {
            Text(note).font(FxFont.sub).foregroundStyle(Fx.text2)
        }
        if hasAdult {
            FxGroup {
                FxLinkRow("18+") {
                    LoraManager(adultOnly: true, onChanged: { left in
                        all = left
                        onChanged?(left)
                    })
                }
            }
        }
        ForEach(groups) { g in section(g) }
        if !picked.isEmpty {
            Color.clear.frame(height: Size.primary + 16)      // the last rows can scroll clear of the button
        }
    }

    private func section(_ g: AddonGroup) -> some View {
        let ids = Set(g.rows.map(\.file))
        let allPicked = ids.isSubset(of: picked)
        let size = g.rows.reduce(0) { $0 + $1.size }
        return FxGroup("\(g.title) · \(g.rows.count) · \(LoraEntry.sizeText(size))") {
            FxButtonRow(allPicked ? "Clear" : "Select All", tint: Fx.accentText) {
                if allPicked { picked.subtract(ids) } else { picked.formUnion(ids) }
            }
            .disabled(working)
            ForEach(g.rows) { e in row(e) }
        }
    }

    @ViewBuilder private var removeButton: some View {
        if !picked.isEmpty {
            FxButton("Remove \(picked.count) · \(LoraEntry.sizeText(pickedSize))", wide: true, working: working) {
                asking = true
            }
            .disabled(working)
            .padding(.horizontal, Space.page)
            .padding(.bottom, inSheet ? 8 : FloatingTabBar.clearance + 8)
        }
    }

    private func row(_ e: LoraEntry) -> some View {
        let on = picked.contains(e.file)
        return Button {
            if on { picked.remove(e.file) } else { picked.insert(e.file) }
        } label: {
            FxRow(e.name, value: LoraEntry.sizeText(e.size)) {
                if e.explicit { Text("18+").font(FxFont.tinyBold).foregroundStyle(Fx.adult) }
                FxIcon("checkmark").foregroundStyle(Fx.accent).opacity(on ? 1 : 0)
            }
        }
        .buttonStyle(FxPressStyle())
        .disabled(working)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func load() async {
        loading = all.isEmpty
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
                note = String(format: "Removed %d · %.1f GB", files.count, r.freedGB)
                onChanged?(r.loras)
            } catch {
                note = error.localizedDescription
                if let fresh = try? await Desktop.shared.loraList() { all = fresh.loras }
            }
        }
    }
}
