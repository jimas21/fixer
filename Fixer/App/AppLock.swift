import Combine
import SwiftUI
import UIKit

/// When Fixer asks for Face ID: when it is opened, and again after it was away for longer than the chosen time. Saying
/// no leaves Fixer usable with its locked things locked; nothing asks again by itself until the next lock.
@MainActor
final class AppLock: ObservableObject {
    static let shared = AppLock()

    enum Delay: Int, CaseIterable, Identifiable {
        case always = 0, oneMinute = 1, fiveMinutes = 5, fifteenMinutes = 15, oneHour = 60
        var id: Int { rawValue }
        var title: String {
            switch self {
            case .always: return "Always"
            case .oneMinute: return "After 1 minute"
            case .fiveMinutes: return "After 5 minutes"
            case .fifteenMinutes: return "After 15 minutes"
            case .oneHour: return "After 1 hour"
            }
        }
    }

    @Published var delay: Delay { didSet { UserDefaults.standard.set(delay.rawValue, forKey: "lock.after") } }
    /// The chat that was open when Fixer locked: its messages stay hidden until Face ID. nil at launch and when unlocked.
    @Published private(set) var hiddenChat: UUID?
    /// Fixer is locked: Make, the words in the message bar and the names in the Queue are hidden too.
    @Published private(set) var sessionHidden = false
    /// Set by RootTabs: the open conversation when it has messages.
    var openChat: @MainActor () -> UUID? = { nil }
    /// Set by RootTabs: saves the open conversation as it stands.
    var keepChat: @MainActor () -> Void = {}

    /// Face ID is being asked: the cover stays on until it is answered.
    private(set) var asking = false
    private var owed = true                  // to be asked at the next opening: the first one, or a prompt cut off by leaving
    private var leftAt: Date?
    private var watch: AnyCancellable?

    private init() {
        let kept = UserDefaults.standard.object(forKey: "lock.after") as? Int
        delay = kept.flatMap(Delay.init(rawValue:)) ?? .fifteenMinutes
        watch = LibraryStore.shared.$state.sink { [weak self] state in self?.libraryChanged(state) }
    }

    private func libraryChanged(_ state: LibraryStore.State) {
        switch state {
        case .unlocked, .unavailable: show()         // no passcode on this iPhone: nothing is hidden
        case .locked, .unlocking: break
        }
    }

    private func show() {
        if hiddenChat != nil { hiddenChat = nil }
        if sessionHidden { sessionHidden = false }
    }

    private var isUnavailable: Bool {
        if case .unavailable = LibraryStore.shared.state { return true }
        return false
    }

    /// The scene became active. Face ID itself makes it inactive and active again: that is not an opening.
    func appOpened() {
        guard !asking else { return }
        let away = leftAt.map { Date().timeIntervalSince($0) }
        leftAt = nil
        // A clock that went backwards counts as a long absence.
        let long = away.map { $0 < 0 || $0 >= Double(delay.rawValue * 60) } ?? false
        guard owed || long, !isUnavailable else { return }
        owed = false
        if long { lock() }
        if LibraryStore.shared.state != .unlocked { ask() }
    }

    private func ask() {
        asking = true
        Privacy.coverScreen(true)
        Task { @MainActor in
            await LibraryStore.shared.unlock(automatic: true)
            asking = false
            if owed {                                // left while the prompt was up, and maybe back already
                if UIApplication.shared.applicationState == .active { appOpened() }
                return
            }
            // Face ID hands the screen back a moment after its answer; the scene's own change uncovers it then.
            if UIApplication.shared.applicationState != .active { try? await Task.sleep(nanoseconds: 500_000_000) }
            if !asking, UIApplication.shared.applicationState == .active { Privacy.coverScreen(false) }
        }
    }

    /// The scene went to the background.
    func appLeft() {
        leftAt = Date()
        if asking { owed = true; lock(); return }
        if delay == .always {
            lock()
        } else {
            SealedFiles.removeTempCopies()           // players make their copy again
            LibraryVault.removeTempVideos()
        }
    }

    /// Settings > Privacy.
    func lockNow() { lock() }

    /// An Unlock button.
    func unlock() async { await LibraryStore.shared.unlock() }

    private func lock() {
        guard !isUnavailable else { return }
        Speaker.shared.stop()
        hiddenChat = openChat()
        sessionHidden = true                        // all of Make, whatever is in it: pictures, a photo just added, the words
        SealedFiles.forgetKept(under: History.root)
        History.dropCaches()                        // History's rows and the decoded pictures go with the keys
        LibraryStore.shared.lock()
        MemoryStore.shared.lock()                   // after the Library: its key must be gone
        SongStore.shared.lock()
    }
}
