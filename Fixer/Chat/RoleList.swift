import SwiftUI

/// One character in the list, with its chat on this phone.
private struct RoleItem: Identifiable {
    let tag: RoleTag
    let row: RoleRow?                               // nil: the computer didn't name it
    let chat: ChatSummary?
    var id: String { tag.id.lowercased() }
}

/// The Roleplay part of History: this mode's characters, each with its chat.
struct RoleList<Status: View>: View {
    private let chat: Chat
    private let chats: [ChatSummary]                // this mode's chats with a character, newest first
    private let status: (ChatSummary) -> Status
    private let onOpen: (ChatSummary) -> Void
    private let onDeleted: () -> Void
    private let onChat: () -> Void
    @ObservedObject private var store = RoleStore.shared
    @State private var swiping = false
    @State private var opening: String?
    @State private var failed: String?
    @State private var editing: RoleTag?
    @State private var asked: RoleItem?

    init(chat: Chat, chats: [ChatSummary], status: @escaping (ChatSummary) -> Status, onOpen: @escaping (ChatSummary) -> Void,
         onDeleted: @escaping () -> Void, onChat: @escaping () -> Void) {
        self.chat = chat
        self.chats = chats
        self.status = status
        self.onOpen = onOpen
        self.onDeleted = onDeleted
        self.onChat = onChat
    }

    /// The computer's list, then the chats here that it did not name. By the last message; one without a chat comes first.
    private var items: [RoleItem] {
        var out: [RoleItem] = []
        var named: Set<String> = []
        for row in store.rows {
            let key = row.id.lowercased()
            named.insert(key)
            let bound = chats.first(where: { $0.id == row.chat })
            let mine = bound ?? chats.first(where: { $0.role?.id.lowercased() == key })
            out.append(RoleItem(tag: row.tag, row: row, chat: mine))
        }
        for c in chats {
            guard let tag = c.role, named.insert(tag.id.lowercased()).inserted else { continue }
            out.append(RoleItem(tag: tag, row: nil, chat: c))
        }
        return out.sorted { a, b in
            let first: Date = a.chat?.updated ?? Date.distantFuture
            let second: Date = b.chat?.updated ?? Date.distantFuture
            return first > second
        }
    }

    private var asksToDelete: Binding<Bool> {
        Binding<Bool>(get: { asked != nil }, set: { if !$0 { asked = nil } })
    }

    var body: some View {
        rows
            .padding(.top, Space.compact)
            .sheet(item: $editing, onDismiss: onDeleted) { tag in
                FxSheetStack { RolePage(chat: chat, id: tag.id, onChat: onChat) }
            }
            .confirmationDialog("Delete \(asked?.tag.name ?? "Character") and the chat?", isPresented: asksToDelete,
                                titleVisibility: .visible, presenting: asked) { item in
                Button("Delete", role: .destructive) { delete(item) }
                Button("Cancel", role: .cancel) {}
            }
    }

    private var rows: some View {
        let all = items
        let shut = store.phase == .shut || store.phase == .locked
        let known = store.phase == .open || store.phase == .away
        return LazyVStack(alignment: .leading, spacing: 0) {
            if shut { lockedRow }
            if let line = failed ?? store.failed {
                FxErrorRow(line).padding(.vertical, Space.compact)
            }
            if all.isEmpty, known {
                Text("No Characters")
                    .font(FxFont.sub).foregroundStyle(Fx.text3)
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 32)
            }
            ForEach(all) { item in row(item) }
        }
    }

    private var lockedRow: some View {
        FxPlainRow("Characters Locked") {
            FxIcon("lock")
        } trailing: {
            FxButton("Unlock", kind: .small) {
                Task {
                    await AppLock.shared.unlock()
                    store.load()
                }
            }
        }
    }

    private func row(_ item: RoleItem) -> some View {
        Button {
            guard !swiping else { return }          // the end of a swipe is not a tap on the row
            open(item)
        } label: {
            FxPlainRow(item.tag.name, detail: item.chat?.detail, picked: item.chat?.id == chat.conversation.id) {
                RoleFace(tag: item.tag)
            } trailing: {
                if opening == item.id {
                    FxSpinner()
                } else if let c = item.chat {
                    status(c)
                }
            }
        }
        .buttonStyle(FxPressStyle())
        .contentShape(.contextMenuPreview, RoundedRectangle(cornerRadius: Radius.bubble, style: .continuous))
        .contextMenu {
            if item.row != nil {
                Button { editing = item.tag } label: { Label("Edit", systemImage: "pencil") }
            }
            Button(role: .destructive) { asked = item } label: { Label("Delete", systemImage: "trash") }
        }
        .swipeToDelete(item.tag.name, swiping: $swiping) { asked = item }
    }

    /// Its chat here, when the computer has the character bound to that one; else the computer is asked first.
    private func open(_ item: RoleItem) {
        if let c = item.chat, item.row == nil || item.row?.chat == c.id {
            onOpen(c)
            return
        }
        guard opening == nil else { return }
        opening = item.id
        failed = nil
        Task {
            do {
                try await RoleStore.openChat(item.tag, known: item.chat?.id ?? item.row?.chat, in: chat)
                onChat()
            } catch { say(error) }
            opening = nil
        }
    }

    private func delete(_ item: RoleItem) {
        failed = nil
        Task {
            do {
                if item.row != nil { try await store.delete(item.tag.id) }
                if let c = item.chat { chat.deleteConversation(c.id) }
                onDeleted()
            } catch { say(error) }
        }
    }

    private func say(_ error: Error) {
        if error is CancellationError { return }
        failed = error.localizedDescription
    }
}

extension RoleStore {
    /// The chats with this character on this phone, in the mode on screen, newest first.
    static func chats(of id: String) async -> [UUID] {
        let room = Modes.shared.room
        let key = id.lowercased()
        let rows = await Task.detached(priority: .userInitiated) { History.summaries().rows }.value
        return rows.filter { $0.role?.id.lowercased() == key && Modes.belongs($0.mode, to: room) }.map { $0.id }
    }

    /// Binds the character to its chat here, or to a new one, and shows it.
    static func openChat(_ tag: RoleTag, known: UUID?, in chat: Chat) async throws {
        let here = await chats(of: tag.id)
        var id = here.first ?? known ?? UUID()
        if let known, here.contains(known) { id = known }
        if History.hasLockedFiles(id) {
            await AppLock.shared.unlock()
            if History.hasLockedFiles(id) { throw PCError.server("Unlock Fixer and try again.") }
        }
        let c = try await shared.open(tag.id, chat: id)
        chat.openRole(c, chat: id)
    }
}
