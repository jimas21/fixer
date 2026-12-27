import SwiftUI

// MARK: - Macro list

/// Settings → Macros: saved presets (prompt add-on, negative, add-on stack, settings, optional model).
/// Swipe a row to delete it (after a confirm); hold it for the rest. Saved on the computer. 18+ ones are on a page of
/// their own, behind the "18+" row, which is only there while 18+ is on.
struct MacroList: View {
    private let adultOnly: Bool
    private let pushed: Bool
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var modes = Modes.shared
    @EnvironmentObject private var router: AppRouter
    @Environment(\.fxInSheet) private var inSheet
    @Environment(\.dismiss) private var dismiss
    @State private var macros: [Desktop.Macro] = []
    @State private var roles: [Desktop.Role] = []
    @State private var library: [LoraEntry] = []
    @State private var loading = true
    @State private var failed: String?
    @State private var removing: Desktop.Macro?
    @State private var editing: Desktop.Macro?
    @State private var notice: String?

    /// `pushed`: opened from the row of another list, so it goes back instead of closing.
    init(adultOnly: Bool = false, pushed: Bool = false) { self.adultOnly = adultOnly; self.pushed = pushed }

    /// A sheet is Make's own and follows its 18+; Settings never names an 18+ macro in the ordinary mode.
    private var adultAllowed: Bool { inSheet ? rules.explicitNow : modes.settingsShowAdult }
    private var shown: [Desktop.Macro] { macros.filter { $0.adult == adultOnly && (adultAllowed || !$0.adult) } }
    private var hasAdult: Bool { !adultOnly && adultAllowed && macros.contains { $0.adult } }

    var body: some View {
        FxPage(adultOnly ? "Macros · 18+" : "Macros", leading: inSheet && !pushed ? .close : .back) {
            content
        }
        .task { await load() }
        .onChange(of: adultAllowed) { _, on in
            guard !on else { return }
            if editing?.adult == true { editing = nil }
            if removing?.adult == true { removing = nil }
            if pushed { dismiss() }
        }
        .navigationDestination(isPresented: Binding(get: { editing != nil }, set: { if !$0 { editing = nil } })) {
            if let m = editing {
                MacroEditor(macro: m, library: library, roles: roles, onSaved: { macros = $0 })
            }
        }
        .alert("Delete \(removing?.name ?? "Macro")?", isPresented: Binding(
            get: { removing != nil }, set: { if !$0 { removing = nil } })) {
            Button("Delete", role: .destructive) {
                if let m = removing { Task { await remove(m) } }
                removing = nil
            }
            Button("Cancel", role: .cancel) { removing = nil }
        } message: {
            Text("This can’t be undone.")
        }
    }

    @ViewBuilder private var content: some View {
        if loading {
            FxLoading().frame(maxWidth: .infinity)
        } else if let failed {
            FxErrorRow(failed) {
                FxButton("Try Again", kind: .small) { Task { await load() } }
            }
        } else {
            startRows
            if hasAdult {
                FxGroup { FxLinkRow("18+") { MacroList(adultOnly: true, pushed: true) } }
            }
            if !shown.isEmpty {
                FxGroup("Saved") {
                    ForEach(shown) { m in row(m) }
                }
            }
            if let notice { FxErrorRow(notice) }
        }
    }

    private var startRows: some View {
        FxGroup {
            FxLinkRow("Add Macro", icon: "plus") {
                MacroEditor(macro: Desktop.Macro(), library: library, roles: roles, onSaved: { macros = $0 })
            }
            FxLinkRow("Suggestions", icon: "sparkles") {
                MacroRecommend(onAdded: { macros = $0 }, library: library, roles: roles)
            }
        }
    }

