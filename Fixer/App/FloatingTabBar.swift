import SwiftUI
import UIKit

/// The floating tab bar: Chat, Roleplay, Make, Library, Settings on every screen.
struct FloatingTabBar: View {
    /// Watched here, not handed down as a binding: the bar redraws by itself whenever the tab changes.
    @ObservedObject var router: AppRouter
    @AppStorage("pc.role") private var hasRoles = false         // `Desktop.keepsRoles`

    private struct Item: Identifiable {
        let tab: RootTab
        let title: String
        let icon: String
        var id: String { title }
    }

    private static let all: [Item] = [
        Item(tab: .chat, title: "Chat", icon: "bubble.left"),
        Item(tab: .roleplay, title: "Roleplay", icon: "theatermasks"),
        Item(tab: .make, title: "Make", icon: "wand.and.stars"),
        Item(tab: .library, title: "Library", icon: "photo.stack"),
        Item(tab: .settings, title: "Settings", icon: "slider.horizontal.3"),
    ]

    private var items: [Item] { Self.all.filter { $0.tab != .roleplay || hasRoles } }

    var body: some View {
        let now = router.tab
        HStack(spacing: 0) {
            ForEach(items) { item in button(item, on: now == item.tab) }
        }
        .padding(4)
        .frame(minHeight: Size.tabBar)
        .background {
            Capsule().fill(Fx.canvas)                // the raised fill is see-through in light mode
            Capsule().fill(Fx.raised)
        }
        .overlay { Capsule().strokeBorder(Fx.hairline, lineWidth: 1).allowsHitTesting(false) }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .padding(.horizontal, Space.page)
        .padding(.bottom, Self.safeBottom == 0 ? 8 : -Self.drop)
        .sensoryFeedback(.selection, trigger: now)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Tabs")
    }

    private func button(_ item: Item, on: Bool) -> some View {
        Button {
            router.tab = item.tab
        } label: {
            VStack(spacing: 2) {
                FxIcon(item.icon)
                Text(item.title).font(FxFont.microBold).lineLimit(1).minimumScaleFactor(0.7).padding(.horizontal, 2)
            }
            .foregroundStyle(on ? Fx.onChip : Fx.text3)
            .frame(maxWidth: .infinity, minHeight: Size.tabBar - 8)
            .background { Capsule().fill(Fx.chipOn).opacity(on ? 1 : 0) }
            .contentShape(Capsule())
        }
        .buttonStyle(FxPressStyle())
        .id(on ? item.title + " on" : item.title)        // the chosen tab is drawn afresh, never from an older state
        .accessibilityLabel(item.title)
        .accessibilityAddTraits(on ? [.isButton, .isSelected] : .isButton)
        .accessibilityShowsLargeContentViewer {
            Label(item.title, systemImage: item.icon)
        }
    }
}

extension FloatingTabBar {
    /// The height of the home indicator's area, 0 when unknown (or on an iPhone with a home button).
    @MainActor static var safeBottom: CGFloat {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let window = scenes.compactMap { $0.keyWindow }.first ?? scenes.first?.windows.first
        return window?.safeAreaInsets.bottom ?? 0
    }
    /// How far the bar sits into that area: its lower edge is 20 pt above the screen's edge.
    @MainActor static var drop: CGFloat { max(0, safeBottom - 20) }
    /// The room the bar takes above that area.
    @MainActor static var clearance: CGFloat { Size.tabBar - drop + (safeBottom == 0 ? 8 : 0) }
}

/// Keeps a screen's content (and its own bottom controls) clear of the floating tab bar. Put it on the screen's root
/// view inside its navigation stack; it gives the room back while the keyboard is up (the bar is hidden then), and
/// takes none inside a sheet.
private struct TabBarClearance: ViewModifier {
    let fade: Bool
    @EnvironmentObject private var keyboard: KeyboardObserver      // it also says when the home indicator's height is known
    @Environment(\.fxInSheet) private var inSheet

    init(fade: Bool) { self.fade = fade }

    private var room: CGFloat { inSheet || keyboard.visible ? 0 : FloatingTabBar.clearance }

    func body(content: Content) -> some View {
        content.safeAreaInset(edge: .bottom, spacing: 0) {
            Color.clear
                .frame(height: room)
                .background { if fade && room > 0 { FxBottomFade(above: 26) } }
        }
    }
}

extension View {
    /// `fade`: false on a screen that has an `FxDock`, which draws its own.
    func tabBarClearance(fade: Bool = true) -> some View { modifier(TabBarClearance(fade: fade)) }
}
