import SwiftUI
import UIKit

// The small parts every screen is built from. Colours, type and sizes come from Theme.swift; a screen never makes its
// own version of what is here.

// MARK: - Shared behaviour

/// A pressed button dims. Being off shows on the label itself (`fxDimWhenOff`).
struct FxPressStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .opacity(configuration.isPressed ? 0.7 : 1)
            .animation(Motion.fast, value: configuration.isPressed)
    }
}

private struct FxDimmedKey: EnvironmentKey { static let defaultValue = false }

private extension EnvironmentValues {
    /// Something around this part is already dimmed: dimming it again would make it fainter still.
    var fxDimmed: Bool {
        get { self[FxDimmedKey.self] }
        set { self[FxDimmedKey.self] = newValue }
    }
}

private struct FxDimWhenOff: ViewModifier {
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.fxDimmed) private var dimmed

    func body(content: Content) -> some View {
        content
            .environment(\.fxDimmed, dimmed || !isEnabled)
            .opacity(isEnabled || dimmed ? 1 : 0.4)
    }
}

/// The view's own rectangle, taller by `by` at the top and the bottom: a 44 pt tap area for a lower button.
struct FxTallShape: Shape {
    var by: CGFloat
    func path(in rect: CGRect) -> Path { Path(rect.insetBy(dx: 0, dy: -by)) }
}

extension View {
    /// 0.4 while `.disabled()` is on.
    func fxDimWhenOff() -> some View { modifier(FxDimWhenOff()) }

    /// Icon-only buttons get a 44 pt tap area.
    func iconButton() -> some View {
        self.frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
    }
}

// MARK: - Icons, dots, progress

enum FxIconSize {
    case xs, s, m, l

    var box: CGFloat {
        switch self {
        case .xs: return 12
        case .s: return 16
        case .m: return 20
        case .l: return 24
        }
    }
    var symbol: CGFloat {
        switch self {
        case .xs: return 11
        case .s: return 14
        case .m: return 17
        case .l: return 20
        }
    }
}

/// An SF Symbol in the colour around it, scaled with the text size.
struct FxIcon: View {
    private let name: String
    private let size: FxIconSize
    @ScaledMetric(relativeTo: .body) private var scale: CGFloat = 1

    init(_ name: String, _ size: FxIconSize = .m) {
        self.name = name
        self.size = size
    }

    var body: some View {
        Image(systemName: name)
            .font(.system(size: size.symbol * scale, weight: size == .xs ? .bold : .regular))
            .frame(width: size.box * scale, height: size.box * scale)
            .accessibilityHidden(true)
    }
}

/// Fixer's own eye mark, drawn in a circle. The same colours in light and dark.
struct FxMark: View {
    private let size: CGFloat

    init(size: CGFloat = 44) { self.size = size }

    var body: some View {
        Canvas { context, area in
            context.scaleBy(x: area.width / 44, y: area.height / 44)
            context.fill(Path(CGRect(x: 0, y: 0, width: 44, height: 44)), with: .color(Fx.markFill))
            context.stroke(Self.lids, with: .color(Fx.markLine), style: StrokeStyle(lineWidth: 1.6, lineCap: .round))
            context.stroke(Self.lash, with: .color(Fx.markLine), style: StrokeStyle(lineWidth: 1.3, lineCap: .round))
            context.stroke(Self.circle(5), with: .color(Fx.markEye), lineWidth: 1.2)
            context.fill(Self.circle(2.2), with: .color(Fx.markEye))
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .accessibilityHidden(true)
    }

    private static let lids: Path = {
        var p = Path()
        p.move(to: CGPoint(x: 6, y: 24))
        p.addCurve(to: CGPoint(x: 36, y: 24), control1: CGPoint(x: 14, y: 13), control2: CGPoint(x: 28, y: 13))
        p.move(to: CGPoint(x: 7, y: 25))
        p.addCurve(to: CGPoint(x: 35, y: 25), control1: CGPoint(x: 15, y: 34), control2: CGPoint(x: 27, y: 34))
        return p
    }()
    private static let lash: Path = {
        var p = Path()
        p.move(to: CGPoint(x: 36, y: 24))
        p.addCurve(to: CGPoint(x: 38.3, y: 9), control1: CGPoint(x: 40, y: 22), control2: CGPoint(x: 39, y: 15))
        return p
    }()
    private static func circle(_ r: CGFloat) -> Path {
        Path(ellipseIn: CGRect(x: 21 - r, y: 24 - r, width: r * 2, height: r * 2))
    }
}

struct FxDot: View {
    private let color: Color
    private let size: CGFloat

