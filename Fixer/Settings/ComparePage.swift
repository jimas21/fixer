import SwiftUI
import UIKit

// Settings > Pictures > Compare: lettered pictures the computer drew, judged one sheet at a time. The pictures are held
// in memory only: they go when the page is left, when Fixer goes to the background, when it locks and when the mode
// changes. Nothing here knows what drew them: the phone shows what the computer sends and sends back the taps.

/// The marks an unusable picture can carry, as shown and as sent.
private let compareMarks = ["Hands", "Limbs", "Count", "Text", "Missing", "Toned Down"]

struct CompareState {
    let exists: Bool
    let ready: Int
    let judged: Int
    let total: Int
    let drawing: Bool
    let paused: Bool
    let needs: [String]                 // the subjects he has to type
    let canReveal: Bool
    let revealed: Bool

    init(_ d: [String: Any]) {
        exists = d["exists"] as? Bool ?? false
        ready = (d["ready"] as? NSNumber)?.intValue ?? 0
        judged = (d["judged"] as? NSNumber)?.intValue ?? 0
        total = (d["total"] as? NSNumber)?.intValue ?? 0
        drawing = d["drawing"] as? Bool ?? false
        paused = d["paused"] as? Bool ?? false
        needs = d["needs"] as? [String] ?? []
        canReveal = d["can_reveal"] as? Bool ?? false
        revealed = d["revealed"] as? Bool ?? false
    }
}

/// His taps on one sheet. No pictures.
struct ComparePicks {
    var best: Set<String> = []
    var unusable: Set<String> = []
    var marks: [String: Set<String>] = [:]
    var grades: [String: String] = [:]
}

struct ComparePicture {
    let id = UUID()
    let image: UIImage?                 // nil: hidden by the Content Filter
}

struct CompareSheet {
    static let source = "source"

    let id: String
    let number: Int
    let count: Int
    let edits: Bool
    let title: String
    let letters: [String]
    let hasSource: Bool
    var pictures: [String: ComparePicture] = [:]        // by letter, and the source
    var picks = ComparePicks()
    var again = false                                   // asked for with Back

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, let letters = d["letters"] as? [String] else { return nil }
        self.id = id
        self.letters = letters
        number = (d["number"] as? NSNumber)?.intValue ?? 0
        count = (d["of"] as? NSNumber)?.intValue ?? 0
        edits = d["kind"] as? String == "edits"
        title = d["title"] as? String ?? ""
        hasSource = d["has_source"] as? Bool ?? false
    }

    var wanted: [String] { (hasSource ? [Self.source] : []) + letters }
    var complete: Bool { wanted.allSatisfy { pictures[$0] != nil } }
    var hidden: Bool { pictures.values.contains { $0.image == nil } }
}

struct CompareRow: Identifiable {
    let id: Int
    let name: String
    let best: Double
    let unusable: Int
    let shown: Int
}

struct CompareResults {
    let rows: [CompareRow]
    let notes: [String]

    init(_ d: [String: Any]) {
        var out: [CompareRow] = []
        for (i, r) in (d["rows"] as? [[String: Any]] ?? []).enumerated() {
            out.append(CompareRow(id: i, name: r["name"] as? String ?? "",
                                  best: (r["best"] as? NSNumber)?.doubleValue ?? 0,
                                  unusable: (r["unusable"] as? NSNumber)?.intValue ?? 0,
                                  shown: (r["shown"] as? NSNumber)?.intValue ?? 0))
        }
        rows = out
        notes = d["notes"] as? [String] ?? []
    }
}

/// The picture the full-screen viewer opens on.
struct CompareStart: Identifiable { let id: UUID }

/// The comparison for as long as its page is open.
@MainActor
final class CompareModel: ObservableObject {
    @Published private(set) var state: CompareState?
    @Published private(set) var sheet: CompareSheet?            // the one in front of him
    @Published private(set) var results: CompareResults?
    @Published private(set) var failed: String?
    @Published private(set) var sending = false                 // a tap is on its way: nothing else is sent meanwhile
    @Published private(set) var steppedBack = false             // Back goes one sheet only
    @Published private(set) var erased = false
    @Published var viewing: CompareStart?

