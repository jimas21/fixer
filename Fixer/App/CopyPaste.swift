import SwiftUI
import UIKit
import UniformTypeIdentifiers

/// Copying out of Fixer (12-23, the owner: "copy paste of text and images… just don't work right"). What is copied stays
/// on this iPhone (not on his other Apple devices) and is gone after ten minutes.
@MainActor
enum Clip {
    private static var limits: [UIPasteboard.OptionsKey: Any] {
        [.localOnly: true, .expirationDate: Date().addingTimeInterval(600)]
    }

    static func copy(_ text: String) {
        UIPasteboard.general.setItems([[UTType.utf8PlainText.identifier: text]], options: limits)
    }

    /// Encoded off the main thread: a large picture takes a second.
    static func copy(_ image: UIImage) {
        Task {
            let item = await Task.detached(priority: .userInitiated) { () -> (type: String, data: Data)? in
                let alpha = image.cgImage.map { ![.none, .noneSkipLast, .noneSkipFirst].contains($0.alphaInfo) } ?? false
                if alpha { return image.pngData().map { (type: UTType.png.identifier, data: $0) } }
                return image.jpegData(compressionQuality: 0.95).map { (type: UTType.jpeg.identifier, data: $0) }
            }.value
            if let item { UIPasteboard.general.setItems([[item.type: item.data]], options: limits) }
        }
    }
}

/// Whether the clipboard holds a picture that hasn't been pasted here yet. Asking that never reads the picture, so iOS
/// shows no "pasted from" question.
@MainActor
final class ClipboardWatch: ObservableObject {
    static let shared = ClipboardWatch()
    @Published private(set) var hasPicture = false
    private var usedCount = -1

    private init() {
        for name in [UIPasteboard.changedNotification, UIApplication.didBecomeActiveNotification] {
            NotificationCenter.default.addObserver(forName: name, object: nil, queue: .main) { _ in
                MainActor.assumeIsolated { ClipboardWatch.shared.refresh() }
            }
        }
        refresh()
    }

    func refresh() {
        let board = UIPasteboard.general
        let now = board.hasImages && board.changeCount != usedCount
        if now != hasPicture { hasPicture = now }
    }

    /// It was pasted: don't offer the same picture again.
    func used() {
        usedCount = UIPasteboard.general.changeCount
        refresh()
    }
}

/// Apple's own Paste button, for a picture: the tap itself is the permission, so there is no pop-up.
struct PastePictureButton: View {
    let onPicture: (UIImage) -> Void

    var body: some View {
        PasteButton(supportedContentTypes: [.image]) { providers in
            guard let provider = providers.first(where: { $0.canLoadObject(ofClass: UIImage.self) }) else { return }
            _ = provider.loadObject(ofClass: UIImage.self) { object, _ in
                guard let picture = object as? UIImage else { return }
                DispatchQueue.main.async {
                    ClipboardWatch.shared.used()
                    onPicture(picture)
                }
            }
        }
        .labelStyle(.titleAndIcon)
        .buttonBorderShape(.capsule)
        .accessibilityLabel("Paste Picture")
    }
}

/// A message's words on their own page, where any part can be selected and copied: in the chat every paragraph is a
/// separate piece, so a selection could never cross from one to the next.
struct SelectTextSheet: View {
    let text: String
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        FxSheetStack {
            SelectableText(text: text)
                .ignoresSafeArea(edges: .bottom)
                .safeAreaInset(edge: .top, spacing: 0) { head }
                .background(Fx.canvas.ignoresSafeArea())
                .toolbar(.hidden, for: .navigationBar)
        }
    }

    private var head: some View {
        FxHeader("Select Text", leading: .close, onLeading: { dismiss() }) {
            FxCircleButton("doc.on.doc", label: "Copy All") { Clip.copy(text); dismiss() }
        }
    }
}

/// The system's Copy on a selection goes through the same limits.
private final class LimitedTextView: UITextView {
    override func copy(_ sender: Any?) {
        if let range = selectedTextRange, let part = text(in: range), !part.isEmpty { Clip.copy(part) }
    }
}

private struct SelectableText: UIViewRepresentable {
    let text: String

    func makeUIView(context: Context) -> UITextView {
        let v = LimitedTextView()
        v.isEditable = false
        v.isSelectable = true
        v.dataDetectorTypes = [.link]
        v.font = .preferredFont(forTextStyle: .body)
        v.adjustsFontForContentSizeCategory = true
        v.backgroundColor = .clear
        v.textColor = UIColor(Fx.text)
        v.tintColor = UIColor(Fx.accentText)
        v.textContainerInset = UIEdgeInsets(top: 16, left: 14, bottom: 32, right: 14)
        v.text = text
        return v
    }

    func updateUIView(_ v: UITextView, context: Context) {
        if v.text != text { v.text = text }
    }
}
