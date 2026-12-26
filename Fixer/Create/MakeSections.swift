import SwiftUI
import UIKit

/// Quick picks, grouped into collapsible sections (11-19: the flat "Quick picks" card listed every active group at
/// once; this buckets them under named headers that collapse by default and shrink away entirely when a kind of pick
/// isn't in the recipe). Each expanded row reuses the existing `quickRow` / `quickRowTiled`, so the chips themselves
/// are unchanged. Also here: the pictograph tile plumbing (Goal 2) — art names are placeholders for now.
extension CreateScreen {

    // MARK: sections

    /// The named sections quick-pick groups fall into, in display order. A group id in none of these lists lands in a
    /// trailing "More" section, so a new catalogue group is never dropped silently.
    static var quickSectionMap: [(name: String, ids: [String])] { [
        ("People",   ["subject", "heritage", "age"]),
        ("Body",     ["body", "body_size", "height", "fitness", "anatomy_f", "anatomy_m"]),
        ("Hair",     ["hair", "hair_color"]),
        ("Face",     ["features", "expression"]),
        ("Wardrobe", ["outfit", "props", "accessories"]),
        ("Scene",    ["setting", "lighting", "camera"]),
        ("Action",   ["pose", "act", "motion"]),
        ("Explicit", RemoteConfig.list("make_explicit_groups") ?? []),
    ] }

