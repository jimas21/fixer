import PhotosUI
import SwiftUI
import UIKit

/// The saved songs and albums, newest first. It sits inside a page's scroll view: Make's Songs chip and the Library's
/// Songs filter show the same list.
struct SongList: View {
    private let query: String
    private let picked: Binding<Set<UUID>>?          // Select mode: rows are ticked, with no swipe and no menu
    @ObservedObject private var store = SongStore.shared
    @ObservedObject private var player = SongPlayer.shared
    @ObservedObject private var library = LibraryStore.shared
    @EnvironmentObject private var router: AppRouter
    @State private var shownLyrics: UUID?
    @State private var openAlbums: Set<String> = []
    @State private var artTarget: ArtTarget?                 // "New Artwork" is asking for a wish
    @State private var artWish = ""
    @State private var photoKey: String?                     // "Choose Artwork" is open for this key
    @State private var photoTarget: String?                  // the key the chosen photo is for (survives the picker closing)
    @State private var photoItem: PhotosPickerItem?

    private struct ArtTarget: Identifiable {
        let id: String                                       // the artwork key
        let title, tags, lyrics, idea: String
    }

    init(query: String = "", picked: Binding<Set<UUID>>? = nil) {
        self.query = query
        self.picked = picked
    }

    /// The songs listed for these words, album tracks included.
    var ids: [UUID] {
        shown.flatMap { entry -> [UUID] in
            switch entry {
            case .song(let s): return [s.id]
            case .album(_, _, let tracks): return tracks.map(\.id)
            }
        }
    }

    private var words: String { query.trimmingCharacters(in: .whitespacesAndNewlines) }

    private func matches(_ s: SongItem) -> Bool {
        [s.title, s.albumTitle ?? "", s.idea, s.tags].contains { $0.localizedCaseInsensitiveContains(words) }
    }

    private var shown: [SongStore.Entry] {
        if words.isEmpty { return store.entries }
        return store.entries.filter { entry in
            switch entry {
            case .song(let s): return matches(s)
            case .album(_, let title, let tracks):
                return title.localizedCaseInsensitiveContains(words) || tracks.contains { matches($0) }
            }
        }
    }

    var body: some View {
        rows
            .task { if store.locked { await LibraryStore.shared.unlock(automatic: true) } }   // once, when the list appears
            .alert("New Artwork", isPresented: Binding(get: { artTarget != nil }, set: { if !$0 { artTarget = nil } })) {
                TextField("Description (Optional)", text: $artWish)
                Button("Paint") { paintWished() }
                Button("Cancel", role: .cancel) { artTarget = nil }
            }
            .photosPicker(isPresented: Binding(get: { photoKey != nil }, set: { if !$0 { photoKey = nil } }),
                          selection: $photoItem, matching: .images)
            .onChange(of: photoItem) { _, item in takePhoto(item) }
    }

    private var rows: some View {
        LazyVStack(spacing: 0) {
            if store.locked {
                FxEmpty("Songs Locked", icon: "lock", button: "Unlock", working: library.state == .unlocking) {
                    Task { await LibraryStore.shared.unlock() }
                }
            } else if store.songs.isEmpty, !store.running {
                FxEmpty("No Songs", icon: "music.note")
            } else if !store.songs.isEmpty, shown.isEmpty {
                FxEmpty("No Results", icon: "magnifyingglass")
            }
            ForEach(shown) { entry in
                if let picked {
                    pickRow(entry, picked)
                } else {
                    row(entry)
                }
            }
        }
    }

    @ViewBuilder private func row(_ entry: SongStore.Entry) -> some View {
        switch entry {
        case .song(let s):
            songRow(s).swipeToDelete(s.displayTitle) { store.delete(s) }
        case .album(let id, let title, let tracks):
            albumCard(id, title, tracks)
                .swipeToDelete(title, enabled: !openAlbums.contains(id)) { store.deleteAlbum(id) }
        }
    }

