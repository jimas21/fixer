import SwiftUI

// Rows and the cards they sit on. A row is one line: a title, and at most a value at the right.

private struct FxRowHeightKey: EnvironmentKey { static let defaultValue: CGFloat = Size.row }

extension EnvironmentValues {
    /// How high a row is at least: 52 on a card, 44 straight on a sheet.
    var fxRowHeight: CGFloat {
        get { self[FxRowHeightKey.self] }
        set { self[FxRowHeightKey.self] = newValue }
    }
}

/// Builds a pushed page only when it is opened.
private struct FxLazy<Content: View>: View {
    let make: () -> Content
    var body: some View { make() }
}

/// Rows with a hairline between them.
struct FxDividedRows<Content: View>: View {
    private let content: Content

    init(@ViewBuilder content: () -> Content) { self.content = content() }

    var body: some View {
        VStack(spacing: 0) {
            Group(subviews: content) { rows in
                ForEach(rows) { row in
                    row
                    if row.id != rows.last?.id { Rectangle().fill(Fx.hairline).frame(height: 1) }
                }
            }
        }
    }
}

/// `beside`: words at the right end, over the rows' own `beside` values.
struct FxLabel: View {
    private let title: String
    private let changed: Bool
    private let inset: CGFloat
    private let beside: String?

    init(_ title: String, changed: Bool = false, inset: CGFloat = 16, beside: String? = nil) {
        self.title = title
        self.changed = changed
        self.inset = inset
        self.beside = beside
    }

    var body: some View {
        HStack(spacing: Space.tight) {
            if changed { FxDot(Fx.accent) }
            Text(title).font(FxFont.sub).foregroundStyle(Fx.text3)
            if let beside {
                Spacer(minLength: Space.tight)
                Text(beside).font(FxFont.sub).foregroundStyle(Fx.text3).padding(.trailing, inset)
            }
        }
        .padding(.leading, inset)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityValue(changed ? "Changed" : "")
        .accessibilityAddTraits(.isHeader)
    }
}

/// Rows on one card. Not lazy: up to about 60 rows; longer lists use `LazyVStack` with `FxPlainRow`.
struct FxGroup<Content: View>: View {
    private let label: String?
    private let beside: String?
    private let content: Content

    init(_ label: String? = nil, beside: String? = nil, @ViewBuilder content: () -> Content) {
        self.label = label
        self.beside = beside
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            if let label { FxLabel(label, beside: beside) }
            FxDividedRows { content }
                .padding(.horizontal, 16)
                .background(RoundedRectangle(cornerRadius: Radius.card, style: .continuous).fill(Fx.card))
                .clipShape(RoundedRectangle(cornerRadius: Radius.card, style: .continuous))
                .overlay {
                    RoundedRectangle(cornerRadius: Radius.card, style: .continuous).strokeBorder(Fx.hairline, lineWidth: 1)
                        .allowsHitTesting(false)
                }
        }
        .padding(.top, label == nil ? Space.gap : Space.group)
    }
}

/// The row: icon, title, value, whatever comes last, chevron.
struct FxRow<Trailing: View>: View {
    private let title: String
    private let icon: String?
    private let value: String?
    private let tint: Color
    private let changed: Bool
    private let chevron: Bool
    private let dot: Color?
    private let trailing: Trailing
    @Environment(\.fxRowHeight) private var height

    init(_ title: String, icon: String? = nil, value: String? = nil, tint: Color = Fx.text, changed: Bool = false,
         chevron: Bool = false, dot: Color? = nil, @ViewBuilder trailing: () -> Trailing) {
        self.title = title
        self.icon = icon
        self.value = value
        self.tint = tint
        self.changed = changed
        self.chevron = chevron
        self.dot = dot
        self.trailing = trailing()
    }

    var body: some View {
        HStack(spacing: Space.gap) {
            if let dot {
                FxDot(dot).frame(width: 20)
            } else if let icon {
                FxIcon(icon).foregroundStyle(tint == Fx.text ? Fx.text2 : tint)
            }
            words
            Spacer(minLength: 0)
            if let value {
                Text(value).font(FxFont.body).foregroundStyle(Fx.text3).lineLimit(1)
            }
            trailing
            if chevron { FxIcon("chevron.right", .s).foregroundStyle(Fx.offDot) }
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: height, alignment: .leading)
        .contentShape(Rectangle())
        .fxDimWhenOff()
        .accessibilityElement(children: Trailing.self == EmptyView.self ? .combine : .contain)
        .accessibilityHint(changed ? "Changed" : "")
    }

