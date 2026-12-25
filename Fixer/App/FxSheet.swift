import SwiftUI

// Sheets and the menus that open over a screen.

/// Every sheet: title at the left, a small Done at the right, as tall as its content. Only one sheet can be up per
/// presenter: a sheet or dialog opened from inside a sheet is attached to the content given here, not to the screen.
struct FxSheet<Content: View>: View {
    private let title: String
    private let done: String
    private let onDone: (() -> Void)?
    private let content: Content
    @Environment(\.dismiss) private var dismiss
    @State private var height: CGFloat = 0
    @State private var detent: PresentationDetent = .medium

    init(_ title: String, done: String = "Done", onDone: (() -> Void)? = nil, @ViewBuilder content: () -> Content) {
        self.title = title
        self.done = done
        self.onDone = onDone
        self.content = content()
    }

    private static func fitted(_ height: CGFloat) -> PresentationDetent { .height(min(height + 72, 760)) }
    private var detents: Set<PresentationDetent> { height > 0 ? [Self.fitted(height), .large] : [.medium] }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) { content }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, Space.page)
                .padding(.bottom, 16)
                .onGeometryChange(for: CGFloat.self) { $0.size.height.rounded(.up) } action: { fit($0) }
        }
        .scrollBounceBehavior(.basedOnSize)
        .scrollDismissesKeyboard(.interactively)
        .safeAreaInset(edge: .top, spacing: 0) { head }
        .environment(\.fxInSheet, true)
        .tint(Fx.accent)
        .presentationDetents(detents, selection: $detent)
        .presentationDragIndicator(.visible)
        .presentationBackground(Fx.card)
        .presentationCornerRadius(Radius.card)
    }

    /// The sheet follows its content's height, unless it was pulled all the way up.
    private func fit(_ now: CGFloat) {
        guard now > 0, abs(now - height) > 1 else { return }
        height = now
        if detent != .large { detent = Self.fitted(now) }
    }

    private var head: some View {
        HStack(spacing: Space.tight) {
            Text(title).font(FxFont.title).foregroundStyle(Fx.text).lineLimit(1).accessibilityAddTraits(.isHeader)
            Spacer(minLength: 0)
            if !done.isEmpty {
                FxButton(done, kind: .quiet) {
                    if let onDone { onDone() } else { dismiss() }
                }
            }
        }
        .frame(minHeight: Size.small)
        .padding(.horizontal, Space.page)
        .padding(.top, 20)
        .padding(.bottom, 10)
        .background(Fx.card)
    }
}

/// Rows straight on a sheet: the dividers of a group without its card.
struct FxSheetRows<Content: View>: View {
    private let label: String?
    private let changed: Bool
    private let content: Content

    init(_ label: String? = nil, changed: Bool = false, @ViewBuilder content: () -> Content) {
        self.label = label
        self.changed = changed
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let label { FxLabel(label, changed: changed, inset: 0).padding(.top, 10) }
            FxDividedRows { content }
        }
        .environment(\.fxRowHeight, Size.sheetRow)
    }
}

/// A sheet that pushes pages. Its first page is `FxPage(..., leading: .close)`.
struct FxSheetStack<Content: View>: View {
    private let content: Content

    init(@ViewBuilder content: () -> Content) { self.content = content() }

    var body: some View {
        NavigationStack { content }
            .environment(\.fxInSheet, true)
            .tint(Fx.accent)
            .presentationDragIndicator(.visible)
            .presentationBackground(Fx.canvas)
            .presentationCornerRadius(Radius.card)
    }
}

// MARK: - Menus over the screen

/// Closes the menu a row sits in.
struct FxCloseMenu {
    var run: () -> Void = {}
    func callAsFunction() { run() }
}

private struct FxCloseMenuKey: EnvironmentKey { static let defaultValue = FxCloseMenu() }

extension EnvironmentValues {
    var fxCloseMenu: FxCloseMenu {
        get { self[FxCloseMenuKey.self] }
        set { self[FxCloseMenuKey.self] = newValue }
    }
}