    private var upcoming: CompareSheet?                         // loads while he looks at the current one
    private var kept: [String: ComparePicks] = [:]              // his taps by sheet, for Back and a reload
    private var turn = 0                                        // counts up when all is dropped: late answers are ignored
    private var fetch: Task<Void, Never>?
    private var again = false                                   // asked for more while a request was running
    private var askedResults = false
    private var visible = false

    private var shut: Bool { AppLock.shared.sessionHidden }

    var canBack: Bool {
        guard let state else { return false }
        return !steppedBack && state.judged > 0 && !state.revealed
    }

    /// The sheet in front of him, for the full-screen viewer: the source first, then by letter.
    var viewerItems: [MediaItem] {
        guard let sheet else { return [] }
        return sheet.wanted.compactMap { letter -> MediaItem? in
            guard let picture = sheet.pictures[letter], let image = picture.image else { return nil }
            return MediaItem(id: picture.id, kind: .picture, source: .memory(image),
                             note: letter == CompareSheet.source ? "Source" : letter)
        }
    }

    /// nil for the source.
    func letter(of picture: UUID) -> String? {
        sheet?.letters.first { sheet?.pictures[$0]?.id == picture }
    }

    // MARK: coming and going

    func appear() {
        visible = true
        load()
    }

    func leave() {
        visible = false
        drop()
    }

    /// The pictures, and everything on the screen, go from memory. His taps stay while the page does.
    func drop() {
        turn += 1
        stopFetch()
        keep(sheet)
        keep(upcoming)
        sheet = nil
        upcoming = nil
        viewing = nil
        state = nil
        results = nil
        askedResults = false
        failed = nil
        sending = false
        steppedBack = false
    }

    /// Another mode: nothing of this one stays.
    func forget() {
        drop()
        kept = [:]
    }

    private func keep(_ s: CompareSheet?) {
        if let s { kept[s.id] = s.picks }
    }

    private func stopFetch() {
        fetch?.cancel()
        fetch = nil
        again = false
    }

    // MARK: asking

    /// Asks for what the page lacks: the sheet in front of him, then the one after it. One such request at a time.
    func load() {
        guard visible, !shut, !sending, !erased, UIApplication.shared.applicationState != .background else { return }
        guard fetch == nil else {
            again = true
            return
        }
        if state?.revealed == true {
            if results == nil, !askedResults { reveal() }
            return
        }
        if let s = sheet, !s.complete, s.again {
            get("back")
            return
        }
        var have: [String] = []
        var got: [String: [String]] = [:]
        if let s = sheet {
            if !s.complete {
                got[s.id] = Array(s.pictures.keys)
                if let n = upcoming, n.complete { have.append(n.id) }
            } else {
                if let n = upcoming, n.complete { return }
                have.append(s.id)
                if let n = upcoming { got[n.id] = Array(n.pictures.keys) }
            }
        }
        get("next", ["have": have, "got": got])
    }

    /// Nothing ready yet, or the next sheet isn't here: worth asking again.
    func poll() {
        guard failed == nil, fetch == nil, let state, state.exists, !state.revealed, !state.canReveal else { return }
        load()
    }

    func retry() {
        failed = nil
        askedResults = false
        load()
    }

    /// `next` or `back`: frames that may bring a sheet, its pictures after its header.
    private func get(_ action: String, _ payload: [String: Any] = [:]) {
        failed = nil
        let mine = turn
        fetch = Task {
            var into: String?               // the sheet the pictures belong to
            var added = false
            do {
                let frames = try Desktop.shared.compareOp(action, payload)
                for try await f in frames {
                    guard mine == turn, !Task.isCancelled else { return }
                    if f["t"] as? String == "image" {
                        if let id = into, await picture(f, into: id, turn: mine) { added = true }
                    } else if let d = f["sheet"] as? [String: Any], let new = CompareSheet(d) {
                        into = new.id
                        place(new, back: action == "back")
                    } else {
                        take(f)
                    }
                }
            } catch {
                guard mine == turn, !Task.isCancelled else { return }
                fetch = nil
                again = false
                failed = error.localizedDescription
                return
            }
            guard mine == turn, !Task.isCancelled else { return }
            fetch = nil
            // On to the next one once a sheet has come in whole; anything else waits for the next look.
            let whole = added && isWhole(into ?? "")
            let unread = state?.revealed == true && results == nil
            if again || whole || unread {
                again = false
                load()
            }
        }
    }

