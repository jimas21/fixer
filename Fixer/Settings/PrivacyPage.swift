import SwiftUI

/// Settings → Privacy: the lock, erasing, and removing Fixer.
struct PrivacyPage: View {
    @ObservedObject var chat: Chat
    @ObservedObject private var lock = AppLock.shared
    @ObservedObject private var desktop = Desktop.shared
    @EnvironmentObject private var router: AppRouter
    @AppStorage(TidyText.keepSongsKey) private var keepSongs = true    // 11-20: the saved "Keep my songs" setting
    @State private var ask: TidyAsk?
    @State private var hasKey = false
    @State private var copied: String?
    @State private var entered: String?
    @State private var entering = false
    @State private var typed = ""

    var body: some View {
        FxPage("Privacy") {
            lockGroup
            recoveryGroup
            eraseGroup
            FxGroup {
                RemoveFixerRow(chat: chat)
            }
        }
        .tidyFlow($ask, chat: chat, onClear: {
            router.clearedCount += 1
            hasKey = false                                 // it goes with the rest
            entered = nil
        })
        .alert("Enter Recovery Code", isPresented: $entering) {
            TextField("Code", text: $typed)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.characters)
            Button("Restore") { restoreKey() }
            Button("Cancel", role: .cancel) { typed = "" }
        } message: {
            if hasKey { Text("Replaces the key on this iPhone. This can’t be undone.") }
        }
        .onAppear { readKey() }
    }

    /// The key to what the computer keeps of the chats: its code to keep elsewhere, or one kept from before.
    @ViewBuilder private var recoveryGroup: some View {
        if hasKey || Desktop.keepsRecords {
            FxGroup {
                if hasKey { FxButtonRow("Copy Recovery Code", value: copied) { copyCode() } }
                FxButtonRow("Enter Recovery Code", value: entered) {
                    typed = ""
                    entering = true
                }
            }
        }
    }

    private func readKey() {
        hasKey = RoomKeys.exists
        copied = RoomKeys.codeCopied ? "Copied" : nil
    }

    private func unlocked() async -> Bool {
        await LibraryStore.shared.unlock()
        switch LibraryStore.shared.state {
        case .unlocked, .unavailable: return true
        case .locked, .unlocking: return false
        }
    }

    private func copyCode() {
        Task {
            guard await unlocked() else { return }
            guard let code = RoomKeys.code() else { copied = "Unavailable"; return }
            Clip.copy(code)
            RoomKeys.codeCopied = true
            copied = "Copied"
        }
    }

    private func restoreKey() {
        let said = typed
        typed = ""
        Task {
            guard await unlocked() else { return }
            guard let key = RoomKeys.key(from: said) else { entered = "Not Valid"; return }
            entered = RoomKeys.replace(with: key) ? "Restored" : "Not Saved"
            readKey()
        }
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