    init(_ color: Color = Fx.online, size: CGFloat = 8) {
        self.color = color
        self.size = size
    }

    var body: some View {
        Circle().fill(color).frame(width: size, height: size).accessibilityHidden(true)
    }
}

/// One turn a second; still under Reduce Motion.
struct FxSpinner: View {
    @Environment(\.accessibilityReduceMotion) private var reduce

    init() {}

    var body: some View {
        TimelineView(.animation(minimumInterval: nil, paused: reduce)) { timeline in
            let turn = timeline.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1)
            ZStack {
                Circle().strokeBorder(Fx.switchOff, lineWidth: 2)
                Circle().inset(by: 1).trim(from: 0, to: 0.25).stroke(Fx.text, lineWidth: 2)
                    .rotationEffect(.degrees(-135 + (reduce ? 0 : turn * 360)))
            }
        }
        .frame(width: 16, height: 16)
        .accessibilityElement()
        .accessibilityLabel("Working")
    }
}

struct FxProgressBar: View {
    private let value: Double

    init(_ value: Double) { self.value = value.isFinite ? min(max(value, 0), 1) : 0 }

    var body: some View {
        GeometryReader { area in
            ZStack(alignment: .leading) {
                Rectangle().fill(Fx.switchOff)
                Rectangle().fill(Fx.accent).frame(width: area.size.width * value)
            }
        }
        .frame(height: 3)
        .accessibilityElement()
        .accessibilityLabel("Progress")
        .accessibilityValue("\(Int(value * 100)) percent")
    }
}

// MARK: - Round buttons

/// The look of a header circle, for a Menu or a ShareLink.
struct FxCircleLabel: View {
    private let icon: String
    private let changed: Bool
    private let overPicture: Bool

    init(_ icon: String, changed: Bool = false, overPicture: Bool = false) {
        self.icon = icon
        self.changed = changed
        self.overPicture = overPicture
    }

    var body: some View {
        FxIcon(icon)
            .foregroundStyle(overPicture ? Fx.overText : Fx.text)
            .frame(width: Size.touch, height: Size.touch)
            .background(Circle().fill(overPicture ? Fx.tile : Fx.raised))
            .overlay(Circle().strokeBorder(Fx.hairline, lineWidth: 1))
            .overlay(alignment: .topTrailing) {
                if changed {
                    Circle().fill(Fx.accent)
                        .overlay(Circle().strokeBorder(Fx.canvas, lineWidth: 2))
                        .frame(width: 12, height: 12)
                        .padding(1)
                }
            }
            .contentShape(Circle())
            .dynamicTypeSize(...DynamicTypeSize.xxLarge)
            .fxDimWhenOff()
    }
}

/// Header circle. `changed` adds the accent dot.
struct FxCircleButton: View {
    private let icon: String
    private let label: String
    private let changed: Bool
    private let overPicture: Bool
    private let action: () -> Void

    init(_ icon: String, label: String, changed: Bool = false, overPicture: Bool = false, action: @escaping () -> Void) {
        self.icon = icon
        self.label = label
        self.changed = changed
        self.overPicture = overPicture
        self.action = action
    }

    var body: some View {
        Button(action: action) { FxCircleLabel(icon, changed: changed, overPicture: overPicture) }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel(label)
            .accessibilityValue(changed ? "Changed" : "")
    }
}

enum FxRoundLook { case send, stop, plus, play, listening }

struct FxRoundButton: View {
    private let icon: String
    private let look: FxRoundLook
    private let size: CGFloat
    private let label: String
    private let enabled: Bool
    private let action: () -> Void

    init(_ icon: String, _ look: FxRoundLook, size: CGFloat = Size.touch, label: String, enabled: Bool = true,
         action: @escaping () -> Void) {
        self.icon = icon
        self.look = look
        self.size = size
        self.label = label
        self.enabled = enabled
        self.action = action
    }

