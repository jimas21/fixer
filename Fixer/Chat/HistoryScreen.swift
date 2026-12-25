import SwiftUI

/// Past chats, a page pushed from the clock. `archived`: the same page for the archived ones.
struct HistoryScreen: View {
    @ObservedObject var chat: Chat
    var archived = false
    var close: (() -> Void)? = nil          // back to the chat; nil: one page back
    @EnvironmentObject private var router: AppRouter
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var library = LibraryStore.shared
    @State private var items: [Conversation] = []
    @State private var swipingRow = false       // a row is being swiped: its tap must not open it
    @State private var lockedCount = 0          // conversations that stay sealed until the owner unlocks
    @State private var lockedNote: String?
    @State private var query = ""
    @State private var filter = Filter.all
    @State private var menuOpen = false
    @State private var tidy: TidyAsk?
    @State private var toast: FxToast?
    @State private var renaming: Conversation?
    @State private var newName = ""
    @State private var erased = false           // Erase Everything has run from here: nothing is listed again

    enum Filter: String, CaseIterable {
        case all = "All", unread = "Unread", working = "Working", pinned = "Pinned"
    }

    var body: some View {
        watched
            .fxMenu(isPresented: $menuOpen, alignment: .topTrailing,
                    insets: EdgeInsets(top: 52, leading: 16, bottom: 0, trailing: 16)) {
                FxMenuRow("Free Up Computer", icon: "memorychip") { tidy = .free }
                FxMenuRow("Erase Everything", icon: "trash", tint: Fx.danger) { tidy = .erase }
            }
            // the erase sheet hangs on this page, so the page stays: leaving now would cancel the erase halfway
            .tidyFlow($tidy, chat: chat, onClear: { router.clearedCount += 1; emptyList() },
                      onDone: { words in toast = FxToast(words) })
            .alert("Rename", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } })) {
                TextField("Name", text: $newName)
                Button("Rename") { rename() }
                Button("Cancel", role: .cancel) { renaming = nil }
            }
    }

    private var watched: some View {
        page
            .overlay(alignment: .top) {
                Color.clear.frame(height: Size.touch + 20).allowsHitTesting(false).fxToast($toast)
            }
            .onAppear {
                // never while the open chat is locked: writing it again would make it readable without Face ID
                if AppLock.shared.hiddenChat != chat.conversation.id { chat.save() }
                reload()
            }
            .task { await askIfLocked() }
            .onChange(of: library.state) { _, now in if now != .unlocking { reload() } }
            .onChange(of: chat.busy == nil) { _, _ in reload() }
            .onChange(of: chat.jobs.count) { _, _ in reload() }
            .onChange(of: chat.doneCount) { _, _ in reload() }
    }

    private var page: some View {
        FxPage(archived ? "Archived" : "History") {
            if !archived {
                FxCircleButton("square.and.pencil", label: "New Chat") { chat.newChat(); leave() }
                FxCircleButton("ellipsis", label: "Options") { menuOpen.toggle() }
            }
        } content: {
            if !archived { top }
            if lockedCount > 0, library.state != .unlocked, !archived { lockedRow }
            if let lockedNote {
                Text(lockedNote).font(FxFont.small).foregroundStyle(Fx.danger).padding(.top, Space.tight)
            }
            list
        }
    }

    private var top: some View {
        VStack(spacing: Space.compact) {
            FxSearch("Search Chats", text: $query)
            FxChipRow {
                ForEach(Filter.allCases, id: \.self) { f in
                    FxChip(f.rawValue, on: filter == f) { filter = f }
                }
            }
        }
    }

    // MARK: rows

    private var shown: [Conversation] {
        let words = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return items.filter { c in
            guard (c.archived == true) == archived else { return false }
            switch filter {
            case .all: break
            case .unread: guard c.unread == true else { return false }
            case .working: guard isWorking(c) else { return false }
            case .pinned: guard c.pinned == true else { return false }
            }
            guard !words.isEmpty else { return true }
            return c.title.localizedCaseInsensitiveContains(words)
                || c.messages.contains { $0.text.localizedCaseInsensitiveContains(words) }
        }
    }

    private var list: some View {
        let all = shown
        let pinned = archived ? [] : all.filter { $0.pinned == true }
        let rest = archived ? all : all.filter { $0.pinned != true }
        let archivedCount = items.filter { $0.archived == true }.count
        return LazyVStack(alignment: .leading, spacing: 0) {
            if all.isEmpty, archived || lockedCount == 0 {
                Text(query.isEmpty && filter == .all ? "No Chats" : "No Results")
                    .font(FxFont.sub).foregroundStyle(Fx.text3)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 32)
            }
            if !pinned.isEmpty {
                label("Pinned")
                ForEach(pinned) { c in row(c) }
            }
            if !rest.isEmpty {
                if !archived { label("Recent") }
                ForEach(rest) { c in row(c) }
            }
            if !archived, archivedCount > 0 { archivedRow(archivedCount) }
        }
    }

    private func label(_ title: String) -> some View {
        FxLabel(title, inset: 0).padding(.top, Space.group).padding(.bottom, Space.tight)
    }

    private func row(_ c: Conversation) -> some View {
        Button {
            guard !swipingRow else { return }        // the end of a swipe is not a tap on the row
            Task { await openConversation(c) }
        } label: {
            FxPlainRow(c.title, detail: detail(c), picked: c.id == chat.conversation.id) {
                EmptyView()
            } trailing: {
                status(c)
            }
        }
        .buttonStyle(FxPressStyle())
        .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous))
        .contextMenu { menu(c) }
        .swipeToDelete(c.title, swiping: $swipingRow) { delete(c) }
    }

    @ViewBuilder private func menu(_ c: Conversation) -> some View {
        if !archived {
            Button { edit(c) { $0.pinned = c.pinned == true ? nil : true } } label: {
                Label(c.pinned == true ? "Unpin" : "Pin", systemImage: "pin")
            }
        }
        Button { newName = c.title; renaming = c } label: { Label("Rename", systemImage: "pencil") }
        ShareLink(item: transcript(c)) { Label("Share", systemImage: "square.and.arrow.up") }
        Button { edit(c) { $0.archived = archived ? nil : true } } label: {
            Label(archived ? "Unarchive" : "Archive", systemImage: "archivebox")
        }
        Button(role: .destructive) { delete(c) } label: { Label("Delete", systemImage: "trash") }
    }

    private func archivedRow(_ count: Int) -> some View {
        NavigationLink {
            HistoryScreen(chat: chat, archived: true, close: { leave() })
        } label: {
            FxPlainRow("Archived") {
                FxIcon("archivebox")
            } trailing: {
                Text("\(count)").font(FxFont.body).foregroundStyle(Fx.text3)
                FxIcon("chevron.right", .s).foregroundStyle(Fx.offDot)
            }
        }
        .buttonStyle(FxPressStyle())
    }

    // MARK: what a row says

    private func isWorking(_ c: Conversation) -> Bool {
        (chat.conversation.id == c.id && chat.busy != nil)
            || chat.jobs.contains { $0.conversation == c.id }
            || chat.scanLive?.conversation == c.id
    }

    private func needsReply(_ c: Conversation) -> Bool {
        if chat.pendingPlan != nil, chat.pendingPlanChat == c.id { return true }
        guard let asked = c.messages.last(where: { $0.skill != nil }), asked.skill?.answered == nil else { return false }
        return Date().timeIntervalSince(asked.date) < SkillAsk.lasts
    }

    @ViewBuilder private func status(_ c: Conversation) -> some View {
        if isWorking(c) {
            Text("Working").font(FxFont.small).foregroundStyle(Fx.text)
        } else if needsReply(c) {
            Text("Needs Reply").font(FxFont.small).foregroundStyle(Fx.pending)
        } else {
            HStack(spacing: 6) {
                Text(age(c.updated)).font(FxFont.tiny).foregroundStyle(Fx.text4)
                if c.unread == true { FxDot(Fx.accent).accessibilityLabel("Unread") }
            }
        }
    }

    private func age(_ date: Date) -> String {
        let s = Date().timeIntervalSince(date)
        if s < 60 { return "Now" }
        if s < 3600 { return "\(Int(s / 60)) min" }
        if s < 86_400 { return "\(Int(s / 3600)) h" }
        if s < 7 * 86_400 { return "\(Int(s / 86_400)) d" }
        return date.formatted(.dateTime.month(.abbreviated).day())
    }

    private func detail(_ c: Conversation) -> String? {
        if let job = chat.jobs.last(where: { $0.conversation == c.id }) { return job.title }
        guard let m = c.messages.last(where: { !$0.text.isEmpty || $0.image != nil || $0.video != nil || $0.file != nil })
        else { return nil }
        let words = ReplyText.plain(String(m.text.prefix(200))).replacingOccurrences(of: "\n", with: " ")
        if !words.isEmpty { return words }
        return m.video != nil ? "Video" : m.image != nil ? "Picture" : "File"
    }

    private func transcript(_ c: Conversation) -> String {
        c.messages.filter { !$0.text.isEmpty && $0.error != true }
            .map { ($0.role == .me ? "Me: " : "Fixer: ") + ($0.role == .me ? $0.text : ReplyText.plain($0.text)) }
            .joined(separator: "\n\n")
    }

    // MARK: actions

    private func leave() {
        if let close { close() } else { dismiss() }
    }

    /// The files go after this is called, so a reload during the erase would list them again.
    private func emptyList() {
        erased = true
        items = []
        lockedCount = 0
        lockedNote = nil
        query = ""
        filter = .all
    }

    private func reload() {
        guard !erased else { return }
        items = History.list()
        lockedCount = History.lockedCount
    }

    private func edit(_ c: Conversation, _ change: (inout Conversation) -> Void) {
        chat.change(c.id, change)
        reload()
    }

    private func rename() {
        let name = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        if let c = renaming, !name.isEmpty {
            edit(c) { $0.title = name; $0.named = true }
        }
        renaming = nil
    }

    private func delete(_ c: Conversation) {
        chat.deleteConversation(c.id)
        items.removeAll { $0.id == c.id }
    }

    /// Sealed conversations need the owner: asked once when the page opens (Cancel leaves the Unlock row).
    private func askIfLocked() async {
        // automatic: a Face ID prompt the owner cancelled isn't raised again each time History opens (the row's
        // Unlock button still asks).
        if History.lockedCount > 0, library.state != .unlocked { await library.unlock(automatic: true); reload() }
    }

    private func unlockAndReload() async {
        await library.unlock()
        reload()
    }

    /// Opens a saved conversation. Its pictures and videos may be sealed too (the conversation can be readable
    /// because it was written this run); the owner is asked before it opens so nothing shows up blank.
    private func openConversation(_ c: Conversation) async {
        lockedNote = nil
        if History.hasLockedFiles(c.id), library.state != .unlocked { await library.unlock() }
        if History.hasLockedFiles(c.id) {
            lockedNote = "Unlock with Face ID or your passcode to open this conversation."
            reload()
            return
        }
        // the open one stays as it is (opening it again would stop its reply)
        if c.id != chat.conversation.id {
            chat.open(History.load(c.id) ?? c)      // the saved copy, with any results that arrived while it was locked
        }
        leave()
    }

    private var lockedRow: some View {
        VStack(alignment: .leading, spacing: 0) {
            FxPlainRow("\(lockedCount) Locked \(lockedCount == 1 ? "Chat" : "Chats")") {
                FxIcon("lock")
            } trailing: {
                if library.state == .unlocking {
                    FxSpinner()
                } else if case .unavailable = library.state {
                    EmptyView()
                } else {
                    FxButton("Unlock", kind: .small) { Task { await unlockAndReload() } }
                }
            }
            if case .unavailable(let why) = library.state {
                Text(why).font(FxFont.small).foregroundStyle(Fx.text3).padding(.top, Space.half)
            }
        }
        .padding(.top, Space.tight)
    }
}
