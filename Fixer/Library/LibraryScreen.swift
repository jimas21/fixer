import AVFoundation
import Photos
import SwiftUI
import UIKit

/// Everything Fixer made, kept sealed on this iPhone. Face ID is asked when Fixer opens (AppLock); songs have their
/// own list in here.
struct LibraryScreen: View {
    @ObservedObject var chat: Chat
    @ObservedObject private var store = LibraryStore.shared
    @ObservedObject private var songs = SongStore.shared
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var modes = Modes.shared
    @EnvironmentObject private var router: AppRouter

    enum Filter: String, CaseIterable, Identifiable {
        case all = "All", pictures = "Pictures", videos = "Videos", songs = "Songs", protected = "Protected"
        var id: String { rawValue }
    }

    @State private var filter = Filter.all
    @State private var viewing: LibraryEntry?
    @State private var menuOpen = false
    @State private var tidy: TidyAsk?
    @State private var toast: FxToast?
    @State private var query = ""
    @State private var selecting = false
    @State private var picked: Set<UUID> = []
    @State private var asking = false
    @State private var deleting = false

    private let columns = [GridItem(.adaptive(minimum: 110), spacing: 4)]

    var body: some View {
        NavigationStack {
            page
                .fxMenu(isPresented: $menuOpen, alignment: .topTrailing,
                        insets: EdgeInsets(top: 52, leading: 0, bottom: 0, trailing: Space.page)) { menuRows }
                .tidyFlow($tidy, chat: chat, onClear: { router.clearedCount += 1 },
                          onDone: { toast = FxToast($0) })
                // Automatic: a prompt he turned down at opening does not come back by itself.
                .task(id: router.tab) { if router.tab == .library { await store.unlock(automatic: true) } }
                .onChange(of: store.state) { _, now in if now != .unlocked { viewing = nil; endSelect() } }
                .onChange(of: modes.room) { _, _ in query = ""; viewing = nil; endSelect() }
                .onChange(of: filter) { _, _ in picked = chosen }          // what isn't shown isn't picked
                .onChange(of: query) { _, _ in picked = chosen }
                .confirmationDialog(question, isPresented: $asking, titleVisibility: .visible) {
                    Button("Delete", role: .destructive) { deletePicked() }
                    Button("Cancel", role: .cancel) {}
                } message: {
                    Text(warning)
                }
                .fullScreenCover(item: $viewing) { entry in
                    LibraryMediaViewer(start: entry.id, filter: filter, chat: chat, router: router)
                }
        }
    }

    private var page: some View {
        FxPage(title, leading: .none, trailing: {
            if selecting {
                FxCircleButton("xmark", label: "Cancel") { endSelect() }
            } else {
                if canSelect { FxButton("Select", kind: .small) { selecting = true } }
                FxCircleButton("ellipsis", label: "Options") { menuOpen = true }
            }
        }) {
            Color.clear.frame(height: 0).fxToast($toast).padding(.horizontal, -Space.page)
            chips
            if filter == .songs { songPage } else { picturePage }
            if selecting {
                Color.clear.frame(height: Size.primary + 16)      // the last row can scroll clear of the bar
            }
        }
        .overlay(alignment: .bottom) {
            if selecting {
                SelectBar(all: allPicked, count: chosen.count, working: deleting,
                          selectAll: { picked = allPicked ? [] : picked.union(offered) },
                          delete: { asking = true })
            }
        }
    }

    // MARK: select and delete

    private var title: String {
        guard selecting else { return "Library" }
        return chosen.isEmpty ? "Select Items" : "\(chosen.count) Selected"
    }

    private var canSelect: Bool {
        if filter == .songs { return !songs.locked && !songs.songs.isEmpty }
        return store.state == .unlocked && !shown.isEmpty
    }

    /// What can be picked: what is on screen.
    private var selectable: [UUID] {
        if filter == .songs { return songs.locked ? [] : SongList(query: query).ids }
        return store.state == .unlocked ? shown.map(\.id) : []
    }

    /// What Select All takes: protected items only in their own filter, or by hand.
    private var offered: Set<UUID> {
        if filter == .songs || filter == .protected { return Set(selectable) }
        return Set(selectable).subtracting(shown.filter { $0.isProtected }.map(\.id))
    }

