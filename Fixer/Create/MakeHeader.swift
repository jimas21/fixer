import SwiftUI

/// Make's header: the mode's name, Stop All, the Queue and Options, with Picture | Video | Song under them and the
/// quiet line below.
extension CreateScreen {
    var makeHeader: some View {
        ModeHeader(subtitle: desktop.isOn ? "Make" : "Computer Off", menuOpen: $modeMenuOpen) {
            headerButtons
        } below: {
            FxSegmented("Make", [FxOption("picture", "Picture"), FxOption("video", "Video"), FxOption("song", "Song")],
                        selection: $mode, inHeader: true)
        }
        .fxToast($makeToast, onAction: { toastAction() })
        .fxAnimation(Motion.pop, value: showStopAll)
    }

    @ViewBuilder private var headerButtons: some View {
        if showStopAll {
            FxButton("Stop All", kind: .dangerText, action: stopEverything)
                .accessibilityHint("Stops every picture and video this iPhone has running on your computer")
        }
        if desktop.isPaired {
            FxCircleButton("list.bullet", label: "Queue") { showQueue = true }
        }
        FxCircleButton("ellipsis", label: "Options", changed: !optionsChanged.isEmpty) {
            Self.hideKeyboard()
            makePage = .options
        }
    }
}
