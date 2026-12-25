import SwiftUI

/// Everything Fixer remembers: read, search, change, add or delete it.
struct MemoryScreen: View {
    @ObservedObject private var store = MemoryStore.shared
    @State private var search = ""
    @State private var editing: Memo?
    @State private var adding = false
    @State private var askAll = false

    private var shown: [Memo] {
        let q = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return q.isEmpty ? store.memos : store.memos.filter { $0.text.localizedCaseInsensitiveContains(q) }
    }

    var body: some View {
        List {
            if store.locked {
                Section {
                    Button { Task { await store.unlock() } } label: { Label("Unlock to see your memories", systemImage: "faceid") }
                }
            }
            Section {
                Toggle("Use memory in chats", isOn: $store.use)
                Toggle("Save by itself", isOn: $store.auto).disabled(!store.use)
            } footer: {
                Text(store.auto ? "Fixer notes lasting things you tell it and shows each one in the chat, where you can change or undo it."
                                : "Fixer only saves something when you ask it to.")
            }
            Section {
                ForEach(shown) { memo in
                    Button { editing = memo } label: {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(memo.text).foregroundStyle(.primary).multilineTextAlignment(.leading)
                            Text((memo.byFixer ? "Noted by Fixer" : "Added by you") + ", "
                                 + memo.changed.formatted(date: .abbreviated, time: .omitted))
                                .font(.footnote).foregroundStyle(.secondary)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .swipeActions {
                        Button("Delete", role: .destructive) { store.delete(memo.id) }
                    }
                    .contextMenu {
                        Button { Clip.copy(memo.text) } label: { Label("Copy", systemImage: "doc.on.doc") }
                        Button(role: .destructive) { store.delete(memo.id) } label: { Label("Delete", systemImage: "trash") }
                    }
                }
                if shown.isEmpty, !store.locked {
                    Text(search.isEmpty ? "Nothing yet. Tell Fixer something to remember, or add it with +." : "No memory has those words.")
                        .foregroundStyle(.secondary)
                }
            } header: {
                Text(store.memos.isEmpty ? "Memories" : "Memories (\(store.memos.count))")
            } footer: {
                Text("Kept only on this iPhone, encrypted, and never in a backup. When you send a message they go encrypted to your "
                     + "computer, which uses them for that answer and doesn't store them.")
            }
            if !store.memos.isEmpty || store.locked {
                Section {
                    Button("Delete all memories", role: .destructive) { askAll = true }
                }
            }
        }
        .searchable(text: $search, prompt: "Search memories")
        .navigationTitle("Memory")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button { adding = true } label: { Image(systemName: "plus") }.accessibilityLabel("Add a memory")
            }
        }
        .confirmationDialog("Delete every memory?", isPresented: $askAll, titleVisibility: .visible) {
            Button("Delete all", role: .destructive) { store.deleteAll() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This can't be undone.")
        }
        .sheet(item: $editing) { memo in MemoEditor(memo: memo) }
        .sheet(isPresented: $adding) { MemoEditor(memo: nil) }
        .onAppear { store.load() }
    }
}

/// Writes or changes one memory.
struct MemoEditor: View {
    let memo: Memo?
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @FocusState private var typing: Bool

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("For example: I train for a marathon in spring", text: $text, axis: .vertical)
                        .lineLimit(3...12)
                        .focused($typing)
                } footer: {
                    Text("One thing per memory works best.")
                }
                if let memo {
                    Section {
                        Button("Delete this memory", role: .destructive) { MemoryStore.shared.delete(memo.id); dismiss() }
                    }
                }
            }
            .navigationTitle(memo == nil ? "New memory" : "Memory")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        if let memo { MemoryStore.shared.edit(memo.id, text: text) } else { MemoryStore.shared.add(text, byFixer: false) }
                        dismiss()
                    }
                    .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
            .onAppear { text = memo?.text ?? ""; typing = memo == nil }
        }
        .presentationDetents([.medium, .large])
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
                Image(systemName: "bookmark")
                Text(label(memo)).multilineTextAlignment(.leading)
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            .padding(.horizontal, 10)
            .frame(minHeight: 44, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(memo == nil)
        .contextMenu {
            if memo != nil {
                Button(role: .destructive) { store.delete(id) } label: { Label("Forget this", systemImage: "trash") }
            }
        }
        .sheet(item: $editing) { memo in MemoEditor(memo: memo) }
    }

    private func label(_ memo: Memo?) -> String {
        guard let memo else { return action == "forget" ? "Forgot a memory" : "A memory that is gone or locked now" }
        return (action == "change" ? "Memory updated: " : "Remembered: ") + memo.text
    }
}