    private var fill: Color {
        switch look {
        case .send: return Fx.sendFill
        case .stop, .plus: return Fx.raisedBar
        case .play: return Fx.chipOn
        case .listening: return Fx.accent
        }
    }
    private var words: Color {
        switch look {
        case .send, .listening: return Fx.onBrand
        case .stop, .plus: return Fx.text
        case .play: return Fx.onChip
        }
    }

    var body: some View {
        Button(action: action) {
            FxIcon(icon)
                .foregroundStyle(words)
                .frame(width: size, height: size)
                .background(Circle().fill(fill))
                .contentShape(Circle())
                .dynamicTypeSize(...DynamicTypeSize.xxLarge)
                .fxDimWhenOff()
        }
        .buttonStyle(FxPressStyle())
        .disabled(!enabled)
        .accessibilityLabel(label)
    }
}

/// The one round Stop.
struct FxStopButton: View {
    private let size: CGFloat
    private let label: String
    private let action: () -> Void

    init(size: CGFloat = Size.touch, label: String = "Stop", action: @escaping () -> Void) {
        self.size = size
        self.label = label
        self.action = action
    }

    var body: some View { FxRoundButton("stop.fill", .stop, size: size, label: label, action: action) }
}

// MARK: - Buttons with words

enum FxButtonKind { case primary, small, quiet, text, dangerText }

/// The look of a button, for a PhotosPicker, Menu, ShareLink or NavigationLink.
struct FxButtonLabel: View {
    private let title: String
    private let icon: String?
    private let kind: FxButtonKind
    private let wide: Bool
    private let working: Bool

    init(_ title: String, icon: String? = nil, kind: FxButtonKind = .primary, wide: Bool = false, working: Bool = false) {
        self.title = title
        self.icon = icon
        self.kind = kind
        self.wide = wide
        self.working = working
    }

    private var height: CGFloat {
        switch kind {
        case .primary: return Size.primary
        case .small, .quiet: return Size.small
        case .text, .dangerText: return Size.touch
        }
    }
    private var side: CGFloat {
        switch kind {
        case .primary: return 20
        case .small, .quiet: return 16
        case .text, .dangerText: return 12
        }
    }
    private var words: Color {
        switch kind {
        case .primary: return Fx.onBrand
        case .small: return Fx.onChip
        case .quiet: return Fx.text
        case .text: return Fx.text2
        case .dangerText: return Fx.danger
        }
    }
    private var fill: Color {
        switch kind {
        case .primary: return Fx.primaryFill
        case .small: return Fx.chipOn
        case .quiet: return Fx.tile
        case .text, .dangerText: return Color.clear
        }
    }

    var body: some View {
        HStack(spacing: kind == .primary ? 8 : 6) {
            if working {
                FxSpinner()
            } else if let icon {
                FxIcon(icon, kind == .primary ? .m : .s)
            }
            Text(title)
                .font(kind == .primary ? FxFont.title : FxFont.subBold)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
        }
        .foregroundStyle(words)
        .padding(.horizontal, side)
        .frame(maxWidth: wide ? .infinity : nil, minHeight: height)
        .background(Capsule().fill(fill))
        .contentShape(FxTallShape(by: max(0, (Size.touch - height) / 2)))
        .fxDimWhenOff()
    }
}

struct FxButton: View {
    private let title: String
    private let icon: String?
    private let kind: FxButtonKind
    private let wide: Bool
    private let working: Bool
    private let action: () -> Void

    init(_ title: String, icon: String? = nil, kind: FxButtonKind = .primary, wide: Bool = false, working: Bool = false,
         action: @escaping () -> Void) {
        self.title = title
        self.icon = icon
        self.kind = kind
        self.wide = wide
        self.working = working
        self.action = action
    }

    var body: some View {
        Button(action: action) { FxButtonLabel(title, icon: icon, kind: kind, wide: wide, working: working) }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel(title)
            .accessibilityValue(working ? "Working" : "")
    }
}

// MARK: - Chips

/// Filter and style chips.
struct FxChip: View {
    private let title: String
    private let icon: String?
    private let on: Bool
    private let adult: Bool
    private let count: Int?
    private let action: () -> Void

