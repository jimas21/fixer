import Combine
import SwiftUI

// The casebook: linked notes by topic that the computer keeps, one sealed book for each mode. The phone shows the current mode's,
// and keeps none of it: it goes from memory when the mode changes, when Fixer locks, and when the screen closes.

struct BookEntry: Identifiable {
    let id: String
    let name: String
    let about: String
    let outside: Bool               // named after text from a web page or a file
    let lines: [BookLine]?          // nil: only its name has been read
    let links: [BookLink]
    let changes: [Int]              // the numbers of the changes that are about it

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, let name = d["name"] as? String else { return nil }
        self.id = id
        self.name = name
        about = d["about"] as? String ?? ""
        outside = d["outside"] as? Bool ?? false
        lines = (d["lines"] as? [[String: Any]])?.compactMap { BookLine($0) }
        links = (d["links"] as? [String: String] ?? [:]).map { BookLink(name: $0.key, entry: $0.value) }
            .sorted { $0.name < $1.name }
        changes = (d["changes"] as? [NSNumber] ?? []).map { $0.intValue }
    }
}

struct BookLink: Identifiable {
    let name: String
    let entry: String               // the id of the entry it leads to
    var id: String { name }
}

struct BookLine: Identifiable {
    let id: Int                     // its number in the book
    let text: String
    let date: String
    let kind: String                // fact, decided, open or done
    let mine: Bool
    let outside: Bool
    let maybe: Bool                 // may be out of date
    let replaced: Bool

    init?(_ d: [String: Any]) {
        guard let n = d["n"] as? NSNumber, let text = d["text"] as? String else { return nil }
        id = n.intValue
        self.text = Self.plain(text)
        date = d["date"] as? String ?? ""
        kind = d["kind"] as? String ?? ""
        mine = d["mine"] as? Bool ?? false
        outside = d["outside"] as? Bool ?? false
        maybe = d["maybe"] as? Bool ?? false
        replaced = ((d["replaced"] as? NSNumber)?.intValue ?? 0) != 0
    }

    var type: String {
        switch kind {
        case "decided": return "Decision"
        case "open": return "Open"
        case "done": return "Done"
        default: return "Fact"
        }
    }

    /// The day as the phone writes days. The computer sends 2026-12-25.
    var day: String {
        let parts = date.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3,
              let day = Calendar(identifier: .gregorian).date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
        else { return date }
        return day.formatted(date: .abbreviated, time: .omitted)
    }

    /// `[[Deck plan]]` is shown as its name.
    static func plain(_ text: String) -> String {
        text.replacingOccurrences(of: #"\[\[([^\[\]]{1,80})\]\]"#, with: "$1", options: .regularExpression)
    }
}

struct BookChange: Identifiable {
    let id: Int                     // the number the chat shows it with
    let text: String
    let undone: Bool
    let canUndo: Bool

    init?(_ d: [String: Any]) {
        guard let n = d["n"] as? NSNumber, let text = d["text"] as? String else { return nil }
        id = n.intValue
        self.text = BookLine.plain(text)
        undone = d["undone"] as? Bool ?? false
        canUndo = d["undo"] as? Bool ?? false
    }
}

/// The current mode's book, for as long as its screen is open.
@MainActor
final class Casebook: ObservableObject {
    /// asking: nothing read yet. shut: Fixer is locked. locked: the computer can't open the book.
    enum Phase { case asking, shut, locked, open }

    @Published private(set) var phase = Phase.asking
    @Published private(set) var entries: [BookEntry] = []
    @Published private(set) var changes: [BookChange] = []
    /// The entry on the screen. nil closes it.
    @Published var opened: BookEntry?
    /// The change that took a whole entry out just now, for Undo.
    @Published private(set) var deleted: Int?
    @Published private(set) var failed: String?
    @Published private(set) var working = false       // something is being undone or removed
    @Published private(set) var gone = false          // the computer went back to a version without a casebook

    /// The list, or the entry on the screen, hasn't been read.
    var unread: Bool { phase == .asking || (opened != nil && opened?.lines == nil) }

    private var turn = 0                              // only the latest request's answer is shown
    private var visit = 0                             // counts up when the mode changes or Fixer locks
    private var again = false                         // asked to read while something was being changed
    private var watches: [AnyCancellable] = []

