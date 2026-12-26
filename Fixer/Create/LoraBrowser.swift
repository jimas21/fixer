import SwiftUI
import UIKit

// MARK: - What the computer says about LoRAs

/// One LoRA in the computer's library. `file` is its id: the name the phone sends back with a job (for a video pair,
/// the first-half file stands for both).
struct LoraEntry: Identifiable, Hashable {
    let file: String
    var name: String
    var family: String          // moss, krea2, qwen21, qwen-edit, wan22 or unknown (12-19: sdxl, chroma removed)
    var size: Double            // bytes (a pair: both files)
    var triggers: [String]
    var strength: Double        // the strength it is used at unless a run says otherwise
    var alwaysOn: Bool          // used with every picture or video of its model, the chat's included
    var explicit: Bool          // 11-19: an 18+ add-on: hidden and never used while 18+ is off
    var source: String
    var pair: Bool              // one file of a video pair
    var role: String?           // "high" or "low" for a file of a pair
    var id: String { file }

    /// The model families a LoRA can be filed under.
    static let families = ["moss", "krea2", "qwen21", "qwen-edit", "wan22"]

    /// The library as the rows to show. The second-half file of a video pair is left out: the first-half file
    /// stands for both, and the computer keeps the two in step.
    static func rows(_ raw: Any?) -> [LoraEntry] {
        let all = (raw as? [[String: Any]] ?? []).compactMap { LoraEntry($0) }
        return all.filter { !($0.pair && $0.role == "low") }
    }

