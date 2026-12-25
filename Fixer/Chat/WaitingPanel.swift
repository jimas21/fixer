import SwiftUI

/// The messages waiting their turn, above the message bar: how many, then one line each, with a pencil that takes the
/// words back into the bar and an x that drops them. After a Stop they wait for Send All.
struct WaitingPanel: View {
    @ObservedObject var chat: Chat
    /// The pencil only works while the bar is empty: it would write over what is there.
    let canEdit: Bool
    let onEdit: (UUID) -> Void

    private var line: [WaitingMessage] { chat.waitingHere }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            head
            if line.count > 3 {
                ScrollView { rows }.frame(height: Size.touch * 3)
            } else {
                rows
            }
        }
        .padding(.leading, Space.page)
        .padding(.trailing, 6)
        .padding(.top, Space.tight)
        .padding(.bottom, 6)
        .background(RoundedRectangle(cornerRadius: Radius.panel, style: .continuous).fill(Fx.card))
        .overlay {
            RoundedRectangle(cornerRadius: Radius.panel, style: .continuous).strokeBorder(Fx.hairline, lineWidth: 1)
                .allowsHitTesting(false)
        }
    }

    private var head: some View {
        HStack(spacing: Space.tight) {
            Text("\(line.count) waiting").font(FxFont.small).foregroundStyle(Fx.text3)
            Spacer(minLength: 0)
            if chat.isHeld {
                FxButton("Send All", kind: .small) { chat.sendAllWaiting() }
            }
        }
        .frame(minHeight: Size.small)
        .padding(.trailing, Space.half)
    }

    private var rows: some View {
        VStack(spacing: 0) {
            ForEach(Array(line.enumerated()), id: \.element.id) { i, message in
                if i > 0 { Rectangle().fill(Fx.hairline).frame(height: 1) }
                row(i + 1, message)
            }
        }
    }

    private func row(_ number: Int, _ message: WaitingMessage) -> some View {
        HStack(spacing: Space.tight) {
            Text("\(number). \(message.text)")
                .font(FxFont.sub)
                .foregroundStyle(Fx.text)
                .lineLimit(1)
            Spacer(minLength: 0)
            if !message.photos.isEmpty { count("photo", message.photos.count, "Photos") }
            if !message.files.isEmpty { count("doc", message.files.count, "Files") }
            button("pencil", "Edit message \(number)") { onEdit(message.id) }
                .disabled(!canEdit)
            button("xmark", "Remove message \(number)") { chat.removeWaiting(message.id) }
        }
        .frame(minHeight: Size.touch)
    }

    private func count(_ icon: String, _ n: Int, _ name: String) -> some View {
        HStack(spacing: Space.half) {
            FxIcon(icon, .s)
            Text("\(n)").font(FxFont.tiny)
        }
        .foregroundStyle(Fx.text3)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(name): \(n)")
    }

    private func button(_ icon: String, _ label: String, _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            FxIcon(icon, .s)
                .foregroundStyle(Fx.text2)
                .iconButton()
                .fxDimWhenOff()
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel(label)
    }
}
