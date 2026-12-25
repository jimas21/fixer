import SwiftUI
import UIKit
import VisionKit

/// Apple's document camera, for "Scan Document" in the + menu: the pages come back as photos of the message. Cancel
/// and a failure give none. The presenter closes it.
struct DocumentScanner: UIViewControllerRepresentable {
    let onDone: ([UIImage]) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(onDone: onDone) }

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let camera = VNDocumentCameraViewController()
        camera.delegate = context.coordinator
        return camera
    }

    func updateUIViewController(_ uiViewController: VNDocumentCameraViewController, context: Context) {}

    final class Coordinator: NSObject, VNDocumentCameraViewControllerDelegate {
        let onDone: ([UIImage]) -> Void
        init(onDone: @escaping ([UIImage]) -> Void) { self.onDone = onDone }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController,
                                          didFinishWith scan: VNDocumentCameraScan) {
            let count = min(scan.pageCount, QuietComposer.maxPhotos)       // one message holds no more
            onDone((0..<count).map { ImageKit.upright(scan.imageOfPage(at: $0)) })
        }

        func documentCameraViewControllerDidCancel(_ controller: VNDocumentCameraViewController) {
            onDone([])
        }

        func documentCameraViewController(_ controller: VNDocumentCameraViewController, didFailWithError error: Error) {
            onDone([])
        }
    }
}
