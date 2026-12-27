import SwiftUI
import UIKit

/// A character: a short form for a new one, and everything the computer keeps of it afterwards.
struct RolePage: View {
    let chat: Chat
    let onChat: () -> Void                  // its chat has been opened
    @ObservedObject private var store = RoleStore.shared
    @Environment(\.dismiss) private var dismiss
    @State private var id: String?          // nil: not made yet
    @State private var newID = UUID().uuidString
    @State private var kept: RoleCharacter?
    @State private var name = ""
    @State private var age = ""
    @State private var texts: [String: String] = [:]
    @State private var working: String?     // what is being done
    @State private var failed: String?
    @State private var asking = false
    @State private var making: Task<Void, Never>?

    init(chat: Chat, id: String?, onChat: @escaping () -> Void = {}) {
        self.chat = chat
        self.onChat = onChat
        _id = State(initialValue: id)
    }

    private var fields: [RoleField] {
        if id == nil { return [.who, .textsLike, .look] }
        return RoleField.allCases
    }

    var body: some View {
        FxPage(id == nil ? "New Character" : kept?.row.name ?? "Character", leading: .close) {
            if id != nil, kept == nil {
                if failed == nil { FxLoading().padding(.top, Space.gap) }
            } else {
                form
            }
            if let failed { FxErrorRow(failed).padding(.top, Space.gap) }
            buttons
        }
        .task { await load() }
        .onDisappear { if kept == nil { making?.cancel() } }
        .confirmationDialog("Delete \(name) and the chat?", isPresented: $asking, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { delete() }
            Button("Cancel", role: .cancel) {}
        }
    }

    @ViewBuilder private var form: some View {
        if let kept {
            VStack(spacing: Space.compact) {
                RoleFace(tag: kept.row.tag, size: 112)
                if !kept.row.face.isEmpty { FxButton("New Face", kind: .small) { newFace() } }
            }
            .frame(maxWidth: .infinity)
            .padding(.top, Space.gap)
        }
        FxGroup("Name") { FxFieldRow("Name", text: $name) }
        FxGroup("Age") { FxFieldRow("Age", text: $age).keyboardType(.numberPad) }
        ForEach(fields) { field in
            FxGroup(field.title) { FxFieldRow(field.title, text: text(field), lines: 1...10) }
        }
        if let kept {
            FxGroup {
                FxToggleRow("Messages First", isOn: Binding<Bool>(get: { kept.row.writesFirst }, set: { writeFirst($0) }))
            }
            .disabled(working != nil)
        }
        if let notes = kept?.remembers, !notes.isEmpty {
            FxGroup("What They Remember") {
                ForEach(notes) { note in noteRow(note) }
            }
        }
    }

    private func noteRow(_ note: RoleNote) -> some View {
        HStack(spacing: Space.tight) {
            Text(verbatim: note.text).font(FxFont.body).foregroundStyle(Fx.text)
            Spacer(minLength: 0)
            Button { save([:], forget: [note.id]) } label: {
                FxIcon("trash", .s).foregroundStyle(Fx.text3).iconButton()
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel("Delete")
        }
        .padding(.vertical, 8)
    }

    private var buttons: some View {
        VStack(spacing: Space.compact) {
            if id == nil {
                FxButton(working ?? "Create", wide: true, working: working != nil) { make() }
            } else if kept != nil {
                if changes.isEmpty {
                    FxButton(working ?? "Chat", wide: true, working: working != nil) { openChat() }
                } else {
                    FxButton(working ?? "Save", wide: true, working: working != nil) { save(changes, forget: []) }
                }
                FxButton("Delete", kind: .dangerText) { asking = true }
            }
        }
        .disabled(working != nil)
        .frame(maxWidth: .infinity)
        .padding(.top, Space.group)
    }

    private func text(_ field: RoleField) -> Binding<String> {
        Binding<String>(get: { texts[field.rawValue] ?? "" }, set: { texts[field.rawValue] = $0 })
    }

    private var typedAge: Int? { Int(age.trimmingCharacters(in: .whitespacesAndNewlines)) }

    /// Only what is different from what the computer keeps.
    private var changes: [String: Any] {
        guard let kept else { return [:] }
        var out: [String: Any] = [:]
        if name != kept.row.name { out["name"] = name }
        if age != String(kept.row.age) { out["age"] = typedAge ?? 0 }
        for field in RoleField.allCases {
            let now = texts[field.rawValue] ?? ""
            let before = kept.texts[field.rawValue] ?? ""
            if now != before { out[field.rawValue] = now }
        }
        return out
    }

    private func show(_ c: RoleCharacter) {
        kept = c
        name = c.row.name
        age = String(c.row.age)
        texts = c.texts
        id = c.id
    }

    private func load() async {
        guard let id, kept == nil else { return }
        do {
            let c = try await store.get(id)
            show(c)
        } catch { say(error) }
    }

    private func say(_ error: Error) {
        if error is CancellationError { return }
        failed = error.localizedDescription
    }

    private func run(_ title: String, _ work: @escaping @MainActor () async throws -> Void) {
        guard working == nil else { return }
        UIApplication.dismissKeyboard()
        working = title
        failed = nil
        making = Task { @MainActor in
            do { try await work() } catch { say(error) }
            working = nil
        }
    }

    private func make() {
        var sent: [String: Any] = ["name": name.trimmingCharacters(in: .whitespacesAndNewlines)]
        if let typedAge { sent["age"] = typedAge }
        for field in fields {
            let words = (texts[field.rawValue] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if !words.isEmpty { sent[field.rawValue] = words }
        }
        let ready = sent
        run("Creating…") {
            let c = try await store.make(newID, fields: ready, status: { working = $0 })
            show(c)
            RoleAlerts.ask()
        }
    }

    private func save(_ fields: [String: Any], forget: [Int]) {
        guard let id else { return }
        let typed = (name: name, age: age, texts: texts)
        let onlyNotes = fields.isEmpty || fields["writes_first"] != nil
        run("Saving…") {
            let c = try await store.save(id, fields: fields, forget: forget, status: { working = $0 })
            show(c)
            if fields["writes_first"] as? Bool == false, let own = c.row.chat { chat.dropLater(own) }
            if onlyNotes {                      // what is typed and not saved yet stays
                name = typed.name
                age = typed.age
                texts = typed.texts
            }
        }
    }

    private func writeFirst(_ on: Bool) {
        if on { RoleAlerts.ask() }
        save(["writes_first": on], forget: [])
    }

    private func newFace() {
        guard let id else { return }
        let typed = (name: name, age: age, texts: texts)
        run("Saving…") {
            let c = try await store.newFace(id)
            show(c)
            name = typed.name                   // what is typed and not saved yet stays
            age = typed.age
            texts = typed.texts
        }
    }

    private func openChat() {
        guard let kept else { return }
        run("Opening…") {
            try await RoleStore.openChat(kept.row.tag, known: kept.row.chat, in: chat)
            dismiss()
            onChat()
        }
    }

    private func delete() {
        guard let kept else { return }
        run("Deleting…") {
            let mine = await RoleStore.chats(of: kept.id)
            try await store.delete(kept.id)
            for one in mine { chat.deleteConversation(one) }
            dismiss()
        }
    }
}