    init() {
        watches = [
            Modes.shared.moved.sink { [weak self] _ in self?.changedMode() },
            AppLock.shared.$sessionHidden.sink { [weak self] hidden in self?.hid(hidden) },
            LibraryStore.shared.$state.dropFirst().sink { [weak self] state in self?.library(state) },
        ]
    }

    private func changedMode() { clear(); load() }
    private func hid(_ hidden: Bool) { if hidden { clear(); phase = .shut } }
    private func library(_ state: LibraryStore.State) { if state == .unlocked { load() } }      // read after the state has changed

    private func clear() {
        turn += 1
        visit += 1
        phase = .asking
        entries = []
        changes = []
        opened = nil
        deleted = nil
        failed = nil
        working = false
        again = false
    }

    func load() { Task { await ask() } }

    /// In a task of its own: a pull to refresh that is cut off doesn't cut the request off.
    func refresh() async { await Task { await ask() }.value }

    func unlock() {
        Task {
            await LibraryStore.shared.unlock()
            await ask()
        }
    }

    func open(_ id: String) {
        guard let entry = entries.first(where: { $0.id == id }) else { return }
        opened = entry
        load()
    }

    /// `lines` nil: the whole entry.
    func remove(_ id: String, lines: [Int]? = nil) { Task { await run("remove", id: id, lines: lines) } }
    func undo(_ change: Int) { Task { await run("undo", id: opened?.id, change: change) } }

    private func ask() async { await run(opened == nil ? "list" : "open", id: opened?.id) }

    private func run(_ action: String, id: String? = nil, lines: [Int]? = nil, change: Int? = nil) async {
        let changing = action == "undo" || action == "remove"
        guard !working else {
            if !changing { again = true }
            return
        }
        let room = Modes.shared.room
        guard let vault = RoomKeys.vault(for: [room]) else {      // locked; or no chat has made a key yet, so there is no book
            clear()
            phase = RoomKeys.exists ? .shut : .open
            return
        }
        turn += 1
        let mine = turn, now = visit
        working = changing
        failed = nil
        if changing { deleted = nil }
        var payload: [String: Any] = ["action": action, "mode": room, "vault": vault]
        if let id { payload["id"] = id }
        if let lines { payload["lines"] = lines }
        if let change { payload["change"] = change }
        do {
            let f = try await Desktop.shared.skillOp("casebook", payload)
            guard mine == turn else { return }
            guard let d = f["casebook"] as? [String: Any], let mode = d["mode"] as? String,
                  mode == room.trimmingCharacters(in: .whitespacesAndNewlines).lowercased() else { throw PCError.bad }
            working = false
            take(d, id: id)
            if action == "remove", (d["entry"] as? [String: Any]) == nil { deleted = (d["done"] as? NSNumber)?.intValue }
        } catch {
            guard mine == turn else { return }
            working = false
            if Desktop.isOldComputer(error) {
                Desktop.keepsCasebook = false
                clear()
                gone = true
                return
            }
            let said = error.localizedDescription
            if changing, (error as? PCError)?.isUnreachable != true {      // refused, or cut off: what stands now
                await ask()
                guard now == visit else { return }
            }
            failed = said
        }
        if again {
            again = false
            load()
        }
    }

    private func take(_ d: [String: Any], id: String?) {
        guard d["state"] as? String == "open" else {
            clear()
            phase = .locked
            return
        }
        entries = (d["entries"] as? [[String: Any]] ?? []).compactMap { BookEntry($0) }
        changes = (d["changes"] as? [[String: Any]] ?? []).compactMap { BookChange($0) }
        phase = .open
        guard let id, opened?.id == id else { return }
        opened = (d["entry"] as? [String: Any]).flatMap { BookEntry($0) }      // gone: back to the list
    }
}

/// Memory → Casebook: the current mode's entries.
struct CasebookScreen: View {
    @StateObject private var book = Casebook()
    @ObservedObject private var modes = Modes.shared
    @Environment(\.dismiss) private var dismiss
    @State private var search = ""
    @State private var toast: FxToast?

    private var shown: [BookEntry] {
        let q = search.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return book.entries }
        return book.entries.filter { ($0.name + " " + $0.about).localizedCaseInsensitiveContains(q) }
    }