    /// A song, or an album standing for all its tracks.
    private func pickRow(_ entry: SongStore.Entry, _ picked: Binding<Set<UUID>>) -> some View {
        let title: String, art: String, icon: String, ids: [UUID]
        switch entry {
        case .song(let s):
            title = s.displayTitle
            art = s.artKey
            icon = "music.note"
            ids = [s.id]
        case .album(let id, let name, let tracks):
            title = name
            art = id
            icon = "square.stack"
            ids = tracks.map(\.id)
        }
        let on = ids.allSatisfy { picked.wrappedValue.contains($0) }
        return Button {
            if on { picked.wrappedValue.subtract(ids) } else { picked.wrappedValue.formUnion(ids) }
        } label: {
            HStack(spacing: Space.compact) {
                PickMark(on: on)
                artThumb(art, side: Size.art, placeholder: icon)
                Text(title).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(1)
                Spacer(minLength: 0)
            }
            .frame(maxWidth: .infinity, minHeight: Size.plainRow, alignment: .leading)
            .contentShape(Rectangle())
            .overlay(alignment: .bottom) { divider }
        }
        .buttonStyle(FxPressStyle())
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    // MARK: artwork

    private func paint(_ key: String, _ title: String, _ songs: [SongItem]) {
        let first = songs.first
        artWish = ""
        artTarget = ArtTarget(id: key, title: title, tags: first?.tags ?? "",
                              lyrics: songs.map(\.lyrics).filter { $0 != "[Instrumental]" }.joined(separator: "\n\n"),
                              idea: first?.idea ?? "")
    }

    private func paintWished() {
        if let t = artTarget {
            store.paintArt(key: t.id, title: t.title, tags: t.tags, lyrics: t.lyrics, idea: t.idea,
                           wish: artWish.trimmingCharacters(in: .whitespacesAndNewlines))
        }
        artTarget = nil
    }

    private func takePhoto(_ item: PhotosPickerItem?) {
        guard let item, let key = photoTarget else { return }     // photoKey may already be cleared by the picker closing
        Task {
            if let data = try? await item.loadTransferable(type: Data.self), let img = UIImage(data: data) {
                store.setArt(key, image: img)
            }
            photoItem = nil
            photoKey = nil
            photoTarget = nil
        }
    }

    @ViewBuilder private func artMenu(_ key: String, _ title: String, _ songs: [SongItem]) -> some View {
        Button("New Artwork", systemImage: "paintbrush") { paint(key, title, songs) }
        Button("Choose Artwork", systemImage: "photo") { photoTarget = key; photoKey = key }
        if store.cover(key) != nil {
            Button("Remove Artwork", systemImage: "photo.badge.minus") { store.removeArt(key) }
        }
    }

    /// The artwork (or a placeholder; a spinner while it is being painted).
    private func artThumb(_ key: String, side: CGFloat, placeholder: String) -> some View {
        ZStack {
            if let c = store.cover(key) {
                Image(uiImage: c).resizable().scaledToFill()
            } else {
                Fx.tile
                FxIcon(placeholder, .l).foregroundStyle(Fx.text2)
            }
            if store.painting.contains(key) {
                Fx.scrim
                FxSpinner()
            }
        }
        .frame(width: side, height: side)
        .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
        .accessibilityHidden(true)
    }

    // MARK: album

    private func albumCard(_ id: String, _ title: String, _ tracks: [SongItem]) -> some View {
        VStack(spacing: 0) {
            albumHead(id, title, tracks)
            if openAlbums.contains(id) {
                ForEach(tracks) { s in
                    songRow(s, inAlbum: true).swipeToDelete(s.displayTitle) { store.delete(s) }
                }
            }
        }
    }

    private func albumHead(_ id: String, _ title: String, _ tracks: [SongItem]) -> some View {
        let total = tracks.reduce(0) { $0 + $1.seconds }
        return HStack(spacing: Space.compact) {
            artThumb(id, side: Size.albumArt, placeholder: "square.stack")
            VStack(alignment: .leading, spacing: Space.tight) {
                Text(title).font(FxFont.body).foregroundStyle(Fx.text).lineLimit(2)
                HStack(spacing: Space.tight) {
                    FxButton("Play", icon: "play.fill", kind: .small) { player.play(tracks) }
                    FxButton("\(tracks.count) Tracks", kind: .quiet) { toggleAlbum(id) }
                }
            }
            Spacer(minLength: 0)
            Text(SongMakerView.length(total)).font(FxFont.body).foregroundStyle(Fx.text3).lineLimit(1)
            Menu {
                artMenu(id, title, tracks)
                Button("Delete Album", systemImage: "trash", role: .destructive) { store.deleteAlbum(id) }
            } label: {
                FxIcon("ellipsis").foregroundStyle(Fx.text2).iconButton()
            }
            .accessibilityLabel("More for \(title)")
        }
        .padding(.vertical, 8)
        .overlay(alignment: .bottom) { divider }
    }

    private func toggleAlbum(_ id: String) {
        withAnimation(Motion.base) {
            if openAlbums.contains(id) { openAlbums.remove(id) } else { openAlbums.insert(id) }
        }
    }

    private var divider: some View { Rectangle().fill(Fx.hairline).frame(height: 1) }

    // MARK: song

    private func songRow(_ s: SongItem, inAlbum: Bool = false) -> some View {
        let on = player.playing == s.id
        return VStack(alignment: .leading, spacing: Space.tight) {
            HStack(spacing: 10) {
                FxRoundButton(on ? "stop.fill" : "play.fill", .play,
                              label: on ? "Stop \(s.displayTitle)" : "Play \(s.displayTitle)") { player.toggle(s) }
                if !inAlbum { artThumb(s.artKey, side: Size.art, placeholder: "music.note") }
                titleButton(s)
                songMenu(s, inAlbum: inAlbum)
            }
            if on { FxProgressBar(player.position) }
            if shownLyrics == s.id {
                Text(s.lyrics).font(FxFont.small).foregroundStyle(Fx.text2).textSelection(.enabled)
            }
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, minHeight: Size.plainRow, alignment: .leading)
        .overlay(alignment: .bottom) { divider }
    }

    // 11-20 (the owner): tapping the song shows and hides its lyrics, no menu needed.
    private func titleButton(_ s: SongItem) -> some View {
        Button { toggleLyrics(s) } label: {
            HStack(spacing: Space.tight) {
                Text((s.track.map { "\($0). " } ?? "") + s.displayTitle)
                    .font(FxFont.body).foregroundStyle(Fx.text).lineLimit(1)
                Spacer(minLength: 0)
                Text(SongMakerView.length(s.seconds)).font(FxFont.body).foregroundStyle(Fx.text3).lineLimit(1)
            }
            .frame(minHeight: Size.touch)
            .contentShape(Rectangle())
        }
        .buttonStyle(FxPressStyle())
        .accessibilityHint(s.instrumental ? "Instrumental" : (shownLyrics == s.id ? "Hides the lyrics" : "Shows the lyrics"))
    }

    private func toggleLyrics(_ s: SongItem) {
        guard !s.instrumental else { return }
        withAnimation(Motion.base) { shownLyrics = shownLyrics == s.id ? nil : s.id }
    }

    private func songMenu(_ s: SongItem, inAlbum: Bool) -> some View {
        Menu {
            ShareLink(item: SongShare(url: store.url(of: s)), preview: SharePreview(s.displayTitle)) {
                Label("Share", systemImage: "square.and.arrow.up")
            }
            if !s.instrumental {
                Button("Lyrics", systemImage: "text.quote") { toggleLyrics(s) }
            }
            Button("Another Take", systemImage: "arrow.triangle.2.circlepath") { store.anotherTake(s) }
                .disabled(store.running)
            Button("Edit and Remake", systemImage: "slider.horizontal.3") { router.makeSong(.edit(s)) }
            Button("Start New Song", systemImage: "waveform") { router.makeSong(.startFrom(s)) }
            if !inAlbum { artMenu(s.artKey, s.displayTitle, [s]) }
            Button("Delete", systemImage: "trash", role: .destructive) { store.delete(s) }
        } label: {
            FxIcon("ellipsis").foregroundStyle(Fx.text2).iconButton()
        }
        .accessibilityLabel("More for \(s.displayTitle)")
    }
}
