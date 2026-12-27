import SwiftUI

/// Past chats, a page pushed from the clock. `archived`: the same page for the archived ones.
struct HistoryScreen: View {
    @ObservedObject var chat: Chat
    var archived = false
    var close: (() -> Void)? = nil          // back to the chat; nil: one page back
    @EnvironmentObject private var router: AppRouter
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var library = LibraryStore.shared
    @ObservedObject private var modes = Modes.shared
    @State private var items: [ChatSummary] = []
    @State private var loaded = false           // the first read is in: "No Chats" may be said
    @State private var reading: Task<Void, Never>?
    @State private var opening = false
    @State private var swipingRow = false       // a row is being swiped: its tap must not open it
    @State private var lockedCount = 0          // conversations that stay sealed until the owner unlocks
    @State private var lockedNote: String?
    @State private var query = ""
    @State private var filter = Filter.all
    @State private var part = Part.chats
    @State private var newRole = false
    @ObservedObject private var roles = RoleStore.shared
    @State private var menuOpen = false
    @State private var tidy: TidyAsk?
    @State private var toast: FxToast?
    @State private var renaming: ChatSummary?
    @State private var newName = ""
    @State private var erased = false           // Erase Everything has run from here: nothing is listed again
    @State private var selecting = false
    @State private var picked: Set<UUID> = []
    @State private var asking = false

    enum Filter: String, CaseIterable {
        case all = "All", unread = "Unread", working = "Working", pinned = "Pinned"
    }

    enum Part: Hashable { case chats, roleplay }