    init?(_ d: [String: Any]) {
        guard let file = d["file"] as? String, !file.isEmpty else { return nil }
        self.file = file
        let given = (d["name"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        name = given.isEmpty ? LoraEntry.tidy(file) : given
        family = d["family"] as? String ?? "unknown"
        size = (d["size"] as? NSNumber)?.doubleValue ?? 0
        triggers = d["triggers"] as? [String] ?? []
        strength = (d["strength"] as? NSNumber)?.doubleValue ?? 1
        alwaysOn = d["always_on"] as? Bool ?? false
        explicit = d["explicit"] as? Bool ?? true        // not said: hidden while 18+ is off
        source = d["source"] as? String ?? ""
        if let pairID = d["pair"] as? String {
            pair = !pairID.isEmpty
        } else {
            pair = false
        }
        role = d["role"] as? String
    }

    /// A file an older computer listed by name only.
    init(file: String) {
        self.file = file
        name = LoraEntry.tidy(file)
        family = "unknown"
        size = 0
        triggers = []
        strength = 1
        alwaysOn = false
        explicit = true                  // nothing is known about it: hidden while 18+ is off
        source = ""
        pair = false
        role = nil
    }

    /// A file name as a readable name.
    static func tidy(_ file: String) -> String {
        var s = file
        if s.lowercased().hasSuffix(".safetensors") { s = String(s.dropLast(".safetensors".count)) }
        return s.replacingOccurrences(of: "_", with: " ").replacingOccurrences(of: "-", with: " ")
    }

    /// The model a family of LoRAs works with, in plain words.
    static func familyName(_ family: String) -> String {
        switch family {
        case "moss": return "MOSS-Image / Kromoss"
        case "krea2": return "Krea 2"
        case "qwen21": return "Qwen-Image 2.1"
        case "qwen-edit": return "Qwen Edit"
        case "wan22": return "Wan 2.2 video"
        default: return "Not sorted yet"
        }
    }

    static func sizeText(_ bytes: Double) -> String {
        if bytes <= 0 { return "Size unknown" }
        if bytes >= 1e9 { return String(format: "%.1f GB", bytes / 1e9) }
        return String(format: "%.0f MB", Swift.max(1, bytes / 1e6))
    }
}

/// One LoRA found by a search. `ref` is the computer's id for it (it goes back to look it up); `thumb` is the
/// address of its preview, which the computer fetches.
struct LoraSearchResult: Identifiable, Hashable {
    let ref: String
    let name: String
    let size: Double
    let downloads: Int
    let thumb: String?
    let base: String            // Civitai's base-model label (e.g. "Chroma", "Pony", "Wan Video 2.2 T2V-A14B")
    let fits: Bool              // whether it matches one of the engines being searched
    var id: String { ref }

    init?(_ d: [String: Any]) {
        guard let ref = d["source_id"] as? String, !ref.isEmpty else { return nil }
        self.ref = ref
        let given = d["name"] as? String ?? ""
        name = given.isEmpty ? "Add-on" : given
        size = ((d["size_mb"] as? NSNumber)?.doubleValue ?? 0) * 1_048_576
        downloads = (d["downloads"] as? NSNumber)?.intValue ?? 0
        thumb = d["thumb"] as? String
        base = d["base"] as? String ?? ""
        fits = d["fits"] as? Bool ?? true
    }

    /// A short engine badge from the base-model label.
    var engineLabel: String {
        let b = base.lowercased()
        if b.contains("chroma") { return "Chroma" }
        if b.contains("moss") { return "MOSS" }
        if b.contains("krea") && b.contains("2") { return "Krea 2" }
        if b.contains("wan") { return "Wan 2.2" }
        if b.contains("qwen") { return "Qwen" }
        if ["sdxl", "pony", "illustrious", "noobai"].contains(where: b.contains) { return "SDXL" }
        return base
    }
}

/// One file among several found behind a link. `id` is the link that leads to just that file.
struct LoraChoice: Identifiable, Hashable {
    let id: String
    let name: String
}

/// What the computer found behind a link or a search result, shown before anything is downloaded.
struct LoraCard {
    let name: String
    let size: Double            // bytes; 0 when the source doesn't say
    let family: String          // "" when the computer couldn't tell, or when it fits no model here
    let fits: String            // the model it works with ("" = none here)
    let triggers: [String]
    let warnings: [String]
    let files: [String]
    let askFamily: Bool         // the computer couldn't tell which model it is for: the owner picks
    let description: String     // plain text from the creator (untrusted: never rendered as markdown)
    let gallery: [String]       // example-image links, already safe-filtered by the computer
    let up: Int
    let down: Int
    let downloads: Int
    let creator: String
    let tags: [String]
    let strength: Double?       // suggested starting strength

    /// It was made for a model this computer doesn't have: there is nothing to add.
    var refused: Bool { family.isEmpty && !askFamily }

    init?(_ d: [String: Any]) {
        guard let name = d["name"] as? String else { return nil }
        self.name = name.isEmpty ? "Add-on" : name
        size = ((d["size_mb"] as? NSNumber)?.doubleValue ?? 0) * 1_048_576
        family = d["family"] as? String ?? ""
        fits = d["fits"] as? String ?? ""
        triggers = d["triggers"] as? [String] ?? []
        var notes: [String] = []
        if let one = d["warning"] as? String, !one.isEmpty { notes.append(one) }
        warnings = notes
        files = d["files"] as? [String] ?? []
        askFamily = d["needs_pick"] as? Bool ?? false
        description = d["description"] as? String ?? ""
        gallery = (d["gallery"] as? [[String: Any]] ?? []).compactMap { $0["url"] as? String }
        let r = d["rating"] as? [String: Any]
        up = (r?["up"] as? NSNumber)?.intValue ?? 0
        down = (r?["down"] as? NSNumber)?.intValue ?? 0
        downloads = (r?["downloads"] as? NSNumber)?.intValue ?? 0
        creator = d["creator"] as? String ?? ""
        tags = d["tags"] as? [String] ?? []
        strength = (d["strength"] as? NSNumber)?.doubleValue
    }
}

struct LoraInspection {
    let card: LoraCard?
    let choices: [LoraChoice]   // not empty: several files were found, and one has to be picked first
}

/// What the card screen was opened for: a pasted link, or a search result (`ref`, the computer's id for it).
struct LoraRequest: Hashable {
    var link: String?
    var ref: String?
    var title: String
}

// MARK: - Add a LoRA

/// "Add a LoRA": browse Civitai or Hugging Face for add-ons made for the model in use, or paste a link. Both lead to
/// the same card, which says what the add-on is and what it fits before anything is downloaded. The searching and
/// downloading happen on the computer; the phone keeps no search words, links or previews.
struct LoraBrowser: View {
    let family: String
    let modelName: String
    var onAdded: (LoraEntry) -> Void = { _ in }
    @State private var tab = "browse"
    @State private var source = "civitai"
    @State private var query = ""
    @State private var engines: Set<String>        // which engines to search (defaults to the one in use)
    @State private var category = ""               // a chosen category tag ("" = none)
    @State private var sort = "popular"            // popular | trending | rated | new
    @State private var results: [LoraSearchResult] = []
    @State private var cursor: String?
    @State private var searching = false
    @State private var searchedWords = ""      // the words of the last search
    @State private var searchNote: String?
    @State private var searchRun = 0
    @State private var loadedKey: String?          // the facets the list on screen was loaded for
    @State private var linkText = ""
    @State private var request: LoraRequest?

    /// The categories to browse: the label shown, and the Civitai tag sent.
    private let categories = [("Characters", "character"), ("Style", "style"), ("Concept", "concept"),
                              ("Clothing", "clothing"), ("Poses", "poses"), ("Background", "background")]

    init(family: String, modelName: String, initialQuery: String = "",
         onAdded: @escaping (LoraEntry) -> Void = { _ in }) {
        self.family = family
        self.modelName = modelName
        self.onAdded = onAdded
        _engines = State(initialValue: family.isEmpty ? [] : [family])
        _query = State(initialValue: initialQuery)      // 11-22: seed a search (from a macro "worth getting" row)
    }

    var body: some View {
        FxSheetStack {
            FxPage("Add-ons", leading: .close) {
                FxSegmented("How to Find It", [FxOption("browse", "Browse"), FxOption("paste", "Link")], selection: $tab)
                if tab == "browse" {
                    browsePage
                } else {
                    pastePage
                }
            }
            .navigationDestination(item: $request) { r in
                LoraCardView(request: r, onAdded: onAdded)
            }
        }
    }

    // MARK: browse

    private var browsePage: some View {
        VStack(alignment: .leading, spacing: 0) {
            browseControls
            browseResults
        }
        .task(id: facetKey) {
            if loadedKey == facetKey, !results.isEmpty { return }      // back from a details page: keep the list
            await search(reset: true)
            if !Task.isCancelled { loadedKey = facetKey }
        }
        // The search field's clear button.
        .onChange(of: query) { _, now in
            if now.isEmpty, !searchedWords.isEmpty { Task { await search(reset: true) } }
        }
    }

    /// Source, search, engines, sort and categories, above the results.
    private var browseControls: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            FxSegmented("From", [FxOption("civitai", "Civitai"), FxOption("hf", "Hugging Face")], selection: $source)
            FxSearch("Search Add-ons", text: $query,
                     onSubmit: { category = ""; Task { await search(reset: true) } })
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            if source == "civitai" {
                engineChips
                FxSegmented("Sort", [FxOption("popular", "Popular"), FxOption("trending", "Trending"),
                                     FxOption("rated", "Top Rated"), FxOption("new", "New")], selection: $sort)
                categoryChips
            } else {
                FxLabel(modelName)
            }
        }
        .padding(.top, Space.compact)
    }