    private func isWhole(_ id: String) -> Bool {
        if let s = sheet, s.id == id { return s.complete }
        if let n = upcoming, n.id == id { return n.complete }
        return false
    }

    /// A sheet's header: where its pictures will go. One partly here already stays as it is.
    private func place(_ header: CompareSheet, back: Bool) {
        if sheet?.id == header.id || upcoming?.id == header.id { return }
        var new = header
        new.picks = kept[new.id] ?? ComparePicks()
        new.again = back
        if back {
            keep(sheet)
            if let s = sheet { upcoming = s }
            sheet = new
            steppedBack = true
        } else if sheet == nil {
            sheet = new
        } else {
            upcoming = new
        }
    }

    /// One picture, checked by the Content Filter like any other the computer sends. True when it was new.
    private func picture(_ f: [String: Any], into id: String, turn mine: Int) async -> Bool {
        guard let letter = f["letter"] as? String, let b64 = f["v"] as? String, let data = Data(base64Encoded: b64),
              let ui = UIImage(data: data), let cg = ui.cgImage else { return false }
        let edits = sheet?.id == id ? sheet?.edits == true : upcoming?.edits == true
        let hide = await ContentGate.blocks(cg, edits ? Rules.shared.editFilter : Rules.shared.newFilter)
        guard mine == turn, !Task.isCancelled else { return false }
        let one = ComparePicture(image: hide ? nil : ui)
        if sheet?.id == id, sheet?.pictures[letter] == nil {
            sheet?.pictures[letter] = one
            return true
        }
        if upcoming?.id == id, upcoming?.pictures[letter] == nil {
            upcoming?.pictures[letter] = one
            return true
        }
        return false
    }

    private func take(_ f: [String: Any]) {
        if let d = f["compare"] as? [String: Any] {
            let now = CompareState(d)
            state = now
            if !now.exists || now.revealed {
                sheet = nil
                upcoming = nil
                viewing = nil
            }
            if !now.exists {
                results = nil
                kept = [:]
            }
        }
        if let d = f["results"] as? [String: Any] { results = CompareResults(d) }
    }

    // MARK: taps

    func toggleBest(_ letter: String) {
        guard !sending, var s = sheet else { return }
        if s.picks.best.remove(letter) == nil {
            s.picks.best.insert(letter)
            s.picks.unusable.remove(letter)
        }
        sheet = s
    }

    func toggleUnusable(_ letter: String) {
        guard !sending, var s = sheet else { return }
        if s.picks.unusable.remove(letter) == nil {
            s.picks.unusable.insert(letter)
            s.picks.best.remove(letter)
        }
        sheet = s
    }

    func toggleMark(_ letter: String, _ mark: String) {
        guard !sending, var s = sheet else { return }
        var marks = s.picks.marks[letter] ?? []
        if marks.remove(mark) == nil { marks.insert(mark) }
        s.picks.marks[letter] = marks
        sheet = s
    }

    func toggleGrade(_ letter: String, _ grade: String) {
        guard !sending, var s = sheet else { return }
        if s.picks.grades[letter] == grade {
            s.picks.grades[letter] = nil
        } else {
            s.picks.grades[letter] = grade
        }
        sheet = s
    }

    /// Next or Skip. A sheet with a picture he couldn't see goes as skipped, so it isn't counted.
    func answer(skip: Bool) {
        guard let s = sheet else { return }
        var payload: [String: Any] = ["sheet": s.id, "skip": skip || s.hidden]
        if s.edits {
            payload["grades"] = s.picks.grades
        } else {
            var marks: [String: [String]] = [:]
            for letter in s.picks.unusable {
                let chosen = compareMarks.filter { s.picks.marks[letter]?.contains($0) == true }
                if !chosen.isEmpty { marks[letter] = chosen }
            }
            payload["best"] = s.picks.best.sorted()
            payload["unusable"] = s.picks.unusable.sorted()
            payload["marks"] = marks
        }
        send("pick", payload) {
            self.stopFetch()                    // sent before the pick: it could bring the judged sheet back
            self.keep(s)
            self.steppedBack = false
            self.viewing = nil
            self.sheet = self.upcoming
            self.upcoming = nil
        }
    }