    init(_ title: String, icon: String? = nil, on: Bool = false, adult: Bool = false, count: Int? = nil,
         action: @escaping () -> Void) {
        self.title = title
        self.icon = icon
        self.on = on
        self.adult = adult
        self.count = count
        self.action = action
    }

    private var words: Color { adult ? Fx.adult : on ? Fx.onChip : Fx.text }

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if let icon { FxIcon(icon, .s) }
                Text(title).font(on ? FxFont.subBold : FxFont.sub).lineLimit(1)
                if let count { FxCount(count) }
            }
            .foregroundStyle(words)
            .padding(.horizontal, 15)
            .frame(minHeight: Size.chip)
            .background(Capsule().fill(on ? Fx.chipOn : Fx.raised))
            .overlay(Capsule().strokeBorder(Fx.hairline, lineWidth: 1))
            .contentShape(FxTallShape(by: 4))
            .fxDimWhenOff()
        }
        .buttonStyle(FxPressStyle())
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// Chips inside a card or a sheet.
struct FxWrapChip: View {
    private let title: String
    private let icon: String?
    private let on: Bool
    private let adult: Bool
    private let removable: Bool
    private let action: () -> Void

    init(_ title: String, icon: String? = nil, on: Bool = false, adult: Bool = false, removable: Bool = false,
         action: @escaping () -> Void) {
        self.title = title
        self.icon = icon
        self.on = on
        self.adult = adult
        self.removable = removable
        self.action = action
    }

    private var words: Color { adult ? Fx.adult : on ? Fx.onChip : Fx.text }

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                if let icon { FxIcon(icon, .s) }
                Text(title).font(on ? FxFont.subBold : FxFont.sub).lineLimit(1)
                if removable { FxIcon("xmark", .xs) }
            }
            .foregroundStyle(words)
            .padding(.horizontal, 12)
            .frame(minHeight: Size.wrapChip)
            .background(Capsule().fill(on ? Fx.chipOn : Fx.tile))
            .contentShape(FxTallShape(by: 3))
            .fxDimWhenOff()
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel(removable ? "Remove \(title)" : title)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// One sideways strip of chips, running to the screen's right edge.
struct FxChipRow<Content: View>: View {
    private let content: Content

    init(@ViewBuilder content: () -> Content) { self.content = content() }

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: Space.tight) { content }
                .padding(.vertical, 4)              // the chips' tap areas reach a little past them
                .padding(.trailing, Space.page)
        }
        .padding(.vertical, -4)
        .padding(.trailing, -Space.page)
    }
}

/// Lays chips out left to right, wrapping onto new lines (a plain flow layout).
struct FlowRows: Layout {
    var spacing: CGFloat = 6

    /// A part wider than the row gets the row's width (its text shortens), so it never runs over what is beside it.
    private func fit(_ s: LayoutSubview, in width: CGFloat) -> CGSize {
        let ideal = s.sizeThatFits(.unspecified)
        guard width.isFinite, width > 0, ideal.width > width else { return ideal }
        return s.sizeThatFits(ProposedViewSize(width: width, height: nil))
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? .infinity
        var x: CGFloat = 0, y: CGFloat = 0, line: CGFloat = 0, widest: CGFloat = 0
        for s in subviews {
            let size = fit(s, in: width)
            if x > 0, x + size.width > width { y += line + spacing; x = 0; line = 0 }
            x += size.width + spacing
            line = max(line, size.height)
            widest = max(widest, x - spacing)
        }
        return CGSize(width: proposal.width ?? widest, height: y + line)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, line: CGFloat = 0
        for s in subviews {
            let size = fit(s, in: bounds.width)
            if x > bounds.minX, x + size.width > bounds.maxX { y += line + spacing; x = bounds.minX; line = 0 }
            s.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            line = max(line, size.height)
        }
    }
}

// MARK: - Choosing

struct FxOption<Value: Hashable>: Identifiable {
    let value: Value
    let title: String
    var id: Value { value }

    init(_ value: Value, _ title: String) {
        self.value = value
        self.title = title
    }
}

/// Segments of equal width. `inHeader`: the taller ones under Make's header.
struct FxSegmented<Value: Hashable>: View {
    private let label: String
    private let options: [FxOption<Value>]
    @Binding private var selection: Value
    private let inHeader: Bool