    private var chosen: Set<UUID> { picked.intersection(selectable) }

    private var allPicked: Bool { !offered.isEmpty && offered.isSubset(of: picked) }

    private var kindWord: String {
        if filter == .songs { return "Song" }
        let ids = chosen
        let kinds = shown.filter { ids.contains($0.id) }.map(\.meta.kind)
        if kinds.allSatisfy({ $0 == .picture }) { return "Picture" }
        if kinds.allSatisfy({ $0 == .video }) { return "Video" }
        return "Item"
    }

    private var question: String {
        chosen.count == 1 ? "Delete \(kindWord)?" : "Delete \(chosen.count) \(kindWord)s?"
    }

    private var warning: String {
        let ids = chosen
        let kept = filter == .songs ? 0 : shown.filter { ids.contains($0.id) && $0.isProtected }.count
        return kept == 0 ? "This can’t be undone." : "\(kept) Protected. This can’t be undone."
    }

    private func endSelect() {
        selecting = false
        picked = []
        asking = false
    }

    private func deletePicked() {
        let ids = chosen
        guard !ids.isEmpty, !deleting else { return }
        let done = "\(ids.count) \(kindWord)\(ids.count == 1 ? "" : "s") Deleted"
        if filter == .songs {
            let gone = songs.delete(ids)
            endSelect()
            if gone > 0 { toast = FxToast(done) }
            return
        }
        deleting = true
        Task {
            await store.delete(Array(ids))
            deleting = false
            endSelect()
            toast = FxToast(done)
        }
    }

    @ViewBuilder private var menuRows: some View {
        if desktop.isOn {
            FxMenuRow("Free Up Computer", icon: "memorychip") { tidy = .free }
        }
        FxMenuRow("Erase Everything", icon: "trash", tint: Fx.danger) { tidy = .erase }
    }

    private var chips: some View {
        FxChipRow {
            ForEach(Filter.allCases) { f in
                FxChip(f.rawValue, on: filter == f) { filter = f }
            }
        }
    }

    // MARK: songs

    /// The song list handles its own locked and empty states. What a remake from here is doing shows above it.
    @ViewBuilder private var songPage: some View {
        FxSearch("Search Songs", text: $query)
            .padding(.top, Space.gap)
        if let status = songs.status { songProgress(status) }
        if let note = songs.note { FxErrorRow(note) }
        SongList(query: query, picked: selecting ? $picked : nil)
    }

