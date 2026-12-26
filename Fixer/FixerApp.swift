import SwiftUI

@main
struct FixerApp: App {
    @Environment(\.scenePhase) private var phase

    @State private var pendingLink: PCLink?

    init() {
        Privacy.forgetOldInstallKey()
        SecretPrefs.adopt(["rules.instructions", "modes.adult", "modes.lastAdult", "make.offTriggers"])   // out of the plain settings
        RemoteConfig.tidy()
        Privacy.excludeFromBackup()
        LibraryVault.sweepOrphans()               // half-saved Library files nobody can read; before any save starts
        SealedFiles.removeTempCopies()            // decrypted copies a player needed; none may outlive the app run
        // Seals what an older build left in the clear (conversations, their pictures and videos). Never deletes.
        Task.detached(priority: .utility) { History.sealLegacy() }
        Task.detached(priority: .utility) { ModelStore.removeOldChatModel() }
        AudioFocus.mix()                          // 11-20: never silence the music or podcast already playing
        _ = Modes.shared                          // the mode, and with it the 18+ flag, before any screen reads it
    }

    var body: some Scene {
        WindowGroup {
            RootTabs()
                .onOpenURL { url in
                    // fixer://pair?... from the QR code pair.py shows on the PC. Asked first: a link from anywhere
                    // else must never quietly re-pair this phone.
                    if let link = PCLink.from(url: url) { pendingLink = link }
                }
                .alert("Connect to Computer?", isPresented: Binding(get: { pendingLink != nil },
                                                                     set: { if !$0 { pendingLink = nil } })) {
                    Button("Connect") { if let l = pendingLink { Desktop.shared.pair(l) }; pendingLink = nil }
                    Button("Cancel", role: .cancel) { pendingLink = nil }
                } message: {
                    Text("This replaces the current connection. Address: "
                         + [pendingLink?.home, pendingLink?.away].compactMap { $0 }.joined(separator: " and ")
                         + ". Only connect with a code from your own computer.")
                }
        }
        .onChange(of: phase) { _, now in
            // Opening Fixer wakes the computer: the chat model loads now, so the first message doesn't wait.
            // 11-17: and finished work it kept for this iPhone while Fixer was closed is collected where it was asked for.
            if now == .active {
                Modes.shared.noteBack()                  // only with "Turn Off 18+" set to a time
                Desktop.shared.warmUp()                  // 11-19: one request; it also collects held results
                AppLock.shared.appOpened()               // Face ID, when Fixer opens or was away long enough
            }
            // The app-switcher snapshot shows nothing; the cover also stays on while Face ID is being asked.
            Privacy.coverScreen(now != .active || AppLock.shared.asking)
            // Settings are rewritten as a new file (which drops the mark), so it's set again on leaving the app.
            if now == .background {
                AppLock.shared.keepChat()                // before the lock takes the keys: iOS may close Fixer any time now
                Speaker.shared.stop()                    // nothing is spoken with Fixer off the screen
                Modes.shared.noteLeft()
                Privacy.excludeFromBackup()
                Desktop.shared.leave()                   // 11-18: the computer may give its memory back early
                AppLock.shared.appLeft()                 // locks at once, or after the time chosen in Settings
                History.dropCaches()                     // decoded chat pictures held in memory go too (re-read when needed)
            }
        }
    }
}
