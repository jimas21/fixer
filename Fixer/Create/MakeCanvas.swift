import AVFoundation
import SwiftUI
import UIKit

/// The picture card at the top of Make (what is being drawn, else the one being worked on) and the roll of this
/// session's pictures under it.
extension CreateScreen {
    // MARK: the picture at the top

    /// Tap it to open it full screen.
    var composePicture: some View {
        ZStack {
            Fx.tile
            composePictureInner
            composePictureOverlay
        }
        .frame(height: Size.canvas)
        .frame(maxWidth: .infinity)
        .clipShape(RoundedRectangle(cornerRadius: Radius.card, style: .continuous))
    }

    @ViewBuilder var composePictureInner: some View {
        if createRunning, let preview {
            composeFit(preview, badge: false, tap: nil)
        } else if changeRunning, let w = working, store.reviseBaseID == w.id {
            composeFit(store.revisePreview ?? w.image, badge: false, tap: nil)
        } else if let w = working {
            composeFit(w.image, badge: w.videoURL != nil) { viewing = w }
        } else {
            canvasEmpty
        }
    }

    func composeFit(_ image: UIImage, badge: Bool, tap: (() -> Void)?) -> some View {
        Image(uiImage: image)
            .resizable()
            .scaledToFit()
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .overlay(alignment: .bottomTrailing) {
                if tap != nil {
                    FxIcon("arrow.up.left.and.arrow.down.right", .s)
                        .foregroundStyle(Fx.overText)
                        .frame(width: 30, height: 30)
                        .background(Circle().fill(Fx.scrim))
                        .padding(8)
                }
            }
            .contentShape(Rectangle())
            .onTapGesture {
                if focus != nil || keyboard.visible { focus = nil; Self.hideKeyboard() } else { tap?() }
            }
            .accessibilityElement()
            .accessibilityLabel(badge ? "Video, open full screen" : "Picture, open full screen")
            .accessibilityAddTraits(.isButton)
    }

    // MARK: what lies over it

    /// What the computer is doing (with its progress along the bottom edge), a finished video's length, or a note.
    @ViewBuilder var composePictureOverlay: some View {
        if let text = runStatus {
            ZStack(alignment: .bottom) {
                canvasPill {
                    FxSpinner()
                    Text(text).lineLimit(1)
                }
                .padding(.bottom, 10)
                FxProgressBar(runProgress)
            }
            .frame(maxHeight: .infinity, alignment: .bottom)
            .allowsHitTesting(false)
        } else if let note = idleNote {
            canvasNote(note)
                .onTapGesture { noteDismissed = note }
                .accessibilityHint("Tap to dismiss")
        } else if let url = working?.videoURL {
            canvasPill {
                FxIcon("play.fill", .s)
                MakeVideoLength(url: url)
            }
            .padding(.bottom, 10)
            .frame(maxHeight: .infinity, alignment: .bottom)
            .allowsHitTesting(false)
        } else if let note = working?.note {
            canvasNote(note)
                .allowsHitTesting(false)
        }
    }

    private func canvasNote(_ note: String) -> some View {
        canvasPill { Text(note).lineLimit(2) }
            .padding(.horizontal, 48)                // clear of the open button
            .padding(.bottom, 10)
            .frame(maxHeight: .infinity, alignment: .bottom)
    }

    private func canvasPill<C: View>(@ViewBuilder _ content: () -> C) -> some View {
        HStack(spacing: Space.tight) { content() }
            .font(FxFont.smallBold)
            .foregroundStyle(Fx.overText)
            .padding(.horizontal, 12)
            .frame(minHeight: Size.small)
            .background(Capsule().fill(Fx.scrim))
            .contentShape(Capsule())
    }

    // MARK: empty state (inside the picture card)

    var canvasEmpty: some View {
        canvasEmptyContent
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .contentShape(Rectangle())
            .onTapGesture { if focus != nil || keyboard.visible { focus = nil; Self.hideKeyboard() } }
    }