    /// `activeGroups` bucketed into the named sections above. A section with no active group is dropped; each section
    /// keeps the group order given by the map; unmapped active groups fall into a trailing "More" section.
    var quickSections: [QuickSection] {
        let groups = activeGroups
        let byID = Dictionary(groups.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        var used = Set<String>()
        var out: [QuickSection] = []
        for section in Self.quickSectionMap {
            var gs: [QuickGroup] = []
            for id in section.ids {
                if let g = byID[id] { gs.append(g); used.insert(id) }
            }
            if !gs.isEmpty { out.append(QuickSection(name: section.name, groups: gs)) }
        }
        let more = groups.filter { !used.contains($0.id) }
        if !more.isEmpty { out.append(QuickSection(name: "More", groups: more)) }
        return out
    }

    /// How many of a group's options are switched on in the words the sheet is showing. Explicit options are counted
    /// only while Explicit is on, matching exactly what `quickRow` renders (reuses `PhraseList.contains`, the same
    /// membership test a chip uses to know it is active).
    func quickSelectedCount(_ g: QuickGroup) -> Int {
        let options = g.options + (makeExplicit ? g.explicitOptions : [])
        let text = quickBinding.wrappedValue
        return options.reduce(0) { $0 + (PhraseList.contains(text, $1) ? 1 : 0) }
    }

    /// Replaces the flat "Quick picks" card: one collapsible group per named section. Collapsed by default; each
    /// header shows a count of what's switched on and its names; expanded rows reuse `quickRowTiled`. 11-19: the style
    /// tips live here too, as their own collapsible sections after the quick picks, marked apart (their own label,
    /// sparkle chips) because they work differently: they never show in the words, the server adds them on Create,
    /// worded for the model. `tips` is empty where tips don't apply (Change, video).
    func quickSectionsCard(tips: [PromptToggleGroup]) -> some View {
        MakeSectionsCard(
            sections: quickSections,
            selectedNames: { quickSelectedNames($0) },
            row: { AnyView(quickRowTiled($0)) },
            tips: tips,
            tipNames: { g in g.items.filter { chosen.contains($0.id) }.map(\.label) },
            tipRow: { AnyView(tipRow($0)) },
            clearTips: chosen.isEmpty ? nil : { chosen.removeAll() },
            expanded: $quickExpanded
        )
        .fxAnimation(Motion.base, value: makeExplicit)   // 11-19: the 18+ rows slide in / out, the rest shifts
    }

    /// The body of the 18+ Quick Picks page: every group that has 18+ options, its 18+ side only.
    var adultPicksPage: some View {
        let groups = activeGroups.filter { !$0.explicitOptions.isEmpty }
        return FxSheetRows {
            ForEach(groups) { g in adultPickRow(g) }
        }
    }

    /// 11-19: the picks switched on in a group, in the group's own order (everyday first, then 18+ while it's on).
    func quickSelectedNames(_ g: QuickGroup) -> [String] {
        let text = quickBinding.wrappedValue
        return (g.options + (makeExplicit ? g.explicitOptions : [])).filter { PhraseList.contains(text, $0) }
            .reduce(into: [String]()) { if !$0.contains($1) { $0.append($1) } }
    }

    /// 11-19: the "see all" sheet for one group (opened from its add chip): every option, with its pictograph
    /// where one exists, 18+ ones (only while 18+ is on) in their own block.
    /// 11-20 (the owner): each row's sheet shows only its own side, the everyday options or the 18+ ones.
    func quickPickSheet(_ g: QuickGroup) -> some View {
        let everydaySet = Set(g.options.map { $0.lowercased() })
        let adult = makeExplicit ? g.explicitOptions.filter { !everydaySet.contains($0.lowercased()) } : []
        let showAdult = sheetAdult && !adult.isEmpty
        let opts = showAdult
            ? adult.map { PickOption(id: $0, label: $0, asset: nil, explicit: true) }
            : g.options.map { PickOption(id: $0, label: $0, asset: Pictograph.asset(groupID: g.id, option: $0),
                                         explicit: false) }
        return QuickPickSheet(title: showAdult ? "\(g.label) · 18+" : g.label, options: opts,
                              isOn: { PhraseList.contains(quickBinding.wrappedValue, $0) },
                              toggle: { tapQuick($0) })
    }

    /// 11-19: the same sheet for one style-tip group.
    func tipPickSheet(_ g: PromptToggleGroup) -> some View {
        let side = g.items.filter { $0.explicit == sheetAdult }
        let items = side.isEmpty ? g.items : side
        let name = g.name.isEmpty ? "Style Tips" : g.name
        return QuickPickSheet(title: sheetAdult && !side.isEmpty ? "\(name) · 18+" : name,
                       options: items.map { PickOption(id: $0.id, label: $0.label, asset: nil, explicit: $0.explicit) },
                       isOn: { chosen.contains($0) },
                       toggle: { id in
                           if chosen.contains(id) { chosen.remove(id) } else { chosen.insert(id) }
                           quickTick += 1
                       })
    }

    /// Every row is the group's name, an add chip and the picks that are on; the pictographs show in the add sheet
    /// (`QuickPickSheet`), where there is room to see them all.
    @ViewBuilder
    func quickRowTiled(_ g: QuickGroup) -> some View {
        quickRow(g)
    }
}

// MARK: - The collapsible sections

/// One named section of quick-pick groups. Identified by its name (names are unique across `quickSectionMap` plus
/// the trailing "More"), which is also the key used for the per-section expand state.
struct QuickSection: Identifiable {
    let name: String
    let groups: [QuickGroup]
    var id: String { name }
}

/// The collapsible quick-pick sections. The expand state (a set of expanded section names) is owned by CreateScreen
/// (`quickExpanded`), NOT held here: `composeStack` identifies sections by offset, and that offset shifts when the
/// results roll appears or the recipe row comes and goes, which would reset a local @State and snap every section
/// shut. Everything a row draws comes in through closures, so this file never reimplements a chip.
struct MakeSectionsCard: View {
    let sections: [QuickSection]
    /// 11-19: what's picked in a group, shown beside the section's name (a count alone said nothing).
    let selectedNames: (QuickGroup) -> [String]
    let row: (QuickGroup) -> AnyView
    /// The style-tip groups, each its own collapsible section after the quick picks (empty: none shown).
    let tips: [PromptToggleGroup]
    let tipNames: (PromptToggleGroup) -> [String]
    let tipRow: (PromptToggleGroup) -> AnyView
    /// Turns every tip off; nil when none is on.
    let clearTips: (() -> Void)?
    /// Collapsed by default: a section key is in here only after it has been opened (tip sections: "tip:<name>").
    @Binding var expanded: Set<String>

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(sections) { section in
                FxGroup {
                    header(key: section.name, name: section.name,
                           picked: section.groups.flatMap { selectedNames($0) })
                    if expanded.contains(section.name) {
                        ForEach(section.groups) { g in row(g) }
                    }
                }
            }
            if !tips.isEmpty { tipGroup }
        }
    }

    private var tipGroup: some View {
        FxGroup("Style Tips") {
            ForEach(Array(tips.enumerated()), id: \.offset) { i, g in
                let name = g.name.isEmpty ? "Tips \(i + 1)" : g.name      // an unnamed group still gets a header
                header(key: "tip:" + name, name: name, picked: tipNames(g))
                if expanded.contains("tip:" + name) { tipRow(g) }
            }
            if let clearTips {
                FxButtonRow("Clear Style Tips", icon: "xmark", action: clearTips)
            }
        }
    }

    private func header(key: String, name: String, picked: [String]) -> some View {
        let isOpen = expanded.contains(key)
        let count = picked.count
        return Button {
            if expanded.contains(key) { expanded.remove(key) } else { expanded.insert(key) }
        } label: {
            // 11-19: what's on stays in view while closed: no scrolling 40 chips to remember what was picked.
            FxRow(name, value: isOpen || picked.isEmpty ? nil : picked.joined(separator: ", ")) {
                if count > 0 { FxCount(count) }
                FxIcon(isOpen ? "chevron.up" : "chevron.down", .s).foregroundStyle(Fx.offDot)
            }
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel(count > 0 ? "\(name), \(count) selected" : name)
        .accessibilityHint(isOpen ? "Collapse" : "Expand")
    }
}

// MARK: - Pictograph tile (Goal 2)

