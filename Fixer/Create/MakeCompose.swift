import PhotosUI
import SwiftUI

/// Make as one compose sheet (owner's pick, 11-18: "one compose sheet, show the pic at the top, click it to get
/// bigger, the roll below it"). Down the page: the picture (MakeCanvas.swift), the tiles, the roll, the style chips,
/// the words, and one group of rows that open the rest as pages (MakePages.swift). Create is pinned at the bottom
/// (it rides above the keyboard when the words have it).
extension CreateScreen {
    /// The form shows only in its own mode, and not while Fixer is locked.
    @ViewBuilder var makeComposeStage: some View {
        let shown = !lock.sessionHidden && formRoom == modes.room
        composeStage
            .opacity(shown ? 1 : 0)
            .allowsHitTesting(shown)
            .accessibilityHidden(!shown)
            .overlay { if lock.sessionHidden { lockedStage } }
    }

    @ViewBuilder private var composeStage: some View {
        if mode == "song" {
            SongMakerView()                              // 11-20: songs have their own form (SongMaker.swift)
                .id(modes.room)                          // its own state (a loaded recording, a search) starts afresh
                .safeAreaInset(edge: .top, spacing: 0) { makeHeader }
        } else {
            pictureComposeStage
        }
    }

    private var lockedStage: some View {
        FxEmpty(mode == "song" ? "Songs Locked" : "Pictures Locked", icon: "lock", button: "Unlock") {
            Task { await AppLock.shared.unlock() }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Fx.canvas)
        .safeAreaInset(edge: .top, spacing: 0) { makeHeader }
    }

    private var pictureComposeStage: some View {
        ScrollView {
            VStack(spacing: Space.compact) {
                ForEach(composeStack) { section in
                    section.view
                }
            }
            .padding(.horizontal, Space.page)
            .padding(.bottom, 16)
            // 11-19: pinned to exactly the screen's width. Anything inside wider than that (the chip strips run to
            // the screen edge with a negative padding) made this vertical scroll pan sideways too, so the owner could
            // grab the whole Make page and drag it around.
            .containerRelativeFrame(.horizontal)
            .clipped()
        }
        .scrollDismissesKeyboard(.interactively)
        .scrollIndicators(.hidden)
        .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        .safeAreaInset(edge: .top, spacing: 0) { makeHeader }
        .safeAreaInset(edge: .bottom, spacing: 0) { FxDock { mainRow } }
    }

    // MARK: the controls, all inline

    /// The whole scroll as a FLAT list of type-erased sections (the picture, the roll, then the controls). Erasing
    /// each one to AnyView is what keeps this safe: stacking every control inline as one combined view made the
    /// scroll content's static generic type so deeply nested that resolving its metadata overflowed the stack the
    /// instant Make appeared (SIGSEGV in swift_getTypeByMangledName). One AnyView per section stops the types fusing.
    ///
    /// 11-22: each section has its own steady id, so a section that appears or goes (the roll, the trigger words) no
    /// longer shifts every later one: they keep their sheets and open/closed state.
    var composeStack: [MakeSection] {
        var out = canvasSections
        // 11-19 (the owner): the model / shape / pictures tiles sit right under the picture, before any other
        // setting, in every mode.
        if let tiles = composeTiles { out.append(MakeSection("tiles", tiles)) }
        if desktop.isOn, !store.results.isEmpty {
            out.append(MakeSection("roll", AnyView(resultsRoll)))
        }
        out.append(contentsOf: composeSections)
        return out
    }

    /// The picture; or a way to check the connection when the computer is off.
    private var canvasSections: [MakeSection] {
        if !desktop.isOn { return [MakeSection("offline", AnyView(offlineCard))] }
        return [MakeSection("picture", AnyView(composePicture))]
    }

    private var offlineCard: some View {
        FxAskCard(desktop.link?.name ?? "Computer", value: "Not Connected", trailing: false) {
            FxButton("Check Connection", kind: .small) { checkConnection() }
        }
    }

    private func checkConnection() {
        Task {
            do {
                let answer = try await desktop.status()
                makeToast = FxToast(answer)
            } catch {
                makeToast = FxToast(error.localizedDescription)
            }
        }
    }

    /// The tile row for what is being made (pinned under the picture by `composeStack`).
    var composeTiles: AnyView? {
        if effectiveTarget == .change { return AnyView(changeTiles) }
        if mode == "video" { return AnyView(videoTiles) }
        if let r = recipe { return AnyView(pictureTiles(r)) }
        return nil
    }

