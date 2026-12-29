import SwiftUI

/// The pages Make's rows, chips and Options circle open, each in the screen's one sheet. Only one sheet can be up per
/// presenter, so whatever a page opens (a list of every pick, the macro alerts, the Queue) is attached inside it.
enum MakePage: String, Identifiable {
    case quickPicks, adultPicks, adultStyles, macros, adultMacros, photo, startPhoto, addons, body, people,
         modelSettings, promptUsed, options
    var id: String { rawValue }
}

extension CreateScreen {
    /// One erased view per page, so the screen's type stays small (see `composeStack`).
    func makePageView(_ page: MakePage) -> AnyView {
        switch page {
        case .quickPicks: return AnyView(quickPicksSheetPage)
        case .adultPicks: return AnyView(adultPicksSheetPage)
        case .adultStyles: return AnyView(adultStylesSheetPage)
        case .macros: return AnyView(macrosSheetPage)
        case .adultMacros: return AnyView(adultMacrosSheetPage)
        case .photo: return AnyView(FxSheet("Photo") { photoSection })
        case .startPhoto: return AnyView(FxSheet("Start Photo") { videoPhotoPage })
        case .addons: return AnyView(FxSheet("Add-ons") { loraSection })
        case .body: return AnyView(FxSheet("Body") { bodyPanel })
        case .people: return AnyView(peopleSheetPage)
        case .modelSettings: return AnyView(modelSettingsSheetPage)
        case .promptUsed: return AnyView(promptUsedSheetPage)
        case .options: return AnyView(optionsSheetPage)
        }
    }

    private var quickPicksSheetPage: some View {
        withPickSheets(FxSheet("Quick Picks") { quickSectionsCard(tips: pageTips) })
    }

    private var adultPicksSheetPage: some View {
        withPickSheets(FxSheet("18+ Quick Picks") { adultPicksPage })
            .onChange(of: makeExplicit) { _, on in if !on { makePage = nil } }
    }

    private var adultStylesSheetPage: some View {
        FxSheet("18+ Styles") { adultStylesPage }
            .onChange(of: makeExplicit) { _, on in if !on { makePage = nil } }
    }

    /// Every option of one quick-pick or style-tip group, opened over the page it was tapped in.
    private func withPickSheets<Page: View>(_ page: Page) -> some View {
        page
            .sheet(item: $quickSheet) { g in quickPickSheet(g) }
            .sheet(item: $tipSheet) { g in tipPickSheet(g) }
    }

    /// 11-22: the whole macro list, in Make. "Use in Make" sets router.useMacro, which closes this and loads it.
    private var macrosSheetPage: some View {
        FxSheetStack {
            MacroList()
                .safeAreaInset(edge: .bottom) {
                    pinnedMacrosStrip.padding(.horizontal, Space.page).background(Fx.canvas)
                }
        }
        .onDisappear { Task { await refreshMacros() } }
    }

    private var adultMacrosSheetPage: some View {
        FxSheetStack { MacroList(adultOnly: true) }
            .onChange(of: makeExplicit) { _, on in if !on { makePage = nil } }
            .onDisappear { Task { await refreshMacros() } }
    }

    private var modelSettingsSheetPage: some View {
        FxSheet("Model Settings") {
            if mode == "video" {
                videoSettingsPage
            } else if let r = recipe {
                pictureSettingsPage(r)
            }
        }
    }

    /// "Edit the words" puts them in the form for a new picture, so the page gets out of the way.
    private var promptUsedSheetPage: some View {
        FxSheet("Prompt Used") { drawnFromCard }
            .onChange(of: target) { _, now in if now == .new { makePage = nil } }
    }
}
