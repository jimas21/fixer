import SwiftUI

// 12-29: "Draw as a saved person" in Make. A person is a chatless library character (a "doll") that every mode sees.
// Pick one here and Make locks the picture to them — their seed, their pinned base, and their one reference face
// swapped on after the draw — so they look the same in every picture, the way consistent-character tools work. The
// first picture of a new person sets their look: the phone keeps that photo as their face (set_face, which needs the
// mode key the phone holds), and from then on the computer swaps it on. The lock itself is done on the computer from
// the person's id plus the mode key the request carries; the key never rides the draw queue.
extension CreateScreen {
    /// The row in Make that opens the People page, listed beside Add-ons / Body.
    @ViewBuilder var peopleRow: some View {
        if mode == "picture", effectiveTarget == .new, recipe != nil {
            FxButtonRow("Person", icon: "person.crop.circle", value: dollName ?? "Anyone", chevron: true) {
                focus = nil
                Self.hideKeyboard()
                makePage = .people
            }
        }
    }

    var peopleSheetPage: some View {
        FxSheet("Person") {
            MakePeoplePicker(pickedID: doll, onPick: { pickDoll($0) }, onClear: { clearDoll() }, onNew: { makeNewPerson($0) })
        }
    }

    func pickDoll(_ row: RoleRow) {
        doll = row.id
        dollName = row.name
        dollFaceless = row.face.isEmpty
        makePage = nil
    }

    func clearDoll() {
        doll = nil
        dollName = nil
        dollFaceless = false
    }

    func makeNewPerson(_ name: String) {
        let clean = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return }
        Task {
            do {
                let made = try await RoleStore.shared.makeDoll(UUID().uuidString, name: clean)
                await RoleStore.shared.refresh()
                doll = made.id
                dollName = made.row.name
                dollFaceless = made.row.face.isEmpty
                makePage = nil
            } catch {
                makeToast = FxToast("Couldn't make the person. Check that your computer is on and unlocked.")
            }
        }
    }

    /// The first picture of a faceless person becomes their locked face, kept by the phone (with its key). Once only:
    /// `dollCapturePending` is set when a make of a faceless person starts, and cleared here on the first picture.
    func captureDollFace(_ id: String, _ image: UIImage) {
        guard dollCapturePending else { return }
        dollCapturePending = false
        dollFaceless = false
        Task { try? await RoleStore.shared.setFace(id, image: image) }
    }
}

/// The list of saved people to draw as, with a way to make a new one.
struct MakePeoplePicker: View {
    @ObservedObject private var store = RoleStore.shared
    let pickedID: String?
    let onPick: (RoleRow) -> Void
    let onClear: () -> Void
    let onNew: (String) -> Void

    @State private var askNew = false
    @State private var newName = ""

    private var people: [RoleRow] { store.rows.filter { $0.chat == nil } }

    var body: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            Text("Draw as a saved person so they stay the same in every picture. The first picture you make of a new person sets their look.")
                .font(FxFont.sub).foregroundStyle(Fx.text3)
            if pickedID != nil {
                FxButtonRow("Anyone", icon: "person.crop.circle.badge.xmark") { onClear() }
            }
            switch store.phase {
            case .shut, .locked:
                note("Unlock Fixer to pick a person.")
            case .away:
                note("Your computer isn't reachable right now.")
            default:
                if people.isEmpty {
                    note("No people yet. Make one below.")
                } else {
                    ForEach(people) { row in personRow(row) }
                }
            }
            FxButtonRow("New Person", icon: "plus") { newName = ""; askNew = true }
        }
        .task { store.load() }
        .alert("New Person", isPresented: $askNew) {
            TextField("Name", text: $newName)
            Button("Create") { onNew(newName) }
                .disabled(newName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            Button("Cancel", role: .cancel) { }
        } message: {
            Text("Give them a name. You can fill in who they are, and roleplay as them, in Roleplay.")
        }
    }

    private func note(_ text: String) -> some View {
        Text(text).font(FxFont.sub).foregroundStyle(Fx.text3).padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func personRow(_ row: RoleRow) -> some View {
        Button { onPick(row) } label: {
            HStack(spacing: Space.compact) {
                face(row)
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.name).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(1)
                    Text(row.face.isEmpty ? "Look set by the first picture" : "Look set")
                        .font(FxFont.sub).foregroundStyle(Fx.text3)
                }
                Spacer(minLength: 0)
                if pickedID == row.id { FxIcon("checkmark", .s).foregroundStyle(Fx.accentText) }
            }
            .padding(.vertical, 6)
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel("\(row.name)\(pickedID == row.id ? ", picked" : "")")
    }

    @ViewBuilder private func face(_ row: RoleRow) -> some View {
        ZStack {
            Fx.tile
            if let img = store.faces[RoleStore.faceKey(row.tag)] {
                Image(uiImage: img).resizable().scaledToFill()
            } else {
                FxIcon("person.fill", .s).foregroundStyle(Fx.text3)
            }
        }
        .frame(width: 46, height: 46)
        .clipShape(Circle())
        .task(id: RoleStore.faceKey(row.tag)) { await store.loadFace(row.tag) }
    }
}
