import SwiftUI

// 12-29: pick pictures from Fixer's own Library while making, as an alternative to the iOS photo library (which never
// holds Fixer's generated pictures unless they were saved out). Reuses LibraryStore and the Library's own visibility
// rules, so it shows exactly the pictures of the mode the owner is in, and nothing while the Library is locked.
struct MakeLibraryPicker: View {
    let maxCount: Int
    let onPick: ([UUID]) -> Void

    @ObservedObject private var store = LibraryStore.shared
    @Environment(\.dismiss) private var dismiss
    @State private var picked: [UUID] = []

    private let columns = [GridItem(.adaptive(minimum: 110), spacing: 4)]
    private var pics: [LibraryEntry] { LibraryScreen.visible(store.entries, .pictures) }

    var body: some View {
        NavigationStack {
            Group {
                switch store.state {
                case .unlocked:
                    if pics.isEmpty {
                        FxEmpty("No Pictures", icon: "photo.stack")
                    } else {
                        ScrollView {
                            LazyVGrid(columns: columns, spacing: 4) { ForEach(pics) { tile($0) } }
                                .padding(Space.compact)
                        }
                    }
                case .locked, .unlocking:
                    FxEmpty("Library Locked", icon: "lock", button: "Unlock",
                            working: store.state == .unlocking, note: store.message) { Task { await store.unlock() } }
                case .unavailable(let why):
                    FxEmpty(why, icon: "lock")
                }
            }
            .navigationTitle("Your Library")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button(picked.isEmpty ? "Add" : "Add \(picked.count)") { onPick(picked); dismiss() }
                        .disabled(picked.isEmpty)
                }
            }
            .task { if store.state != .unlocked { await store.unlock(automatic: true) } }
        }
    }

    private func tile(_ e: LibraryEntry) -> some View {
        let idx = picked.firstIndex(of: e.id)
        return Button {
            if let idx { picked.remove(at: idx) }
            else if picked.count < maxCount { picked.append(e.id) }
        } label: {
            Fx.tile
                .aspectRatio(1, contentMode: .fit)
                .overlay {
                    if let t = store.thumbnail(for: e) {
                        Image(uiImage: t).resizable().scaledToFill()
                    } else {
                        FxIcon("photo").foregroundStyle(Fx.text2)
                    }
                }
                .clipShape(RoundedRectangle(cornerRadius: Radius.grid, style: .continuous))
                .overlay(alignment: .bottomTrailing) {
                    PickMark(on: idx != nil).background(Circle().fill(Fx.canvas)).padding(4)
                }
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel("Library picture\(idx != nil ? ", chosen \(idx! + 1)" : "")")
    }
}