    @ViewBuilder private var canvasEmptyContent: some View {
        if mode == "picture", loading {
            FxLoading()
        } else if mode == "picture", let failed {
            FxEmpty(failed, icon: "exclamationmark.circle", button: "Try Again") { Task { await load() } }
        } else if mode == "picture", recipes.isEmpty {
            FxEmpty("No Picture Models", icon: "photo")
        } else {
            FxEmpty(mode == "video" ? "No Video" : "No Picture", icon: mode == "video" ? "film" : "photo")
        }
    }

    // MARK: the roll

    /// Everything made this session as a strip of thumbnails under the picture, oldest on the left. Tap one to put it
    /// on the canvas; tap the one that is showing to open it full screen. The strip keeps the one on the canvas in the
    /// middle, and ends with a way into the Library.
    var resultsRoll: some View {
        let list = store.results
        let current = working?.id
        return ScrollViewReader { proxy in
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(spacing: Space.tight) {
                    ForEach(Array(list.enumerated()), id: \.element.id) { index, r in
                        rollThumb(r, index: index, count: list.count, on: r.id == current)
                            .id(r.id)
                    }
                    libraryTile
                }
                .padding(.horizontal, 2)
            }
            .frame(height: 48)
            .onChange(of: current) { _, id in
                guard let id else { return }
                withAnimation(Motion.snap) { proxy.scrollTo(id, anchor: .center) }
            }
            .onAppear {
                if let current { proxy.scrollTo(current, anchor: .center) }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Made this session")
    }

    private var libraryTile: some View {
        Button { router.tab = .library } label: {
            FxIcon("photo.stack")
                .foregroundStyle(Fx.text2)
                .frame(width: 40, height: 40)
                .background(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous).fill(Fx.tile))
                .frame(width: Size.touch, height: Size.touch)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("All in Library")
    }

    private func rollThumb(_ r: CreateResult, index: Int, count: Int, on: Bool) -> some View {
        Button {
            if on {
                viewing = r
            } else {
                withAnimation(Motion.snap) { workingID = r.id }
            }
        } label: {
            rollPicture(r, on: on)
        }
        .buttonStyle(.plain)
        .contextMenu { rollMenu(r) }
        .fxAnimation(Motion.pop, value: on)
        .accessibilityLabel("\(r.videoURL != nil ? "Video" : "Picture") \(index + 1) of \(count)")
        .accessibilityHint(on ? "Opens it full screen" : "Shows it on the canvas")
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func rollPicture(_ r: CreateResult, on: Bool) -> some View {
        let side: CGFloat = on ? Size.touch : 40
        return Image(uiImage: r.thumb)
            .resizable()
            .scaledToFill()
            .frame(width: side, height: side)
            .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
            .overlay {
                if r.videoURL != nil { FxIcon("play.fill", .s).foregroundStyle(Fx.overText) }
            }
            .overlay {
                RoundedRectangle(cornerRadius: Radius.inner, style: .continuous)
                    .strokeBorder(on ? Fx.text : Color.clear, lineWidth: 2)
            }
            .opacity(on ? 1 : 0.7)
            .frame(width: Size.touch, height: Size.touch)
            .contentShape(Rectangle())
    }

    @ViewBuilder private func rollMenu(_ r: CreateResult) -> some View {
        if r.videoURL == nil {
            Button { useForVideo(r) } label: { Label("Make Video", systemImage: "film") }
            Button { Clip.copy(r.image) } label: { Label("Copy Picture", systemImage: "doc.on.doc") }
        }
        Button { viewing = r } label: { Label("Open Full Screen", systemImage: "arrow.up.left.and.arrow.down.right") }
        if r.videoURL == nil {
            Button { moreLike(r, strong: false) } label: { Label("More Like This (Subtle)", systemImage: "square.on.square") }
            Button { moreLike(r, strong: true) } label: { Label("More Like This (Strong)", systemImage: "square.on.square.dashed") }
        }
    }
}

/// A finished video's length, read from its file.
private struct MakeVideoLength: View {
    let url: URL
    @State private var seconds: Int?

    var body: some View {
        Text(seconds.map { "\($0) seconds" } ?? "Video")
            .task(id: url) {
                seconds = nil
                guard let length = try? await AVURLAsset(url: url).load(.duration), length.seconds.isFinite else { return }
                seconds = Int(length.seconds.rounded())
            }
    }
}