    init(_ label: String, _ options: [FxOption<Value>], selection: Binding<Value>, inHeader: Bool = false) {
        self.label = label
        self.options = options
        self._selection = selection
        self.inHeader = inHeader
    }

    var body: some View {
        HStack(spacing: 0) {
            ForEach(options) { option in segment(option) }
        }
        .padding(inHeader ? 4 : 2)
        .background(Capsule().fill(inHeader ? Fx.raised : Fx.tile))
        .overlay {
            if inHeader { Capsule().strokeBorder(Fx.hairline, lineWidth: 1) }
        }
        .fxDimWhenOff()
        .accessibilityRepresentation {
            Picker(label, selection: $selection) {
                ForEach(options) { option in Text(option.title).tag(option.value) }
            }
            .pickerStyle(.segmented)
        }
    }

    private func segment(_ option: FxOption<Value>) -> some View {
        let on = option.value == selection
        return Button { selection = option.value } label: {
            Text(option.title)
                .font(FxFont.smallBold)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .padding(.horizontal, 4)
                .frame(maxWidth: .infinity, minHeight: inHeader ? Size.headerSegment : Size.segment)
                .foregroundStyle(on ? Fx.onChip : Fx.text2)
                .background(Capsule().fill(on ? Fx.chipOn : Color.clear))
                .contentShape(FxTallShape(by: inHeader ? 4 : 6))
        }
        .buttonStyle(FxPressStyle())
    }
}

/// The switch alone, for a row that has its own words. `label` is for VoiceOver.
struct FxSwitch: View {
    private let label: String
    @Binding private var isOn: Bool
    private let adult: Bool

    init(_ label: String, isOn: Binding<Bool>, adult: Bool = false) {
        self.label = label
        self._isOn = isOn
        self.adult = adult
    }

    var body: some View {
        Button { isOn.toggle() } label: {
            FxSwitchTrack(isOn: isOn, adult: adult).contentShape(FxTallShape(by: 7)).fxDimWhenOff()
        }
        .buttonStyle(FxPressStyle())
        .accessibilityRepresentation { Toggle(label, isOn: $isOn).toggleStyle(.switch) }
    }
}

/// The drawing of the switch. Screens use `FxToggleRow`, `FxSwitch` or `FxToggleStyle`.
struct FxSwitchTrack: View {
    let isOn: Bool
    let adult: Bool

    var body: some View {
        Capsule()
            .fill(isOn ? (adult ? Fx.adult : Fx.accent) : Fx.switchOff)
            .frame(width: 51, height: 31)
            .overlay(alignment: isOn ? .trailing : .leading) {
                Circle().fill(Fx.onBrand).frame(width: 27, height: 27).padding(2)
            }
            .animation(Motion.fast, value: isOn)
            .sensoryFeedback(.selection, trigger: isOn)
    }
}

/// The app's switch, with the toggle's own label in front of it (the label always shows: for a bare switch use `FxSwitch`).
struct FxToggleStyle: ToggleStyle {
    private let adult: Bool

    init(adult: Bool = false) { self.adult = adult }

    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: Space.compact) {
            configuration.label
            Spacer(minLength: 0)
            FxSwitchTrack(isOn: configuration.isOn, adult: adult)
        }
        .contentShape(Rectangle())
        .onTapGesture { configuration.isOn.toggle() }
        .fxDimWhenOff()
        .accessibilityRepresentation {
            Toggle(isOn: configuration.$isOn) { configuration.label }.toggleStyle(.switch)
        }
    }
}

// MARK: - Counts, badges, tiles

struct FxCount: View {
    private let n: Int

    init(_ n: Int) { self.n = n }

    var body: some View {
        Text("\(n)")
            .font(FxFont.tinyBold)
            .monospacedDigit()
            .foregroundStyle(Fx.text2)
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Fx.tile))
    }
}

enum FxBadgeKind { case good, muted, waiting, danger, picture }

struct FxBadge: View {
    private let title: String
    private let icon: String?
    private let kind: FxBadgeKind

    init(_ title: String, icon: String? = nil, _ kind: FxBadgeKind = .muted) {
        self.title = title
        self.icon = icon
        self.kind = kind
    }

