import SwiftUI

/// 11-18: Free Up Computer and Erase Everything, the one place for their words and their two flows. Every screen that
/// offers them (Chat, History, Make, the line of jobs, Library, Settings) uses `tidyFlow` and keeps no copy.
enum TidyText {
    static let freeTitle = "Free Up Computer"
    static let freeCaption = "Everything running stops."
    static let freeConfirmTitle = "Free Up Computer?"
    static let freeConfirmButton = "Free Up"
    static let freeDone = "Computer Freed"

    static let eraseTitle = "Erase Everything"
    static let eraseCaption = "Chats, pictures, videos and memories are deleted on this iPhone and the computer. "
        + "Protected items stay."
    static func eraseMessage(keepSongs: Bool) -> String { keepSongs ? eraseCaption + " Songs stay." : eraseCaption }
    /// 11-20 (the owner: "it should just be a toggle, do not ask every time"): one saved setting, on by default.
    static let keepSongsKey = "erase.keepSongs"
    static let eraseConfirmTitle = "Erase Everything?"
    static let eraseConfirmButton = "Erase Everything"

    static let oldComputer = "Update Fixer Desktop"
}

enum TidyAsk: Hashable { case free, erase }

extension View {
    /// Both flows: Apple's confirmation, then freeing (its result as words through `onDone`) or the erase sheet. Put it
    /// on something that stays on screen, not inside a menu. `erase` does nothing when `chat` is nil.
    func tidyFlow(_ ask: Binding<TidyAsk?>, chat: Chat?, onClear: @escaping () -> Void = {},
                  onDone: @escaping (String) -> Void = { _ in }) -> some View {
        modifier(TidyFlow(ask: ask, chat: chat, onClear: onClear, onDone: onDone))
    }
}

private struct TidyFlow: ViewModifier {
    @Binding var ask: TidyAsk?
    let chat: Chat?
    let onClear: () -> Void
    let onDone: (String) -> Void
    @StateObject private var free = TidyFree()
    @State private var erasing = false
    @AppStorage(TidyText.keepSongsKey) private var keepSongs = true

    private func asking(_ which: TidyAsk) -> Binding<Bool> {
        Binding(get: { ask == which && (which == .free || chat != nil) },
                set: { shown in if !shown, ask == which { ask = nil } })
    }

    private func runFree() {
        free.run(after: { onDone(free.message ?? TidyText.freeDone) })
    }

    func body(content: Content) -> some View {
        content
            .confirmationDialog(TidyText.freeConfirmTitle, isPresented: asking(.free), titleVisibility: .visible) {
                Button(TidyText.freeConfirmButton, role: .destructive) { runFree() }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text(TidyText.freeCaption)
            }
            .confirmationDialog(TidyText.eraseConfirmTitle, isPresented: asking(.erase), titleVisibility: .visible) {
                Button(TidyText.eraseConfirmButton, role: .destructive) { erasing = true }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text(TidyText.eraseMessage(keepSongs: keepSongs))
            }
            .sheet(isPresented: $erasing) { eraseSheet }
            .onChange(of: ask) { _, now in
                if now == .erase, chat == nil { ask = nil }
            }
    }

    @ViewBuilder private var eraseSheet: some View {
        if let chat {
            FxSheetStack {
                ClearEverythingView(chat: chat, onClear: onClear, onFinished: { erasing = false }, startNow: true)
            }
        }
    }
}

// MARK: - Freeing

/// The free flow's state: Desktop.freeMemory(), and its result as words. A nil answer means the computer is too old.
@MainActor
final class TidyFree: ObservableObject {
    @Published var working = false
    @Published var message: String?

    func run(after: @escaping () -> Void = {}) {
        guard !working else { return }
        working = true
        message = nil
        Task {
            do {
                let answer = try await Desktop.shared.freeMemory()
                message = answer == nil ? TidyText.oldComputer : TidyText.freeDone
            } catch {
                message = error.localizedDescription
            }
            working = false
            after()
        }
    }
}