    @ViewBuilder private var browseResults: some View {
        if let searchNote {
            Text(searchNote).font(FxFont.sub).foregroundStyle(Fx.text2).padding(.top, Space.gap)
        }
        LazyVStack(spacing: 0) {
            ForEach(results) { r in
                Button {
                    request = LoraRequest(link: nil, ref: r.ref, title: r.name)
                } label: {
                    resultRow(r)
                }
                .buttonStyle(FxPressStyle())
                .onAppear {
                    if r.id == results.last?.id { Task { await search(reset: false) } }
                }
            }
        }
        if searching { FxLoading().frame(maxWidth: .infinity).padding(.top, Space.gap) }
    }

    /// A change to the engines, category, sort or source re-runs the search from the first page.
    private var facetKey: String {
        source + "|" + engines.sorted().joined(separator: ",") + "|" + category + "|" + sort
    }

    private var engineChips: some View {
        FxChipRow {
            ForEach(LoraEntry.families, id: \.self) { f in
                FxChip(Self.engineShort(f), on: engines.contains(f)) {
                    if engines.contains(f) {
                        if engines.count > 1 { engines.remove(f) }   // keep at least one engine selected
                    } else {
                        engines.insert(f)
                    }
                }
            }
        }
    }

    private var categoryChips: some View {
        FxChipRow {
            FxChip("All", on: category.isEmpty) { category = "" }
            ForEach(categories.indices, id: \.self) { i in
                let c = categories[i]
                FxChip(c.0, on: category == c.1) {
                    query = ""
                    category = (category == c.1) ? "" : c.1
                }
            }
        }
    }