    private var fill: Color {
        switch kind {
        case .good: return Fx.workRow
        case .muted, .waiting, .danger: return Fx.tile
        case .picture: return Fx.scrim
        }
    }
    private var words: Color {
        switch kind {
        case .good: return Fx.online
        case .muted: return Fx.text2
        case .waiting: return Fx.pending
        case .danger: return Fx.danger
        case .picture: return Fx.overText
        }
    }

    var body: some View {
        HStack(spacing: 4) {
            if let icon { FxIcon(icon, .xs) }
            Text(title).font(kind == .picture ? FxFont.microBold : FxFont.tinyBold).lineLimit(1)
        }
        .foregroundStyle(words)
        .padding(.horizontal, 6)
        .padding(.vertical, 2)
        .background(RoundedRectangle(cornerRadius: Radius.badge, style: .continuous).fill(fill))
    }
}

/// Make's tiles: a caption over its value.
struct FxTile: View {
    private let caption: String
    private let value: String
    private let on: Bool
    private let adult: Bool

    init(_ caption: String, _ value: String, on: Bool = false, adult: Bool = false) {
        self.caption = caption
        self.value = value
        self.on = on
        self.adult = adult
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(caption).font(FxFont.micro).foregroundStyle(adult ? Fx.adult : Fx.text2)
            Text(value).font(FxFont.smallBold).foregroundStyle(Fx.text)
        }
        .lineLimit(1)
        .minimumScaleFactor(0.8)
        .padding(8)
        .frame(maxWidth: .infinity, minHeight: Size.tile, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(on ? Fx.selected : Fx.tile))
        .overlay {
            RoundedRectangle(cornerRadius: Radius.inner, style: .continuous)
                .strokeBorder(on ? Fx.accent : Color.clear, lineWidth: 1)
        }
        .contentShape(Rectangle())
        .fxDimWhenOff()
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

// MARK: - Fields and boxes

struct FxSearch: View {
    private let prompt: String
    @Binding private var text: String
    private let icon: String
    private let onSubmit: (() -> Void)?

    init(_ prompt: String, text: Binding<String>, icon: String = "magnifyingglass", onSubmit: (() -> Void)? = nil) {
        self.prompt = prompt
        self._text = text
        self.icon = icon
        self.onSubmit = onSubmit
    }

    var body: some View {
        HStack(spacing: 10) {
            FxIcon(icon).foregroundStyle(Fx.text)
            TextField(prompt, text: $text, prompt: Text(prompt).foregroundStyle(Fx.text4))
                .font(FxFont.body)
                .foregroundStyle(Fx.text)
                .tint(Fx.accentText)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .submitLabel(.search)
                .onSubmit { onSubmit?() }
            if !text.isEmpty {
                Button { text = "" } label: {
                    FxIcon("xmark", .xs).foregroundStyle(Fx.text2)
                        .frame(width: 36, height: Size.touch)
                        .contentShape(Rectangle())
                }
                .buttonStyle(FxPressStyle())
                .accessibilityLabel("Clear")
            }
        }
        .padding(.leading, 14)
        .padding(.trailing, text.isEmpty ? 14 : 4)
        .frame(minHeight: Size.search)
        .background(Capsule().fill(Fx.field))
        .overlay(Capsule().strokeBorder(Fx.hairline, lineWidth: 1))
    }
}

/// The box a prompt is written in.
struct FxBox<Content: View>: View {
    private let minHeight: CGFloat
    private let content: Content

    init(minHeight: CGFloat = 74, @ViewBuilder content: () -> Content) {
        self.minHeight = minHeight
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) { content }
            .frame(maxWidth: .infinity, minHeight: max(0, minHeight - 28), alignment: .topLeading)
            .padding(.vertical, 14)
            .padding(.horizontal, 16)
            .background(RoundedRectangle(cornerRadius: Radius.card, style: .continuous).fill(Fx.field))
            .overlay(RoundedRectangle(cornerRadius: Radius.card, style: .continuous).strokeBorder(Fx.hairline, lineWidth: 1))
    }
}

struct FxCard<Content: View>: View {
    private let content: Content

    init(@ViewBuilder content: () -> Content) { self.content = content() }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) { content }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(16)
            .background(RoundedRectangle(cornerRadius: Radius.card, style: .continuous).fill(Fx.card))
            .overlay(RoundedRectangle(cornerRadius: Radius.card, style: .continuous).strokeBorder(Fx.hairline, lineWidth: 1))
    }
}

