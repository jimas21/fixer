import SwiftUI

/// Settings → Privacy: the lock, erasing, and removing Fixer.
struct PrivacyPage: View {
    @ObservedObject var chat: Chat
    @ObservedObject private var lock = AppLock.shared
    @ObservedObject private var desktop = Desktop.shared
    @EnvironmentObject private var router: AppRouter
    @AppStorage(TidyText.keepSongsKey) private var keepSongs = true    // 11-20: the saved "Keep my songs" setting
    @State private var ask: TidyAsk?

    var body: some View {
        FxPage("Privacy") {
            lockGroup
            eraseGroup
            FxGroup {
                RemoveFixerRow(chat: chat)
            }
        }
        .tidyFlow($ask, chat: chat, onClear: { router.clearedCount += 1 })
    }

    private var lockGroup: some View {
        FxGroup("Lock") {
            FxLinkRow("Face ID", icon: "lock", value: lock.delay.title) { FaceIDPage() }
            FxButtonRow("Lock Now") { lock.lockNow() }
        }
    }

    private var eraseGroup: some View {
        FxGroup("Erase") {
            FxToggleRow("Keep Songs When Erasing", isOn: $keepSongs)
            if desktop.isOn { DeleteMacrosRow() }
            FxButtonRow("Erase Everything", tint: Fx.danger) { ask = .erase }
        }
    }
}

/// How long away before Face ID is asked again.
private struct FaceIDPage: View {
    @ObservedObject private var lock = AppLock.shared
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        FxPage("Face ID") {
            FxGroup("Require Face ID") {
                ForEach(AppLock.Delay.allCases) { delay in
                    FxPickRow(delay.title, on: delay == lock.delay) {
                        lock.delay = delay
                        dismiss()
                    }
                }
            }
            FxGroup {
                FxButtonRow("Lock Now", icon: "lock") { lock.lockNow() }
            }
        }
    }
}

/// Settings → About. The one place the engine's name shows.
struct AboutPage: View {
    var body: some View {
        FxPage("About") {
            FxGroup {
                FxRow("Version", value: SettingsScreen.version)
                FxRow("Engine", value: "Basalt")
            }
        }
    }
}