    func back() {
        guard !sending, !shut else { return }
        stopFetch()
        get("back")
    }

    func subject(_ name: String, _ text: String, done: @escaping @MainActor () -> Void) {
        send("subject", ["name": name, "text": text], done: done)
    }

    func start() { send("start") }

    func reveal() {
        askedResults = true
        send("reveal")
    }

    func erase() {
        send("erase") {
            self.kept = [:]
            Desktop.keepsCompare = false
            self.erased = true
        }
    }

    /// An action that answers with the state (and, for `reveal`, the results).
    private func send(_ action: String, _ payload: [String: Any] = [:], done: @escaping @MainActor () -> Void = {}) {
        guard !sending, !shut else { return }
        sending = true
        failed = nil
        let mine = turn
        Task {
            do {
                let frames = try Desktop.shared.compareOp(action, payload)
                for try await f in frames {
                    guard mine == turn else { return }
                    take(f)
                }
            } catch {
                guard mine == turn else { return }
                sending = false
                failed = error.localizedDescription
                return
            }
            guard mine == turn else { return }
            sending = false
            done()
            load()
        }
    }
}

/// The page itself.
struct ComparePage: View {
    @StateObject private var model = CompareModel()
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var lock = AppLock.shared
    @Environment(\.scenePhase) private var phase
    @Environment(\.dismiss) private var dismiss
    @State private var typed: [String: String] = [:]
    @State private var confirmErase = false

    private static let columns = [GridItem(.flexible(), spacing: Space.tight, alignment: .top),
                                  GridItem(.flexible(), spacing: Space.tight, alignment: .top)]

    private var title: String {
        model.sheet.map { "\($0.number) of \($0.count)" } ?? "Compare"
    }

    var body: some View {
        watched
            .fullScreenCover(item: $model.viewing) { start in CompareViewer(model: model, start: start.id) }
            .confirmationDialog("Erase?", isPresented: $confirmErase, titleVisibility: .visible) {
                Button("Erase", role: .destructive) { model.erase() }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("This can’t be undone.")
            }
    }