    private var words: some View {
        HStack(spacing: Space.tight) {
            if changed { FxDot(Fx.accent) }
            Text(title)
                .font(FxFont.body)
                .foregroundStyle(tint)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

extension FxRow where Trailing == EmptyView {
    init(_ title: String, icon: String? = nil, value: String? = nil, tint: Color = Fx.text, changed: Bool = false,
         chevron: Bool = false, dot: Color? = nil) {
        self.init(title, icon: icon, value: value, tint: tint, changed: changed, chevron: chevron, dot: dot,
                  trailing: { EmptyView() })
    }
}

/// Pushes a page. Needs a navigation stack around it (a tab's own, or an `FxSheetStack`).
struct FxLinkRow<Destination: View>: View {
    private let title: String
    private let icon: String?
    private let value: String?
    private let destination: () -> Destination

    init(_ title: String, icon: String? = nil, value: String? = nil, @ViewBuilder destination: @escaping () -> Destination) {
        self.title = title
        self.icon = icon
        self.value = value
        self.destination = destination
    }

    var body: some View {
        NavigationLink {
            FxLazy(make: destination)
        } label: {
            FxRow(title, icon: icon, value: value, chevron: true)
        }
        .buttonStyle(FxPressStyle())
    }
}

/// Does something. `chevron`: it opens something.
struct FxButtonRow: View {
    private let title: String
    private let icon: String?
    private let value: String?
    private let tint: Color
    private let chevron: Bool
    private let working: Bool
    private let action: () -> Void

    init(_ title: String, icon: String? = nil, value: String? = nil, tint: Color = Fx.text, chevron: Bool = false,
         working: Bool = false, action: @escaping () -> Void) {
        self.title = title
        self.icon = icon
        self.value = value
        self.tint = tint
        self.chevron = chevron
        self.working = working
        self.action = action
    }

    var body: some View {
        Button { if !working { action() } } label: {
            FxRow(title, icon: icon, value: value, tint: tint, chevron: chevron && !working) {
                if working { FxSpinner() }
            }
        }
        .buttonStyle(FxPressStyle())
        .accessibilityElement(children: .combine)
    }
}

struct FxToggleRow: View {
    private let title: String
    private let icon: String?
    @Binding private var isOn: Bool
    private let adult: Bool
    private let changed: Bool
    private let dot: Color?

    init(_ title: String, icon: String? = nil, isOn: Binding<Bool>, adult: Bool = false, changed: Bool = false,
         dot: Color? = nil) {
        self.title = title
        self.icon = icon
        self._isOn = isOn
        self.adult = adult
        self.changed = changed
        self.dot = dot
    }

    var body: some View {
        FxRow(title, icon: icon, changed: changed, dot: dot) { FxSwitchTrack(isOn: isOn, adult: adult) }
            .onTapGesture { isOn.toggle() }
            .accessibilityRepresentation { Toggle(title, isOn: $isOn).toggleStyle(.switch) }
    }
}

/// One of several choices, with a tick on the current one.
struct FxPickRow: View {
    private let title: String
    private let icon: String?
    private let on: Bool
    private let tint: Color
    private let action: () -> Void

    init(_ title: String, icon: String? = nil, on: Bool, tint: Color = Fx.text, action: @escaping () -> Void) {
        self.title = title
        self.icon = icon
        self.on = on
        self.tint = tint
        self.action = action
    }

    var body: some View {
        Button(action: action) {
            FxRow(title, icon: icon, tint: tint) {
                if on { FxIcon("checkmark").foregroundStyle(Fx.accent) }
            }
        }
        .buttonStyle(FxPressStyle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// Pushes a page of choices; the row shows the current one. Needs a navigation stack around it.
struct FxChoiceRow<Value: Hashable>: View {
    private let title: String
    private let icon: String?
    private let options: [FxOption<Value>]
    @Binding private var selection: Value

    init(_ title: String, icon: String? = nil, options: [FxOption<Value>], selection: Binding<Value>) {
        self.title = title
        self.icon = icon
        self.options = options
        self._selection = selection
    }

    private var current: String? { options.first(where: { $0.value == selection })?.title }

    var body: some View {
        FxLinkRow(title, icon: icon, value: current) {
            FxChoicePage(title: title, options: options, selection: $selection)
        }
    }
}

private struct FxChoicePage<Value: Hashable>: View {
    let title: String
    let options: [FxOption<Value>]
    @Binding var selection: Value
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        FxPage(title) {
            FxGroup {
                ForEach(options) { option in
                    FxPickRow(option.title, on: option.value == selection) {
                        selection = option.value
                        dismiss()
                    }
                }
            }
        }
    }
}

/// The recommended value, in a column of its own at the right end of a row. Empty: nothing is recommended.
struct FxRecommended: View {
    private let value: String

    init(_ value: String) { self.value = value }

    var body: some View {
        Text(value)
            .font(FxFont.body)
            .foregroundStyle(Fx.text4)
            .lineLimit(1)
            .frame(minWidth: 64, alignment: .trailing)
            .accessibilityLabel("Recommended \(value)")
            .accessibilityHidden(value.isEmpty)
    }
}

/// A number: a tap opens a slider under it. `recommended`: shown beside it ("" keeps the column's place).
struct FxNumberRow: View {
    private let title: String
    @Binding private var value: Double
    private let range: ClosedRange<Double>
    private let step: Double
    private let recommended: String?
    private let show: (Double) -> String
    private let onReset: (() -> Void)?
    private let onEnd: () -> Void
    @State private var open = false

    init(_ title: String, value: Binding<Double>, in range: ClosedRange<Double>, step: Double, recommended: String? = nil,
         show: @escaping (Double) -> String, onReset: (() -> Void)? = nil, onEnd: @escaping () -> Void = {}) {
        self.title = title
        self._value = value
        self.range = range
        self.step = step
        self.recommended = recommended
        self.show = show
        self.onReset = onReset
        self.onEnd = onEnd
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                Button { open.toggle() } label: { FxRow(title, value: show(value)) }
                    .buttonStyle(FxPressStyle())
                    .accessibilityHint(open ? "Closes the slider" : "Opens the slider")
                if let onReset { reset(onReset) }
                if let recommended { FxRecommended(recommended).padding(.leading, Space.gap) }
            }
            if open { slider.transition(.opacity) }
        }
        .fxAnimation(Motion.base, value: open)
    }

    private func reset(_ run: @escaping () -> Void) -> some View {
        Button(action: run) {
            FxIcon("arrow.uturn.backward", .s).foregroundStyle(Fx.accentText).iconButton()
        }
        .buttonStyle(FxPressStyle())
        .padding(.trailing, -12)
        .accessibilityLabel("Reset \(title)")
    }

    private var slider: some View {
        Slider(value: $value, in: range, step: step, onEditingChanged: { editing in if !editing { onEnd() } })
            .tint(Fx.accent)
            .padding(.bottom, 10)
            .accessibilityLabel(title)
            .accessibilityValue(show(value))
    }
}

struct FxFieldRow: View {
    private let prompt: String
    @Binding private var text: String
    private let secure: Bool
    private let lines: ClosedRange<Int>
    private let onSubmit: (() -> Void)?
    @Environment(\.fxRowHeight) private var height

    init(_ prompt: String, text: Binding<String>, secure: Bool = false, lines: ClosedRange<Int> = 1...1,
         onSubmit: (() -> Void)? = nil) {
        self.prompt = prompt
        self._text = text
        self.secure = secure
        self.lines = lines
        self.onSubmit = onSubmit
    }

    private var hint: Text { Text(prompt).foregroundStyle(Fx.text4) }

    var body: some View {
        field
            .font(FxFont.body)
            .foregroundStyle(Fx.text)
            .tint(Fx.accentText)
            .onSubmit { onSubmit?() }
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: height, alignment: .leading)
            .contentShape(Rectangle())
    }

    @ViewBuilder private var field: some View {
        if secure {
            SecureField(prompt, text: $text, prompt: hint)
        } else if lines.upperBound > 1 {
            TextField(prompt, text: $text, prompt: hint, axis: .vertical).lineLimit(lines)
        } else {
            TextField(prompt, text: $text, prompt: hint)
        }
    }
}

/// A row straight on the canvas, with a hairline below. `detail` is content only (a chat's last message).
struct FxPlainRow<Leading: View, Trailing: View>: View {
    private let title: String
    private let detail: String?
    private let picked: Bool
    private let leading: Leading
    private let trailing: Trailing

    init(_ title: String, detail: String? = nil, picked: Bool = false, @ViewBuilder leading: () -> Leading,
         @ViewBuilder trailing: () -> Trailing) {
        self.title = title
        self.detail = detail
        self.picked = picked
        self.leading = leading()
        self.trailing = trailing()
    }

    var body: some View {
        HStack(spacing: Space.gap) {
            leading.foregroundStyle(Fx.text2)
            words
            Spacer(minLength: 0)
            trailing
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: Size.plainRow, alignment: .leading)
        .background {
            if picked {
                RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.selected).padding(.horizontal, -10)
            }
        }
        .overlay(alignment: .bottom) {
            if !picked { Rectangle().fill(Fx.hairline).frame(height: 1) }
        }
        .contentShape(Rectangle())
        .fxDimWhenOff()
        .accessibilityAddTraits(picked ? .isSelected : [])
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(title).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(detail == nil ? 2 : 1)
            if let detail { Text(detail).font(FxFont.small).foregroundStyle(Fx.text3).lineLimit(1) }
        }
        .multilineTextAlignment(.leading)
    }
}