    static func engineShort(_ f: String) -> String {
        switch f {
        case "moss": return "MOSS"
        case "krea2": return "Krea 2"
        case "qwen21": return "Qwen"
        case "qwen-edit": return "Qwen Edit"
        case "wan22": return "Wan 2.2"
        default: return f
        }
    }

    private func resultRow(_ r: LoraSearchResult) -> some View {
        FxPlainRow(r.name, detail: resultDetail(r), leading: { LoraThumbView(thumb: r.thumb) }, trailing: {
            // 11-22: always show which model this add-on is for, so compatibility is never a mystery.
            if !r.fits { FxBadge("Other Model", icon: nil, .waiting) }
            FxIcon("chevron.right", .s).foregroundStyle(Fx.offDot)
        })
    }

    private func resultDetail(_ r: LoraSearchResult) -> String {
        var parts: [String] = []
        if !r.engineLabel.isEmpty { parts.append(r.engineLabel) }
        if r.size > 0 { parts.append(LoraEntry.sizeText(r.size)) }
        if r.downloads > 0 { parts.append("\(r.downloads) downloads") }
        return parts.joined(separator: " · ")
    }

    /// The first page (`reset`) or the next one. A page that comes back after a newer search started is dropped.
    private func search(reset: Bool) async {
        if !reset, cursor == nil || searching { return }
        searchRun += 1
        let run = searchRun
        let from = reset ? nil : cursor
        let words = query.trimmingCharacters(in: .whitespacesAndNewlines)
        searching = true
        searchedWords = words
        if reset { searchNote = nil; cursor = nil }      // the old cursor belongs to the old query and filters
        let (apiSort, period): (String, String?) =
            sort == "trending" ? ("popular", "week") :
            sort == "rated" ? ("rated", nil) :
            sort == "new" ? ("new", nil) : ("popular", nil)
        do {
            let page = try await Desktop.shared.loraSearch(
                source: source, family: family, query: words, cursor: from,
                families: engines.isEmpty ? nil : Array(engines),
                sort: apiSort, period: period, category: category.isEmpty ? nil : category)
            guard run == searchRun else { return }
            if reset {
                results = page.results
            } else {
                let have = Set(results.map(\.id))
                results.append(contentsOf: page.results.filter { !have.contains($0.id) })
            }
            cursor = page.cursor
            searchNote = results.isEmpty ? "No Results" : nil
        } catch {
            guard run == searchRun else { return }
            if reset { results = [] }                      // not the old search's list under the new error note
            if !Task.isCancelled { searchNote = error.localizedDescription }
        }
        searching = false
    }

    // MARK: paste

    private var pastePage: some View {
        let trimmed = linkText.trimmingCharacters(in: .whitespacesAndNewlines)
        return VStack(spacing: 0) {
            FxGroup {
                FxFieldRow("Link", text: $linkText, lines: 1...4)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                    .accessibilityHint("A Civitai or Hugging Face page, or a direct link to a .safetensors file")
                FxButtonRow("Paste", icon: "doc.on.clipboard") {
                    if let s = UIPasteboard.general.string { linkText = s }
                }
            }
            FxButton("Look Up", wide: true) {
                request = LoraRequest(link: trimmed, ref: nil, title: "Add-on")
            }
            .disabled(trimmed.isEmpty)
            .padding(.top, Space.gap)
        }
    }
}

