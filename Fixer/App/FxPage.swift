import SwiftUI
import UIKit

// Whole pages: the header with its circles, the scrolling page under it, and what sits at the bottom of a screen.

private struct FxInSheetKey: EnvironmentKey { static let defaultValue = false }

extension EnvironmentValues {
    /// True inside `FxSheet` and `FxSheetStack`: there is no tab bar to stay clear of.
    var fxInSheet: Bool {
        get { self[FxInSheetKey.self] }
        set { self[FxInSheetKey.self] = newValue }
    }
}

enum FxLeading { case none, back, close }

/// The canvas behind a header, fading out at its lower edge, so the page slides under it.
struct FxHeaderFade: View {
    var body: some View {
        LinearGradient(stops: [.init(color: Fx.canvas, location: 0), .init(color: Fx.canvas, location: 0.78),
                               .init(color: Fx.canvas.opacity(0), location: 1)],
                       startPoint: .top, endPoint: .bottom)
            .ignoresSafeArea(edges: .top)
            .allowsHitTesting(false)
    }
}

/// Title header: a circle at the left, the title in the middle, circles at the right.
struct FxHeader<Trailing: View>: View {
    private let title: String
    private let leading: FxLeading
    private let onLeading: () -> Void
    private let trailing: Trailing
    @State private var side: CGFloat = Size.touch          // how wide the circles at the right are
    @Environment(\.fxInSheet) private var inSheet

    init(_ title: String, leading: FxLeading = .none, onLeading: @escaping () -> Void = {},
         @ViewBuilder trailing: () -> Trailing) {
        self.title = title
        self.leading = leading
        self.onLeading = onLeading
        self.trailing = trailing()
    }

    var body: some View {
        ZStack {
            Text(title)
                .font(FxFont.title)
                .foregroundStyle(Fx.text)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .padding(.horizontal, max(side, Size.touch) + 8)
                .accessibilityAddTraits(.isHeader)
            HStack(spacing: Space.tight) {
                circle
                Spacer(minLength: 0)
                HStack(spacing: Space.tight) { trailing }
                    .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { side = $0 }
            }
        }
        .frame(maxWidth: .infinity, minHeight: Size.touch)
        .padding(.horizontal, Space.page)
        .padding(.top, inSheet ? 16 : 2)                    // a sheet has its grabber there
        .padding(.bottom, 18)
        .background { FxHeaderFade() }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    }

    @ViewBuilder private var circle: some View {
        switch leading {
        case .none: EmptyView()
        case .back: FxCircleButton("chevron.left", label: "Back", action: onLeading)
        case .close: FxCircleButton("xmark", label: "Close", action: onLeading)
        }
    }
}

/// A whole scrolling page with that header. `.task`, `.refreshable`, sheets and dialogs go on the page from outside.
struct FxPage<Trailing: View, Content: View>: View {
    private let title: String
    private let leading: FxLeading
    private let trailing: Trailing
    private let content: Content
    @Environment(\.dismiss) private var dismiss

    init(_ title: String, leading: FxLeading = .back, @ViewBuilder trailing: () -> Trailing,
         @ViewBuilder content: () -> Content) {
        self.title = title
        self.leading = leading
        self.trailing = trailing()
        self.content = content()
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) { content }
                .padding(.horizontal, Space.page)
                .padding(.bottom, 24)
                .frame(maxWidth: 680)
                .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .safeAreaInset(edge: .top, spacing: 0) {
            FxHeader(title, leading: leading, onLeading: { dismiss() }) { trailing }
        }
        .tabBarClearance()
        .background(Fx.canvas.ignoresSafeArea())
        .background { SwipeBack() }
        .toolbar(.hidden, for: .navigationBar)
        .navigationBarBackButtonHidden()
    }
}

extension FxPage where Trailing == EmptyView {
    init(_ title: String, leading: FxLeading = .back, @ViewBuilder content: () -> Content) {
        self.init(title, leading: leading, trailing: { EmptyView() }, content: content)
    }
}

/// Keeps the swipe from the left edge while Apple's navigation bar is hidden.
struct SwipeBack: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> UIViewController { Holder() }
    func updateUIViewController(_ controller: UIViewController, context: Context) {}

    private final class Holder: UIViewController {
        /// One for the whole app: the recognizer holds its delegate weakly.
        private static let gate = Gate()

        override func viewDidLoad() {
            super.viewDidLoad()
            view.backgroundColor = .clear
            view.isUserInteractionEnabled = false
        }

        override func viewDidAppear(_ animated: Bool) {
            super.viewDidAppear(animated)
            guard let swipe = navigationController?.interactivePopGestureRecognizer else { return }
            swipe.delegate = Self.gate
            swipe.isEnabled = true
        }
    }

    private final class Gate: NSObject, UIGestureRecognizerDelegate {
        /// Only with a page to go back to: on the first page the swipe would leave the stack stuck.
        func gestureRecognizerShouldBegin(_ recognizer: UIGestureRecognizer) -> Bool {
            guard let nav = recognizer.view?.next as? UINavigationController else { return false }
            return nav.viewControllers.count > 1 && nav.transitionCoordinator == nil
        }
    }
}

/// What sits at the bottom of a screen above the tab bar (the message bar, Create). Use it inside
/// `.safeAreaInset(edge: .bottom, spacing: 0)`, with `.tabBarClearance(fade: false)` on the screen.
struct FxDock<Content: View>: View {
    private let content: Content

    init(@ViewBuilder content: () -> Content) { self.content = content() }

    var body: some View {
        VStack(spacing: 0) { content }
            .frame(maxWidth: .infinity)
            .padding(.horizontal, Space.page)
            .padding(.bottom, 8)
            .background { FxBottomFade(above: 24) }
    }
}

/// The canvas behind something at the bottom, fading in over the `above` points over it.
struct FxBottomFade: View {
    let above: CGFloat

    var body: some View {
        VStack(spacing: 0) {
            LinearGradient(colors: [Fx.canvas.opacity(0), Fx.canvas], startPoint: .top, endPoint: .bottom)
                .frame(height: above)
            Fx.canvas
        }
        .padding(.top, -above)
        .ignoresSafeArea(.container, edges: .bottom)
        .allowsHitTesting(false)
    }
}
