import SwiftUI
import UIKit
import VisionKit

/// The rows of the + menu. A row shows only when it can do something here.
private struct PlusMenuRows: View {
    let onCamera: () -> Void
    let onScanDocument: () -> Void
    let onPhotos: () -> Void
    let onFiles: () -> Void
    let onDrawing: () -> Void
    let onPaste: (UIImage) -> Void
    let onScanVideo: () -> Void
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var clip = ClipboardWatch.shared

    var body: some View {
        if UIImagePickerController.isSourceTypeAvailable(.camera) {
            FxMenuRow("Camera", icon: "camera", action: onCamera)
        }
        if VNDocumentCameraViewController.isSupported {
            FxMenuRow("Scan Document", icon: "doc.viewfinder", action: onScanDocument)
        }
        FxMenuRow("Photos", icon: "photo", action: onPhotos)
        if desktop.isOn {
            FxMenuRow("Files", icon: "folder", action: onFiles)
        }
        FxMenuRow("Drawing", icon: "pencil", action: onDrawing)
        if clip.hasPicture {
            FxMenuRow("Paste Picture", icon: "doc.on.clipboard") {
                if let picture = UIPasteboard.general.image {
                    onPaste(ImageKit.upright(picture))
                    ClipboardWatch.shared.used()
                }
            }
        }
        if desktop.isOn {
            FxMenuRow("Scan Video", icon: "film", action: onScanVideo)
        }
    }
}

extension View {
    /// The + menu, on the chat screen's root view. `bottom`: from the bottom safe edge to just above the message bar.
    func plusMenu(isPresented: Binding<Bool>, bottom: CGFloat, onCamera: @escaping () -> Void,
                  onScanDocument: @escaping () -> Void, onPhotos: @escaping () -> Void, onFiles: @escaping () -> Void,
                  onDrawing: @escaping () -> Void, onPaste: @escaping (UIImage) -> Void,
                  onScanVideo: @escaping () -> Void) -> some View {
        fxMenu(isPresented: isPresented, alignment: .bottomLeading,
               insets: EdgeInsets(top: 0, leading: Space.page, bottom: bottom, trailing: 0), width: 304) {
            PlusMenuRows(onCamera: onCamera, onScanDocument: onScanDocument, onPhotos: onPhotos, onFiles: onFiles,
                         onDrawing: onDrawing, onPaste: onPaste, onScanVideo: onScanVideo)
        }
    }
}