/// A search result's preview, fetched through the computer when its row comes on screen.
private struct LoraThumbView: View {
    let thumb: String?
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            Fx.tile
            if let image {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                FxIcon("photo").foregroundStyle(Fx.text2)
            }
        }
        .frame(width: Size.thumb, height: Size.thumb)
        .clipShape(RoundedRectangle(cornerRadius: Radius.inner, style: .continuous))
        .task(id: thumb) {
            image = nil
            guard let thumb else { return }
            let loaded = try? await Desktop.shared.loraThumb(thumb)
            image = loaded
        }
        .accessibilityHidden(true)
    }
}

/// A card's description: plain text (never markdown: it is the creator's, untrusted), cut short with a "more".
private struct LoraDescription: View {
    let text: String
    @State private var open = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(text)
                .font(FxFont.small)
                .foregroundStyle(Fx.text2)
                .lineLimit(open ? nil : 4)
            if text.count > 160 {
                FxButton(open ? "Less" : "More", kind: .text) { open.toggle() }
            }
        }
    }
}

/// One example picture in a card's gallery, fetched larger through the computer.
private struct LoraGalleryImage: View {
    let url: String
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            Fx.tile
            if let image {
                Image(uiImage: image).resizable().scaledToFit()
            } else {
                FxSpinner()
            }
        }
        .task(id: url) {
            image = nil
            image = try? await Desktop.shared.loraThumb(url, max: 768)
        }
        .accessibilityHidden(true)
    }
}

// MARK: - The confirmation card

/// What a link or a search result turned out to be: name, size, the model it fits, its trigger words and any
/// warnings, with Add, a progress bar and Cancel. Nothing is downloaded until Add is tapped.
struct LoraCardView: View {
    let request: LoraRequest
    var onAdded: (LoraEntry) -> Void
    @State private var card: LoraCard?
    @State private var choices: [LoraChoice] = []
    @State private var loading = true
    @State private var note: String?
    @State private var family = ""
    @State private var pickedLink: String?          // the one file chosen among several
    @State private var adding: Task<Void, Never>?
    @State private var progress: Double = 0
    @State private var status: String?
    @State private var added: LoraEntry?

    var body: some View {
        FxPage(card?.name ?? request.title) {
            if loading { FxLoading().frame(maxWidth: .infinity) }
            if let note { FxErrorRow(note) }
            if card == nil, !choices.isEmpty { fileChoices }
            if let card {
                details(card)
                facts(card)
                questions(card)
                actions(card)
            }
        }
        .task { await inspect() }
        .onDisappear { adding?.cancel() }
    }

    private var fileChoices: some View {
        FxGroup("Files") {
            ForEach(choices) { c in
                FxButtonRow(c.name) {
                    pickedLink = c.id
                    Task { await inspect() }
                }
            }
        }
    }

    @ViewBuilder
    private func details(_ c: LoraCard) -> some View {
        if !c.gallery.isEmpty {
            TabView {
                ForEach(c.gallery, id: \.self) { u in LoraGalleryImage(url: u) }
            }
            .tabViewStyle(.page)
            .frame(height: 320)
            .clipShape(RoundedRectangle(cornerRadius: Radius.card, style: .continuous))
        }
        if !c.description.isEmpty || !c.tags.isEmpty {
            FxCard {
                if !c.tags.isEmpty {
                    FlowRows {
                        ForEach(c.tags, id: \.self) { t in FxBadge(t) }
                    }
                }
                if !c.description.isEmpty { LoraDescription(text: c.description) }
            }
            .padding(.top, Space.gap)
        }
    }