/// A question or a status with buttons.
struct FxAskCard<Buttons: View>: View {
    private let title: String
    private let value: String?
    private let trailing: Bool
    private let buttons: Buttons

    init(_ title: String, value: String? = nil, trailing: Bool = true, @ViewBuilder buttons: () -> Buttons) {
        self.title = title
        self.value = value
        self.trailing = trailing
        self.buttons = buttons()
    }

    var body: some View {
        FxCard {
            HStack(spacing: 12) {
                Text(title).font(FxFont.title).foregroundStyle(Fx.text)
                Spacer(minLength: 0)
                if let value { Text(value).font(FxFont.sub).foregroundStyle(Fx.text3) }
            }
            .accessibilityElement(children: .combine)
            HStack(spacing: Space.tight) { buttons }
                .frame(maxWidth: .infinity, alignment: trailing ? .trailing : .leading)
                .padding(.top, Space.compact)
        }
    }
}

/// An error: plain words, small buttons under them.
struct FxErrorRow<Buttons: View>: View {
    private let text: String
    private let buttons: Buttons

    init(_ text: String, @ViewBuilder buttons: () -> Buttons) {
        self.text = text
        self.buttons = buttons()
    }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            FxIcon("exclamationmark.circle").foregroundStyle(Fx.errorText).padding(.top, 1)
            VStack(alignment: .leading, spacing: Space.compact) {
                Text(text).font(FxFont.body).foregroundStyle(Fx.text).fixedSize(horizontal: false, vertical: true)
                if Buttons.self != EmptyView.self {
                    HStack(spacing: Space.tight) { buttons }
                }
            }
            Spacer(minLength: 0)
        }
    }
}

extension FxErrorRow where Buttons == EmptyView {
    init(_ text: String) { self.init(text, buttons: { EmptyView() }) }
}

struct FxLoading: View {
    private let title: String

    init(_ title: String = "Loading") { self.title = title }

    var body: some View {
        HStack(spacing: Space.tight) {
            FxSpinner().accessibilityHidden(true)
            Text(title).font(FxFont.sub).foregroundStyle(Fx.text2)
        }
    }
}

/// A locked or empty screen.
struct FxEmpty: View {
    private let title: String
    private let icon: String
    private let button: String?
    private let working: Bool
    private let note: String?
    private let action: () -> Void

    init(_ title: String, icon: String, button: String? = nil, working: Bool = false, note: String? = nil,
         action: @escaping () -> Void = {}) {
        self.title = title
        self.icon = icon
        self.button = button
        self.working = working
        self.note = note
        self.action = action
    }

