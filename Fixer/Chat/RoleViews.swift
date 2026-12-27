import SwiftUI
import UIKit

// How a chat with a character looks: its name at the top, its words in bubbles that arrive one after the other, a
// quiet place where a photo is on its way.

/// The character's face, or the first letter of its name.
struct RoleFace: View {
    let tag: RoleTag
    var size: CGFloat = 44
    @ObservedObject private var store = RoleStore.shared

    private var letter: String { tag.name.trimmingCharacters(in: .whitespacesAndNewlines).first.map { String($0).uppercased() } ?? "" }

    var body: some View {
        ZStack {
            Circle().fill(Fx.tile)
            if let face = store.faces[RoleStore.faceKey(tag)] {
                Image(uiImage: face).resizable().scaledToFill()
            } else {
                Text(verbatim: letter).font(size > 60 ? FxFont.large : FxFont.title).foregroundStyle(Fx.text2)
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
        .task(id: RoleStore.faceKey(tag) + (store.phase == .open ? "+" : "")) { await store.loadFace(tag) }
        .accessibilityHidden(true)
    }
}

/// The chat's header while it is a character's: a tap opens the character's page.
struct RoleHeader: View {
    let tag: RoleTag?                       // nil: the chat is locked
    let away: Bool
    let onBack: () -> Void
    let onOpen: (RoleTag) -> Void

    var body: some View {
        HStack(spacing: Space.tight) {
            FxCircleButton("chevron.left", label: "Back", action: onBack)
            if let tag { who(tag) }
            Spacer(minLength: 0)
        }
        .frame(maxWidth: .infinity, minHeight: Size.touch)
        .padding(.horizontal, Space.page)
        .padding(.top, 2)
        .padding(.bottom, 18)
        .background { FxHeaderFade() }
        .dynamicTypeSize(...DynamicTypeSize.xxLarge)
    }

    private func who(_ tag: RoleTag) -> some View {
        Button {
            UIApplication.dismissKeyboard()
            onOpen(tag)
        } label: {
            HStack(spacing: 10) {
                RoleFace(tag: tag)
                VStack(alignment: .leading, spacing: 0) {
                    Text(verbatim: tag.name).font(FxFont.title).foregroundStyle(Fx.text)
                    if away { Text("Not Connected").font(FxFont.small).foregroundStyle(Fx.text3) }
                }
                .lineLimit(1)
            }
            .padding(.trailing, 8)
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
    }
}

/// How much of a new answer has been shown. nil: all of it.
struct RolePace: Equatable {
    let message: UUID
    var shown: Int
}

/// One message of the character: a bubble for each part, or its photo and nothing else.
struct RoleMessage: View {
    let message: Message
    let conversation: UUID
    let shown: Int?                     // how many parts are out; nil = all
    let writing: Bool                   // its words are still on the way
    let onOpenPhoto: () -> Void
    let onSpeak: (String) -> Void
    @State private var selecting = false

    private var parts: [String] { RoleText.parts(message.text) }

    var body: some View {
        let all = parts
        let out = min(shown ?? all.count, all.count)
        return VStack(alignment: .leading, spacing: 6) {
            if let name = message.image {
                ChatPicture(name: name, conversation: conversation, aspect: message.aspect, tallest: 420, open: onOpenPhoto)
                    .id(name)
            }
            ForEach(Array(all.prefix(out).enumerated()), id: \.offset) { _, part in bubble(part) }
            if (writing && all.isEmpty) || out < all.count { RoleDots() }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .sheet(isPresented: $selecting) { SelectTextSheet(text: message.text) }
    }

    private func bubble(_ part: String) -> some View {
        Text(verbatim: part)
            .font(FxFont.body)
            .foregroundStyle(Fx.text)
            .padding(.horizontal, 16)
            .padding(.vertical, Space.compact)
            .background(RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous).fill(Fx.card))
            .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous))
            .contextMenu {
                Button { Clip.copy(part) } label: { Label("Copy", systemImage: "doc.on.doc") }
                Button { Clip.copy(message.text) } label: { Label("Copy All", systemImage: "doc.on.doc.fill") }
                Button { selecting = true } label: { Label("Select Text", systemImage: "selection.pin.in.out") }
                SpeakItem(message: message.id, words: message.text, speak: onSpeak)
                ShareLink(item: message.text) { Label("Share", systemImage: "square.and.arrow.up") }
            }
            .frame(maxWidth: 318, alignment: .leading)
    }
}

/// Someone is typing.
struct RoleDots: View {
    @Environment(\.accessibilityReduceMotion) private var reduce

    var body: some View {
        TimelineView(.animation(minimumInterval: 0.05, paused: reduce)) { timeline in
            let now = timeline.date.timeIntervalSinceReferenceDate
            HStack(spacing: 5) {
                ForEach(0..<3, id: \.self) { i in
                    Circle().fill(Fx.text3)
                        .frame(width: 7, height: 7)
                        .opacity(reduce ? 0.7 : 0.35 + 0.65 * max(0, sin(now * 5 - Double(i) * 0.9)))
                }
            }
        }
        .padding(.horizontal, 16)
        .frame(height: 40)
        .background(RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous).fill(Fx.card))
        .accessibilityElement()
        .accessibilityLabel("Typing")
    }
}

/// A photo on its way. A tap offers Stop.
struct RolePhotoPlace: View {
    let stop: () -> Void

    var body: some View {
        Menu {
            Button(role: .destructive, action: stop) { Label("Stop", systemImage: "stop") }
        } label: {
            RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.tile)
                .aspectRatio(3 / 4, contentMode: .fit)
                .frame(maxWidth: 315)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Photo on Its Way")
    }
}