    private func row(_ m: Desktop.Macro) -> some View {
        let name = m.name.isEmpty ? "Untitled" : m.name
        return Button { editing = m } label: {
            FxRow(name, chevron: true) {
                if m.pinned {
                    FxIcon("pin", .s).foregroundStyle(Fx.text2)
                        .accessibilityHidden(false).accessibilityLabel("Pinned")
                }
                if m.adult { Text("18+").font(FxFont.tinyBold).foregroundStyle(Fx.adult) }
            }
        }
        .buttonStyle(FxPressStyle())
        .contextMenu {
            Button("Use in Make", systemImage: "wand.and.stars") { use(m) }
            Button(m.pinned ? "Unpin" : "Pin", systemImage: m.pinned ? "pin.slash" : "pin") {
                Task { await togglePin(m) }
            }
            Button("Edit", systemImage: "pencil") { editing = m }
            Button("Delete", systemImage: "trash", role: .destructive) { removing = m }
        }
        .swipeToDelete(name) { removing = m }
    }

    private func use(_ m: Desktop.Macro) {
        router.useMacro = m.forMake(roles: roles)
        router.tab = .make
    }

    private func load() async {
        guard desktop.isPaired else { failed = "Computer not connected."; loading = false; return }
        loading = macros.isEmpty; failed = nil
        do {
            let r = try await desktop.macrosGet()
            macros = r.macros; roles = r.roles; library = r.library
        } catch {
            failed = "Can’t reach the computer."
        }
        loading = false
    }

    private func remove(_ m: Desktop.Macro) async {
        do {
            macros = try await desktop.deleteMacro(id: m.id)
            notice = nil
        } catch {
            notice = "Couldn’t Delete"
        }
    }

    /// 11-22: pin/unpin a macro — pinned ones show as one-tap favorite chips in Make.
    private func togglePin(_ m: Desktop.Macro) async {
        var macro = m
        macro.pinned.toggle()
        do { macros = try await desktop.saveMacro(macro); notice = nil }
        catch { notice = "Couldn’t Update" }
    }
}

// MARK: - Macro editor

struct MacroEditor: View {
    @State var macro: Desktop.Macro
    let library: [LoraEntry]
    var roles: [Desktop.Role] = []
    var onSaved: ([Desktop.Macro]) -> Void
    @EnvironmentObject private var router: AppRouter
    @ObservedObject private var desktop = Desktop.shared
    @Environment(\.dismiss) private var dismiss
    @Environment(\.fxInSheet) private var inSheet
    @State private var saving = false
    @State private var notice: String?
    @State private var analyzing = false
    @State private var suggestions: [Desktop.MacroSuggestion] = []
    @State private var showReview = false
    @State private var recipes: [CreateRecipe] = []      // the computer's picture models, as the chat lists them

    private var unsavable: Bool { saving || macro.name.trimmingCharacters(in: .whitespaces).isEmpty }

    var body: some View {
        FxPage(macro.name.isEmpty ? "New Macro" : macro.name, trailing: {
            FxCircleButton("checkmark", label: "Save") { Task { await save() } }
                .disabled(unsavable)
        }) {
            textGroups
            addons
            settings
            endRows
            if let notice { FxErrorRow(notice) }
        }
        .task { recipes = await desktop.imageRecipes() }
        .sheet(isPresented: $showReview) {
            MacroReview(suggestions: suggestions) { picked in
                for s in picked { if let a = s.apply { macro.merge(a) } }
                showReview = false
            }
        }
    }

    @ViewBuilder private var textGroups: some View {
        FxGroup("Name") {
            FxFieldRow("Name", text: $macro.name)
        }
        FxGroup("Prompt") {
            FxFieldRow("Prompt", text: $macro.promptAdd, lines: 2...8)
        }
        FxGroup("Negative Prompt") {
            FxFieldRow("Negative Prompt", text: $macro.negativeAdd, lines: 1...6)
        }
    }

