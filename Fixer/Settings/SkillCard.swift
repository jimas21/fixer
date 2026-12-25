import SwiftUI

/// One skill: the check's result, what it needs, and all of its instructions. Get is his yes.
struct SkillCardScreen: View {
    var found: String? = nil            // its id in the catalogue
    var mine: String? = nil             // or the name of one he has: read as saved, nothing fetched

    @ObservedObject private var skills = Skills.shared
    @Environment(\.dismiss) private var dismiss
    @State private var card: SkillDetail?
    @State private var lines: [String] = []
    @State private var whole = false
    @State private var status = ""
    @State private var failed: String?
    @State private var working = false
    @State private var asking = false
    @State private var updating = false
    @State private var notice: String?

    private var row: SkillRow? {
        if let mine { return skills.rows.first { $0.name == mine } }
        return skills.rows.first { !$0.ref.isEmpty && $0.ref == card?.ref }
    }

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0) {
                content
            }
            .padding(.horizontal, Space.page)
            .padding(.bottom, 24)
            .frame(maxWidth: 680)
            .frame(maxWidth: .infinity)
        }
        .safeAreaInset(edge: .top, spacing: 0) {
            FxHeader(row?.title ?? card?.name ?? "Skill", leading: .back, onLeading: { dismiss() }) { EmptyView() }
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { getButton }
        .tabBarClearance(fade: false)
        .background(Fx.canvas.ignoresSafeArea())
        .background { SwipeBack() }
        .toolbar(.hidden, for: .navigationBar)
        .navigationBarBackButtonHidden()
        .task {
            if card == nil { await load() }
            if !skills.loaded { await skills.refresh() }
        }
        .sheet(isPresented: $updating, onDismiss: { Task { await load(); await skills.refresh() } }) {
            if let row { SkillUpdateSheet(name: row.name) }
        }
        .confirmationDialog("Remove this skill from your computer?", isPresented: $asking, titleVisibility: .visible) {
            Button("Remove", role: .destructive) { remove() }
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    @ViewBuilder private var content: some View {
        if let card {
            facts(card)
            check(card)
            if let row { controls(row) }
            text(card)
        } else if let failed {
            Text(failed).font(FxFont.small).foregroundStyle(Fx.text3)
        } else {
            FxLoading(status.isEmpty ? "Loading" : status)
        }
    }

    @ViewBuilder private func facts(_ c: SkillDetail) -> some View {
        FxGroup {
            FxRow("Name", value: c.name)
            if !c.author.isEmpty { FxRow("Author", value: c.author) }
            if !c.source.isEmpty {
                FxRow("Source", value: c.source)
                FxRow("Trust", value: FoundSkill.trustLabel(c.trust))
            }
            FxRow("Licence", value: c.licence.isEmpty ? "Not Stated" : c.licence)
            FxRow("Files", value: "\(c.fileCount), "
                  + ByteCountFormatter.string(fromByteCount: Int64(c.bytes), countStyle: .file))
            if c.url.hasPrefix("https://github.com/"), let url = URL(string: c.url) {
                Link(destination: url) { FxRow("Source Page", chevron: true) }
                    .buttonStyle(FxPressStyle())
            }
        }
        if !c.description.isEmpty {
            FxLabel("Summary").padding(.top, Space.group).padding(.bottom, Space.tight)
            FxCard {
                Text(verbatim: c.description).font(FxFont.sub).foregroundStyle(Fx.text)
            }
        }
    }

    @ViewBuilder private func check(_ c: SkillDetail) -> some View {
        FxLabel("Check").padding(.top, Space.group).padding(.bottom, Space.tight)
        FxCard {
            VStack(alignment: .leading, spacing: Space.tight) {
                Text(verbatim: c.says).font(FxFont.subBold).foregroundStyle(Fx.text)
                if !c.whyNot.isEmpty { Text(verbatim: c.whyNot).font(FxFont.small).foregroundStyle(Fx.danger) }
                findings(c)
                needs(c)
                if !c.unsaved.isEmpty {
                    Text(verbatim: "Not Saved: " + c.unsaved.joined(separator: ", "))
                        .font(FxFont.small).foregroundStyle(Fx.text3)
                }
                if !c.sites.isEmpty {
                    Text(verbatim: "Websites: " + c.sites.joined(separator: ", "))
                        .font(FxFont.small).foregroundStyle(Fx.text2)
                }
            }
        }
    }

    private func findings(_ c: SkillDetail) -> some View {
        ForEach(c.findings) { f in
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: "\(f.file) line \(f.line): \(f.kind)")
                    .font(FxFont.micro).foregroundStyle(f.serious ? Fx.danger : Fx.text2)
                Text(verbatim: f.text).font(FxFont.code).foregroundStyle(Fx.text)
            }
        }
    }

    @ViewBuilder private func needs(_ c: SkillDetail) -> some View {
        if !c.needs.isEmpty {
            FxBadge("Missing Tools", .waiting)
            Text(verbatim: c.needs.joined(separator: "\n")).font(FxFont.small).foregroundStyle(Fx.pending)
        }
    }

    @ViewBuilder private func controls(_ row: SkillRow) -> some View {
        FxGroup {
            FxToggleRow("Switched On", isOn: Binding(get: { row.on }, set: { set(row.name, $0) }))
            if let badge = row.badge { FxRow("Status", value: badge) }
            if row.origin == "community", row.state == "update" || row.state == "edited" {
                FxButtonRow("Update", chevron: true) { updating = true }
            }
            FxButtonRow("Remove", tint: Fx.danger) { asking = true }
        }
        if let problem = row.problem {
            FxErrorRow(problem).padding(.top, Space.compact)
        }
    }

    /// The whole instruction text, as plain text: nothing in it is a link or formatting.
    @ViewBuilder private func text(_ c: SkillDetail) -> some View {
        HStack {
            FxLabel("Instructions")
            FxButton("Copy", icon: "doc.on.doc", kind: .text) { Clip.copy(c.text) }
        }
        .padding(.top, Space.compact)
        let first = 40
        FxCard {
            LazyVStack(alignment: .leading, spacing: 2) {
                ForEach(Array((whole ? lines : Array(lines.prefix(first))).enumerated()), id: \.offset) { _, line in
                    Text(verbatim: line.isEmpty ? " " : line)
                        .font(FxFont.code)
                        .foregroundStyle(Fx.text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
        }
        if !whole && lines.count > first {
            FxButton("Show All", kind: .text) { whole = true }
                .frame(maxWidth: .infinity)
                .accessibilityHint("\(lines.count) lines")
        }
    }

    @ViewBuilder private var getButton: some View {
        if found != nil, let card, !card.installed, card.canGet {
            FxDock {
                FxButton("Get", wide: true, working: working) { add(card) }
                    .disabled(working)
            }
        } else if found != nil, card?.installed == true {
            FxDock {
                FxBadge("Added", .good)
            }
        }
    }

    private func show(_ d: SkillDetail) {
        card = d
        lines = d.text.components(separatedBy: "\n")
    }

    private func load() async {
        let payload: [String: Any] = found.map { ["id": $0] } ?? ["name": mine ?? ""]
        do {
            let f = try await Desktop.shared.skillOp("skills_inspect", payload, status: { status = $0 })
            show(SkillDetail(f["skill"] as? [String: Any] ?? [:]))
            failed = nil
        } catch {
            if card == nil { failed = Skills.words(error) }
        }
    }

    private func add(_ c: SkillDetail) {
        working = true
        Task {
            do {
                let f = try await Desktop.shared.skillOp("skills_get",
                                                         ["id": c.ref, "commit": c.commit, "digest": c.digest])
                if let changed = f["changed"] as? [String: Any] {
                    whole = false
                    show(SkillDetail(changed))
                    notice = "Changed Since Opened. Nothing Added."
                } else if f["installed"] != nil {
                    card?.installed = true
                    await skills.refresh()
                }
            } catch {
                notice = Skills.words(error)
            }
            working = false
        }
    }

    private func set(_ name: String, _ on: Bool) {
        Task {
            do { try await skills.set(name, on: on) }
            catch { notice = Skills.words(error) }
        }
    }

    private func remove() {
        guard let name = row?.name else { return }
        Task {
            do {
                try await skills.remove(name)
                if mine != nil { dismiss() } else { card?.installed = false }
            } catch {
                notice = Skills.words(error)
            }
        }
    }
}
