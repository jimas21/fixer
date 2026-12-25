import SwiftUI

/// The catalogue of skills other people wrote. The computer keeps its own copy and searches that.
struct SkillBrowser: View {
    @AppStorage("skills.source") private var source = "all"
    @AppStorage("skills.category") private var category = ""
    @State private var query = ""
    @State private var results: [FoundSkill] = []
    @State private var categories: [String] = []
    @State private var more = false
    @State private var page = 1
    @State private var searching = false
    @State private var run = 0               // a page that comes back after a newer search started is dropped
    @State private var loadedKey: String?
    @State private var status = ""
    @State private var note: String?
    @State private var listDate = ""
    @State private var stale = false

    private var facetKey: String { source + "|" + category + "|" + query }

    var body: some View {
        FxPage("Browse Skills") {
            filters
            progress
            cards
            listLine
        }
        .task(id: facetKey) {
            if loadedKey == facetKey, !results.isEmpty { return }      // back from a card: keep the list
            try? await Task.sleep(nanoseconds: 300_000_000)           // typing stopped
            if Task.isCancelled { return }
            await search(reset: true)
            if !Task.isCancelled { loadedKey = facetKey }
        }
        .refreshable { await search(reset: true, refresh: true) }
    }

    private var filters: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            FxSearch("Search Skills", text: $query)
            FxSegmented("From", [FxOption("all", "All"), FxOption("official", "Official"), FxOption("github", "GitHub")],
                        selection: $source)
            if !categories.isEmpty { chips }
        }
    }

    @ViewBuilder private var progress: some View {
        if let note {
            Text(note).font(FxFont.small).foregroundStyle(Fx.text3).padding(.top, Space.compact)
        }
        if searching && results.isEmpty {
            FxLoading(status.isEmpty ? "Loading" : status).padding(.top, Space.compact)
        }
    }

    private var chips: some View {
        FxChipRow {
            FxChip("All", on: category.isEmpty) { category = "" }
            ForEach(categories, id: \.self) { c in
                FxChip(c, on: category == c) { category = c }
            }
        }
    }

    private var cards: some View {
        LazyVStack(spacing: Space.compact) {
            ForEach(results) { r in
                NavigationLink { SkillCardScreen(found: r.id) } label: { card(r) }
                    .buttonStyle(FxPressStyle())
                    .onAppear {
                        if r.id == results.last?.id { Task { await search(reset: false) } }
                    }
            }
        }
        .padding(.top, Space.gap)
    }

    private func card(_ r: FoundSkill) -> some View {
        FxCard {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: Space.tight) {
                    Text(verbatim: r.name).font(FxFont.title).foregroundStyle(Fx.text).lineLimit(1)
                    Spacer(minLength: 0)
                    trustBadge(r.trust)
                }
                Text(verbatim: r.description).font(FxFont.small).foregroundStyle(Fx.text2).lineLimit(2)
                HStack(spacing: Space.tight) {
                    Text(verbatim: r.source).font(FxFont.tiny).foregroundStyle(Fx.text4).lineLimit(1)
                    if r.lacks { FxBadge("Missing Tools", .waiting) }
                    Spacer(minLength: 0)
                    if r.installed { FxBadge("Added", .good) } else { FxButtonLabel("Get", kind: .small) }
                }
            }
            .multilineTextAlignment(.leading)
        }
        .accessibilityElement(children: .combine)
    }

    private func trustBadge(_ trust: String) -> FxBadge {
        switch trust {
        case "official": return FxBadge("Official", .good)
        case "trusted": return FxBadge("Trusted")
        case "owner": return FxBadge("Yours")
        default: return FxBadge("Community")
        }
    }

    @ViewBuilder private var listLine: some View {
        if !listDate.isEmpty {
            Text("List from \(listDate)\(stale ? " · Not Renewed" : "")")
                .font(FxFont.tiny)
                .foregroundStyle(Fx.text4)
                .frame(maxWidth: .infinity)
                .padding(.top, Space.compact)
        }
    }

    /// The first page (`reset`) or the next one.
    private func search(reset: Bool, refresh: Bool = false) async {
        if !reset, !more || searching { return }
        run += 1
        let mine = run
        let next = reset ? 1 : page + 1
        searching = true
        status = ""
        if reset { note = nil; more = false }
        var payload: [String: Any] = ["q": query.trimmingCharacters(in: .whitespacesAndNewlines), "source": source,
                                      "category": category, "page": next]
        if refresh { payload["refresh"] = true }
        do {
            let f = try await Desktop.shared.skillOp("skills_search", payload, status: { status = $0 })
            guard mine == run else { return }
            let found = (f["skills"] as? [[String: Any]] ?? []).compactMap { FoundSkill($0) }
            if reset {
                results = found
            } else {
                let have = Set(results.map(\.id))
                results.append(contentsOf: found.filter { !have.contains($0.id) })
            }
            categories = (f["categories"] as? [[String: Any]] ?? []).compactMap { $0["id"] as? String }
            more = f["more"] as? Bool ?? false
            page = next
            listDate = f["list_date"] as? String ?? ""
            stale = f["stale"] as? Bool ?? false
            note = results.isEmpty ? "No Results" : nil
        } catch {
            guard mine == run else { return }
            if Task.isCancelled { searching = false; return }     // more typing: the list stays until the next answer
            if reset { results = [] }
            note = Skills.words(error)
        }
        searching = false
    }
}
