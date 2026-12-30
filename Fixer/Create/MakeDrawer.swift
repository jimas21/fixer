import PhotosUI
import SwiftUI

/// The bodies of Make's pages (the photo, style tips, add-ons, the model's settings, the start photo and the words
/// used), plus `drawerSection`. The rows on the Make screen open them in sheets (MakePages.swift).
extension CreateScreen {

    /// A block on one of Make's pages: an optional label over its content.
    func drawerSection<C: View>(_ title: String?, @ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            if let title { FxLabel(title, inset: 0) }
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, Space.compact)
    }

    // MARK: picture

    /// The Model Settings page: the model's settings, the recipe's closing words, Advanced and Reset.
    @ViewBuilder
    func pictureSettingsPage(_ r: CreateRecipe) -> some View {
        // 11-19: the model's own Explicit add-on menu only shows while Explicit is on this session.
        let settings = r.controls.filter { !$0.advanced && !["prompt", "shape", "count"].contains($0.key)
                                           && (makeExplicit || $0.key != "explicit") }
        if !settings.isEmpty {
            FxSheetRows {
                ForEach(settings) { c in settingRow(c) }
            }
        }
        recipeWords
        advancedSection(r)
    }

    @ViewBuilder
    private func settingRow(_ c: CreateControl) -> some View {
        switch c.kind {
        case "text": textSetting(c)
        case "seed": seedSetting
        case "menu": menuSetting(c)
        default: numberSetting(c)
        }
    }

    private func textSetting(_ c: CreateControl) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 0) {
                Text(c.label).font(FxFont.sub).foregroundStyle(Fx.text3)
                Spacer(minLength: 0)
                if !(texts[c.key] ?? "").isEmpty { settingReset(c.label) { texts[c.key] = nil } }
            }
            .padding(.top, 8)
            FxFieldRow(c.label, text: Binding(get: { texts[c.key] ?? "" }, set: { texts[c.key] = $0.isEmpty ? nil : $0 }),
                       lines: 2...5)
        }
    }

    /// The arrow beside a changed setting (as on the number rows): back to the model's recommended value.
    private func settingReset(_ label: String, _ run: @escaping () -> Void) -> some View {
        Button(action: run) {
            FxIcon("arrow.uturn.backward", .s).foregroundStyle(Fx.accentText).iconButton()
        }
        .buttonStyle(FxPressStyle())
        .padding(.trailing, -12)
        .accessibilityLabel("Reset \(label)")
    }

    private var seedSetting: some View {
        FxRow("Seed", value: fixedSeed.map { String($0) } ?? "Random") {
            if fixedSeed != nil {
                FxButton("Random", kind: .text) { fixedSeed = nil }
            }
        }
    }

    private func menuSetting(_ c: CreateControl) -> some View {
        let current = Binding<String>(get: { menus[c.key] ?? c.defaultText ?? c.options.first ?? "" },
                                      set: { setMenu(c, $0) })
        return HStack(spacing: 0) {
            Menu {
                Picker(c.label, selection: current) {
                    ForEach(c.options, id: \.self) { Text($0).tag($0) }
                }
            } label: {
                FxRow(c.label, value: current.wrappedValue, chevron: true)
            }
            if menus[c.key] != nil { settingReset(c.label) { menus[c.key] = nil } }
        }
    }

    private func numberSetting(_ c: CreateControl) -> some View {
        let value = Binding<Double>(get: { numbers[c.key] ?? c.defaultNumber ?? c.min }, set: { setNumber(c, $0) })
        let whole = c.kind == "int"
        let undo: (() -> Void)? = numbers[c.key] == nil ? nil : { numbers[c.key] = nil }
        return FxNumberRow(c.label, value: value, in: c.min...c.max, step: c.step,
                           show: { v in whole ? String(Int(v)) : String(format: "%.1f", v) }, onReset: undo)
    }

    // MARK: the photo

    /// The Photo page.
    @ViewBuilder var photoSection: some View {
        if let photo {
            chosenPhoto(photo)
        } else {
            VStack(alignment: .leading, spacing: Space.compact) {
                PhotosPicker(selection: $photoPicks, maxSelectionCount: 3, matching: .images) {
                    FxButtonLabel("Add Photos", icon: "photo", kind: .primary, wide: true)
                }
                .accessibilityHint("Add one to edit it, redraw it, or borrow from it. Add two or three to combine them.")
                Button { showLibraryPhotos = true } label: {
                    FxButtonLabel("From Your Library", icon: "photo.on.rectangle", kind: .quiet, wide: true)
                }
                .accessibilityHint("Pick pictures Fixer already made, from your Library.")
                PastePictureButton { takePhotos([ImageKit.upright($0)]) }
            }
        }
    }

    private func chosenPhoto(_ photo: UIImage) -> some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            if photoMode == "start" {
                HStack(spacing: Space.compact) {
                    photoThumb(photo, 1, remove: nil)
                    Spacer(minLength: 0)
                    removePhotoButton
                }
            } else {
                // 11-17: parts can be taken from different photos: up to three photos, called photo 1, 2, 3.
                HStack(spacing: Space.tight) {
                    photoStrip(photo)
                    removePhotoButton
                }
            }
            FxSegmented("Use the Photo", [FxOption("edit", "Edit"), FxOption("start", "Start From"),
                                          FxOption("reference", "Reference")], selection: $photoMode)
                .accessibilityHint(photoHelp)
            FxSheetRows {
                photoModelRow
                if photoMode != "start" { photoAddonRow }
                if photoMode == "start" {
                    FxNumberRow("Change", value: $strength, in: 0.2...1.0, step: 0.05,
                                show: { v in "\(Int((v * 100).rounded()))%" })
                }
            }
        }
    }

    private var removePhotoButton: some View {
        FxRoundButton("xmark", .plus, label: "Remove Photos") { photo = nil; morePhotos = [] }
    }

    private func photoStrip(_ first: UIImage) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 10) {
                photoThumb(first, 1, remove: nil)
                ForEach(Array(morePhotos.enumerated()), id: \.offset) { i, ui in
                    photoThumb(ui, i + 2) { morePhotos.remove(at: i) }
                }
                if morePhotos.count < 2 { addPhotoTile }
            }
        }
    }

    private var addPhotoTile: some View {
        PhotosPicker(selection: $morePick, matching: .images) {
            FxIcon("plus")
                .foregroundStyle(Fx.text2)
                .frame(width: 64, height: 64)
                .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.tile))
        }
        .accessibilityLabel("Add Another Photo")
    }

    private func photoThumb(_ ui: UIImage, _ n: Int, remove: (() -> Void)?) -> some View {
        Image(uiImage: ui)
            .resizable()
            .scaledToFill()
            .frame(width: 64, height: 64)
            .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
            .accessibilityLabel("Photo \(n)")
            .overlay(alignment: .bottomLeading) { FxBadge("\(n)", .picture).padding(3) }
            .overlay(alignment: .topTrailing) {
                if let remove {
                    Button(action: remove) {
                        FxIcon("xmark", .xs)
                            .foregroundStyle(Fx.overText)
                            .frame(width: 22, height: 22)
                            .background(Circle().fill(Fx.scrim))
                            .frame(width: Size.touch, height: Size.touch, alignment: .topTrailing)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(FxPressStyle())
                    .padding(2)
                    .accessibilityLabel("Remove photo \(n)")
                }
            }
    }

    /// With a photo, any model can work on it (11-17: an uploaded photo leaves the choice of model to the user): an editor keeps
    /// the rest of the photo; a picture model redraws it from the photo.
    private var photoModelRow: some View {
        Menu {
            Picker("Model", selection: photoModelChoice) {
                Section("Keep the Rest") {
                    Text("Auto").tag("auto")
                    Text("Qwen Edit").tag("qwen")
                    if makeExplicit { Text("Qwen Edit Explicit").tag("qwen-explicit") }
                    if hasQwen21 { Text("Qwen-Image 2.1").tag("qwen21") }
                    if hasMossEdit { Text("MOSS Edit").tag("moss") }
                }
                Section("Redraw With") {
                    ForEach(shownRecipes) { r in Text(r.name).tag("recipe:" + r.id) }
                }
            }
        } label: {
            FxRow("Model", value: photoMode == "start" ? (recipe?.name ?? "None") : editorName, chevron: true)
        }
        .accessibilityHint(editorHelp)
    }

    /// The 18+ add-on of a Qwen-Image 2.1 photo edit.
    @ViewBuilder private var photoAddonRow: some View {
        if editor == "qwen21", makeExplicit, qwen21HasAddon {
            if addonOptions.count > 1 {
                Menu {
                    Picker("18+ Add-on", selection: Binding(get: { addonValue }, set: { explicitAddon = $0 })) {
                        ForEach(addonOptions, id: \.self) { Text($0).tag($0) }
                    }
                } label: {
                    FxRow("18+ Add-on", value: addonValue, chevron: true)
                }
            } else {
                FxRow("18+ Add-on", value: "Missing")
            }
        }
    }

    /// The style tips: a row of tap-on / tap-off phrasings per group.
    /// 11-19: the style-tip groups to show: 18+ tips only while 18+ is on, and no group left empty.
    func shownToggles(_ r: CreateRecipe) -> [PromptToggleGroup] {
        guard !makeExplicit else { return r.toggles }
        return r.toggles.compactMap { g in
            let items = g.items.filter { !$0.explicit }
            return items.isEmpty ? nil : PromptToggleGroup(name: g.name, items: items)
        }
    }

    /// One style-tip group's chips (its section header carries the group name). Shown inside the quick-pick page by
    /// `quickSectionsCard(tips:)`. 11-19: only the tips that are ON show, after an add chip that opens them all; a
    /// group's 18+ tips have their own row underneath.
    func tipRow(_ g: PromptToggleGroup) -> some View {
        let everyday = g.items.filter { !$0.explicit }
        let adult = g.items.filter(\.explicit)
        let name = g.name.isEmpty ? "Style Tips" : g.name
        return VStack(alignment: .leading, spacing: 0) {
            if !everyday.isEmpty {
                pickBlock(name, total: everyday.count, open: { sheetAdult = false; tipSheet = g }) {
                    ForEach(everyday.filter { chosen.contains($0.id) }) { t in tipChip(t) }
                }
            }
            if !adult.isEmpty {
                pickBlock("\(name) · 18+", adult: true, total: adult.count,
                          open: { sheetAdult = true; tipSheet = g }) {
                    ForEach(adult.filter { chosen.contains($0.id) }) { t in tipChip(t) }
                }
            }
        }
    }

    /// A tip chip is marked apart from a quick-pick chip by a leading sparkle: a tip is added on Create, not written
    /// into the words.
    private func tipChip(_ t: PromptToggle) -> some View {
        let on = chosen.contains(t.id)
        return FxWrapChip(t.label, icon: "sparkles", on: on, adult: t.explicit) {
            if on { chosen.remove(t.id) } else { chosen.insert(t.id) }
            quickTick += 1
        }
        .accessibilityHint("Style tip")
    }

    // MARK: add-ons (LoRAs)
    /// Which LoRAs fit what the dock would make right now: the video model, the photo editor, or the picture model.
    var loraFamily: String {
        if mode == "video" { return videoLoraFamily }
        if photo != nil, photoMode != "start" { return editsWithMoss ? "moss" : editsWith21 ? "qwen21" : "qwen-edit" }
        return recipe?.loraFamily ?? ""
    }

    /// 12-27: the computer edits with Qwen-Image 2.1 or MOSS only when picked. Auto is Rapid-AIO on every picture, whose
    /// add-ons are the Qwen Edit ones.
    var editsWith21: Bool { editor == "qwen21" }

    /// MOSS-Image's editor, picked (its add-ons are the MOSS family).
    var editsWithMoss: Bool { hasMossEdit && editor == "moss" }

    var loraModelName: String {
        if mode == "video" { return "Wan 2.2 video" }
        if photo != nil, photoMode != "start" { return editsWithMoss ? "MOSS edit" : editsWith21 ? "Qwen-Image 2.1" : editor == "qwen" ? "Qwen Edit" : "Rapid-AIO" }
        return recipe?.name ?? "this model"
    }

    /// The add-ons on the computer that fit it. One the computer couldn't sort is offered everywhere.
    var fittingLoras: [LoraEntry] {
        let family = loraFamily
        return loraLibrary.filter { ($0.family == family || $0.family == "unknown") && (makeExplicit || !$0.explicit) }
    }

    /// The add-ons switched on by hand: pictures and videos keep their own.
    private var loraPicks: [LoraPick] { mode == "video" ? videoLoras : loras }

    private func setLoraPicks(_ picks: [LoraPick]) {
        if mode == "video" { videoLoras = picks } else { loras = picks }
    }

    /// What goes with the next run: the picks that fit, then the "always use" add-ons that were never picked, so
    /// their extra activation words are sent too.
    var activeLoras: [LoraPick] {
        let fitting = fittingLoras
        let names = Set(fitting.map(\.file))
        let picks = loraPicks.filter { names.contains($0.name) }
        let picked = Set(picks.map(\.name))
        let always = fitting.filter { $0.alwaysOn && !picked.contains($0.file) }
            .map { LoraPick(name: $0.file, strength: $0.strength) }
        return picks + always
    }

    /// How many add-ons one job uses at once — live from the computer (the `lora_cap` knob), not hardcoded.
    var loraCap: Int { recipeStore.catalog?.loraCap ?? 4 }

    /// The names of add-ons the computer will leave out: it uses `loraCap` at once, a video pair counting as 2, and
    /// keeps them in this order (the same walk as the computer's).
    var loraLeftOut: [String] {
        var total = 0
        var out: [String] = []
        for p in activeLoras {
            let e = loraLibrary.first { $0.file == p.name }
            let weight = (e?.pair ?? false) ? 2 : 1
            if total + weight <= loraCap { total += weight } else { out.append(e?.name ?? p.name) }
        }
        return out
    }

    func isLoraOn(_ e: LoraEntry) -> Bool {
        e.alwaysOn || loraPicks.contains { $0.name == e.file }
    }

    private func loraStrengthValue(_ e: LoraEntry) -> Double {
        loraPicks.first { $0.name == e.file }?.strength ?? e.strength
    }

    private func loraStrength(_ e: LoraEntry) -> Binding<Double> {
        Binding(get: { loraStrengthValue(e) },
                set: { v in
                    var picks = loraPicks
                    if let i = picks.firstIndex(where: { $0.name == e.file }) {
                        picks[i].strength = v
                    } else {
                        picks.append(LoraPick(name: e.file, strength: v))
                    }
                    setLoraPicks(picks)
                })
    }

    private func setLora(_ e: LoraEntry, on: Bool) {
        var picks = loraPicks
        picks.removeAll { $0.name == e.file }
        if on { picks.append(LoraPick(name: e.file, strength: e.strength)) }
        setLoraPicks(picks)
        if !on, e.alwaysOn { setLoraAlways(e, false) }
    }

    /// "Always use with this model": kept on the computer, so the chat's pictures and videos get it too.
    private func setLoraAlways(_ e: LoraEntry, _ on: Bool) {
        let level = loraStrengthValue(e)
        if on, !loraPicks.contains(where: { $0.name == e.file }) {
            setLoraPicks(loraPicks + [LoraPick(name: e.file, strength: level)])
        }
        if let i = loraLibrary.firstIndex(where: { $0.file == e.file }) { loraLibrary[i].alwaysOn = on }
        Task {
            do {
                let saved = try await Desktop.shared.loraSet(file: e.file, strength: level, alwaysOn: on)
                if let i = loraLibrary.firstIndex(where: { $0.file == saved.file }) { loraLibrary[i] = saved }
            } catch {
                if let i = loraLibrary.firstIndex(where: { $0.file == e.file }) { loraLibrary[i].alwaysOn = !on }
                styleNote = error.localizedDescription
            }
        }
    }

    /// 11-19: mark an add-on 18+ (or not), on the computer, so it is left out of every job while 18+ is off.
    private func setLoraExplicit(_ e: LoraEntry, _ on: Bool) {
        if let i = loraLibrary.firstIndex(where: { $0.file == e.file }) { loraLibrary[i].explicit = on }
        Task {
            do {
                let saved = try await Desktop.shared.loraSet(file: e.file, explicit: on)
                if let i = loraLibrary.firstIndex(where: { $0.file == saved.file }) { loraLibrary[i] = saved }
            } catch {
                if let i = loraLibrary.firstIndex(where: { $0.file == e.file }) { loraLibrary[i].explicit = !on }
                styleNote = error.localizedDescription
            }
        }
    }

    /// An "always" add-on's strength is kept on the computer too, once the slider is let go.
    private func saveLoraStrength(_ e: LoraEntry) {
        let level = loraStrengthValue(e)
        Task {
            if let saved = try? await Desktop.shared.loraSet(file: e.file, strength: level),
               let i = loraLibrary.firstIndex(where: { $0.file == saved.file }) {
                loraLibrary[i] = saved
            }
        }
    }

    /// A LoRA just added in the browser: listed at once, and switched on when it fits what is being made.
    private func loraAdded(_ e: LoraEntry) {
        if let i = loraLibrary.firstIndex(where: { $0.file == e.file }) {
            loraLibrary[i] = e
        } else {
            loraLibrary.append(e)
        }
        if e.family == loraFamily || e.family == "unknown" { setLora(e, on: true) }
    }

    /// The Add-ons page.
    var loraSection: some View {
        loraList
            .sheet(isPresented: $showLoraBrowser) {
                LoraBrowser(family: loraFamily, modelName: loraModelName, onAdded: { e in loraAdded(e) })
            }
            .sheet(isPresented: $showLoraManager) {
                FxSheetStack {
                    LoraManager(asSheet: true, onChanged: { left in
                        let keep = Set(left.map(\.file))
                        loras.removeAll { !keep.contains($0.name) }
                        videoLoras.removeAll { !keep.contains($0.name) }
                        loraLibrary = left
                    })
                }
            }
            .confirmationDialog("Remove \(removingLora?.name ?? "it")?",
                                isPresented: Binding(get: { removingLora != nil },
                                                     set: { if !$0 { removingLora = nil } }),
                                titleVisibility: .visible) {
                if let l = removingLora {
                    Button("Remove from Computer", role: .destructive) { removeLora(l) }
                }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("Adding it again later downloads it again.")
            }
    }

    /// What is switched on comes first, then what else fits the model named at the top. An add-on the computer couldn't
    /// sort has its own group, so it is never mistaken for one made for this model.
    private var loraList: some View {
        let fitting = fittingLoras
        let leftOut = Set(loraLeftOut)
        let q = loraSearch.trimmingCharacters(in: .whitespacesAndNewlines)
        let found = q.isEmpty ? fitting : fitting.filter { e in
            e.name.localizedCaseInsensitiveContains(q) || e.triggers.contains { $0.localizedCaseInsensitiveContains(q) }
        }
        let on = found.filter { isLoraOn($0) }
        let off = found.filter { !isLoraOn($0) }
        return VStack(alignment: .leading, spacing: Space.compact) {
            Text(loraModelName).font(FxFont.sub).foregroundStyle(Fx.text2)
            if fitting.count > 8 || !q.isEmpty { FxSearch("Search", text: $loraSearch) }
            if found.isEmpty {
                Text("No Add-ons").font(FxFont.sub).foregroundStyle(Fx.text3)
                    .accessibilityHint("None for \(loraModelName)")
            }
            loraGroup("On", on, leftOut: leftOut)
            loraGroup("Available", off.filter { $0.family != "unknown" && !$0.explicit }, leftOut: leftOut)
            loraGroup("18+", off.filter { $0.family != "unknown" && $0.explicit }, leftOut: leftOut, tint: Fx.adult)
            loraGroup("Not Sorted", off.filter { $0.family == "unknown" }, leftOut: leftOut)
            HStack(spacing: Space.tight) {
                FxButton("Add", icon: "plus", kind: .small) { showLoraBrowser = true }
                    .accessibilityLabel("Add a LoRA")
                FxButton("Manage", icon: "list.bullet", kind: .quiet) { showLoraManager = true }   // 12-19
            }
            .padding(.top, Space.tight)
        }
        .onChange(of: loraFamily) { _, _ in loraSearch = "" }
    }

    @ViewBuilder
    private func loraGroup(_ title: String, _ entries: [LoraEntry], leftOut: Set<String>, tint: Color = Fx.text2) -> some View {
        if !entries.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                Text(title).font(FxFont.sub).foregroundStyle(tint).accessibilityAddTraits(.isHeader)
                FxSheetRows {
                    ForEach(entries) { e in loraRow(e, leftOut: leftOut.contains(e.name)) }
                }
            }
        }
    }

    /// The model an unsorted add-on was made for, set by hand; kept on the computer.
    private func setLoraFamily(_ e: LoraEntry, _ family: String) {
        Task {
            do {
                let saved = try await Desktop.shared.loraSet(file: e.file, family: family)
                if let i = loraLibrary.firstIndex(where: { $0.file == saved.file }) { loraLibrary[i] = saved }
            } catch {
                styleNote = error.localizedDescription
            }
        }
    }

    /// Delete the add-on's file from the computer, and drop it from the picks and the library here.
    private func removeLora(_ e: LoraEntry) {
        loras.removeAll { $0.name == e.file }
        videoLoras.removeAll { $0.name == e.file }
        loraLibrary.removeAll { $0.file == e.file }
        Task {
            do { try await Desktop.shared.loraRemove(e.file) }
            catch {
                styleNote = error.localizedDescription                 // put it back if the computer refused
                if let fresh = try? await Desktop.shared.loraList() { loraLibrary = fresh.loras }
            }
        }
    }

    /// The activation words to send for an add-on: nil to use its own defaults, else its own words plus any the
    /// user typed into the "activation words" box (so the computer adds exactly these).
    func loraSendTriggers(_ file: String) -> [String]? {
        let extra = (loraExtra[file] ?? "")
            .split(whereSeparator: { $0 == "," || $0 == ";" || $0 == "\n" })
            .map { String($0).trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
        // 11-21: trigger words switched off in the trigger row are left out (an empty list sends none at all).
        let own = loraLibrary.first { $0.file == file }?.triggers ?? []
        let off = offTriggers
        var all = own.filter { !off.contains($0.lowercased()) }
        guard !extra.isEmpty || all.count != own.count else { return nil }
        for w in extra where !all.contains(w) { all.append(w) }
        return all
    }

    /// 11-21: the trigger words switched off (lowercased), kept across launches.
    var offTriggers: Set<String> {
        Set(offTriggersRaw.split(separator: "\n").map { String($0) })
    }

    func toggleTrigger(_ word: String) {
        var off = offTriggers
        let k = word.lowercased()
        if off.contains(k) { off.remove(k) } else { off.insert(k) }
        let kept = off.sorted().joined(separator: "\n")
        offTriggersRaw = kept
        SecretPrefs.set(kept, forKey: "make.offTriggers")
        quickTick += 1
    }

    /// The trigger words of the add-ons in use now (the same list the computer adds on its own), each once.
    var activeTriggerWords: [String] {
        var seen = Set<String>()
        var out: [String] = []
        for p in activeLoras {
            for t in loraLibrary.first(where: { $0.file == p.name })?.triggers ?? [] {
                let w = t.trimmingCharacters(in: .whitespacesAndNewlines)
                if !w.isEmpty, seen.insert(w.lowercased()).inserted { out.append(w) }
            }
        }
        return out
    }

    /// A chip per trigger word of the add-ons that are on: lit = sent, struck through = left out. Not there when no
    /// add-on is on or none has trigger words.
    @ViewBuilder var triggerRow: some View {
        let words = activeTriggerWords
        if !words.isEmpty {
            let off = offTriggers
            FlowRows(spacing: 6) {
                ForEach(words, id: \.self) { w in
                    let on = !off.contains(w.lowercased())
                    FxWrapChip(w, on: on) { toggleTrigger(w) }
                        .strikethrough(!on)
                        .opacity(on ? 1 : 0.6)
                        .accessibilityHint(on ? "Sent with the add-on" : "Left out")
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }

    /// One add-on: its name, a switch, and a chevron that drops down its own options: strength, the activation words
    /// some add-ons need, "always on" and 18+. One row is open at a time.
    private func loraRow(_ e: LoraEntry, leftOut: Bool) -> some View {
        let expanded = expandedLora == e.file
        return VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: Space.tight) {
                Button {
                    withAnimation(Motion.base) { expandedLora = expanded ? nil : e.file }
                } label: {
                    loraTitle(e, expanded: expanded, leftOut: leftOut)
                }
                .buttonStyle(FxPressStyle())
                .accessibilityHint(expanded ? "Collapse" : "Expand")
                // The switch alone: the name stands in the title beside it, once.
                FxSwitchTrack(isOn: isLoraOn(e), adult: e.explicit)
                    .contentShape(Rectangle())
                    .onTapGesture { setLora(e, on: !isLoraOn(e)) }
                    .accessibilityRepresentation {
                        Toggle(e.name, isOn: Binding(get: { isLoraOn(e) }, set: { setLora(e, on: $0) }))
                            .toggleStyle(.switch)
                    }
            }
            .frame(minHeight: Size.sheetRow)
            // On the name's line only, and not while open: a sideways drag on the strength slider was read as a delete.
            .swipeToDelete(e.name, enabled: !expanded) { removingLora = e }
            if expanded { loraOptions(e) }
        }
        .contextMenu {
            Button(role: .destructive) { removingLora = e } label: {
                Label("Remove from Computer", systemImage: "trash")
            }
        }
    }

    private func loraTitle(_ e: LoraEntry, expanded: Bool, leftOut: Bool) -> some View {
        HStack(spacing: Space.tight) {
            FxIcon(expanded ? "chevron.down" : "chevron.right", .s).foregroundStyle(Fx.offDot)
            VStack(alignment: .leading, spacing: 4) {
                Text(e.name).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(expanded ? nil : 2)
                    .multilineTextAlignment(.leading)
                if leftOut { FxBadge("Not Used", .waiting) }
            }
            .padding(.vertical, 6)
            Spacer(minLength: 0)
            if isLoraOn(e) {
                Text("\(Int((loraStrengthValue(e) * 100).rounded()))%").font(FxFont.sub).foregroundStyle(Fx.text2)
            }
        }
        .contentShape(Rectangle())
    }

    private func loraOptions(_ e: LoraEntry) -> some View {
        FxDividedRows {
            if !e.triggers.isEmpty {
                FlowRows(spacing: 4) {
                    ForEach(Array(e.triggers.enumerated()), id: \.offset) { _, t in FxBadge(t) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            if e.family == "unknown" {
                Menu {
                    ForEach(LoraEntry.families, id: \.self) { f in
                        Button(LoraEntry.familyName(f)) { setLoraFamily(e, f) }
                    }
                } label: {
                    FxRow("Model", value: "Not Set", chevron: true)
                }
            }
            if isLoraOn(e) {
                FxNumberRow("Strength", value: loraStrength(e), in: 0...2, step: 0.05,
                            show: { v in "\(Int((v * 100).rounded()))%" },
                            onEnd: { if e.alwaysOn { saveLoraStrength(e) } })
            }
            FxFieldRow("Activation Words",
                       text: Binding(get: { loraExtra[e.file] ?? "" }, set: { loraExtra[e.file] = $0 }),
                       lines: 1...3)
            FxToggleRow("Always On", isOn: Binding(get: { e.alwaysOn }, set: { setLoraAlways(e, $0) }))
            FxToggleRow("18+", isOn: Binding(get: { e.explicit }, set: { setLoraExplicit(e, $0) }), adult: true)
        }
        .padding(.leading, 28)
    }

    func advancedSection(_ r: CreateRecipe) -> some View {
        let advanced = r.controls.filter { $0.advanced && (makeExplicit || $0.key != "explicit") }
        let untouched = numbers.keys.allSatisfy { $0 == "count" } && menus.isEmpty && fixedSeed == nil
            && texts.keys.allSatisfy { $0 == "prompt" }
        return VStack(alignment: .leading, spacing: Space.compact) {
            if !advanced.isEmpty {
                MakeDisclosure(title: "Advanced") {
                    ForEach(advanced) { c in settingRow(c) }
                }
            }
            FxButton("Reset to Recommended", icon: "arrow.uturn.backward", kind: .quiet) { resetSettings() }
            .disabled(untouched)
        }
        .padding(.top, Space.compact)
    }

    // MARK: video

    /// The Start Photo page.
    var videoPhotoPage: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            if let videoPhoto {
                HStack(spacing: Space.compact) {
                    Image(uiImage: videoPhoto).resizable().scaledToFill().frame(width: 72, height: 72)
                        .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
                        .accessibilityLabel("Start photo")
                    Spacer(minLength: 0)
                    FxRoundButton("xmark", .plus, label: "Remove Photo") { self.videoPhoto = nil; videoPhotoID = nil }
                }
            }
            sessionStillStrip
            PhotosPicker(selection: $videoPhotoPick, matching: .images) {
                FxButtonLabel("Choose Photo", icon: "photo", kind: .primary, wide: true)
            }
        }
    }

    @ViewBuilder private var sessionStillStrip: some View {
        let stills = sessionStills
        if !stills.isEmpty {
            VStack(alignment: .leading, spacing: Space.tight) {
                FxLabel("This Session", inset: 0)
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: Space.tight) {
                        ForEach(stills.reversed()) { r in sessionStill(r) }
                    }
                }
            }
        }
    }

    /// One of this session's pictures, to start the video from. The one in use is outlined.
    private func sessionStill(_ r: CreateResult) -> some View {
        let on = videoPhoto != nil && r.libraryID != nil && r.libraryID == videoPhotoID
        return Button { useForVideo(r) } label: {
            Image(uiImage: r.thumb)
                .resizable()
                .scaledToFill()
                .frame(width: 64, height: 64)
                .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
                .overlay {
                    RoundedRectangle(cornerRadius: Radius.inner, style: .continuous)
                        .strokeBorder(Fx.accent, lineWidth: on ? 2 : 0)
                }
                .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel("Picture made this session")
        .accessibilityHint("Starts the video from it")
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// The video's own settings page. Its length and the 18+ switch are tiles on the Make screen.
    @ViewBuilder var videoSettingsPage: some View {
        recipeWords
    }

    // MARK: shared

    /// The recipe's closing words, added after the owner's own.
    @ViewBuilder var recipeWords: some View {
        if effectiveTarget == .new, mode == "video", !videoSuffix.isEmpty {
            closingWords($videoSuffix)
        } else if effectiveTarget == .new, mode == "picture", !styleSuffix.isEmpty {
            closingWords($styleSuffix)
        }
    }

    private func closingWords(_ text: Binding<String>) -> some View {
        drawerSection("Closing Words") {
            FxBox(minHeight: 44) {
                TextField("Closing Words", text: text, axis: .vertical)
                    .font(FxFont.body)
                    .foregroundStyle(Fx.accentText)
                    .accessibilityHint("Added after your words")
            }
        }
    }

    /// 12-17: the exact words the picture on the canvas was drawn from, to read or to change by hand.
    @ViewBuilder var drawnFromCard: some View {
        if let w = working, w.videoURL == nil, !w.drawnWords.isEmpty {
            VStack(alignment: .leading, spacing: Space.compact) {
                FxBox {
                    Text(w.drawnWords).font(FxFont.body).foregroundStyle(Fx.text).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                FxButton("Edit Words", icon: "pencil", kind: .small) { fill(from: w) }
                    .accessibilityHint("Puts them in the form with the same seed and settings")
            }
        }
    }
}

/// A row that opens more rows under it.
private struct MakeDisclosure<Content: View>: View {
    let title: String
    @ViewBuilder var content: () -> Content
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Button { open.toggle() } label: {
                FxRow(title) {
                    FxIcon(open ? "chevron.up" : "chevron.down", .s).foregroundStyle(Fx.offDot)
                }
            }
            .buttonStyle(FxPressStyle())
            .accessibilityHint(open ? "Collapse" : "Expand")
            if open {
                FxDividedRows { content() }
            }
        }
        .fxAnimation(Motion.base, value: open)
    }
}