    private func songProgress(_ status: String) -> some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            HStack(spacing: Space.compact) {
                FxSpinner()
                Text(status).font(FxFont.sub).foregroundStyle(Fx.text2)
                Spacer(minLength: 0)
                FxStopButton { songs.cancel() }
            }
            FxProgressBar(songs.progress)
        }
        .padding(.top, Space.compact)
    }

    // MARK: pictures and videos

    @ViewBuilder private var picturePage: some View {
        switch store.state {
        case .unlocked: grid
        case .unavailable(let why):
            centred(FxEmpty(why, icon: "lock"))
        case .locked, .unlocking:
            centred(FxEmpty("Library Locked", icon: "lock", button: "Unlock", working: store.state == .unlocking,
                            note: store.message) { Task { await store.unlock() } })
        }
    }

    private func centred(_ empty: FxEmpty) -> some View {
        empty.containerRelativeFrame(.vertical) { height, _ in height * 0.7 }
    }

    static func visible(_ entries: [LibraryEntry], _ filter: Filter) -> [LibraryEntry] {
        entries.filter { e in
            switch filter {
            case .all: true
            case .pictures: e.meta.kind == .picture
            case .videos: e.meta.kind == .video
            case .songs: false
            case .protected: e.isProtected
            }
        }
    }

    private var shown: [LibraryEntry] { Self.visible(store.entries, filter) }

    @ViewBuilder private var grid: some View {
        if shown.isEmpty {
            centred(FxEmpty("No Items", icon: "photo.stack"))
        } else {
            LazyVGrid(columns: columns, spacing: 4) {
                ForEach(shown) { e in tile(e) }
            }
            .padding(.top, Space.compact)
        }
    }

    private func tile(_ e: LibraryEntry) -> some View {
        let on = selecting && picked.contains(e.id)
        return Button {
            if selecting { picked.formSymmetricDifference([e.id]) } else { viewing = e }
        } label: {
            Fx.tile
                .aspectRatio(1, contentMode: .fit)
                .overlay { picture(e) }
                .clipShape(RoundedRectangle(cornerRadius: Radius.grid, style: .continuous))
                .overlay(alignment: .bottomLeading) { badge(e).padding(4) }
                .overlay(alignment: .topTrailing) {
                    if e.meta.kind == .video { playMark }
                }
                .overlay(alignment: .bottomTrailing) {
                    if selecting { PickMark(on: on).background(Circle().fill(Fx.canvas)).padding(4) }
                }
        }
        .buttonStyle(FxPressStyle())
        .accessibilityLabel("\(e.meta.kind == .video ? "Video" : "Picture"), \(e.isProtected ? "Protected" : "Erases")")
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    @ViewBuilder private func picture(_ e: LibraryEntry) -> some View {
        if let thumb = store.thumbnail(for: e) {
            Image(uiImage: thumb).resizable().scaledToFill()
        } else {
            FxIcon(e.meta.kind == .video ? "film" : "photo").foregroundStyle(Fx.text2)
        }
    }

    private var playMark: some View {
        FxIcon("play.fill", .xs)
            .foregroundStyle(Fx.overText)
            .frame(width: 22, height: 22)
            .background(Circle().fill(Fx.scrim))
            .padding(4)
    }

    @ViewBuilder private func badge(_ e: LibraryEntry) -> some View {
        if e.isProtected {
            FxBadge("Protected", icon: "lock", .good)
        } else {
            FxBadge("Erases", icon: "trash", .picture)
        }
    }
}

/// The Library's side of the shared viewer: the items in the filter being shown, paged. Temporary: it is closed
/// whenever the Library locks, and a video's decrypted copy is removed with it. Delete and Protect work here;
/// "To chat" and "Make another" hand the item to the other tabs.
private struct LibraryMediaViewer: View {
    let filter: LibraryScreen.Filter
    let chat: Chat
    let router: AppRouter
    @ObservedObject private var store = LibraryStore.shared
    @State private var current: UUID

    init(start: UUID, filter: LibraryScreen.Filter, chat: Chat, router: AppRouter) {
        self.filter = filter
        self.chat = chat
        self.router = router
        _current = State(initialValue: start)
    }

    private var items: [MediaItem] {
        // 11-21: entries are newest-first; reverse so the viewer runs oldest -> newest with the newest on the right.
        LibraryScreen.visible(store.entries, filter).reversed().map {
            MediaItem(id: $0.id, kind: $0.meta.kind == .video ? .video : .picture, source: .library($0.id),
                      libraryID: $0.id, recipeID: $0.meta.recipeID,
                      note: Made.line($0.meta.origin, $0.meta.tool), enhanced: $0.meta.enhanced)
        }
    }

    private var actions: MediaActions {
        var a = MediaActions()
        a.closesAfterAction = true
        a.delete = { item in store.delete(item.id) }
        a.toChat = { [chat, router] item in
            Task {
                guard let ui = await LibraryStore.shared.image(item.id), let cg = ui.cgImage else { return }
                chat.leaveShown()                  // this mode's picture never goes into a lower chat
                chat.commit(cg, caption: "From your Library.", libraryID: item.id)
                router.tab = .chat
            }
        }
        a.makeAnother = { [router] item in
            guard let entry = LibraryStore.shared.entries.first(where: { $0.id == item.id }) else { return }
            router.makeAgain = entry.meta
            router.tab = .make
        }
        a.toMake = { [router] item in                  // 12-29: open the actual picture in Make, to edit or build on
            Task {
                guard let ui = await LibraryStore.shared.image(item.id) else { return }
                router.openInMake = MakeImageOpen(images: [ui])
                router.tab = .make
            }
        }
        return a
    }

    var body: some View {
        MediaViewer(items: items, current: $current, actions: actions)
    }
}