/// A row of an `fxMenu`: it closes the menu, then runs. `detail` is only for a mode's model name.
struct FxMenuRow: View {
    private let title: String
    private let icon: String
    private let detail: String?
    private let tint: Color
    private let ticked: Bool
    private let action: () -> Void
    @Environment(\.fxCloseMenu) private var close

    init(_ title: String, icon: String, detail: String? = nil, tint: Color = Fx.text, ticked: Bool = false,
         action: @escaping () -> Void) {
        self.title = title
        self.icon = icon
        self.detail = detail
        self.tint = tint
        self.ticked = ticked
        self.action = action
    }

    var body: some View {
        Button {
            close()
            action()
        } label: {
            HStack(spacing: Space.gap) {
                FxIcon(icon).foregroundStyle(tint == Fx.text ? Fx.text2 : tint)
                VStack(alignment: .leading, spacing: 0) {
                    Text(title).font(FxFont.body).foregroundStyle(tint)
                    if let detail {
                        Text(detail).font(FxFont.small).foregroundStyle(tint == Fx.adult ? Fx.adult : Fx.text3).lineLimit(1)
                    }
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 0)
                if ticked { FxIcon("checkmark").foregroundStyle(Fx.accent) }
            }
            .padding(.vertical, 4)
            .frame(maxWidth: .infinity, minHeight: Size.menuRow, alignment: .leading)
            .contentShape(Rectangle())
            .fxDimWhenOff()
        }
        .buttonStyle(FxPressStyle())
        .accessibilityAddTraits(ticked ? .isSelected : [])
    }
}

private struct FxMenuOverlay<Rows: View>: ViewModifier {
    @Binding var isPresented: Bool
    let alignment: Alignment
    let insets: EdgeInsets
    let width: CGFloat
    let rows: () -> Rows

    private var corner: UnitPoint {
        if alignment == .topLeading { return .topLeading }
        if alignment == .topTrailing { return .topTrailing }
        if alignment == .bottomLeading { return .bottomLeading }
        if alignment == .bottomTrailing { return .bottomTrailing }
        if alignment == .top { return .top }
        if alignment == .bottom { return .bottom }
        return .center
    }

    func body(content: Content) -> some View {
        content.overlay {
            ZStack(alignment: alignment) {
                if isPresented {
                    Color.clear
                        .contentShape(Rectangle())
                        .ignoresSafeArea()
                        .onTapGesture { isPresented = false }
                        .accessibilityHidden(true)
                    panel
                        .padding(insets)
                        .transition(.scale(scale: 0.96, anchor: corner).combined(with: .opacity))
                        .onDisappear { isPresented = false }        // another tab was opened over it
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: alignment)
            .fxAnimation(Motion.base, value: isPresented)
        }
    }

    private var list: some View {
        FxDividedRows { rows() }
            .padding(.horizontal, 16)
            .padding(.vertical, 6)
    }

    private var panel: some View {
        ViewThatFits(in: .vertical) {
            list
            ScrollView { list }
        }
        .frame(width: width)
        .clipShape(RoundedRectangle(cornerRadius: Radius.card, style: .continuous))
        .background {
            RoundedRectangle(cornerRadius: Radius.card, style: .continuous).fill(Fx.menu)
                .shadow(color: Fx.scrim, radius: 12, x: 0, y: 8)
        }
        .overlay {
            RoundedRectangle(cornerRadius: Radius.card, style: .continuous).strokeBorder(Fx.hairline, lineWidth: 1)
                .allowsHitTesting(false)
        }
        .environment(\.fxCloseMenu, FxCloseMenu { isPresented = false })
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
        .accessibilityAction(.escape) { isPresented = false }
    }
}

extension View {
    /// A menu panel over the screen, put on the screen's root view. A tap anywhere else closes it. The insets count
    /// from the screen's safe area.
    func fxMenu<Rows: View>(isPresented: Binding<Bool>, alignment: Alignment, insets: EdgeInsets,
                            width: CGFloat = Size.menuWidth, @ViewBuilder rows: @escaping () -> Rows) -> some View {
        modifier(FxMenuOverlay(isPresented: isPresented, alignment: alignment, insets: insets, width: width, rows: rows))
    }
}
