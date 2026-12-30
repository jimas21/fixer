import SwiftUI
import PhotosUI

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
    @State private var trainingId: String? = nil        // the person whose full-body lock is training right now
    @State private var trainPct = 0
    @State private var trainErr: String? = nil
    @State private var lookPick: PhotosPickerItem? = nil // a library photo chosen as a person's look
    @State private var lookForID: String? = nil          // the person that photo is for
    @State private var showLookPicker = false
    @State private var busyLook: String? = nil           // a look being set right now
    @State private var toDelete: RoleRow? = nil          // a person awaiting delete confirmation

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
                    Text("Set a person's look from a photo in your library, or from the first picture you make of them. A full-body lock then keeps their whole figure the same, not just the face — training it runs on your computer for a while and pauses other pictures.")
                        .font(FxFont.sub).foregroundStyle(Fx.text3).padding(.top, 2)
                    if let e = trainErr {
                        note(e)
                    }
                }
            }
            FxButtonRow("New Person", icon: "plus") { newName = ""; askNew = true }
        }
        .task { store.load() }
        .task(id: trainingId) { await pollTrain() }
        .photosPicker(isPresented: $showLookPicker, selection: $lookPick, matching: .images)
        .onChange(of: lookPick) { _, item in setLook(item) }
        .alert("New Person", isPresented: $askNew) {
            TextField("Name", text: $newName)
            Button("Create") { onNew(newName) }
                .disabled(newName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            Button("Cancel", role: .cancel) { }
        } message: {
            Text("Give them a name. You can fill in who they are, and roleplay as them, in Roleplay.")
        }
        .confirmationDialog("Delete this person?",
                            isPresented: Binding(get: { toDelete != nil }, set: { if !$0 { toDelete = nil } }),
                            presenting: toDelete) { row in
            Button("Delete \(row.name)", role: .destructive) { doDelete(row) }
            Button("Cancel", role: .cancel) { toDelete = nil }
        } message: { row in
            Text(row.lock
                 ? "This removes \(row.name) and their trained full-body lock. This can't be undone."
                 : "This removes \(row.name). This can't be undone.")
        }
    }

    private func note(_ text: String) -> some View {
        Text(text).font(FxFont.sub).foregroundStyle(Fx.text3).padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func personRow(_ row: RoleRow) -> some View {
        HStack(spacing: Space.compact) {
            Button { onPick(row) } label: {
                HStack(spacing: Space.compact) {
                    face(row)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(row.name).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(1)
                        Text(row.lock ? "Full-body lock on" : row.face.isEmpty ? "No look yet" : "Look set")
                            .font(FxFont.sub).foregroundStyle(row.lock ? Fx.accentText : Fx.text3)
                    }
                    Spacer(minLength: 0)
                    if pickedID == row.id { FxIcon("checkmark", .s).foregroundStyle(Fx.accentText) }
                }
                .padding(.vertical, 6)
                .contentShape(Rectangle())
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel("\(row.name)\(pickedID == row.id ? ", picked" : "")")
            .contextMenu {
                Button(role: .destructive) { toDelete = row } label: { Label("Delete", systemImage: "trash") }
            }
            lockTrailing(row)
        }
    }

    /// The per-person full-body-lock control: a progress chip while it trains, a seal once it's on, or a Train button.
    @ViewBuilder private func lockTrailing(_ row: RoleRow) -> some View {
        if trainingId == row.id {
            HStack(spacing: 6) {
                FxSpinner()
                Text("\(trainPct)%").font(FxFont.sub).foregroundStyle(Fx.text3)
            }
        } else if row.lock {
            FxIcon("checkmark.seal.fill", .s).foregroundStyle(Fx.accentText).accessibilityLabel("Full-body lock on")
        } else if !row.face.isEmpty && trainingId == nil {
            Button { startTrain(row) } label: {
                Text("Train").font(FxFont.sub).foregroundStyle(Fx.accentText)
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background(Fx.tile, in: Capsule())
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel("Train \(row.name)'s full-body lock")
        } else if trainingId == nil {
            // No look yet — set one from a photo in the library, then the Train chip appears.
            if busyLook == row.id {
                FxSpinner()
            } else {
                Button { lookForID = row.id; showLookPicker = true } label: {
                    Text("Set look").font(FxFont.sub).foregroundStyle(Fx.accentText)
                        .padding(.horizontal, 10).padding(.vertical, 6)
                        .background(Fx.tile, in: Capsule())
                }
                .buttonStyle(FxPressStyle())
                .accessibilityLabel("Set \(row.name)'s look from a photo")
            }
        }
    }

    private func doDelete(_ row: RoleRow) {
        toDelete = nil
        trainErr = nil
        Task {
            do {
                try await store.delete(row.id)       // run() refreshes the list; the server also clears any trained lock
                if pickedID == row.id { onClear() }
            } catch { trainErr = error.localizedDescription }
        }
    }

    private func setLook(_ item: PhotosPickerItem?) {
        guard let item, let id = lookForID else { return }
        lookPick = nil
        busyLook = id
        trainErr = nil
        Task {
            defer { busyLook = nil; lookForID = nil }
            if let data = try? await item.loadTransferable(type: Data.self), let ui = UIImage(data: data) {
                do { try await store.setFace(id, image: ui); store.load() }
                catch { trainErr = error.localizedDescription }
            } else {
                trainErr = "Couldn't read that photo."
            }
        }
    }

    private func startTrain(_ row: RoleRow) {
        trainErr = nil
        Task {
            do {
                let t = try await store.train(row.id)
                trainPct = t.percent
                trainingId = row.id                      // triggers the poll task
            } catch {
                trainErr = error.localizedDescription
            }
        }
    }

    private func pollTrain() async {
        guard let id = trainingId else { return }
        while !Task.isCancelled {
            guard let t = try? await store.trainStatus(id) else { break }
            trainPct = t.percent
            if !t.training {
                if t.error != nil { trainErr = "Training didn't finish." }
                store.load()                             // refresh rows so the lock shows
                trainingId = nil
                break
            }
            try? await Task.sleep(nanoseconds: 6_000_000_000)
        }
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
