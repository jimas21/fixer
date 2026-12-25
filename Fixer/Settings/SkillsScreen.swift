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
        guard !q.isEmpty, skills.rows.count >= 8 else { return skills.rows }
        return skills.rows.filter { ($0.title + " " + $0.name + " " + $0.description).localizedCaseInsensitiveContains(q) }
    }

    var body: some View {
        FxPage("Skills", trailing: { FxBadge("\(skills.rows.filter { $0.on }.count) on") }) {
            top
            list
            actions
            optionRows
        }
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

    @ViewBuilder private var top: some View {
        if skills.rows.count >= 8 {
            FxSearch("Search Skills", text: $search)
        }
        if let failed = skills.failed {
            Text(failed).font(FxFont.small).foregroundStyle(Fx.text3).padding(.top, Space.compact)
        } else if !skills.loaded {
            FxLoading().padding(.top, Space.compact)
        } else if skills.rows.isEmpty {
            Text("No Skills").font(FxFont.sub).foregroundStyle(Fx.text3)
                .frame(maxWidth: .infinity)
                .padding(.top, Space.compact)
        }
    }

    /// Grouped by where they came from, with labels only when there is more than one source.
    @ViewBuilder private var list: some View {
        let labelled = Set(skills.rows.map(\.origin)).count > 1
        group(labelled ? "Community" : nil, "community")
        group(labelled ? "Made by Fixer" : nil, "fixer")
        group(labelled ? "Added by You" : nil, "owner")
        others(labelled)
    }

    /// Anything from a source this version doesn't know.
    @ViewBuilder private func others(_ labelled: Bool) -> some View {
        let rows = shown.filter { !["community", "fixer", "owner"].contains($0.origin) }
        if !rows.isEmpty {
            FxGroup(labelled ? "Other" : nil) {
                ForEach(rows) { row in line(row) }
            }
        }
    }

    private var actions: some View {
        FxGroup {
            FxLinkRow("Browse Skills", icon: "magnifyingglass") { SkillBrowser() }
            if skills.rows.contains(where: { $0.state == "update" }) {
                FxButtonRow("Update All", icon: "arrow.up", working: updating) { updateAll() }
            }
        }
    }

    @ViewBuilder private var optionRows: some View {
        if options != nil {
            FxGroup("Options") {
                FxToggleRow("Suggest in Chat", isOn: option("suggest"))
                FxToggleRow("Automatic Updates", isOn: option("auto_update"))
                FxToggleRow("Allow Skills with Warnings", isOn: option("warnings"))
            }
        }
    }

    @ViewBuilder private func group(_ title: String?, _ origin: String) -> some View {
        let rows = shown.filter { $0.origin == origin }
        if !rows.isEmpty {
            FxGroup(title) {
                ForEach(rows) { row in line(row) }
            }
        }
    }

    private func line(_ row: SkillRow) -> some View {
        HStack(spacing: Space.gap) {
            NavigationLink { SkillCardScreen(mine: row.name) } label: {
                FxRow(row.title) { badges(row) }
            }
            .buttonStyle(FxPressStyle())
            FxSwitch("Use \(row.title)", isOn: Binding(get: { row.on }, set: { set(row.name, $0) }))
        }
        .contextMenu {
            Button(role: .destructive) { removing = row } label: { Label("Remove", systemImage: "trash") }
        }
        .swipeToDelete(row.title) { removing = row }
    }

    @ViewBuilder private func badges(_ row: SkillRow) -> some View {
        if let badge = row.badge {
            FxBadge(badge, row.state == "withdrawn" ? .danger : .muted)
        }
        if row.problem != nil {
            FxBadge("Problem", .waiting)
        }
        if skills.notListed.contains(row.name) {        // switched on, but too many are: the model isn't told of it
            FxBadge("Off for Now", .waiting)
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
            if !left.isEmpty { notice = "Needs Review: " + left.joined(separator: ", ") }
        }
    }
}

extension SkillRow {
    /// The short word for a skill that needs a look.
    var badge: String? {
        switch state {
        case "update": return "Update"
        case "edited": return "Edited"
        case "withdrawn": return "Withdrawn"
        default: return nil
        }
    }
}
