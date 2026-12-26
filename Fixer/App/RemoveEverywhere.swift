import Security
import SwiftUI

/// 11-20 (the owner: "a convenient way to delete both ends when we don't want it anymore"). "Remove Fixer everywhere":
/// the computer uninstalls Fixer Desktop completely (nothing kept), then this iPhone wipes everything Fixer holds:
/// chats, pictures, videos, songs, the Library, downloaded models, settings, the pairing and its keys. iOS lets no
/// app delete itself, so it ends by saying how to remove the icon (TestFlight puts it back).
enum AppWipe {
    /// Everything in the app's own folders, its keychain items and its settings.
    static func everything() {
        SecretPrefs.forget()
        SealedFiles.forgetAll()                    // every key held in memory, and the decrypted temporary copies
        let jar = HTTPCookieStorage.shared
        for cookie in jar.cookies ?? [] { jar.deleteCookie(cookie) }
        let fm = FileManager.default
        for library in fm.urls(for: .libraryDirectory, in: .userDomainMask) {
            for name in ["Cookies", "HTTPStorages"] {
                try? fm.removeItem(at: library.appendingPathComponent(name, isDirectory: true))
            }
        }
        var dirs = [fm.temporaryDirectory]
        for d in [FileManager.SearchPathDirectory.documentDirectory, .applicationSupportDirectory, .cachesDirectory] {
            dirs += fm.urls(for: d, in: .userDomainMask)
        }
        for dir in dirs {
            for item in (try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)) ?? [] {
                try? fm.removeItem(at: item)
            }
        }
        for c in [kSecClassGenericPassword, kSecClassInternetPassword, kSecClassKey, kSecClassCertificate, kSecClassIdentity] {
            SecItemDelete([kSecClass as String: c] as CFDictionary)
        }
        if let id = Bundle.main.bundleIdentifier { UserDefaults.standard.removePersistentDomain(forName: id) }
        UserDefaults.standard.synchronize()
    }
}

struct RemoveFixerRow: View {
    @ObservedObject var chat: Chat
    @State private var asking = false
    @State private var running = false

    var body: some View {
        FxButtonRow("Remove Fixer", tint: Fx.danger) { asking = true }
            .confirmationDialog("Remove Fixer from this iPhone and your computer?", isPresented: $asking,
                                titleVisibility: .visible) {
                Button("Remove Everything", role: .destructive) { running = true }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("Fixer Desktop is uninstalled and everything on both is deleted for good.")
            }
            .fullScreenCover(isPresented: $running) { RemoveEverywhereView(chat: chat) }
    }
}

struct RemoveEverywhereView: View {
    @ObservedObject var chat: Chat
    @State private var pcLine = "Removing From Computer…"
    @State private var pcHelp: String?               // how to remove it by hand, when the computer didn't do it
    @State private var pcDone = false
    @State private var phoneDone = false

    var body: some View {
        ScrollView {
            VStack(spacing: Space.gap) {
                FxCard {
                    VStack(alignment: .leading, spacing: Space.compact) {
                        row(pcDone, pcHelp != nil, pcLine)
                        if let pcHelp {
                            Text(pcHelp).font(FxFont.small).foregroundStyle(Fx.text2).textSelection(.enabled)
                        }
                        row(phoneDone, false, phoneDone ? "This iPhone Wiped" : "Wiping This iPhone…")
                    }
                }
                if phoneDone { lastStep }
            }
            .padding(Space.page)
            .frame(maxWidth: 680)
            .frame(maxWidth: .infinity)
        }
        .defaultScrollAnchor(.center)
        .background(Fx.canvas.ignoresSafeArea())
        .interactiveDismissDisabled()
        .task { await run() }
    }

    /// iOS lets no app delete itself, so the icon is his to remove.
    private var lastStep: some View {
        FxCard {
            VStack(alignment: .leading, spacing: Space.tight) {
                Text("Remove the App").font(FxFont.title).foregroundStyle(Fx.text)
                Group {
                    Text("Hold the Fixer Icon on the Home Screen")
                    Text("Tap Remove App, Then Delete App")
                }
                .font(FxFont.body)
                .foregroundStyle(Fx.text)
                Text("To Return: TestFlight, Fixer Desktop Installer, Pair")
                    .font(FxFont.small)
                    .foregroundStyle(Fx.text3)
            }
        }
    }

    private func row(_ done: Bool, _ warning: Bool, _ text: String) -> some View {
        HStack(alignment: .top, spacing: Space.compact) {
            if !done {
                FxSpinner().padding(.top, 2)
            } else if warning {
                FxIcon("exclamationmark.circle.fill").foregroundStyle(Fx.pending)
            } else {
                FxIcon("checkmark.circle.fill").foregroundStyle(Fx.online)
            }
            Text(text).font(FxFont.body).foregroundStyle(Fx.text).fixedSize(horizontal: false, vertical: true)
        }
    }

    private func run() async {
        if Desktop.shared.isPaired {
            switch await Desktop.shared.removeFromComputer() {
            case .removing: pcLine = "Computer Removing Fixer Desktop"
            case .unreachable:
                pcLine = "Computer Not Reached"
                pcHelp = "On the computer, run C:\\FixerDesktop\\uninstall.ps1 with PowerShell."
            case .failed(let why):
                pcLine = "Computer: \(why)"
                pcHelp = "On the computer, run C:\\FixerDesktop\\uninstall.ps1 with PowerShell."
            }
        } else {
            pcLine = "No Computer Paired"
        }
        pcDone = true
        SongPlayer.shared.stop()
        SongStore.shared.cancelAll()
        chat.wipeSession()
        CreateStore.shared.clear()
        History.deleteAll()
        Brain.shared.forget()
        Desktop.shared.unpair()
        await LibraryStore.shared.flush()          // a picture still being sealed would write its files and keys after the wipe
        AppWipe.everything()
        try? await Task.sleep(nanoseconds: 400_000_000)
        await LibraryStore.shared.flush()
        AppWipe.everything()                       // once more, in case a save finished meanwhile
        phoneDone = true
    }
}