    private var addons: some View {
        FxGroup("Add-ons") {
            ForEach($macro.loras) { $slot in loraRow($slot) }
            Menu {
                ForEach(choices) { l in
                    Button("\(l.name) · \(LoraEntry.familyName(l.family))") {
                        macro.loras.append(Desktop.MacroLora(file: l.file, strength: l.strength))
                    }
                }
            } label: {
                FxRow("Add", icon: "plus")
            }
            .disabled(choices.isEmpty)
        }
    }

    private var settings: some View {
        FxGroup("Settings") {
            OptionalSlider(title: "Guidance", value: $macro.cfg, range: 1...15, step: 0.5, start: own("cfg") ?? 1)
            OptionalSlider(title: "Steps", value: $macro.steps, range: 1...80, step: 1, start: own("steps") ?? 8)
            FxChoiceRow("Model",
                        options: [FxOption("", "Current")] + modelChoices.map { FxOption($0.id, $0.label) },
                        selection: Binding(get: { macro.model ?? "" }, set: { macro.model = $0.isEmpty ? nil : $0 }))
            FxToggleRow("18+", isOn: $macro.explicit, adult: true)
        }
    }

    /// The chosen model's own number (on "Current", the model Make is on): where a setting starts when switched on.
    private func own(_ key: String) -> Double? {
        let id = macro.model ?? CreateStore.shared.fallbackRecipeID
        let chosen = recipes.first { $0.id == id } ?? (macro.model == nil ? recipes.first : nil)
        return chosen?.controls.first { $0.key == key }?.defaultNumber
    }

    private var endRows: some View {
        FxGroup {
            FxButtonRow("Use in Make", icon: "wand.and.stars") {
                router.useMacro = macro.forMake(roles: roles)
                router.tab = .make
            }
            FxButtonRow("Review", icon: "sparkles", working: analyzing) {
                Task { await analyze() }
            }
        }
    }

    /// A sheet is Make's own and follows its 18+; Settings goes by the mode.
    private var adultAllowed: Bool { inSheet ? Rules.shared.explicitNow : Modes.shared.settingsShowAdult }

    /// Installed add-ons that can be added (18+ ones only while 18+ is on).
    private var choices: [LoraEntry] {
        library.filter { !$0.explicit || adultAllowed }
    }

    private var modelChoices: [(id: String, label: String)] {
        var list = recipes.filter { adultAllowed || !$0.adult }.map { (id: $0.id, label: $0.name) }
        if let m = macro.model, !list.contains(where: { $0.id == m }) { list.append((id: m, label: ModelEntry.displayName(m))) }
        return list
    }

    /// The add-on's own row (swipe or hold to remove), and under it the strength. The slider is not on the swiped row,
    /// so dragging it never removes anything.
    @ViewBuilder private func loraRow(_ slot: Binding<Desktop.MacroLora>) -> some View {
        let id = slot.wrappedValue.id
        let role = slot.wrappedValue.role
        let file = slot.wrappedValue.file ?? ""
        let name = role ?? library.first { $0.file == file }?.name ?? LoraEntry.tidy(file)
        FxRow(name, value: role == nil ? nil : "Role")
            .contextMenu {
                Button("Remove", systemImage: "trash", role: .destructive) { removeLora(id) }
            }
            .swipeToDelete(name) { removeLora(id) }
        if role == nil {
            FxNumberRow("Strength", value: slot.strength, in: 0...2, step: 0.05,
                        show: { String(format: "%.2f", $0) })
        }
    }

    private func removeLora(_ id: UUID) {
        macro.loras.removeAll { $0.id == id }
    }

    private func save() async {
        saving = true; notice = nil
        do {
            let list = try await desktop.saveMacro(macro)
            onSaved(list)
            dismiss()
        } catch {
            notice = "Couldn’t Save"
        }
        saving = false
    }

    private func analyze() async {
        analyzing = true; notice = nil
        do {
            suggestions = try await desktop.analyzeMacro(macro, safe: !Rules.shared.explicitNow)
            if suggestions.isEmpty { notice = "No Suggestions" } else { showReview = true }
        } catch {
            notice = "Couldn’t Review"
        }
        analyzing = false
    }
}

