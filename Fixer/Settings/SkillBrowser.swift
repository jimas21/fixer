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
        List {
            Section {
                Picker("From", selection: $source) {
                    Text("All").tag("all")
                    Text("Official").tag("official")
                    Text("GitHub").tag("github")
                }
                .pickerStyle(.segmented)
                if !categories.isEmpty { chips }
            }
            if let note { Text(note).font(.footnote).foregroundStyle(.secondary) }
            if searching && results.isEmpty {
                HStack(spacing: 8) {
                    ProgressView()
                    Text(verbatim: status.isEmpty ? "Looking…" : status).font(.footnote).foregroundStyle(.secondary)
                }
            }
            Section {
                ForEach(results) { r in
                    NavigationLink { SkillCardScreen(found: r.id) } label: { row(r) }
                        .onAppear {
                            if r.id == results.last?.id { Task { await search(reset: false) } }
                        }
                }
            } footer: {
                if !listDate.isEmpty {
                    Text("List from \(listDate)\(stale ? ", which couldn't be renewed just now" : ""). What you search for stays on your computer.")
                }
            }
        }
        .navigationTitle("Browse skills")
        .navigationBarTitleDisplayMode(.inline)
        .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search skills")
        .textInputAutocapitalization(.never)
        .autocorrectionDisabled()
        .task(id: facetKey) {
            if loadedKey == facetKey, !results.isEmpty { return }      // back from a card: keep the list
            try? await Task.sleep(nanoseconds: 300_000_000)           // typing stopped
            if Task.isCancelled { return }
            await search(reset: true)
            if !Task.isCancelled { loadedKey = facetKey }
        }
        .refreshable { await search(reset: true, refresh: true) }
    }

    private var chips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                chip("All", "")
                ForEach(categories, id: \.self) { c in chip(c, c) }
            }
            .padding(.vertical, 2)
        }
    }

    private func chip(_ label: String, _ value: String) -> some View {
        let on = category == value
        return Button { category = value } label: {
            Text(verbatim: label)
                .font(.footnote.weight(.medium))
                .padding(.horizontal, 12).padding(.vertical, 7)
                .background(Capsule().fill(on ? Fx.accent.opacity(0.18) : Fx.tile))
                .overlay(Capsule().strokeBorder(on ? Fx.accent : Fx.hairline, lineWidth: on ? 1 : 0.5))
                .foregroundStyle(on ? Fx.accent : Fx.secondaryText)
        }
        .buttonStyle(.plain)
    }

    private func row(_ r: FoundSkill) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(verbatim: r.name)
            Text(verbatim: r.description).font(.footnote).foregroundStyle(.secondary).lineLimit(2)
            Text(verbatim: r.source + " · " + FoundSkill.trustLabel(r.trust) + (r.installed ? " · Added" : ""))
                .font(.caption2).foregroundStyle(.secondary).lineLimit(1)
            if r.lacks {
                Text("Needs things Fixer doesn't have").font(.caption2).foregroundStyle(.orange)
            }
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
            note = results.isEmpty ? "Nothing here. Try other words or another category." : nil
        } catch {
            guard mine == run else { return }
            if Task.isCancelled { searching = false; return }     // more typing: the list stays until the next answer
            if reset { results = [] }
            note = Skills.words(error)
        }
        searching = false
    }
}
