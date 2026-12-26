import SwiftUI

/// One piece of computer work this chat started, drawn as a card about the size of the picture it will become:
/// the live preview (or the photo being changed), what it is doing, the line, and Stop for this job.
struct JobCard: View {
    let job: Chat.Job
    let stop: () -> Void
    let showLine: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var sweep = false

    private var shown: UIImage? { job.preview ?? job.base }

    /// Width over height of the picture's place: the picture's own, kept from getting very tall or very low.
    private var ratio: CGFloat {
        guard let shown, shown.size.width > 0, shown.size.height > 0 else { return 1.6 }
        return min(2.2, max(0.86, shown.size.width / shown.size.height))
    }

    var body: some View {
        VStack(spacing: 0) {
            if !job.sound {
                Color.clear
                    .aspectRatio(ratio, contentMode: .fit)
                    .overlay { picture }
                    .clipped()
            }
            if let p = job.progress { FxProgressBar(p) }
            line
        }
        .background(Fx.card)
        .clipShape(RoundedRectangle(cornerRadius: Radius.card, style: .continuous))
        .overlay {
            RoundedRectangle(cornerRadius: Radius.card, style: .continuous).strokeBorder(Fx.hairline, lineWidth: 1)
                .allowsHitTesting(false)
        }
        .transition(.opacity)
        .accessibilityElement(children: .contain)
    }

    private var line: some View {
        HStack(spacing: Space.tight) {
            VStack(alignment: .leading, spacing: 0) {
                Text(job.title).font(FxFont.subBold).foregroundStyle(Fx.text).lineLimit(1)
                Text(job.status).font(FxFont.small).foregroundStyle(Fx.text2).lineLimit(2)
            }
            Spacer(minLength: 0)
            Button(action: showLine) {
                FxIcon("list.bullet").foregroundStyle(Fx.text2).iconButton()
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel("Queue")
            FxButton("Stop", icon: "stop.fill", kind: .small, action: stop)
        }
        .padding(.leading, 16)
        .padding(.trailing, Space.compact)
        .padding(.vertical, 10)
    }

    @ViewBuilder private var picture: some View {
        if let preview = job.preview {
            Image(uiImage: preview).resizable().scaledToFill()
        } else if let base = job.base {
            Image(uiImage: base).resizable().scaledToFill()
                .overlay(Fx.scrim)
                .overlay { highlightBand }
        } else {
            ZStack {
                Fx.tile
                FxIcon("photo", .l).foregroundStyle(Fx.text2)
            }
            .overlay { highlightBand }
        }
    }

    /// A soft band that slides down the picture while it waits. Still under Reduce Motion.
    private var highlightBand: some View {
        GeometryReader { geo in
            LinearGradient(colors: [.clear, Fx.overText.opacity(0.10), .clear], startPoint: .top, endPoint: .bottom)
                .frame(height: 44)
                .offset(y: sweep ? geo.size.height : -44)
                .onAppear {
                    guard !reduceMotion else { return }
                    withAnimation(.linear(duration: 1.6).repeatForever(autoreverses: false)) { sweep = true }
                }
        }
        .allowsHitTesting(false)
    }
}
