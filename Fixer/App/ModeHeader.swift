import SwiftUI
import UIKit

/// Chat and Make: Fixer's mark with the computer's dot, the mode's name with a chevron and a line under it; circles at
/// the right. A tap on the name opens the menu of modes (`modeMenu`, on the screen's root view).
struct ModeHeader<Trailing: View, Below: View>: View {
    private let subtitle: String
    @Binding private var menuOpen: Bool
    private let trailing: Trailing
    private let below: Below
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var desktop = Desktop.shared

    init(subtitle: String, menuOpen: Binding<Bool>, @ViewBuilder trailing: () -> Trailing,
         @ViewBuilder below: () -> Below) {
        self.subtitle = subtitle
        self._menuOpen = menuOpen
        self.trailing = trailing()
        self.below = below()
    }

    var body: some View {
        VStack(spacing: 8) {
            HStack(spacing: Space.tight) {
                who(desktop.linkState)
                Spacer(minLength: 0)
                trailing
            }
            below
        }
        .frame(maxWidth: .infinity, minHeight: Size.touch)
        .padding(.horizontal, Space.page)
        .padding(.top, 2)
        .padding(.bottom, 18)
        .background { FxHeaderFade() }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    }

    private func who(_ link: Desktop.LinkState) -> some View {
        Button {
            UIApplication.dismissKeyboard()
            menuOpen.toggle()
        } label: {
            HStack(spacing: 10) {
                FxMark().overlay(alignment: .bottomTrailing) { LinkDot(link: link) }
                VStack(alignment: .leading, spacing: 0) {
                    HStack(spacing: 5) {
                        Text(modes.current.title).font(FxFont.title)
                        FxIcon(menuOpen ? "chevron.up" : "chevron.down", .xs)
                    }
                    .foregroundStyle(modes.isAdult ? Fx.adult : Fx.text)
                    Text(subtitle).font(FxFont.small).foregroundStyle(Fx.text3)
                }
                .lineLimit(1)
            }
            .padding(.trailing, 8)
            .background { if menuOpen { Capsule().fill(Fx.raised) } }
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel("Mode: \(modes.current.title)")
        .accessibilityValue("\(subtitle). \(link == .on ? "Computer connected" : "Computer not connected")")
    }
}

extension ModeHeader where Below == EmptyView {
    init(subtitle: String, menuOpen: Binding<Bool>, @ViewBuilder trailing: () -> Trailing) {
        self.init(subtitle: subtitle, menuOpen: menuOpen, trailing: trailing, below: { EmptyView() })
    }
}

/// How things stand with the computer: green = connected, amber = not reached, grey = off or not paired.
private struct LinkDot: View {
    let link: Desktop.LinkState

    private var color: Color {
        switch link {
        case .on: return Fx.online
        case .away: return Fx.pending
        case .off: return Fx.offDot
        }
    }

    var body: some View {
        Circle().fill(Fx.canvas)
            .frame(width: 12, height: 12)
            .overlay { Circle().fill(color).padding(2) }
            .padding(.bottom, 1)
    }
}

// MARK: - The menu of modes

private struct ModeMenu: ViewModifier {
    @Binding var isPresented: Bool
    @EnvironmentObject private var router: AppRouter
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var desktop = Desktop.shared

    func body(content: Content) -> some View {
        content.fxMenu(isPresented: $isPresented, alignment: .topLeading,
                       insets: EdgeInsets(top: 52, leading: 16, bottom: 0, trailing: 16)) {
            ForEach(modes.list) { mode in row(mode) }
            FxMenuRow("Add Mode", icon: "plus") { router.openSettings(.modes) }
        }
    }

    private func row(_ mode: AppMode) -> some View {
        let missing = desktop.isOn && !modes.isLocal && mode.modelName.isEmpty
        return FxMenuRow(mode.title, icon: "bubble.left", detail: mode.modelName.isEmpty ? nil : mode.modelName,
                         tint: mode.adult ? Fx.adult : Fx.text, ticked: mode.name == modes.current.name) {
            modes.choose(mode.name)
        }
        .disabled(missing)
    }
}

extension View {
    /// The menu under the mode's name. Put it on the screen's root view.
    func modeMenu(isPresented: Binding<Bool>) -> some View { modifier(ModeMenu(isPresented: isPresented)) }
}
