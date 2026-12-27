import SwiftUI
import UniformTypeIdentifiers

/// The Roleplay tab: the characters, or the chat with one of them.
struct RoleplayScreen: View {
    @ObservedObject var chat: Chat
    @EnvironmentObject private var router: AppRouter

    var body: some View {
        if router.roleChat {
            ChatScreen(chat: chat, onBack: {
                router.roleChat = false
                chat.closeRole()
            })
        } else {
            NavigationStack { RoleHome(chat: chat) }
        }
    }
}

/// The characters of the mode on screen, each with its last message.
private struct RoleHome: View {
    @ObservedObject var chat: Chat
    @EnvironmentObject private var router: AppRouter
    @ObservedObject private var library = LibraryStore.shared
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var chatModels = ChatModels.shared
    @State private var items: [ChatSummary] = []
    @State private var reading: Task<Void, Never>?
    @State private var plusOpen = false
    @State private var menuOpen = false
    @State private var newRole = false
    @State private var showSettings = false
    @State private var picking = false
    @State private var card: Card?              // the file being read
    @State private var working: String?
    @State private var failed: String?
    @State private var askingAge = false
    @State private var age = ""
    @State private var made: RoleTag?

    private struct Card {
        let id = UUID().uuidString              // the same for a second try: never two characters
        let name: String
        let data: Data
        var person = ""
    }

    var body: some View {
        page
            .fxMenu(isPresented: $plusOpen, alignment: .topTrailing, insets: Self.menuPlace) {
                FxMenuRow("New Character", icon: "person.badge.plus") { newRole = true }
                FxMenuRow("Import Character", icon: "square.and.arrow.down") { picking = true }
            }
            .fxMenu(isPresented: $menuOpen, alignment: .topTrailing, insets: Self.menuPlace) {
                FxMenuRow("Roleplay Settings", icon: "slider.horizontal.3") { showSettings = true }
            }
            .sheet(isPresented: $newRole, onDismiss: { reload() }) {
                FxSheetStack { RolePage(chat: chat, id: nil, onChat: { opened() }) }
            }
            .sheet(item: $made, onDismiss: { reload() }) { tag in
                FxSheetStack { RolePage(chat: chat, id: tag.id, onChat: { opened() }) }
            }
            .sheet(isPresented: $showSettings) {
                if let model { FxSheetStack { ChatModelPage(id: model, roleplay: true) } }
            }
            .fileImporter(isPresented: $picking, allowedContentTypes: [.png, .json]) { result in
                if case .success(let url) = result { read(url) }
            }
            .alert(card?.person.isEmpty == false ? card?.person ?? "Age" : "Age", isPresented: $askingAge) {
                TextField("Age", text: $age).keyboardType(.numberPad)
                Button("Import") { bring(age: Int(age.trimmingCharacters(in: .whitespacesAndNewlines))) }
                Button("Cancel", role: .cancel) { card = nil }
            }
    }

    private static let menuPlace = EdgeInsets(top: 52, leading: 16, bottom: 0, trailing: 16)

    /// The chat model of the mode on screen.
    private var model: String? { modes.current.modelID ?? chatModels.answering?.id }

    private var page: some View {
        FxPage("Roleplay", leading: .none) {
            FxCircleButton("plus", label: "Add Character") { plusOpen.toggle() }
                .disabled(working != nil)
            if model != nil { FxCircleButton("ellipsis", label: "Options") { menuOpen.toggle() } }
        } content: {
            if let working {
                HStack(spacing: Space.compact) {
                    FxSpinner()
                    Text(working).font(FxFont.sub).foregroundStyle(Fx.text3)
                }
                .padding(.vertical, Space.compact)
            }
            if let failed { FxErrorRow(failed).padding(.vertical, Space.compact) }
            RoleList(chat: chat, chats: mine, status: { status($0) }, onOpen: { c in open(c) },
                     onDeleted: { reload() }, onChat: { opened() })
        }
        .onAppear {
            RoleStore.shared.load()
            chat.collectTexts()
            reload()
        }
        .refreshable {
            await RoleStore.shared.refresh()
            reload()
        }
        .onChange(of: router.tab) { _, tab in
            if tab == .roleplay { RoleStore.shared.load(); reload() }
        }
        .onChange(of: library.state) { _, now in if now != .unlocking { reload() } }
        .onChange(of: chat.busy == nil) { _, _ in reload() }
        .onChange(of: chat.jobs.count) { _, _ in reload() }
        .onChange(of: chat.doneCount) { _, _ in reload() }
        .onChange(of: chat.landed) { _, _ in reload() }
        .onChange(of: modes.room) { _, _ in
            failed = nil
            card = nil
            made = nil
            newRole = false
            reload()
        }
    }

    private var mine: [ChatSummary] {
        items.filter { $0.role != nil && Modes.belongs($0.mode, to: modes.room) }.sorted { $0.last > $1.last }
    }

    private func reload() {
        reading?.cancel()
        reading = Task {
            var got = await Task.detached(priority: .userInitiated) { History.summaries() }.value
            guard !Task.isCancelled else { return }
            if !got.waiting.isEmpty {
                for id in got.waiting { _ = History.load(id) }      // what came while they were locked is folded in
                got = await Task.detached(priority: .userInitiated) { History.summaries() }.value
            }
            guard !Task.isCancelled else { return }
            items = got.rows
        }
    }

    @ViewBuilder private func status(_ c: ChatSummary) -> some View {
        HStack(spacing: 6) {
            Text(time(c.last)).font(FxFont.tiny).foregroundStyle(Fx.text4)
            if c.unread { FxDot(Fx.accent).accessibilityLabel("Unread") }
        }
    }

    private func time(_ date: Date) -> String {
        if Calendar.current.isDateInToday(date) { return date.formatted(date: .omitted, time: .shortened) }
        return date.formatted(.dateTime.month(.abbreviated).day())
    }

    private func opened() { router.roleChat = true }

    /// Its files may be sealed: the owner is asked first, so nothing shows up blank.
    private func open(_ c: ChatSummary) {
        failed = nil
        Task {
            if History.hasLockedFiles(c.id) {
                await library.unlock()
                if History.hasLockedFiles(c.id) { failed = "Unlock Fixer and try again."; return }
            }
            guard router.tab == .roleplay, let saved = History.load(c.id), Modes.belongs(saved.mode, to: modes.room) else {
                reload()
                return
            }
            chat.open(saved, keepReply: true)
            opened()
        }
    }

    // MARK: a character card

    private func read(_ url: URL) {
        failed = nil
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        let size = (try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0
        guard size <= 10_000_000 else { failed = "That file is too large. The limit is 10 MB."; return }
        guard let data = try? Data(contentsOf: url) else { failed = "The file can’t be read."; return }
        card = Card(name: url.lastPathComponent, data: data)
        bring(age: nil)
    }

    private func bring(age given: Int?) {
        guard let file = card, working == nil else { return }
        working = "Reading the Card…"
        failed = nil
        Task {
            defer { working = nil }
            do {
                let got = try await RoleStore.shared.importCard(file.id, file: file.data, name: file.name, age: given,
                                                                status: { working = $0 })
                switch got {
                case .made(let c):
                    card = nil
                    RoleAlerts.ask()
                    made = c.row.tag
                case .needsAge(let person):
                    card?.person = person
                    age = ""
                    askingAge = true
                }
            } catch is CancellationError {
                card = nil
            } catch {
                card = nil
                failed = error.localizedDescription
            }
        }
    }
}