    var body: some View {
        watched
            .sheet(isPresented: $newRole) {
                FxSheetStack { RolePage(chat: chat, id: nil, onChat: { leave() }) }
            }
            .fxMenu(isPresented: $menuOpen, alignment: .topTrailing,
                    insets: EdgeInsets(top: 52, leading: 16, bottom: 0, trailing: 16)) {
                if !inRoles { FxMenuRow("Select", icon: "checkmark.circle") { selecting = true } }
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
            .confirmationDialog(chosen.count == 1 ? "Delete Chat?" : "Delete \(chosen.count) Chats?",
                                isPresented: $asking, titleVisibility: .visible) {
                Button("Delete", role: .destructive) { deletePicked() }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("This can’t be undone.")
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
                if !loaded, !archived, chat.conversation.role != nil { part = .roleplay }
                if !archived { roles.load() }
                reload()
            }
            .onReceive(Desktop.notesRemoved) { n in toast = FxToast(n == 1 ? "1 Note Removed" : "\(n) Notes Removed") }
            .task { await askIfLocked() }
            .onChange(of: library.state) { _, now in
                if now != .unlocking { reload() }
                if now == .locked { endSelect() }
            }
            .onChange(of: chat.busy == nil) { _, _ in reload() }
            .onChange(of: part) { _, _ in endSelect() }
            .onChange(of: chat.jobs.count) { _, _ in reload() }
            .onChange(of: chat.doneCount) { _, _ in reload() }
            .onChange(of: modes.room) { _, _ in renaming = nil; query = ""; lockedNote = nil; endSelect(); reload() }
    }

    private var page: some View {
        FxPage(title) {
            if selecting {
                FxCircleButton("xmark", label: "Cancel") { endSelect() }
            } else if !archived {
                if inRoles {
                    if Desktop.keepsRoles { FxCircleButton("plus", label: "New Character") { newRole = true } }
                } else {
                    FxCircleButton("square.and.pencil", label: "New Chat") { chat.newChat(); leave() }
                }
                FxCircleButton("ellipsis", label: "Options") { menuOpen.toggle() }
            } else if !shown.isEmpty {
                FxButton("Select", kind: .small) { selecting = true }
            }
        } content: {
            if !archived { top }
            if lockedCount > 0, library.state != .unlocked, !archived, !selecting { lockedRow }
            if let lockedNote {
                Text(lockedNote).font(FxFont.small).foregroundStyle(Fx.danger).padding(.top, Space.tight)
            }
            if inRoles {
                RoleList(chat: chat, chats: roleChats, status: { status($0) }, onOpen: { c in Task { await openConversation(c) } },
                         onDeleted: { reload() }, onChat: { leave() })
            } else {
                list
            }
            if selecting {
                Color.clear.frame(height: Size.primary + 16)      // the last row can scroll clear of the bar
            }
        }
        .overlay(alignment: .bottom) {
            if selecting {
                SelectBar(all: allPicked, count: chosen.count,
                          selectAll: { picked = allPicked ? [] : picked.union(selectable) },
                          delete: { asking = true })
            }
        }
    }

    // MARK: select and delete

    private var title: String {
        if selecting { return chosen.isEmpty ? "Select Chats" : "\(chosen.count) Selected" }
        return archived ? "Archived" : "History"
    }

    /// The chats listed now that have nothing running.
    private var selectable: Set<UUID> { Set(shown.filter { !isWorking($0) }.map(\.id)) }

    private var chosen: Set<UUID> { picked.intersection(selectable) }

    private var allPicked: Bool { !selectable.isEmpty && selectable.isSubset(of: picked) }

    private func endSelect() {
        selecting = false
        picked = []
        asking = false
    }

    private func deletePicked() {
        let ids = chosen
        guard !ids.isEmpty else { return }
        reading?.cancel()                       // a list read before this would bring the rows back
        chat.deleteConversations(Array(ids))
        items.removeAll { ids.contains($0.id) }
        endSelect()
        toast = FxToast(ids.count == 1 ? "1 Chat Deleted" : "\(ids.count) Chats Deleted")
        reload()
    }

    private var top: some View {
        VStack(spacing: Space.compact) {
            if hasRoles {
                FxSegmented("List", [FxOption(Part.chats, "Chats"), FxOption(Part.roleplay, "Roleplay")], selection: $part)
            }
            if !inRoles {
                FxSearch("Search Chats", text: $query)
                FxChipRow {
                    ForEach(Filter.allCases, id: \.self) { f in
                        FxChip(f.rawValue, on: filter == f) { filter = f }
                    }
                }
            }
        }
    }

    /// Chats with a character, which are listed under Roleplay.
    private var roleChats: [ChatSummary] {
        items.filter { $0.role != nil && Modes.belongs($0.mode, to: modes.room) }
    }
    private var hasRoles: Bool { Desktop.keepsRoles || !roleChats.isEmpty }
    private var inRoles: Bool { !archived && hasRoles && part == .roleplay }

    // MARK: rows

    /// No other mode's chat is listed, searched or counted.
    private var mine: [ChatSummary] { items.filter { $0.role == nil && Modes.belongs($0.mode, to: modes.room) } }

    private var shown: [ChatSummary] {
        let words = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return mine.filter { c in
            guard c.archived == archived else { return false }
            switch filter {
            case .all: break
            case .unread: guard c.unread else { return false }
            case .working: guard isWorking(c) else { return false }
            case .pinned: guard c.pinned else { return false }
            }
            guard !words.isEmpty else { return true }
            return c.title.localizedCaseInsensitiveContains(words)
                || c.words.localizedCaseInsensitiveContains(words)
        }
    }

    private var list: some View {
        let all = shown
        let pinned = archived ? [] : all.filter { $0.pinned }
        let rest = archived ? all : all.filter { !$0.pinned }
        let archivedCount = mine.filter { $0.archived }.count
        return LazyVStack(alignment: .leading, spacing: 0) {
            if all.isEmpty, loaded, archived || lockedCount == 0 {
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
            if !archived, !selecting, archivedCount > 0 { archivedRow(archivedCount) }
        }
    }

    private func label(_ title: String) -> some View {
        FxLabel(title, inset: 0).padding(.top, Space.group).padding(.bottom, Space.tight)
    }

    @ViewBuilder private func row(_ c: ChatSummary) -> some View {
        if selecting {
            pickRow(c)
        } else {
            openRow(c)
        }
    }

    private func pickRow(_ c: ChatSummary) -> some View {
        let on = chosen.contains(c.id)
        let working = isWorking(c)
        return Button {
            picked.formSymmetricDifference([c.id])
        } label: {
            FxPlainRow(c.title, detail: detail(c), picked: on) {
                PickMark(on: on)
            } trailing: {
                status(c)
            }
        }
        .buttonStyle(FxPressStyle())
        .disabled(working)
        .opacity(working ? 0.4 : 1)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func openRow(_ c: ChatSummary) -> some View {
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

    @ViewBuilder private func menu(_ c: ChatSummary) -> some View {
        if !archived {
            Button { edit(c) { $0.pinned = c.pinned ? nil : true } } label: {
                Label(c.pinned ? "Unpin" : "Pin", systemImage: "pin")
            }
        }
        Button { newName = c.title; renaming = c } label: { Label("Rename", systemImage: "pencil") }
        ShareLink(item: ChatWords(id: c.id), preview: SharePreview(c.title)) {
            Label("Share", systemImage: "square.and.arrow.up")
        }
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

    private func isWorking(_ c: ChatSummary) -> Bool { chat.isWorking(c.id) }

    /// Its work goes on only after my yes.
    private func waitsForMe(_ c: ChatSummary) -> Bool {
        chat.jobs.contains { $0.conversation == c.id && $0.work?.state == "waiting" }
    }

    private func needsReply(_ c: ChatSummary) -> Bool {
        if waitsForMe(c) { return true }
        if chat.pendingPlan != nil, chat.pendingPlanChat == c.id { return true }
        guard let asked = c.asked else { return false }
        return Date().timeIntervalSince(asked) < SkillAsk.lasts
    }

    @ViewBuilder private func status(_ c: ChatSummary) -> some View {
        if isWorking(c), !waitsForMe(c) {
            Text("Working").font(FxFont.small).foregroundStyle(Fx.text)
        } else if needsReply(c) {
            Text("Needs Reply").font(FxFont.small).foregroundStyle(Fx.pending)
        } else {
            HStack(spacing: 6) {
                Text(age(c.updated)).font(FxFont.tiny).foregroundStyle(Fx.text4)
                if c.unread { FxDot(Fx.accent).accessibilityLabel("Unread") }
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

    private func detail(_ c: ChatSummary) -> String? {
        if let job = chat.jobs.last(where: { $0.conversation == c.id }) { return job.title }
        return c.detail
    }

    // MARK: actions

    private func leave() {
        if let close { close() } else { dismiss() }
    }

    /// The files go after this is called, so a reload during the erase would list them again.
    private func emptyList() {
        reading?.cancel()
        erased = true
        items = []
        roles.clear()
        lockedCount = 0
        lockedNote = nil
        query = ""
        filter = .all
    }

    /// The rows are read off the main thread; a newer reload takes the place of an older one.
    private func reload() {
        guard !erased else { return }
        reading?.cancel()
        reading = Task {
            var got = await Task.detached(priority: .userInitiated) { History.summaries() }.value
            guard !Task.isCancelled else { return }
            if !got.waiting.isEmpty {
                for id in got.waiting { _ = History.load(id) }      // folds them in and saves, where every other save happens
                got = await Task.detached(priority: .userInitiated) { History.summaries() }.value
            }
            guard !Task.isCancelled, !erased else { return }
            items = got.rows
            lockedCount = got.locked
            loaded = true
        }
    }

    private func edit(_ c: ChatSummary, _ change: (inout Conversation) -> Void) {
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

    private func delete(_ c: ChatSummary) {
        reading?.cancel()                       // a list read before this would bring the row back
        chat.deleteConversation(c.id)
        items.removeAll { $0.id == c.id }
        reload()
    }

    /// Sealed conversations need the owner: asked once when the page opens (Cancel leaves the Unlock row).
    private func askIfLocked() async {
        // automatic: a Face ID prompt the owner cancelled isn't raised again each time History opens (the row's
        // Unlock button still asks).
        guard library.state != .unlocked else { return }
        let locked = await Task.detached(priority: .userInitiated) { History.summaries().locked }.value
        if locked > 0, library.state != .unlocked { await library.unlock(automatic: true); reload() }
    }

    private func unlockAndReload() async {
        await library.unlock()
        reload()
    }

    /// Opens a saved conversation. Its pictures and videos may be sealed too (the conversation can be readable
    /// because it was written this run); the owner is asked before it opens so nothing shows up blank.
    private func openConversation(_ c: ChatSummary) async {
        guard !opening else { return }
        opening = true
        defer { opening = false }
        lockedNote = nil
        let id = c.id
        var locked = await Task.detached(priority: .userInitiated) { History.hasLockedFiles(id) }.value
        if locked, library.state != .unlocked {
            await library.unlock()
            locked = await Task.detached(priority: .userInitiated) { History.hasLockedFiles(id) }.value
        }
        if locked {
            lockedNote = "Unlock with Face ID or your passcode to open this conversation."
            reload()
            return
        }
        // the open one stays as it is (opening it again would stop its reply)
        if id != chat.conversation.id {
            // with any results that arrived while it was locked; never another mode's chat
            guard let saved = History.load(id), Modes.belongs(saved.mode, to: modes.room) else { reload(); return }
            chat.open(saved)
        }
        leave()
    }

    private var lockedRow: some View {
        VStack(alignment: .leading, spacing: 0) {
            // no number: a locked chat's mode can't be read, and the count would tell of other modes' chats
            FxPlainRow("Locked Chats") {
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