    private var watched: some View {
        page
            .onAppear { model.appear() }
            .onDisappear {
                if model.viewing == nil {               // the viewer over it is not leaving
                    typed = [:]
                    model.leave()
                }
            }
            .onChange(of: phase) { _, now in
                if now == .background {
                    typed = [:]
                    model.drop()
                } else if now == .active {
                    model.load()
                }
            }
            .onChange(of: lock.sessionHidden) { _, hidden in
                if hidden {
                    typed = [:]
                    model.drop()
                } else {
                    model.load()
                }
            }
            .onChange(of: modes.room) { _, _ in
                typed = [:]
                model.forget()
                model.load()
            }
            .onChange(of: model.erased) { _, erased in if erased { dismiss() } }
            .task {
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(10))
                    if !Task.isCancelled { model.poll() }
                }
            }
    }

    private var page: some View {
        ScrollViewReader { proxy in
            FxPage(title) {
                Color.clear.frame(height: 0).id("top")
                content
            }
            .onChange(of: model.sheet?.id) { _, _ in proxy.scrollTo("top", anchor: .top) }
        }
    }

    @ViewBuilder private var content: some View {
        if lock.sessionHidden {
            FxGroup {
                FxButtonRow("Unlock", icon: "lock") { Task { await lock.unlock() } }
            }
        } else {
            failure
            if let sheet = model.sheet {
                pictures(sheet)
                buttons(sheet)
            } else if let state = model.state {
                waiting(state)
            } else if model.failed == nil {
                FxLoading().padding(.top, Space.compact)
            }
            if modes.settingsShowAdult, let state = model.state, state.exists, !state.revealed {
                subjects(state.needs)
            }
        }
    }

    @ViewBuilder private var failure: some View {
        if let failed = model.failed {
            if model.sheet?.complete == true {
                FxErrorRow(failed).padding(.vertical, Space.compact)
            } else {
                FxErrorRow(failed) { FxButton("Try Again", kind: .small) { model.retry() } }
                    .padding(.vertical, Space.compact)
            }
        }
    }

    // MARK: a sheet

    @ViewBuilder private func pictures(_ sheet: CompareSheet) -> some View {
        if !sheet.title.isEmpty {
            Text(sheet.title)
                .font(FxFont.body)
                .foregroundStyle(Fx.text)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.bottom, Space.compact)
        }
        if sheet.hasSource {
            tile(sheet, CompareSheet.source, badge: "Source")
                .frame(height: 320)
                .frame(maxWidth: .infinity)
                .padding(.bottom, Space.gap)
        }
        LazyVGrid(columns: Self.columns, spacing: Space.gap) {
            ForEach(sheet.letters, id: \.self) { letter in
                VStack(spacing: Space.tight) {
                    tile(sheet, letter, badge: letter)
                    if sheet.pictures[letter]?.image != nil {
                        CompareControls(model: model, letter: letter)
                    }
                }
            }
        }
    }

    @ViewBuilder private func tile(_ sheet: CompareSheet, _ letter: String, badge: String) -> some View {
        if let picture = sheet.pictures[letter], let image = picture.image {
            Button { model.viewing = CompareStart(id: picture.id) } label: {
                Image(uiImage: image)
                    .resizable()
                    .scaledToFit()
                    .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
                    .overlay(alignment: .topLeading) { FxBadge(badge, .picture).padding(6) }
            }
            .buttonStyle(FxPressStyle())
            .accessibilityLabel(badge)
        } else {
            RoundedRectangle(cornerRadius: Radius.inner, style: .continuous)
                .fill(Fx.tile)
                .aspectRatio(2.0 / 3.0, contentMode: .fit)
                .overlay {
                    if sheet.pictures[letter] == nil {
                        FxSpinner()
                    } else {
                        Text("Hidden by Content Filter")
                            .font(FxFont.small)
                            .foregroundStyle(Fx.text3)
                            .multilineTextAlignment(.center)
                            .padding(Space.tight)
                    }
                }
                .overlay(alignment: .topLeading) { FxBadge(badge, .picture).padding(6) }
        }
    }

    private func buttons(_ sheet: CompareSheet) -> some View {
        HStack(spacing: Space.tight) {
            if model.canBack { FxButton("Back", kind: .quiet) { model.back() } }
            FxButton("Skip", kind: .quiet) { model.answer(skip: true) }
            Spacer(minLength: 0)
            FxButton("Next", working: model.sending) { model.answer(skip: false) }
                .disabled(!sheet.complete)
        }
        .disabled(model.sending)
        .padding(.top, Space.group)
    }

    // MARK: no sheet

    @ViewBuilder private func waiting(_ state: CompareState) -> some View {
        if !state.exists {
            Text("Nothing to Compare")
                .font(FxFont.sub)
                .foregroundStyle(Fx.text3)
                .frame(maxWidth: .infinity)
                .padding(.top, Space.group)
        } else if state.revealed {
            if let results = model.results {
                table(results)
                FxGroup {
                    FxButtonRow("Erase", icon: "trash", tint: Fx.danger) { confirmErase = true }
                        .disabled(model.sending)
                }
            } else if model.failed == nil {
                FxLoading().padding(.top, Space.compact)
            }
        } else {
            FxGroup {
                FxRow("Ready", value: "\(state.ready)")
                FxRow("Judged", value: "\(state.judged) of \(state.total)")
                if state.drawing {
                    FxRow("Drawing") { FxSpinner() }
                }
            }
            if state.paused {
                FxGroup {
                    FxButtonRow("Start", working: model.sending) { model.start() }
                }
            }
            HStack(spacing: Space.tight) {
                if model.canBack { FxButton("Back", kind: .quiet) { model.back() } }
                Spacer(minLength: 0)
                if state.canReveal { FxButton("Reveal", working: model.sending) { model.reveal() } }
            }
            .disabled(model.sending)
            .padding(.top, Space.group)
        }
    }

    @ViewBuilder private func table(_ results: CompareResults) -> some View {
        FxCard {
            Grid(alignment: .trailing, horizontalSpacing: Space.compact, verticalSpacing: Space.tight) {
                GridRow {
                    Text("Name").foregroundStyle(Fx.text3).frame(maxWidth: .infinity, alignment: .leading)
                    Text("Best").foregroundStyle(Fx.text3)
                    Text("Unusable").foregroundStyle(Fx.text3)
                    Text("Shown").foregroundStyle(Fx.text3)
                }
                ForEach(results.rows) { row in
                    GridRow {
                        Text(row.name).frame(maxWidth: .infinity, alignment: .leading)
                        Text(Self.number(row.best))
                        Text("\(row.unusable)")
                        Text("\(row.shown)")
                    }
                }
            }
            .font(FxFont.sub)
            .foregroundStyle(Fx.text)
            .monospacedDigit()
        }
        .padding(.top, Space.gap)
        ForEach(results.notes, id: \.self) { note in
            Text(note)
                .font(FxFont.sub)
                .foregroundStyle(Fx.text3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, Space.compact)
        }
    }

    /// Tied pictures share a point, so Best may be a fraction.
    private static func number(_ value: Double) -> String {
        value == value.rounded() ? "\(Int(value))" : String(format: "%.1f", value)
    }

    // MARK: subjects to type

    @ViewBuilder private func subjects(_ names: [String]) -> some View {
        ForEach(names, id: \.self) { name in
            FxGroup(name) {
                FxFieldRow(name, text: Binding(get: { typed[name] ?? "" }, set: { typed[name] = $0 }), lines: 1...4)
                    .autocorrectionDisabled()
                FxButtonRow("Add") { add(name) }
                    .disabled(model.sending || words(name).isEmpty)
            }
        }
    }

    private func words(_ name: String) -> String {
        (typed[name] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func add(_ name: String) {
        model.subject(name, words(name)) { typed[name] = nil }
    }
}

/// Best and Unusable (with its marks), or Good, OK and Bad: under a picture in the grid and in the viewer.
private struct CompareControls: View {
    @ObservedObject var model: CompareModel
    let letter: String

    private static let grades = [FxOption("good", "Good"), FxOption("ok", "OK"), FxOption("bad", "Bad")]

    var body: some View {
        if let sheet = model.sheet {
            VStack(spacing: Space.tight) {
                if sheet.edits {
                    FlowRows {
                        ForEach(Self.grades) { grade in
                            FxWrapChip(grade.title, on: sheet.picks.grades[letter] == grade.value) {
                                model.toggleGrade(letter, grade.value)
                            }
                        }
                    }
                } else {
                    FlowRows {
                        FxWrapChip("Best", on: sheet.picks.best.contains(letter)) { model.toggleBest(letter) }
                        FxWrapChip("Unusable", on: sheet.picks.unusable.contains(letter)) { model.toggleUnusable(letter) }
                    }
                    if sheet.picks.unusable.contains(letter) {
                        FlowRows {
                            ForEach(compareMarks, id: \.self) { mark in
                                FxWrapChip(mark, on: sheet.picks.marks[letter]?.contains(mark) == true) {
                                    model.toggleMark(letter, mark)
                                }
                            }
                        }
                    }
                }
            }
            .disabled(model.sending)
        }
    }
}

/// The app's full-screen viewer over the sheet's pictures.
private struct CompareViewer: View {
    @ObservedObject var model: CompareModel
    @State private var current: UUID

    init(model: CompareModel, start: UUID) {
        self.model = model
        _current = State(initialValue: start)
    }

    private var actions: MediaActions {
        var a = MediaActions()
        a.judge = { [model] item in
            if let letter = model.letter(of: item.id) { return AnyView(CompareControls(model: model, letter: letter)) }
            return AnyView(EmptyView())
        }
        return a
    }

    var body: some View {
        MediaViewer(items: model.viewerItems, current: $current, actions: actions)
    }
}