    private func facts(_ c: LoraCard) -> some View {
        VStack(spacing: 0) {
            FxGroup {
                if !c.creator.isEmpty { FxRow("Creator", value: c.creator) }
                if c.downloads > 0 { FxRow("Downloads", value: "\(c.downloads)") }
                if c.up + c.down > 0 { FxRow("Rating", value: "\(c.up) up · \(c.down) down") }
                if let s = c.strength { FxRow("Strength", value: String(format: "%.1f", s)) }
                FxRow("Size", value: LoraEntry.sizeText(c.size))
                FxRow("Works With", value: fitsText(c))
                if c.files.count > 1 { FxRow("Files", value: String(c.files.count)) }
                if !c.triggers.isEmpty { triggerRow(c.triggers) }
            }
            ForEach(c.warnings, id: \.self) { w in FxErrorRow(w) }
        }
    }

    private func triggerRow(_ words: [String]) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text("Trigger Words").font(FxFont.body).foregroundStyle(Fx.text)
            Text(words.joined(separator: ", ")).font(FxFont.small).foregroundStyle(Fx.text3).textSelection(.enabled)
        }
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
        .accessibilityHint("Added to the prompt whenever this add-on is used")
    }

    @ViewBuilder
    private func questions(_ c: LoraCard) -> some View {
        if c.askFamily {
            FxGroup {
                FxChoiceRow("Made For",
                            options: [FxOption("", "Choose")]
                                + LoraEntry.families.map { FxOption($0, LoraEntry.familyName($0)) },
                            selection: $family)
            }
            .disabled(adding != nil)          // leaving the page would stop the download
        }
    }

    @ViewBuilder
    private func actions(_ c: LoraCard) -> some View {
        Group {
            if let added {
                FxGroup { FxRow("Added", icon: "checkmark", value: added.name) }
            } else if adding != nil {
                downloading
            } else if c.refused {
                FxErrorRow("No matching model on the computer.")
            } else {
                FxButton("Add", wide: true) { add(c) }
                    .disabled(!ready(c))
            }
        }
        .padding(.top, Space.gap)
    }

    private var downloading: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            FxProgressBar(progress)
            Text(status ?? "Downloading…").font(FxFont.small).foregroundStyle(Fx.text2)
            FxButton("Cancel", kind: .quiet) { cancelAdd() }
        }
    }

    private func fitsText(_ c: LoraCard) -> String {
        if !c.fits.isEmpty { return c.fits }
        if c.askFamily { return "Unknown" }
        return c.family.isEmpty ? "None" : LoraEntry.familyName(c.family)
    }

    private func ready(_ c: LoraCard) -> Bool {
        if c.refused { return false }
        if c.askFamily, family.isEmpty { return false }
        return true
    }

    /// What to ask the computer about: the one file picked among several, else what the screen was opened for.
    private var askLink: String? { pickedLink ?? request.link }
    private var askRef: String? { pickedLink == nil ? request.ref : nil }

    private func inspect() async {
        if card != nil { return }
        loading = true
        note = nil
        do {
            let found = try await Desktop.shared.loraInspect(link: askLink, ref: askRef)
            card = found.card
            choices = found.choices
            if found.card == nil, found.choices.isEmpty { note = "Nothing to add was found there." }
        } catch {
            if !Task.isCancelled { note = error.localizedDescription }
        }
        loading = false
    }

    private func add(_ c: LoraCard) {
        note = nil
        progress = 0
        status = "Starting…"
        // The family always goes along: the computer keeps the two files of a video add-on as a pair only then.
        let chosenFamily = c.askFamily ? family : c.family
        let link = askLink, ref = askRef
        adding = Task {
            do {
                let entry = try await Desktop.shared.loraAdd(link: link, ref: ref, family: chosenFamily,
                                                             status: { s in status = s },
                                                             progress: { v in progress = v })
                added = entry
                onAdded(entry)
            } catch {
                if !Task.isCancelled { note = error.localizedDescription }
            }
            adding = nil
        }
    }

    private func cancelAdd() {
        adding?.cancel()
        adding = nil
        status = nil
    }
}
