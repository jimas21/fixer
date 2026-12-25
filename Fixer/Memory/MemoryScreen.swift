import SwiftUI

/// Everything Fixer remembers: read, search, change, add or delete it.
struct MemoryScreen: View {
    private let leading: FxLeading
    @ObservedObject private var store = MemoryStore.shared
    @State private var search = ""
    @State private var editing: Memo?
    @State private var adding = false
    @State private var askAll = false

    init(leading: FxLeading = .back) { self.leading = leading }

    private var shown: [Memo] {
        let q = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return q.isEmpty ? store.memos : store.memos.filter { $0.text.localizedCaseInsensitiveContains(q) }
    }

    var body: some View {
        FxPage("Memory", leading: leading, trailing: {
            FxCircleButton("plus", label: "Add Memory") { adding = true }
        }) {
            unlockGroup
            switches
            FxSearch("Search Memories", text: $search).padding(.top, Space.gap)
            memories
            deleteAll
        }
        .confirmationDialog("Delete All Memories?", isPresented: $askAll, titleVisibility: .visible) {
            Button("Delete All", role: .destructive) { store.deleteAll() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This can’t be undone.")
        }
        .sheet(item: $editing) { memo in MemoEditor(memo: memo) }
        .sheet(isPresented: $adding) { MemoEditor(memo: nil) }
        .onAppear { store.load() }
    }

    @ViewBuilder private var unlockGroup: some View {
        if store.locked {
            FxGroup {
                FxButtonRow("Unlock", icon: "lock") { Task { await store.unlock() } }
            }
        }
    }

    private var switches: some View {
        FxGroup {
            FxToggleRow("Use in Chats", isOn: $store.use)
            FxToggleRow("Save Automatically", isOn: $store.auto).disabled(!store.use)
        }
    }

    /// Up to 60 sit on one card; more are drawn lazily, straight on the canvas.
    @ViewBuilder private var memories: some View {
        if shown.isEmpty {
            if !store.locked {
                Text(search.isEmpty ? "No Memories" : "No Results")
                    .font(FxFont.sub)
                    .foregroundStyle(Fx.text3)
                    .frame(maxWidth: .infinity)
                    .padding(.top, Space.group)
            }
        } else if shown.count > 60 {
            FxLabel("Memories").padding(.top, Space.group).padding(.bottom, Space.tight)
            LazyVStack(spacing: 0) {
                ForEach(shown) { memo in plainRow(memo) }
            }
        } else {
            FxGroup("Memories") {
                ForEach(shown) { memo in cardRow(memo) }
            }
        }
    }

    private func cardRow(_ memo: Memo) -> some View {
        Button { editing = memo } label: { FxRow(memo.text, chevron: true) }
            .buttonStyle(FxPressStyle())
            .contextMenu { menu(memo) }
            .swipeToDelete("Memory") { store.delete(memo.id) }
    }

    private func plainRow(_ memo: Memo) -> some View {
        Button { editing = memo } label: {
            FxPlainRow(memo.text, leading: { EmptyView() }, trailing: {
                FxIcon("chevron.right", .s).foregroundStyle(Fx.offDot)
            })
        }
        .buttonStyle(FxPressStyle())
        .contextMenu { menu(memo) }
        .swipeToDelete("Memory") { store.delete(memo.id) }
    }

    @ViewBuilder private func menu(_ memo: Memo) -> some View {
        Button { Clip.copy(memo.text) } label: { Label("Copy", systemImage: "doc.on.doc") }
        Button(role: .destructive) { store.delete(memo.id) } label: { Label("Delete", systemImage: "trash") }
    }

    @ViewBuilder private var deleteAll: some View {
        if !store.memos.isEmpty || store.locked {
            FxGroup {
                FxButtonRow("Delete All Memories", tint: Fx.danger) { askAll = true }
            }
        }
    }
}

/// Writes or changes one memory.
struct MemoEditor: View {
    let memo: Memo?
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @FocusState private var typing: Bool

    var body: some View {
        FxSheet(memo == nil ? "New Memory" : "Memory", done: "Save", onDone: { save() }) {
            FxBox {
                TextField("Memory", text: $text, prompt: Text("Memory").foregroundStyle(Fx.text4), axis: .vertical)
                    .font(FxFont.body)
                    .foregroundStyle(Fx.text)
                    .tint(Fx.accentText)
                    .lineLimit(3...12)
                    .focused($typing)
            }
            details
        }
        .onAppear { text = memo?.text ?? ""; typing = memo == nil }
    }

    @ViewBuilder private var details: some View {
        if let memo {
            FxSheetRows {
                FxRow("Added", value: day(memo.added))
                if day(memo.changed) != day(memo.added) {
                    FxRow("Changed", value: day(memo.changed))
                }
                FxRow("Added by", value: memo.byFixer ? "Fixer" : "You")
                FxButtonRow("Delete", icon: "trash", tint: Fx.danger) {
                    MemoryStore.shared.delete(memo.id)
                    dismiss()
                }
            }
            .padding(.top, Space.compact)
        }
    }

    private func day(_ date: Date) -> String { date.formatted(date: .abbreviated, time: .omitted) }

    /// Empty words change nothing.
    private func save() {
        if !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            if let memo { MemoryStore.shared.edit(memo.id, text: text) } else { MemoryStore.shared.add(text, byFixer: false) }
        }
        dismiss()
    }
}

/// In the chat, under a reply: what was just remembered, changed or forgotten. Tap to change it.
struct MemoryNote: View {
    let id: UUID
    let action: String
    @ObservedObject private var store = MemoryStore.shared
    @State private var editing: Memo?

    var body: some View {
        let memo = store.memos.first { $0.id == id }
        Button { editing = memo } label: {
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                FxIcon("bookmark", .s)
                Text(label(memo)).multilineTextAlignment(.leading)
            }
            .font(FxFont.small)
            .foregroundStyle(Fx.text3)
            .padding(.horizontal, Space.half)
            .frame(minHeight: Size.touch, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .disabled(memo == nil)
        .contextMenu {
            if memo != nil {
                Button(role: .destructive) { store.delete(id) } label: { Label("Delete", systemImage: "trash") }
            }
        }
        .sheet(item: $editing) { memo in MemoEditor(memo: memo) }
    }

    private func label(_ memo: Memo?) -> String {
        guard let memo else { return action == "forget" ? "Deleted" : "Unavailable" }
        return (action == "change" ? "Updated: " : "Saved: ") + memo.text
    }
}