    var body: some View {
        FxPage("Casebook") {
            CasebookStatus(book: book)
            if book.phase == .open {
                if book.entries.count >= 8 || !search.isEmpty { FxSearch("Search Entries", text: $search) }
                list
                if !book.changes.isEmpty {
                    FxGroup {
                        FxLinkRow("Changes") { CasebookChanges(book: book) }
                    }
                }
            }
        }
        .overlay(alignment: .top) {
            Color.clear.frame(height: Size.touch + 20).allowsHitTesting(false)
                .fxToast($toast, onAction: { if let change = book.deleted { book.undo(change) } })
        }
        .sheet(item: $book.opened) { entry in CasebookEntrySheet(book: book, given: entry) }
        .refreshable { await book.refresh() }
        .onAppear { book.load() }
        .onChange(of: modes.room) { _, _ in search = "" }
        .onChange(of: book.deleted) { _, change in
            toast = change == nil ? nil : FxToast("Deleted", action: "Undo")
        }
        .onChange(of: book.gone) { _, gone in if gone { dismiss() } }
    }

    /// Up to 60 sit on one card, as in Memory; more are drawn lazily, straight on the canvas.
    @ViewBuilder private var list: some View {
        let rows = shown
        if rows.isEmpty {
            Text(search.isEmpty ? "No Entries" : "No Results")
                .font(FxFont.sub)
                .foregroundStyle(Fx.text3)
                .frame(maxWidth: .infinity)
                .padding(.top, Space.group)
        } else if rows.count > 60 {
            LazyVStack(spacing: 0) {
                ForEach(rows) { entry in plainRow(entry) }
            }
            .padding(.top, Space.gap)
        } else {
            FxGroup {
                ForEach(rows) { entry in cardRow(entry) }
            }
        }
    }

    private func cardRow(_ entry: BookEntry) -> some View {
        Button { book.open(entry.id) } label: { FxRow(entry.name, chevron: true) { marks(entry) } }
            .buttonStyle(FxPressStyle())
            .contextMenu { menu(entry) }
            .swipeToDelete(entry.name, enabled: !book.working) { book.remove(entry.id) }
    }

    private func plainRow(_ entry: BookEntry) -> some View {
        Button { book.open(entry.id) } label: {
            FxPlainRow(entry.name, leading: { EmptyView() }, trailing: {
                marks(entry)
                FxIcon("chevron.right", .s).foregroundStyle(Fx.offDot)
            })
        }
        .buttonStyle(FxPressStyle())
        .contextMenu { menu(entry) }
        .swipeToDelete(entry.name, enabled: !book.working) { book.remove(entry.id) }
    }

    @ViewBuilder private func marks(_ entry: BookEntry) -> some View {
        if entry.outside { FxBadge("External") }
        if modes.isAdult { Text("18+").font(FxFont.tinyBold).foregroundStyle(Fx.adult) }
    }

    private func menu(_ entry: BookEntry) -> some View {
        Button(role: .destructive) { book.remove(entry.id) } label: { Label("Delete", systemImage: "trash") }
    }
}

private struct CasebookFailure: View {
    @ObservedObject var book: Casebook

    var body: some View {
        if let failed = book.failed {
            if book.unread {
                FxErrorRow(failed) { FxButton("Try Again", kind: .small) { book.load() } }
                    .padding(.vertical, Space.compact)
            } else {
                FxErrorRow(failed).padding(.vertical, Space.compact)
            }
        }
    }
}

/// What stands in the way: locked, not read yet, or a request that failed.
private struct CasebookStatus: View {
    @ObservedObject var book: Casebook

    var body: some View {
        CasebookFailure(book: book)
        switch book.phase {
        case .asking:
            if book.failed == nil { FxLoading().padding(.top, Space.compact) }
        case .shut:
            FxGroup {
                FxButtonRow("Unlock", icon: "lock") { book.unlock() }
            }
        case .locked:
            Text("Locked")
                .font(FxFont.sub)
                .foregroundStyle(Fx.text3)
                .frame(maxWidth: .infinity)
                .padding(.top, Space.group)
        case .open:
            EmptyView()
        }
    }
}

/// One entry: its lines, what it leads to, and what was changed in it.
private struct CasebookEntrySheet: View {
    @ObservedObject var book: Casebook
    let given: BookEntry
    @State private var picked: Int?         // the line whose details are open

