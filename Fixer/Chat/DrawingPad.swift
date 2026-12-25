import SwiftUI
import UIKit
import PencilKit

/// "Drawing" in the + menu: a white page, a finger or a Pencil, and the result joins the message's photos. Closing
/// gives nothing. The presenter closes it.
struct DrawingPad: View {
    let onDone: (UIImage?) -> Void
    @State private var canvas = PKCanvasView()
    @State private var empty = true

    var body: some View {
        VStack(spacing: 0) {
            FxHeader("Drawing", leading: .close, onLeading: { onDone(nil) }) {
                FxCircleButton("arrow.uturn.backward", label: "Undo") { canvas.undoManager?.undo() }
                FxCircleButton("checkmark", label: "Done") { onDone(picture()) }
                    .disabled(empty)
            }
            HStack {
                Spacer(minLength: 0)
                FxButton("Clear", kind: .quiet) { canvas.drawing = PKDrawing() }
                    .disabled(empty)
            }
            .padding(.horizontal, Space.page)
            .padding(.bottom, Space.tight)
            DrawingCanvas(canvas: canvas, empty: $empty)
        }
        .background(Fx.canvas.ignoresSafeArea())
    }

    /// The drawing with a little room around it, on white, the same in light and dark.
    private func picture() -> UIImage? {
        let drawing = canvas.drawing
        guard !drawing.bounds.isEmpty else { return nil }
        let area = drawing.bounds.insetBy(dx: -24, dy: -24)
        var ink = UIImage()
        UITraitCollection(userInterfaceStyle: .light).performAsCurrent {
            ink = drawing.image(from: area, scale: 2)
        }
        let format = UIGraphicsImageRendererFormat.default()
        format.scale = 2
        format.opaque = true
        return UIGraphicsImageRenderer(size: area.size, format: format).image { context in
            UIColor.white.setFill()
            context.fill(CGRect(origin: .zero, size: area.size))
            ink.draw(in: CGRect(origin: .zero, size: area.size))
        }
    }
}

/// Apple's drawing surface with its tool picker.
private struct DrawingCanvas: UIViewRepresentable {
    let canvas: PKCanvasView
    @Binding var empty: Bool

    func makeCoordinator() -> Coordinator { Coordinator(empty: $empty) }

    func makeUIView(context: Context) -> PKCanvasView {
        canvas.drawingPolicy = .anyInput
        canvas.backgroundColor = .white
        canvas.isOpaque = true
        canvas.overrideUserInterfaceStyle = .light
        canvas.delegate = context.coordinator
        context.coordinator.picker.setVisible(true, forFirstResponder: canvas)
        context.coordinator.picker.addObserver(canvas)
        let surface = canvas
        DispatchQueue.main.async { _ = surface.becomeFirstResponder() }      // once it is in the window
        return canvas
    }

    func updateUIView(_ uiView: PKCanvasView, context: Context) {}

    final class Coordinator: NSObject, PKCanvasViewDelegate {
        let picker = PKToolPicker()                  // kept here: the picker goes when nothing holds it
        private let empty: Binding<Bool>
        init(empty: Binding<Bool>) { self.empty = empty }

        func canvasViewDrawingDidChange(_ canvasView: PKCanvasView) {
            let now = canvasView.drawing.bounds.isEmpty
            let empty = self.empty
            DispatchQueue.main.async { if empty.wrappedValue != now { empty.wrappedValue = now } }
        }
    }
}