/// Looks up the pictograph art for a quick-pick option, by group id and option text. Returns nil when there is no
/// drawing for that option — the option is then a plain chip.
///
/// The art and its `table` are GENERATED by `tools/pictographs.py`: it draws every icon (monochrome line art, template
/// images in Assets.xcassets/Pictographs, named "pg_<group>_<slug>") and writes `PictographTable.swift`. To add or
/// change a drawing, edit that script and re-run it; `--check` compares the drawings with the live catalogue
/// (recipes.json on the computer). A group with no entry in the table stays plain chips.
enum Pictograph {
    /// Option keys match the catalogue's option TEXT, case-insensitively (see `PictographTable.swift`).
    static func asset(groupID: String, option: String) -> String? {
        guard let group = table[groupID] else { return nil }
        if let exact = group[option] { return exact }
        let lower = option.lowercased()
        return group.first { $0.key.lowercased() == lower }?.value
    }
}

/// A selectable tile: a pictograph over its label, a fixed 76pt wide. An option with no drawing (one added to the
/// catalogue after the art was made) is the same tile with its words alone, so there is never a placeholder glyph.
struct PictographTile: View {
    let asset: String?
    let label: String
    let selected: Bool
    var explicit = false
    let action: () -> Void

    private var ink: Color { explicit ? Fx.adult : Fx.text }

    var body: some View {
        Button(action: action) {
            VStack(spacing: 4) {
                if hasArt {
                    picto.frame(width: 44, height: 44)
                }
                Text(label)
                    .font(selected ? FxFont.microBold : FxFont.micro)
                    .multilineTextAlignment(.center)
                    .lineLimit(hasArt ? 2 : 4)
                    .minimumScaleFactor(0.85)
                    .foregroundStyle(ink)
                    .frame(minHeight: hasArt ? 28 : 76, alignment: hasArt ? .top : .center)
            }
            .frame(width: 76)
            .padding(.vertical, 8)
            .padding(.horizontal, 4)
            .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous)
                .fill(selected ? Fx.selected : Fx.tile))
            .overlay(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous)
                .strokeBorder(selected ? Fx.accent : Color.clear, lineWidth: 1))
            .contentShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel(label)
        .accessibilityAddTraits(selected ? [.isButton, .isSelected] : .isButton)
        .accessibilityHint(explicit ? "18+" : "")
    }

    /// True when the named drawing is really in the asset catalogue.
    private var hasArt: Bool {
        guard let asset else { return false }
        return UIImage(named: asset) != nil
    }

    /// The drawing. The art is template (monochrome) images, so it takes the tile's ink.
    private var picto: some View {
        Image(asset ?? "").resizable().scaledToFit()
            .foregroundStyle(ink)
            .accessibilityHidden(true)
    }
}

// MARK: - "See all" sheet (11-19)

/// One option in the "see all" sheet: `id` is what isOn / toggle use (the words themselves for a quick pick, the
/// tip's id for a style tip); `asset` is its pictograph, if one was drawn.
struct PickOption: Hashable {
    let id: String
    let label: String
    let asset: String?
    let explicit: Bool
}

/// Every option of one group at once, wrapped instead of in one long strip: what's picked sits at the top, a search
/// narrows the rest, and the 18+ options (passed only while 18+ is on) have their own block. Taps switch picks
/// straight away (the same toggles as the rows); Done just closes.
struct QuickPickSheet: View {
    let title: String
    let options: [PickOption]
    let isOn: (String) -> Bool
    let toggle: (String) -> Void
    @State private var search = ""

    private func matches(_ o: PickOption) -> Bool {
        let q = search.trimmingCharacters(in: .whitespaces)
        return q.isEmpty || o.label.localizedCaseInsensitiveContains(q)
    }

    var body: some View {
        let picked = options.filter { isOn($0.id) }
        let everyday = options.filter { !$0.explicit }
        let adult = options.filter(\.explicit)
        FxSheet(title) {
            VStack(alignment: .leading, spacing: Space.group) {
                FxSearch("Search", text: $search)
                if !picked.isEmpty { block("Picked", picked) }
                if !everyday.isEmpty { block("Options", everyday.filter(matches)) }
                if !adult.isEmpty { block("18+", adult.filter(matches), adult: true) }
            }
        }
    }

    private func block(_ head: String, _ items: [PickOption], adult: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            Text(head).font(FxFont.sub).foregroundStyle(adult ? Fx.adult : Fx.text3)
                .accessibilityAddTraits(.isHeader)
            if items.isEmpty {
                Text("No Matches").font(FxFont.sub).foregroundStyle(Fx.text3)
            } else {
                FlowRows(spacing: 6) {
                    ForEach(items, id: \.self) { o in item(o) }
                }
            }
        }
    }

    @ViewBuilder
    private func item(_ o: PickOption) -> some View {
        let on = isOn(o.id)
        if let asset = o.asset, UIImage(named: asset) != nil {
            PictographTile(asset: asset, label: o.label, selected: on, explicit: o.explicit) { toggle(o.id) }
        } else {
            FxWrapChip(o.label, on: on, adult: o.explicit) { toggle(o.id) }
        }
    }
}
