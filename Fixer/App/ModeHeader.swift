import SwiftUI
import UIKit

/// Chat and Make: Fixer's mark with the computer's dot, the mode's name with a chevron and a line under it; circles at
/// the right. A tap on the name opens the menu of modes (`modeMenu`, on the screen's root view).
struct ModeHeader<Trailing: View, Below: View>: View {
    private let subtitle: String
    private let photo: Bool             // a picture is open in the chat
    @Binding private var menuOpen: Bool
    private let trailing: Trailing
    private let below: Below
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var desktop = Desktop.shared

    init(subtitle: String, menuOpen: Binding<Bool>, photo: Bool = false, @ViewBuilder trailing: () -> Trailing,
         @ViewBuilder below: () -> Below) {
        self.subtitle = subtitle
        self.photo = photo
        self._menuOpen = menuOpen
        self.trailing = trailing()
        self.below = below()
    }

    var body: some View {
        VStack(spacing: 8) {
            HStack(spacing: Space.tight) {
                // The computer's readiness goes stale on its own, so where the next answer comes from is looked at
                // again every 30 s.
                TimelineView(.periodic(from: .now, by: 30)) { _ in who(desktop.answerSource(photo: photo)) }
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

    private func who(_ source: Desktop.AnswerSource) -> some View {
        Button {
            UIApplication.dismissKeyboard()
            menuOpen.toggle()
        } label: {
            HStack(spacing: 10) {
                FxMark().overlay(alignment: .bottomTrailing) { AnswerDot(source: source) }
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
        .accessibilityValue("\(subtitle). \(spoken(source))")
    }

    private func spoken(_ source: Desktop.AnswerSource) -> String {
        switch source {
        case .computer: return "Answering on your computer"
        case .iPhoneWarming: return "Answering on this iPhone while your computer starts"
        case .iPhone: return "Answering on this iPhone"
        }
    }
}

extension ModeHeader where Below == EmptyView {
    init(subtitle: String, menuOpen: Binding<Bool>, photo: Bool = false, @ViewBuilder trailing: () -> Trailing) {
        self.init(subtitle: subtitle, menuOpen: menuOpen, photo: photo, trailing: trailing, below: { EmptyView() })
    }
}

/// 11-19: where the NEXT answer comes from: green = the computer; a slow pulse = this iPhone while the computer starts
/// (it takes over once ready); grey = this iPhone (no computer). Same rule as `Chat.send` (`Desktop.answerSource`).
private struct AnswerDot: View {
    let source: Desktop.AnswerSource
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var pulse = false

    private var color: Color {
        switch source {
        case .computer: return Fx.online
        case .iPhoneWarming: return Fx.pending
        case .iPhone: return Fx.offDot
        }
    }

    var body: some View {
        Circle().fill(Fx.canvas)
            .frame(width: 12, height: 12)
            .overlay {
                Circle().fill(color).padding(2).opacity(source == .iPhoneWarming && pulse ? 0.35 : 1)
            }
            .padding(.bottom, 1)
            .onAppear { startPulse(source) }
            .onChange(of: source) { _, now in startPulse(now) }
    }

    private func startPulse(_ s: Desktop.AnswerSource) {
        guard s == .iPhoneWarming, !reduceMotion else {
            withTransaction(Transaction(animation: nil)) { pulse = false }   // ends the repeating pulse cleanly
            return
        }
        withAnimation(.easeInOut(duration: 1.4).repeatForever(autoreverses: true)) { pulse = true }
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
