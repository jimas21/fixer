import PhotosUI
import SwiftUI

/// The compose-sheet building blocks: the style chips, the prompt box, the tile rows and the Make button with its
/// round Stop (MakeCompose.swift arranges them). Everything 18+ is marked in `Fx.adult`.
extension CreateScreen {
    /// The prompt box is two lines at rest, so the picture keeps the room, and grows while it is being typed in.
    var wordLines: ClosedRange<Int> { focus == .words ? 3...6 : 2...3 }

    // MARK: recipe row

    /// The macros pinned to Make. An 18+ one is only there in an 18+ mode.
    private var pinnedMacros: [Desktop.Macro] {
        savedMacros.filter { $0.pinned && (makeExplicit || !$0.explicit) }
    }

    var hasRecipeRow: Bool {
        if canChange || makeExplicit { return true }
        if !visibleStyles.isEmpty || applied != nil { return true }
        return mode == "picture" && (fixedSeed != nil || !pinnedMacros.isEmpty)
    }

    /// Under the picture: New / Change (it chooses what the form does, it isn't a style), the styles in one sideways
    /// strip, the pinned macros, and in an 18+ mode the three chips that open the 18+ pages.
    var recipeRow: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            if canChange { targetSwitch }
            if effectiveTarget == .new {
                styleRow
                if mode == "picture" { pinnedMacrosStrip }
            }
            if makeExplicit { adultRow }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .fxAnimation(Motion.base, value: makeExplicit)
    }

    var targetSwitch: some View {
        HStack(spacing: Space.compact) {
            FxSegmented("Change", [FxOption(MakeTarget.new, "New"), FxOption(MakeTarget.change, "Change")],
                        selection: Binding(get: { effectiveTarget }, set: { target = $0 }))
            if let place = changePlace {
                Text(place).font(FxFont.sub).foregroundStyle(Fx.text3).lineLimit(1)
                    .accessibilityLabel("Changing picture \(place)")
            }
        }
    }

    /// Which of this session's pictures is being changed: "2 of 5".
    private var changePlace: String? {
        guard effectiveTarget == .change, let w = working else { return nil }
        let list = store.results
        let index = (list.firstIndex(where: { $0.id == w.id }) ?? list.count - 1) + 1
        return "\(index) of \(list.count)"
    }

    /// The everyday styles. An 18+ style in use shows here too, so it can be seen and tapped off.
    /// 11-20: an 18+ model has no everyday styles, so the strip can be empty: then it isn't shown.
    @ViewBuilder private var styleRow: some View {
        let shown = visibleStyles.filter { !$0.explicit || (applied?.id == $0.id && !styleIsCustom) }
        if !shown.isEmpty || styleIsCustom || (mode == "picture" && fixedSeed != nil) {
            FxChipRow {
                if styleIsCustom { customChip }
                ForEach(shown) { s in styleChip(s) }
                if mode == "picture", let seed = fixedSeed { seedChip(seed) }
            }
            .accessibilityElement(children: .contain)
            .accessibilityLabel("Style")
        }
    }

    private var adultRow: some View {
        FxChipRow {
            if effectiveTarget == .new, visibleStyles.contains(where: { $0.explicit }) {
                FxChip("18+ Styles", adult: true) { focus = nil; makePage = .adultStyles }
            }
            if recipeStore.catalog != nil, activeGroups.contains(where: { !$0.explicitOptions.isEmpty }) {
                FxChip("18+ Quick Picks", adult: true) { focus = nil; makePage = .adultPicks }
            }
            if effectiveTarget == .new, mode == "picture" {
                FxChip("18+ Macros", adult: true) { focus = nil; makePage = .adultMacros }
            }
        }
    }

    /// The body of the 18+ Styles page.
    var adultStylesPage: some View {
        let adult = visibleStyles.filter(\.explicit)
        return VStack(alignment: .leading, spacing: Space.compact) {
            if adult.isEmpty { Text("No Styles").font(FxFont.sub).foregroundStyle(Fx.text3) }
            FlowRows(spacing: 6) {
                ForEach(adult) { s in adultStyleChip(s) }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func adultStyleChip(_ s: StyleRecipe) -> some View {
        let on = applied?.id == s.id && !styleIsCustom
        return FxWrapChip(s.name, icon: on ? "checkmark" : nil, on: on, adult: true) {
            if on { removeStyle() } else { applyStyle(s) }
        }
        .accessibilityHint(s.note ?? "")
    }

    private func styleChip(_ s: StyleRecipe) -> some View {
        let on = applied?.id == s.id && !styleIsCustom
        // Tapping the style in use lets it go (11-19); tapping another one switches to it.
        return FxChip(s.name, icon: on ? "checkmark" : nil, on: on, adult: s.explicit) {
            if on { removeStyle() } else { applyStyle(s) }
        }
        .accessibilityHint(on ? "Tap to remove this style" : (s.note ?? ""))
    }

    /// The style was changed by hand after it was picked; tapping this lets go of it too.
    private var customChip: some View {
        FxChip("Custom", icon: "xmark", on: true) { removeStyle() }
            .accessibilityHint("Settings were changed by hand after the style. Tap to remove the style")
    }

    private func seedChip(_ seed: Int) -> some View {
        FxChip("Seed \(String(seed))", icon: "xmark") { fixedSeed = nil }
            .accessibilityLabel("Same seed \(String(seed))")
            .accessibilityHint("Use a random seed again")
    }

    // MARK: prompt box

    var promptBinding: Binding<String> {
        Binding(get: { texts["prompt"] ?? "" }, set: { texts["prompt"] = $0 })
    }

    var promptBox: some View {
        FxBox {
            VStack(alignment: .leading, spacing: 2) { promptFields }
                .font(FxFont.body)
                .foregroundStyle(Fx.text)
                .tint(Fx.accentText)
        }
    }

    private func promptHint(_ words: String) -> Text { Text(words).foregroundStyle(Fx.text4) }

    @ViewBuilder private var promptFields: some View {
        if effectiveTarget == .change {
            TextField("Describe the change", text: $changeText, prompt: promptHint("Describe the change"),
                      axis: .vertical)
                .lineLimit(2...5)
                .submitLabel(.go)
                .focused($focus, equals: .change)
                .onSubmit { if let w = working { startChange(w) } }
        } else if mode == "video" {
            if !videoPrefix.isEmpty {
                TextField("Opening Words", text: $videoPrefix, axis: .vertical)
                    .foregroundStyle(Fx.accentText)
                    .focused($focus, equals: .prefix)
            }
            TextField("Describe the video", text: $videoPrompt, prompt: promptHint("Describe the video"),
                      axis: .vertical)
                .lineLimit(wordLines)
                .focused($focus, equals: .words)
        } else {
            if !stylePrefix.isEmpty {
                TextField("Opening Words", text: $stylePrefix, axis: .vertical)
                    .foregroundStyle(Fx.accentText)
                    .focused($focus, equals: .prefix)
            }
            TextField("Describe the picture", text: promptBinding, prompt: promptHint("Describe the picture"),
                      axis: .vertical)
                .lineLimit(wordLines)
                .focused($focus, equals: .words)
        }
        // The photo lives on its own page (the Photo row), where one or several can be added at once.
    }

    // MARK: quick picks

    /// One quick-pick group. 11-19: a row is just the group's name, an add chip, and the picks that are ON (no long
    /// strip of everything to hunt through). The add chip opens every option in a sheet with a search
    /// (`QuickPickSheet`). In an 18+ mode the group's 18+ options have their own row underneath.
    func quickRow(_ g: QuickGroup) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            if !g.options.isEmpty {
                let text = quickBinding.wrappedValue
                let picked = g.options.filter { PhraseList.contains(text, $0) }
                pickBlock(g.label, total: g.options.count, open: { sheetAdult = false; quickSheet = g }) {
                    ForEach(picked, id: \.self) { o in pickedChip(o, adult: false) }
                }
            }
            if makeExplicit { adultPickRow(g) }
        }
        .accessibilityElement(children: .contain)
    }

    /// The group's 18+ options, when it has any.
    @ViewBuilder func adultPickRow(_ g: QuickGroup) -> some View {
        let shownEveryday = Set(g.options.map { $0.lowercased() })
        let adult = g.explicitOptions.filter { !shownEveryday.contains($0.lowercased()) }
        if !adult.isEmpty {
            let text = quickBinding.wrappedValue
            let picked = adult.filter { PhraseList.contains(text, $0) }
            pickBlock("\(g.label) · 18+", adult: true, total: adult.count,
                      open: { sheetAdult = true; quickSheet = g }) {
                ForEach(picked, id: \.self) { o in pickedChip(o, adult: true) }
            }
        }
    }

    /// A name over its chips; the add chip comes first.
    func pickBlock<C: View>(_ title: String, adult: Bool = false, total: Int, open: @escaping () -> Void,
                            @ViewBuilder chips: () -> C) -> some View {
        let picked = chips()
        return VStack(alignment: .leading, spacing: Space.tight) {
            Text(title).font(FxFont.sub).foregroundStyle(adult ? Fx.adult : Fx.text2)
            FlowRows(spacing: 6) {
                FxWrapChip("Add", icon: "plus", adult: adult, action: open)
                    .accessibilityLabel("\(title): choose from all \(total)")
                picked
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 10)
    }

    /// A pick that is on: tapping takes it off, pressing and holding gives it more or less weight.
    private func pickedChip(_ o: String, adult: Bool) -> some View {
        let text = quickBinding.wrappedValue
        let on = PhraseList.contains(text, o)
        let w: Double = on ? PhraseList.weight(text, o) : 1
        let title = abs(w - 1) < 0.001 ? o : "\(o) ×\(String(format: "%.1f", w))"
        return FxWrapChip(title, on: on, adult: adult) { tapQuick(o) }
            .contextMenu {
                if on {
                    Button { nudgeQuick(o, by: 0.1) } label: { Label("Stronger", systemImage: "plus") }
                        .disabled(w >= 1.5)
                    Button { nudgeQuick(o, by: -0.1) } label: { Label("Weaker", systemImage: "minus") }
                        .disabled(w <= 0.8)
                    if abs(w - 1) >= 0.001 {
                        Button { nudgeQuick(o, by: 1 - w) } label: {
                            Label("Back to Normal", systemImage: "arrow.uturn.backward")
                        }
                    }
                }
            }
    }

    // MARK: tiles

    func pictureTiles(_ r: CreateRecipe) -> some View {
        TileRow(weights: [1.6, 1, 1]) {
            Button { if recipes.count > 1 { showModels = true } } label: {
                FxTile("Model", r.name)
            }
            .buttonStyle(FxPressStyle())
            .contextMenu {                                  // press and hold the Model tile
                Button {
                    macroName = "My macro"
                    askMacroName = true
                } label: { Label("Save as Macro", systemImage: "bookmark") }
                .disabled(!canSaveMacro)
            }
            .accessibilityLabel("Model: \(r.name)")
            .accessibilityHint(recipes.count > 1 ? "Opens the list of models" : "")
            Menu {
                Picker("Shape", selection: $shape) {
                    ForEach(shapeOptions, id: \.self) { o in Text(o.capitalized).tag(o) }
                }
            } label: { FxTile("Shape", shape.capitalized) }
                .accessibilityLabel("Shape: \(shape)")
            Menu {
                Picker("Pictures", selection: pictureCount) {
                    ForEach(Array(countRange), id: \.self) { n in Text(String(n)).tag(n) }
                }
            } label: { FxTile("Pictures", String(pictureCount.wrappedValue)) }
                .accessibilityLabel("Pictures: \(pictureCount.wrappedValue)")
        }
    }

    func moreLike(_ r: CreateResult, strong: Bool) {
        store.revise(baseID: r.id, change: "More like this", mode: strong ? "vary-strong" : "vary-subtle",
                     mask: nil, strength: nil)
    }

    /// "Save as macro" needs the computer and something worth keeping: the user's words or an add-on.
    var canSaveMacro: Bool {
        guard desktop.isOn, mode == "picture" else { return false }
        let words = (texts["prompt"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return !words.isEmpty || !activeLoras.isEmpty
    }

    /// 11-22: pinned macros as one-tap chips. Tap one to load it (recipe-replace); the one loaded now is highlighted.
    /// Pin and unpin from the macro list. Hidden when nothing is pinned.
    @ViewBuilder var pinnedMacrosStrip: some View {
        let pins = pinnedMacros
        if !pins.isEmpty {
            FxChipRow {
                ForEach(pins) { m in
                    FxChip(m.name.isEmpty ? "Untitled" : m.name, icon: "pin", on: appliedMacroID == m.id,
                           adult: m.explicit) {
                        router.useMacro = m.forMake(roles: macroRoles)
                    }
                    .accessibilityHint("Load this macro")
                }
            }
        }
    }

    /// Builds a macro from the form as it is now (the user's own words, not the recipe's prefix/suffix) and saves it.
    func saveCurrentAsMacro() {
        let typed = macroName.trimmingCharacters(in: .whitespacesAndNewlines)
        var macro = Desktop.Macro()
        macro.name = typed.isEmpty ? "My macro" : typed
        macro.promptAdd = (texts["prompt"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        macro.negativeAdd = (texts["negative"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        macro.loras = activeLoras.map { Desktop.MacroLora(file: $0.name, strength: $0.strength) }
        macro.cfg = numbers["cfg"]
        macro.steps = numbers["steps"]
        macro.model = recipeID.isEmpty ? nil : recipeID
        macro.explicit = makeExplicit
        let toSave = macro
        Task {
            do {
                savedMacros = try await Desktop.shared.saveMacro(toSave)   // 11-21: listed at once
                macroResult = "Macro Saved"
            } catch {
                macroResult = "Couldn't save the macro. Check that your computer is on."
            }
        }
    }

    /// 11-22 (the owner: "then I should be able to update the macro with the new settings"): push the current form
    /// back onto the macro it was loaded from, keeping its id and name. Only meaningful while a macro is loaded.
    func updateCurrentMacro() {
        guard let id = appliedMacroID, var macro = savedMacros.first(where: { $0.id == id }) else { return }
        macro.promptAdd = (texts["prompt"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        macro.negativeAdd = (texts["negative"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        macro.loras = activeLoras.map { Desktop.MacroLora(file: $0.name, strength: $0.strength) }
        macro.cfg = numbers["cfg"]
        macro.steps = numbers["steps"]
        macro.model = recipeID.isEmpty ? nil : recipeID
        macro.explicit = makeExplicit
        let toSave = macro
        Task {
            do {
                savedMacros = try await Desktop.shared.saveMacro(toSave)
                macroResult = "Macro Updated"
            } catch {
                macroResult = "Couldn't update the macro. Check that your computer is on."
            }
        }
    }

    var enhanceHint: String {
        promptEnhance.wrappedValue
            ? "Detailed words are drawn as you wrote them. Short ones stay word for word, with a little added after them."
            : "Your words go to the picture model exactly as you wrote them."
    }

    var countRange: ClosedRange<Int> {
        let c = countControl
        let lo = Int(c?.min ?? 1), hi = Int(c?.max ?? 4)
        return lo...Swift.max(lo, hi)
    }

    var pictureCount: Binding<Int> {
        Binding(get: { Int(numbers["count"] ?? countControl?.defaultNumber ?? 1) },
                set: { numbers["count"] = Double($0) })
    }

    /// The video's tiles and, under them, its length.
    var videoTiles: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            TileRow(weights: makeExplicit ? [1.6, 1, 1] : [1.6, 1]) {
                FxTile("Model", "Wan 2.2 14B")
                    .accessibilityHint("The 18+ add-on is decided by your words")
                videoPhotoTile
                if makeExplicit { videoAdultTile }
            }
            VStack(alignment: .leading, spacing: Space.tight) {
                FxLabel("Length", inset: 4)
                FxSegmented("Length", [FxOption(5, "5 s"), FxOption(10, "10 s"), FxOption(20, "20 s"),
                                       FxOption(30, "30 s")], selection: $videoSeconds)
            }
        }
    }

    /// The start photo comes from what was just made here as readily as from Photos: nothing has to be saved to the
    /// phone first.
    private var videoPhotoTile: some View {
        Menu {
            if let w = working, w.videoURL == nil {
                Button { useForVideo(w) } label: { Label("Use This Picture", systemImage: "photo") }
            }
            Button { showVideoPhotos = true } label: {
                Label("Choose Photo", systemImage: "photo.on.rectangle")
            }
            if videoPhoto != nil {
                Button(role: .destructive) { videoPhoto = nil; videoPhotoID = nil } label: {
                    Label("Remove Photo", systemImage: "xmark")
                }
            }
        } label: {
            FxTile("Photo", videoPhoto == nil ? "None" : "Added")
        }
        .photosPicker(isPresented: $showVideoPhotos, selection: $videoPhotoPick, matching: .images)
        .accessibilityLabel("Start photo: \(videoPhoto == nil ? "none" : "added")")
    }

    private var videoAdultTile: some View {
        Menu {
            Picker("Explicit", selection: $rules.explicitVideo) {
                Text("Off").tag("off")
                Text("On").tag("on")
                Text("Auto").tag("auto")
            }
        } label: { FxTile("Explicit", rules.videoExplicitNow.capitalized, adult: true) }
            .accessibilityLabel("Explicit videos: \(rules.videoExplicitNow)")
    }

    var changeTiles: some View {
        let redraw = changeMode == "redraw"
        return TileRow(weights: [1.6, 1, 1]) {
            Menu {
                Picker("Editor", selection: $editor) {
                    Text("Auto").tag("auto")
                    Text("Qwen Edit").tag("qwen")
                    if makeExplicit { Text("Qwen Edit Explicit").tag("qwen-explicit") }
                    if hasQwen21 { Text("Qwen-Image 2.1").tag("qwen21") }
                    if hasMossEdit { Text("MOSS Edit").tag("moss") }
                }
                if editor == "qwen21", makeExplicit, qwen21HasAddon {
                    if addonOptions.count > 1 {
                        Picker("18+ Add-on", selection: Binding(get: { addonValue }, set: { explicitAddon = $0 })) {
                            ForEach(addonOptions, id: \.self) { Text($0).tag($0) }
                        }
                    } else {
                        Text("18+ Add-on Missing")
                    }
                }
            } label: {
                FxTile("Editor", redraw ? "Own Model" : editorName)
            }
            .disabled(redraw)
            .accessibilityLabel("Editor: \(redraw ? "the picture's own model" : editorName)")
            .accessibilityHint(editorHelp)
            Menu {
                Picker("How", selection: $changeMode) {
                    Text("Auto").tag("auto")
                    Text("Keep the Rest").tag("edit")
                    Text("Redraw").tag("redraw")
                }
            } label: { FxTile("How", howName) }
                .accessibilityLabel("How: \(howName)")
            Button { useOriginalLoras.toggle() } label: {
                FxTile("Add-ons", useOriginalLoras ? "Original" : "None", on: useOriginalLoras)
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel("Use the original's add-ons")
            .accessibilityValue(useOriginalLoras ? "On" : "Off")
        }
    }

    var howName: String {
        switch changeMode {
        case "edit": "Keep the Rest"
        case "redraw": "Redraw"
        default: "Auto"
        }
    }

    var editorName: String {
        switch editor {
        case "qwen": "Qwen Edit"
        case "qwen-explicit": "Qwen Edit Explicit"
        case "qwen21": "Qwen-Image 2.1"
        case "moss": "MOSS Edit"
        default: "Auto"
        }
    }

    // MARK: the bottom button

    private struct MainSpec {
        var title: String
        var systemImage: String
        var enabled: Bool
        var action: () -> Void
    }

    /// The main button always starts; a new start replaces the unfinished one.
    private var mainSpec: MainSpec {
        if effectiveTarget == .change, let w = working {
            let empty = changeText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            return MainSpec(title: "Change", systemImage: "wand.and.stars", enabled: !empty,
                            action: { startChange(w) })
        }
        if mode == "video" {
            let empty = videoPrompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && videoPhoto == nil
            return MainSpec(title: "Make Video", systemImage: "film", enabled: !empty, action: { startVideoNow() })
        }
        let empty = (texts["prompt"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        return MainSpec(title: "Create", systemImage: "wand.and.stars", enabled: !empty && recipe != nil,
                        action: { if let r = recipe { generate(r) } })
    }

    var mainButton: some View {
        let spec = mainSpec
        return FxButton(spec.title, icon: spec.systemImage, kind: .primary, wide: true, action: spec.action)
            .disabled(!spec.enabled || !desktop.isOn)
    }

    /// Create, with the round Stop beside it while something is being made.
    var mainRow: some View {
        HStack(spacing: 10) {
            mainButton
            if createRunning || changeRunning || store.videoRunning {
                FxStopButton(size: Size.primary) { stopWhatRuns() }
            }
        }
    }

    func startChange(_ w: CreateResult) {
        startTick += 1
        applyChange(w)
    }

    func startVideoNow() {
        startTick += 1
        Self.hideKeyboard()
        let style = applied?.kind == "video" ? applied?.id : nil
        store.startVideo(prompt: assembledVideoPrompt, start: videoPhoto, explicit: rules.videoExplicitNow,
                         parent: videoPhotoID, action: videoPhoto == nil ? "video" : "animate",
                         style: style,
                         loras: activeLoras.map { LoraSetting(name: $0.name, strength: $0.strength, triggers: loraSendTriggers($0.name)) },
                         seconds: videoSeconds)
    }
}

// MARK: - Tiles

/// Tiles in a row, widths by weight. At the biggest text sizes they become two by two.
struct TileRow<Content: View>: View {
    let weights: [CGFloat]
    let content: Content
    @Environment(\.dynamicTypeSize) private var dynamicType

    init(weights: [CGFloat], @ViewBuilder content: () -> Content) {
        self.weights = weights
        self.content = content()
    }

    var body: some View {
        if dynamicType >= .accessibility1 {
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 6), GridItem(.flexible(), spacing: 6)], spacing: 6) {
                content
            }
        } else {
            WeightedRow(weights: weights) { content }
        }
    }
}

/// Lays children side by side, dividing the width by `weights`.
struct WeightedRow: Layout {
    var weights: [CGFloat]
    var spacing: CGFloat = 6

    private func widths(_ total: CGFloat, count: Int) -> [CGFloat] {
        var w = Array(weights.prefix(count))
        while w.count < count { w.append(1) }              // a child without a weight still gets placed
        let sum = w.reduce(0, +)
        guard sum > 0 else { return [] }
        let inner = total - spacing * CGFloat(Swift.max(0, count - 1))
        return w.map { inner * $0 / sum }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let total = proposal.width ?? 320
        let ws = widths(total, count: subviews.count)
        var height: CGFloat = 0
        for (i, s) in subviews.enumerated() where i < ws.count {
            height = Swift.max(height, s.sizeThatFits(ProposedViewSize(width: ws[i], height: nil)).height)
        }
        return CGSize(width: total, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let ws = widths(bounds.width, count: subviews.count)
        var x = bounds.minX
        for (i, s) in subviews.enumerated() where i < ws.count {
            s.place(at: CGPoint(x: x, y: bounds.minY), anchor: .topLeading,
                    proposal: ProposedViewSize(width: ws[i], height: bounds.height))
            x += ws[i] + spacing
        }
    }
}