    /// The controls for what is being made, each type-erased (see `composeStack`).
    var composeSections: [MakeSection] {
        var out: [MakeSection] = []
        if hasRecipeRow { out.append(MakeSection("recipes", AnyView(recipeRow))) }
        out.append(MakeSection("prompt", AnyView(promptBox)))
        if effectiveTarget == .new, !activeTriggerWords.isEmpty {       // 11-21: LoRA trigger words, tap to leave out
            out.append(MakeSection("triggers", AnyView(triggerRow)))
        }
        if hasPageRows { out.append(MakeSection("rows", AnyView(pageRows))) }
        return out
    }

    var hasQuickPicks: Bool { recipeStore.catalog != nil && !activeGroups.isEmpty }

    // MARK: the rows that open pages

    /// A new picture's form, with its model known.
    private var newPicture: Bool { mode == "picture" && effectiveTarget == .new && recipe != nil }
    private var newVideo: Bool { mode == "video" && effectiveTarget == .new }

    /// The model's style tips, where they apply (a new picture).
    var pageTips: [PromptToggleGroup] {
        guard newPicture, let r = recipe else { return [] }
        return shownToggles(r)
    }

    private var promptUsed: Bool {
        effectiveTarget == .change && working?.videoURL == nil && !(working?.drawnWords ?? "").isEmpty
    }

    private var hasPageRows: Bool {
        newPicture || newVideo || hasQuickPicks || promptUsed
    }

    private var pageRows: some View {
        FxGroup {
            quickPicksRow
            macrosRow
            photoRow
            addonsRow
            bodyRow
            modelSettingsRow
            updateMacroRow
            promptUsedRow
        }
    }

    @ViewBuilder private var quickPicksRow: some View {
        if hasQuickPicks || !pageTips.isEmpty {
            let picked = activeGroups.reduce(0) { $0 + quickSelectedNames($1).count }
                + (pageTips.isEmpty ? 0 : chosen.count)
            pageRow("Quick Picks", icon: "sparkles", value: picked == 0 ? "None" : String(picked), page: .quickPicks)
        }
    }

    @ViewBuilder private var macrosRow: some View {
        if newPicture {
            let count = savedMacros.filter { makeExplicit || !$0.explicit }.count
            pageRow("Macros", icon: "wand.and.stars", value: count == 0 ? "None" : String(count), page: .macros)
        }
    }

    @ViewBuilder private var photoRow: some View {
        if newPicture {
            pageRow("Photo", icon: "photo", value: photo == nil ? "None" : "Added", page: .photo)
        } else if newVideo {
            pageRow("Start Photo", icon: "photo", value: videoPhoto == nil ? "None" : "Added", page: .startPhoto)
        }
    }

    @ViewBuilder private var addonsRow: some View {
        if newPicture || newVideo {
            let on = activeLoras.count
            pageRow("Add-ons", icon: "photo.stack", value: on == 0 ? "None" : String(on), page: .addons)
        }
    }

    @ViewBuilder private var bodyRow: some View {
        if newPicture {
            let set = Self.bodyAxes.filter { bodyAxisValue($0) > 0 }.count
            pageRow("Body", icon: "face.smiling", value: set == 0 ? "Standard" : "\(set) Set", page: .body)
        }
    }

    @ViewBuilder private var modelSettingsRow: some View {
        if newPicture {
            pageRow("Model Settings", icon: "slider.horizontal.3", value: settingsChanged ? "Changed" : "Standard",
                    page: .modelSettings)
        } else if newVideo, !videoSuffix.isEmpty {
            pageRow("Model Settings", icon: "slider.horizontal.3", value: nil, page: .modelSettings)
        }
    }

    private var settingsChanged: Bool {
        numbers.keys.contains { $0 != "count" } || !menus.isEmpty || fixedSeed != nil
            || texts.contains { $0.key != "prompt" && !$0.value.isEmpty }
    }

    @ViewBuilder private var updateMacroRow: some View {
        if newPicture, let id = appliedMacroID, let macro = savedMacros.first(where: { $0.id == id }) {
            FxButtonRow("Update Macro", icon: "arrow.triangle.2.circlepath",
                        value: macro.name.isEmpty ? "Macro" : macro.name) { updateCurrentMacro() }
        }
    }

    @ViewBuilder private var promptUsedRow: some View {
        if promptUsed {
            pageRow("Prompt Used", icon: "text.quote", value: nil, page: .promptUsed)
        }
    }

    private func pageRow(_ title: String, icon: String, value: String?, page: MakePage) -> some View {
        FxButtonRow(title, icon: icon, value: value, chevron: true) {
            focus = nil
            Self.hideKeyboard()
            makePage = page
        }
    }
}

/// One section of Make's scroll, with a steady id (see `composeStack`).
struct MakeSection: Identifiable {
    let id: String
    let view: AnyView
    init(_ id: String, _ view: AnyView) { self.id = id; self.view = view }
}