    var body: some View {
        VStack(spacing: 16) {
            Image(systemName: icon)
                .font(.system(size: 36))
                .frame(height: 40)
                .accessibilityHidden(true)
            Text(title).font(FxFont.body)
            if working {
                FxSpinner().frame(minHeight: Size.primary)
            } else if let button {
                FxButton(button, action: action)
            }
            if let note { Text(note).font(FxFont.small).foregroundStyle(Fx.danger) }
        }
        .foregroundStyle(Fx.text2)
        .multilineTextAlignment(.center)
        .padding(.horizontal, 32)
        .padding(.vertical, 24)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

// MARK: - The quiet line under the header

struct FxToast: Equatable {
    var text: String
    var action: String?

    init(_ text: String, action: String? = nil) {
        self.text = text
        self.action = action
    }
}

private struct FxToastLine: ViewModifier {
    @Binding var toast: FxToast?
    let onAction: () -> Void

    func body(content: Content) -> some View {
        VStack(spacing: 0) {
            content.zIndex(1)
            if let toast { line(toast).transition(.opacity) }
        }
        .fxAnimation(Motion.base, value: toast)
        .task(id: toast) {
            guard let shown = toast else { return }
            AccessibilityNotification.Announcement(shown.text).post()
            try? await Task.sleep(nanoseconds: shown.action == nil ? 3_000_000_000 : 6_000_000_000)
            if !Task.isCancelled, toast == shown { toast = nil }
        }
    }

    private func line(_ shown: FxToast) -> some View {
        HStack(spacing: Space.tight) {
            Text(shown.text).font(FxFont.sub).foregroundStyle(Fx.text2).lineLimit(2)
            Spacer(minLength: 0)
            if let action = shown.action {
                Button {
                    toast = nil
                    onAction()
                } label: {
                    Text(action).font(FxFont.subBold).foregroundStyle(Fx.accentText)
                        .padding(.horizontal, 8)
                        .frame(minHeight: 36)
                        .contentShape(FxTallShape(by: 4))
                }
                .buttonStyle(FxPressStyle())
            }
        }
        .padding(.leading, 4)
        .padding(.horizontal, Space.page)
        .frame(minHeight: 36)
        .padding(.bottom, 8)
        .background {
            LinearGradient(stops: [.init(color: Fx.canvas, location: 0), .init(color: Fx.canvas, location: 0.78),
                                   .init(color: Fx.canvas.opacity(0), location: 1)],
                           startPoint: .top, endPoint: .bottom)
                .padding(.top, -18)                 // behind the header's own fade
                .allowsHitTesting(false)
        }
    }
}

// MARK: - Swipe to delete

/// 11-20: songs are deleted quickly by swiping. The song list is not a List, so this is the iOS
/// gesture by hand: swipe left to show Delete (tap it), or swipe all the way to delete at once. Vertical scrolling
/// is untouched: only a mostly sideways drag moves the row.
private struct FxSwipeToDelete: ViewModifier {
    let title: String
    let enabled: Bool
    let onDelete: () -> Void
    var swiping: Binding<Bool>? = nil        // for a row that must know: true from the first sideways move to just after the finger lifts
    @State private var offset: CGFloat = 0
    @State private var width: CGFloat = 320
    @State private var moving = false
    private let reveal: CGFloat = 88

    func body(content: Content) -> some View {
        ZStack(alignment: .trailing) {
            if offset < 0 {
                Button(role: .destructive) { remove() } label: {
                    FxIcon("trash")
                        .foregroundStyle(Fx.overText)
                        .frame(width: max(reveal, -offset), alignment: .center)
                        .frame(maxHeight: .infinity)
                }
                .buttonStyle(.plain)
                .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.danger))
                .accessibilityLabel("Delete \(title)")
            }
            content
                // 12-25: a swipe is not a tap. The row's own button fired when the finger lifted, so swiping a chat
                // away in History also opened it, which closed History.
                .disabled(moving)
                .offset(x: offset)
                .background(GeometryReader { g in Color.clear.onAppear { width = g.size.width } })
                .simultaneousGesture(
                    DragGesture(minimumDistance: 18)
                        .onChanged { v in
                            guard enabled, abs(v.translation.width) > abs(v.translation.height) * 1.4 else { return }
                            if !moving { moving = true; swiping?.wrappedValue = true }
                            let base: CGFloat = offset <= -reveal + 1 && v.translation.width > 0 ? -reveal : 0
                            offset = min(0, base + v.translation.width)
                        }
                        .onEnded { _ in
                            guard enabled else { return }
                            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { moving = false; swiping?.wrappedValue = false }
                            if offset < -width * 0.6 {
                                remove()
                            } else {
                                withAnimation(Motion.base) { offset = offset < -reveal * 0.5 ? -reveal : 0 }
                            }
                        }
                )
        }
        .accessibilityAction(named: "Delete") { remove() }
    }

    private func remove() {
        withAnimation(Motion.base) { offset = -width }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) {
            onDelete()
            offset = 0
        }
    }
}

extension View {
    /// One quiet line under the header. It goes by itself (3 s, or 6 s with an action), is read out by VoiceOver, and
    /// never blocks taps elsewhere. Put it on the header, inside the header's `safeAreaInset`: the line sits under it.
    func fxToast(_ toast: Binding<FxToast?>, onAction: @escaping () -> Void = {}) -> some View {
        modifier(FxToastLine(toast: toast, onAction: onAction))
    }

    /// Swipe left to delete, for rows that are not in a List.
    func swipeToDelete(_ title: String, enabled: Bool = true, swiping: Binding<Bool>? = nil,
                       _ onDelete: @escaping () -> Void) -> some View {
        modifier(FxSwipeToDelete(title: title, enabled: enabled, onDelete: onDelete, swiping: swiping))
    }
}