/// A setting that can be switched off (nil = leave it alone).
private struct OptionalSlider: View {
    let title: String
    @Binding var value: Double?
    let range: ClosedRange<Double>
    let step: Double
    let start: Double

    var body: some View {
        FxToggleRow(title, isOn: Binding(get: { value != nil }, set: { value = $0 ? start : nil }))
        if value != nil {
            FxNumberRow("\(title) Value", value: Binding(get: { value ?? start }, set: { value = $0 }), in: range,
                        step: step, show: { String(format: step < 1 ? "%.1f" : "%.0f", $0) })
        }
    }
}

// MARK: - AI review checklist

private struct MacroReview: View {
    let suggestions: [Desktop.MacroSuggestion]
    var onApply: ([Desktop.MacroSuggestion]) -> Void
    @State private var picked: Set<String> = []

    var body: some View {
        FxSheet("Suggestions", done: "Close") {
            FxSheetRows {
                ForEach(suggestions) { s in row(s) }
            }
            HStack(spacing: Space.tight) {
                FxButton("Select All", kind: .text) {
                    picked = Set(suggestions.filter { $0.apply != nil }.map { $0.id })
                }
                FxButton("Select None", kind: .text) { picked = [] }
            }
            FxButton("Apply", wide: true) { onApply(suggestions.filter { picked.contains($0.id) }) }
                .disabled(picked.isEmpty)
                .padding(.top, Space.tight)
        }
    }