    /// As last read. While the sheet closes, what it was opened with.
    private var entry: BookEntry {
        if let now = book.opened, now.id == given.id { return now }
        return given
    }

    var body: some View {
        let entry = self.entry
        FxSheet(entry.name) {
            CasebookFailure(book: book)
            if !entry.about.isEmpty {
                FxSheetRows("About") { FxRow(entry.about) }
            }
            if let lines = entry.lines {
                group("Notes", lines.filter { !$0.replaced && $0.kind != "open" })
                group("Open", lines.filter { !$0.replaced && $0.kind == "open" })
                group("Replaced", lines.filter { $0.replaced })
                links(entry.links)
                changes(entry.changes)
                FxSheetRows {
                    FxButtonRow("Delete", icon: "trash", tint: Fx.danger) { book.remove(entry.id) }
                        .disabled(book.working)
                }
                .padding(.top, Space.compact)
            } else if book.failed == nil {
                FxLoading().padding(.top, Space.compact)
            }
        }
    }

    @ViewBuilder private func group(_ title: String, _ lines: [BookLine]) -> some View {
        if !lines.isEmpty {
            FxSheetRows(title) {
                ForEach(lines) { line in row(line) }
            }
            .padding(.top, Space.compact)
        }
    }

    /// A tap opens its details under it.
    private func row(_ line: BookLine) -> some View {
        VStack(spacing: 0) {
            Button { picked = picked == line.id ? nil : line.id } label: {
                FxRow(line.text, tint: line.replaced ? Fx.text3 : Fx.text) {
                    if line.outside { FxBadge("External") }
                    if line.maybe, !line.replaced { FxBadge("Outdated?", .waiting) }
                }
            }
            .buttonStyle(FxPressStyle())
            .accessibilityElement(children: .combine)
            .contextMenu {
                Button { Clip.copy(line.text) } label: { Label("Copy", systemImage: "doc.on.doc") }
                Button(role: .destructive) { remove(line) } label: { Label("Delete", systemImage: "trash") }
            }
            .swipeToDelete("Note", enabled: !book.working) { remove(line) }
            if picked == line.id { details(line) }
        }
    }

    private func details(_ line: BookLine) -> some View {
        FxDividedRows {
            FxRow("Type", value: line.type)
            FxRow("Added", value: line.day)
            FxRow("Added by", value: line.mine ? "You" : "Fixer")
            FxButtonRow("Delete", icon: "trash", tint: Fx.danger) { remove(line) }
                .disabled(book.working)
        }
        .padding(.leading, Space.group)
    }

    private func remove(_ line: BookLine) { book.remove(given.id, lines: [line.id]) }

    @ViewBuilder private func links(_ links: [BookLink]) -> some View {
        if !links.isEmpty {
            FxSheetRows("Links") {
                ForEach(links) { link in
                    FxButtonRow(link.name, chevron: true) { book.open(link.entry) }
                }
            }
            .padding(.top, Space.compact)
        }
    }

    @ViewBuilder private func changes(_ numbers: [Int]) -> some View {
        let mine = book.changes.filter { numbers.contains($0.id) }
        if !mine.isEmpty {
            FxSheetRows("Changes") {
                ForEach(mine) { change in CasebookChangeRow(book: book, change: change) }
            }
            .padding(.top, Space.compact)
        }
    }
}

/// Everything changed in this mode's book that is still kept, the newest first.
private struct CasebookChanges: View {
    @ObservedObject var book: Casebook

    var body: some View {
        FxPage("Changes") {
            CasebookStatus(book: book)
            LazyVStack(spacing: 0) {
                ForEach(book.changes) { change in
                    CasebookChangeRow(book: book, change: change)
                    Rectangle().fill(Fx.hairline).frame(height: 1)
                }
            }
        }
        .refreshable { await book.refresh() }
    }
}

private struct CasebookChangeRow: View {
    @ObservedObject var book: Casebook
    let change: BookChange

    var body: some View {
        FxRow("\(change.id) · \(change.text)", tint: change.undone ? Fx.text3 : Fx.text) {
            if change.canUndo {
                FxButton("Undo", kind: .quiet) { book.undo(change.id) }
                    .disabled(book.working)
            } else if change.undone {
                FxBadge("Undone")
            }
        }
    }
}
