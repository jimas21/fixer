import SwiftUI

/// The tabs at the bottom of the app. (Never name a type `Tab`: iOS 18 has one.)
enum RootTab: Hashable { case chat, roleplay, make, library, settings }

/// A page of Settings another screen can open.
enum SettingsPage: String, Identifiable {
    case computer, modes, instructions, memory, skills, voices, responses, pictures, video, privacy, storage, about
    var id: String { rawValue }
}

/// Edit and Remake, or Start New Song, asked for in the song list (Make's or the Library's).
enum SongRequest: Equatable { case edit(SongItem), startFrom(SongItem) }

/// Lets one screen send the owner to another tab, and tells the chat when "Clear everything" has run.
@MainActor
final class AppRouter: ObservableObject {
    @Published var tab: RootTab = .chat {
        didSet { if tab != oldValue { onTab(tab) } }        // before the tab is drawn
    }
    /// The Roleplay tab shows a character's chat, not the list.
    @Published var roleChat = false
    var onTab: (RootTab) -> Void = { _ in }
    /// Bumped when Clear everything finishes, so the chat drops its draft, attachment and open viewers.
    @Published var clearedCount = 0
    /// Set by the Library or the chat to reuse an item's words, model and seed in Make.
    @Published var makeAgain: LibraryMeta?
    /// Set by the Library ("Open in Make"): an actual picture to load into Make as a photo to edit or build on.
    @Published var openInMake: MakeImageOpen?
    /// Set by Settings → Macros ("Use in Make"): a saved macro for Make to load into its form, then clear.
    @Published var useMacro: MacroApply?
    /// The page of Settings to show, from anywhere in the app.
    @Published var settingsPage: SettingsPage?
    /// Set by the song list; Make takes it and clears it.
    @Published var songRequest: SongRequest?

    // A change of tab is never animated: no `withAnimation` around these.
    func openSettings(_ page: SettingsPage) { settingsPage = page; tab = .settings }
    func makeSong(_ request: SongRequest) { songRequest = request; tab = .make }
}

/// 11-21: a saved macro, ready for Make: its add-on roles already resolved to installed files.
struct MacroApply: Equatable {
    struct Lora: Equatable { var file: String; var strength: Double }
    var id = UUID()               // fresh each time, so Make's onChange fires even for the same macro twice
    var macroID: String = ""      // 11-22: the saved macro's real id, so "Update this macro" can overwrite it
    var name: String
    var promptAdd: String
    var negativeAdd: String
    var loras: [Lora]
    var cfg: Double?
    var steps: Double?
    var model: String?
    var explicit: Bool
}

/// 12-29: an actual picture handed from the Library into Make, to edit or build on (not "make again", which reuses
/// only the words, model and seed). A fresh id each time so Make's onChange fires even for the same picture twice.
struct MakeImageOpen: Equatable {
    let id = UUID()
    let images: [UIImage]
    static func == (a: MakeImageOpen, b: MakeImageOpen) -> Bool { a.id == b.id }
}

/// The chat on screen, and whether it is a character's.
private struct ShownChat: Equatable {
    let id: UUID
    let role: Bool
}

/// Chat, Roleplay, Make, Library and Settings, each with its own navigation stack. The chat is created here so every tab shares it.
struct RootTabs: View {
    @StateObject private var chat = Chat()
    @StateObject private var router = AppRouter()
    @StateObject private var keyboard = KeyboardObserver()
    @Environment(\.scenePhase) private var phase
    @AppStorage("pc.role") private var hasRoles = false         // `Desktop.keepsRoles`

    var body: some View {
        TabView(selection: $router.tab) {
            ChatScreen(chat: chat)
                .tabItem { Label("Chat", systemImage: "bubble.left.and.bubble.right") }
                .toolbar(.hidden, for: .tabBar)
                .tag(RootTab.chat)
            RoleplayScreen(chat: chat)
                .tabItem { Label("Roleplay", systemImage: "theatermasks") }
                .toolbar(.hidden, for: .tabBar)
                .tag(RootTab.roleplay)
            CreateScreen(chat: chat)
                .tabItem { Label("Make", systemImage: "paintbrush.pointed") }
                .toolbar(.hidden, for: .tabBar)
                .tag(RootTab.make)
            LibraryScreen(chat: chat)
                .tabItem { Label("Library", systemImage: "photo.stack") }
                .toolbar(.hidden, for: .tabBar)
                .tag(RootTab.library)
            SettingsScreen(chat: chat)
                .tabItem { Label("Settings", systemImage: "gearshape") }
                .toolbar(.hidden, for: .tabBar)
                .tag(RootTab.settings)
        }
        .tint(Fx.accent)
        // One floating bar for every screen, drawn over the tabs. Each screen reserves the room itself with
        // `tabBarClearance()` inside its own navigation stack (an inset on the TabView does not reach the tabs), and the
        // bar steps aside while the keyboard is up.
        .overlay(alignment: .bottom) {
            if !keyboard.visible {
                FloatingTabBar(router: router)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
        }
        .fxAnimation(Motion.bar, value: keyboard.visible)
        .environmentObject(router)
        .environmentObject(keyboard)
        .onGeometryChange(for: CGFloat.self) { $0.safeAreaInsets.bottom } action: { _ in keyboard.measure() }
        .onChange(of: ShownChat(id: chat.conversation.id, role: chat.inRole)) { old, now in settle(old, now) }
        .onChange(of: hasRoles) { _, now in if !now, router.tab == .roleplay { router.tab = .chat } }
        .onChange(of: phase) { _, now in if now == .active { chat.collectTexts() } }
        .onReceive(Modes.shared.moved) { _ in Task { chat.collectTexts() } }        // after the chat has followed
        .onAppear {
            keyboard.measure()
            router.onTab = { [weak chat = self.chat, weak router = self.router] tab in
                if tab == .chat { chat?.showChats() }
                if tab == .roleplay { router?.roleChat = chat?.showRole() ?? false }
            }
            // What AppLock hides when Fixer locks: the open conversation, when there is something in it.
            AppLock.shared.openChat = { [weak open = self.chat] () -> UUID? in
                guard let now = open?.conversation, !now.messages.isEmpty else { return nil }
                return now.id
            }
            AppLock.shared.keepChat = { [weak open = self.chat] in open?.keep() }
        }
    }

    /// An open chat that becomes a character's, or stops being one, goes on in the tab it now belongs to.
    private func settle(_ old: ShownChat, _ now: ShownChat) {
        if now.role {
            if router.tab == .chat { router.tab = .roleplay }
        } else if router.tab == .roleplay, router.roleChat {
            router.roleChat = false
            if old.id == now.id { router.tab = .chat }
        }
    }
}
