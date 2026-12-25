import SwiftUI

/// Settings → Skills, with the computer in use: what he has, with switches, and the way to get more.
struct SkillsScreen: View {
    @ObservedObject private var skills = Skills.shared
    @State private var search = ""
    @State private var options: [String: Any]?
    @State private var removing: SkillRow?
    @State private var updating = false
    @State private var notice: String?

    private var shown: [SkillRow] {
        let q = search.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !q.isEmpty else { return skills.rows }
        return skills.rows.filter { ($0.title + " " + $0.name + " " + $0.description).localizedCaseInsensitiveContains(q) }
    }

    var body: some View {
        List {
            Section {
                NavigationLink { SkillBrowser() } label: { Label("Browse skills", systemImage: "square.grid.2x2") }
                if skills.rows.contains(where: { $0.state == "update" }) {
                    Button(updating ? "Updating…" : "Update all") { updateAll() }
                        .disabled(updating)
                }
            }
            if let failed = skills.failed { Text(failed).font(.footnote).foregroundStyle(.secondary) }
            if skills.loaded && skills.rows.isEmpty {
                Text("No skills yet.").font(.footnote).foregroundStyle(.secondary)
            }
            group("Community", "community")
            group("Made by Fixer", "fixer")
            group("Added by you", "owner")
            if !skills.notListed.isEmpty {
                Section {
                    Text(verbatim: skills.notListed.joined(separator: ", "))
                } header: {
                    Text("Not told to the model")
                } footer: {
                    Text("Too many are switched on. Switch some off and these are offered again.")
                }
            }
            if options != nil {
                Section("Options") {
                    Toggle("Suggest skills in chat", isOn: option("suggest"))
                    Toggle("Update by themselves when no warning signs are found", isOn: option("auto_update"))
                    Toggle("Let me get skills that have warnings, after showing me the lines", isOn: option("warnings"))
                }
            }
        }
        .navigationTitle("Skills")
        .searchable(text: $search, prompt: "Search your skills")
        .task { await load() }
        .refreshable { await load() }
        .confirmationDialog("Remove this skill from your computer?",
                            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
                            titleVisibility: .visible) {
            if let row = removing {
                Button("Remove \(row.title)", role: .destructive) { remove(row.name) }
            }
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    @ViewBuilder private func group(_ title: String, _ origin: String) -> some View {
        let rows = shown.filter { $0.origin == origin }
        if !rows.isEmpty {
            Section(title) {
                ForEach(rows) { row in line(row) }
            }
        }
    }

    private func line(_ row: SkillRow) -> some View {
        HStack(spacing: 12) {
            NavigationLink { SkillCardScreen(mine: row.name) } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(verbatim: row.title)
                    Text(verbatim: row.description).font(.footnote).foregroundStyle(.secondary).lineLimit(1)
                    if !row.source.isEmpty {
                        Text(verbatim: row.source).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                    }
                    if let mark = row.mark {
                        Text(mark).font(.caption2.weight(.semibold))
                            .foregroundStyle(row.state == "withdrawn" ? Fx.danger : Fx.accentText)
                    }
                    if let problem = row.problem {
                        Text(verbatim: problem).font(.caption2).foregroundStyle(.orange)
                    }
                }
            }
            Toggle("Use \(row.title)", isOn: Binding(get: { row.on }, set: { set(row.name, $0) }))
                .labelsHidden()
                .fixedSize()
        }
        .swipeActions {
            Button("Remove") { removing = row }.tint(.red)
        }
    }

    private func option(_ key: String) -> Binding<Bool> {
        Binding(get: { options?[key] as? Bool ?? false }, set: { save(key, $0) })
    }

    private func load() async {
        await skills.refresh()
        if let f = try? await Desktop.shared.skillOp("skills_options", ["action": "get"]) {
            options = f["options"] as? [String: Any]
        }
    }

    private func save(_ key: String, _ value: Bool) {
        let before = options
        options?[key] = value
        Task {
            do {
                let f = try await Desktop.shared.skillOp("skills_options", ["action": "set", "values": [key: value]])
                options = f["options"] as? [String: Any] ?? options
            } catch {
                options = before
                notice = Skills.words(error)
            }
        }
    }

    private func set(_ name: String, _ on: Bool) {
        Task {
            do { try await skills.set(name, on: on) }
            catch { notice = Skills.words(error) }
        }
    }

    private func remove(_ name: String) {
        Task {
            do { try await skills.remove(name) }
            catch { notice = Skills.words(error) }
        }
    }

    /// Takes the updates with nothing to ask about: no warning signs and an unchanged copy. The rest wait on their cards.
    private func updateAll() {
        updating = true
        Task {
            var left: [String] = []
            for row in skills.rows where row.state == "update" {
                do {
                    let f = try await Desktop.shared.skillOp("skills_update", ["action": "preview", "name": row.name])
                    let card = SkillDetail(f["skill"] as? [String: Any] ?? [:])
                    guard card.canGet, f["edited"] as? Bool != true, !card.findings.contains(where: { $0.serious }) else {
                        left.append(row.title)
                        continue
                    }
                    let done = try await Desktop.shared.skillOp("skills_update", ["action": "apply", "name": row.name,
                                                                                  "digest": card.digest])
                    if done["installed"] == nil { left.append(row.title) }
                } catch {
                    left.append(row.title)
                }
            }
            await skills.refresh()
            updating = false
            if !left.isEmpty { notice = "Open these to look before updating: " + left.joined(separator: ", ") }
        }
    }
}