    private func row(_ s: Desktop.MacroSuggestion) -> some View {
        let on = picked.contains(s.id)
        return Button {
            guard s.apply != nil else { return }
            if on { picked.remove(s.id) } else { picked.insert(s.id) }
        } label: {
            HStack(alignment: .top, spacing: Space.compact) {
                FxIcon(s.apply == nil ? "info.circle" : (on ? "checkmark.square.fill" : "square"))
                    .foregroundStyle(on ? Fx.accent : Fx.text2)
                VStack(alignment: .leading, spacing: 2) {
                    Text(s.title).font(FxFont.body).foregroundStyle(Fx.text)
                    Text(s.detail).font(FxFont.small).foregroundStyle(Fx.text3)
                    if s.apply == nil { FxBadge("Advice Only") }
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
            }
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: Size.sheetRow, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

// MARK: - Settings: delete all

/// The "Delete All Macros" row. Not part of any "clear everything" path: macros are durable.
struct DeleteMacrosRow: View {
    @ObservedObject private var desktop = Desktop.shared
    @State private var asking = false
    @State private var notice: String?

    var body: some View {
        FxButtonRow("Delete All Macros", icon: "trash", value: notice, tint: Fx.danger) { asking = true }
            .confirmationDialog("Delete All Macros?", isPresented: $asking, titleVisibility: .visible) {
                Button("Delete All Macros", role: .destructive) {
                    Task {
                        do { try await desktop.deleteAllMacros(); notice = "Deleted" }
                        catch { notice = "Couldn’t Delete" }
                    }
                }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("This can’t be undone.")
            }
    }
}

// MARK: - Recommended macros

/// Settings → Macros → Suggestions: the local AI proposes a few complete macros; each can be added as-is or opened
/// in the editor first, refined one at a time, and it also lists add-ons worth acquiring that aren't installed.
struct MacroRecommend: View {
    var onAdded: ([Desktop.Macro]) -> Void
    var library: [LoraEntry] = []
    var roles: [Desktop.Role] = []
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var rules = Rules.shared
    @State private var context = ""
    @State private var results: [Desktop.Macro] = []
    @State private var wishlist: [Desktop.Wish] = []
    @State private var added: Set<String> = []
    @State private var working = false
    @State private var refiningID: String?
    @State private var notice: String?
    @State private var browseWish: Desktop.Wish?

    var body: some View {
        FxPage("Suggestions") {
            FxGroup {
                FxFieldRow("Style (Optional)", text: $context, lines: 1...4)
                FxButtonRow(results.isEmpty ? "Suggest" : "Suggest Again", icon: "sparkles", working: working) {
                    Task { await fetch() }
                }
            }
            if let notice { FxErrorRow(notice) }
            ForEach(results) { r in resultGroup(r) }
            if results.count > 1, results.contains(where: { !added.contains($0.id) }) {
                FxButton("Add All", wide: true) {
                    Task { for r in results where !added.contains(r.id) { await add(r) } }
                }
                .padding(.top, Space.gap)
            }
            // 11-22: what else is possible — add-ons worth acquiring, each VERIFIED to exist in the real catalog
            // (the computer searched for it), with the model it's for and whether you already have that model. Tapping
            // opens the browser to the real results so you can see and add them.
            if !wishlist.isEmpty {
                FxGroup("Add-ons to Get") {
                    ForEach(wishlist) { w in wishRow(w) }
                }
            }
        }
        .onChange(of: rules.explicitNow) { _, on in
            if !on { results = []; wishlist = []; browseWish = nil }      // they were suggested with 18+ on
        }
        .sheet(item: $browseWish) { w in
            LoraBrowser(family: w.family, modelName: w.modelLabel,
                        initialQuery: w.find)
        }
    }

    private func resultGroup(_ r: Desktop.Macro) -> some View {
        FxGroup(r.name.isEmpty ? "Untitled" : r.name) {
            if !r.promptAdd.isEmpty {
                Text(r.promptAdd).font(FxFont.small).foregroundStyle(Fx.text2).lineLimit(4)
                    .padding(.vertical, 8)
                    .frame(maxWidth: .infinity, alignment: .leading)
            }
            // 11-22: show exactly what the macro will use — the add-ons (with strengths), model and settings
            // — not just a count, so you can see what you're adopting before you add it.
            ForEach(r.detailRows, id: \.key) { row in detailRow(row.key, row.value) }
            if added.contains(r.id) {
                FxRow("Added", icon: "checkmark")
            } else {
                FxButtonRow("Add", icon: "plus") { Task { await add(r) } }
                // 11-22: open it in the editor before saving — tweak words, add-ons, settings, then Save.
                FxLinkRow("Edit", icon: "pencil") {
                    MacroEditor(macro: r, library: library, roles: roles, onSaved: { list in
                        onAdded(list); added.insert(r.id)
                    })
                }
                // 11-22: "more like this" — regenerate just this one into a fresh variation.
                FxButtonRow("More Like This", icon: "arrow.triangle.2.circlepath", working: refiningID == r.id) {
                    Task { await refine(r) }
                }
                .disabled(working || (refiningID != nil && refiningID != r.id))
            }
        }
    }

    private func detailRow(_ key: String, _ value: String) -> some View {
        HStack(alignment: .top, spacing: Space.tight) {
            if !key.isEmpty {
                Text(key).font(FxFont.small).foregroundStyle(Fx.text3)
                Spacer(minLength: 8)
                Text(value).font(FxFont.small).foregroundStyle(Fx.text).multilineTextAlignment(.trailing)
            } else {
                Text(value).font(FxFont.small).foregroundStyle(Fx.adult)
                Spacer(minLength: 0)
            }
        }
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
    }

    /// One "worth getting" add-on: what it's for, whether you already have the model (or it's an upgrade), and the
    /// real candidates the computer found — so you understand the full pipeline before acquiring.
    private func wishRow(_ w: Desktop.Wish) -> some View {
        Button { browseWish = w } label: {
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: Space.tight) {
                    Text(w.find).font(FxFont.body).foregroundStyle(Fx.text)
                    Spacer(minLength: 0)
                    if w.haveModel {
                        FxBadge("Ready", icon: "checkmark", .good)
                    } else if !w.modelLabel.isEmpty {
                        FxBadge("Needs Model", icon: nil, .waiting)
                    }
                }
                if !w.modelLabel.isEmpty {
                    Text(w.modelLabel).font(FxFont.small).foregroundStyle(Fx.text3)
                }
                if !w.why.isEmpty { Text(w.why).font(FxFont.small).foregroundStyle(Fx.text2) }
                // the real add-ons found, so it's concrete, not a vague idea
                ForEach(w.results.prefix(2)) { h in hitRow(h) }
            }
            .multilineTextAlignment(.leading)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
    }

    private func hitRow(_ h: Desktop.CatalogHit) -> some View {
        HStack(spacing: 6) {
            FxIcon("shippingbox", .xs).foregroundStyle(Fx.text3)
            Text(h.name).font(FxFont.tiny).foregroundStyle(Fx.text).lineLimit(1)
            Spacer(minLength: 6)
            if let d = h.downloads {
                Text("\(Self.compact(d))↓").font(FxFont.tiny).foregroundStyle(Fx.text3)
            }
        }
    }

    /// "12.3k" style for a download count.
    private static func compact(_ n: Int) -> String {
        if n >= 1_000_000 { return String(format: "%.1fM", Double(n) / 1_000_000) }
        if n >= 1_000 { return String(format: "%.1fk", Double(n) / 1_000) }
        return "\(n)"
    }

    private func fetch() async {
        working = true; notice = nil
        do {
            let r = try await desktop.recommendMacros(context: context, safe: !Rules.shared.explicitNow)
            results = r.macros; wishlist = r.wishlist
            added = []
            if results.isEmpty { notice = "No Suggestions" }
        } catch {
            notice = "Couldn’t Get Suggestions"
        }
        working = false
    }

    /// Regenerate a single suggestion into a variation, keeping its place in the list.
    private func refine(_ m: Desktop.Macro) async {
        guard let idx = results.firstIndex(where: { $0.id == m.id }) else { return }
        refiningID = m.id; notice = nil
        let base = context.trimmingCharacters(in: .whitespacesAndNewlines)
        let seedName = m.name.isEmpty ? "the current idea" : "\"\(m.name)\""
        var seed = "A fresh variation on \(seedName)"
        if !m.promptAdd.isEmpty { seed += " (\(m.promptAdd.prefix(160)))" }
        seed += ". Different add-ons or phrasing, same spirit."
        let ask = base.isEmpty ? seed : "\(base). \(seed)"
        do {
            let r = try await desktop.recommendMacros(context: ask, safe: !Rules.shared.explicitNow)
            if let fresh = r.macros.first, results.indices.contains(idx) {
                results[idx] = fresh
                added.remove(m.id)
            } else {
                notice = "Couldn’t Refine"
            }
        } catch {
            notice = "Couldn’t Refine"
        }
        refiningID = nil
    }

    private func add(_ m: Desktop.Macro) async {
        do {
            onAdded(try await desktop.saveMacro(m))
            added.insert(m.id)
        } catch {
            notice = "Couldn’t Add"
        }
    }
}

// MARK: - Hand-off to Make

extension Desktop.Macro {
    /// What Make needs to load this macro: add-on roles turned into the installed files they point at (a role that is
    /// off or missing is left out). Make itself drops add-ons that don't fit its model or the 18+ switch.
    func forMake(roles: [Desktop.Role]) -> MacroApply {
        var picks: [MacroApply.Lora] = []
        for l in loras {
            if let r = l.role {
                if let role = roles.first(where: { $0.name == r && $0.enabled }), !role.file.isEmpty {
                    picks.append(MacroApply.Lora(file: role.file, strength: role.strength))
                }
            } else if let f = l.file, !f.isEmpty {
                picks.append(MacroApply.Lora(file: f, strength: l.strength))
            }
        }
        return MacroApply(macroID: id, name: name, promptAdd: promptAdd, negativeAdd: negativeAdd, loras: picks,
                          cfg: cfg, steps: steps, model: model, explicit: explicit)
    }
}
