import SwiftUI

/// Settings > Computer: the switch, its work, its models and the pairing. Not paired: how to pair.
struct ComputerPage: View {
    var chat: Chat?                             // for the queue and freeing up
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    // 11-18: how long after the owner leaves the app the computer frees itself. The computer reads it from the next
    // "leave" or app-open message, so a change is sent at once. 0 = never.
    @AppStorage("pc.freeAfterMinutes") private var freeAfter = 5
    @State private var ask: TidyAsk?
    @State private var freed: String?           // what the last "Free Up Computer" came to
    @State private var checking = false
    @State private var connection: String?
    @State private var disconnecting = false
    @State private var queued: Int?
    @State private var models: Int?
    @State private var hasKey: Bool?            // nil on an older computer that has no add-on library

    private var minutes: Binding<Int> {
        Binding(get: { freeAfter }, set: { freeAfter = $0; Desktop.shared.sendFreeAfter() })
    }
    private let delays = [FxOption(1, "After 1 minute"), FxOption(3, "After 3 minutes"), FxOption(5, "After 5 minutes"),
                          FxOption(10, "After 10 minutes"), FxOption(20, "After 20 minutes"), FxOption(60, "After 1 hour"),
                          FxOption(0, "Never")]

    var body: some View {
        FxPage("Computer") {
            if let link = desktop.link {
                FxGroup {
                    FxToggleRow("Use \(link.name)", isOn: $rules.usePC, dot: desktop.isOn ? Fx.online : Fx.offDot)
                }
                if desktop.isOn {
                    activityGroup
                    modelsGroup
                }
                connectionGroup
            } else {
                pairing
            }
        }
        .task { await load() }
        .refreshable { await load() }
        .tidyFlow($ask, chat: chat, onDone: { words in showFreed(words) })
        .confirmationDialog("Disconnect from the computer?", isPresented: $disconnecting, titleVisibility: .visible) {
            Button("Disconnect", role: .destructive) { desktop.unpair(); connection = nil }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Pairing again needs a new code.")
        }
    }

    private var activityGroup: some View {
        FxGroup("Activity") {
            FxLinkRow("Queue", value: queued.map { "\($0)" }) { QueueScreen(chat: chat) }
            FxChoiceRow("Auto Free Up", options: delays, selection: minutes)
            FxButtonRow("Free Up Computer", value: freed) { ask = .free }
        }
    }

    private var modelsGroup: some View {
        FxGroup("Models") {
            FxLinkRow("Installed Models", value: models.map { "\($0)" }) { ModelsOnComputer() }
            if let hasKey {
                FxLinkRow("Civitai Key", value: hasKey ? "Saved" : "None") { CivitaiKeyPage() }
            }
        }
    }

    private var connectionGroup: some View {
        FxGroup("Connection") {
            FxButtonRow("Check Connection", working: checking) { check() }
            if let connection { FxRow(connection, tint: Fx.text2) }
            FxButtonRow("Disconnect", tint: Fx.danger) { disconnecting = true }
        }
    }

    @ViewBuilder private var pairing: some View {
        FxGroup {
            FxRow("Fixer Desktop", value: "Not Connected", dot: Fx.offDot)
            if desktop.forgetOwed { FxRow("Computer Not Erased Yet", tint: Fx.pending) }
        }
        FxGroup("Pair Computer") {
            step(1, "Open Fixer Desktop")
            step(2, "Choose Pair a Phone")
            step(3, "Scan the Code")
        }
    }

    private func step(_ number: Int, _ title: String) -> some View {
        HStack(spacing: Space.gap) {
            FxCount(number)
            Text(title).font(FxFont.body).foregroundStyle(Fx.text)
            Spacer(minLength: 0)
        }
        .padding(.vertical, 8)
        .frame(minHeight: Size.row)
        .accessibilityElement(children: .combine)
    }

    private func showFreed(_ words: String) {
        freed = words
        Task {
            try? await Task.sleep(nanoseconds: 6_000_000_000)
            if freed == words { freed = nil }
        }
    }

    private func check() {
        checking = true
        connection = nil
        Task {
            do { connection = try await desktop.status() } catch { connection = error.localizedDescription }
            checking = false
        }
    }

    private func load() async {
        guard desktop.isOn else { return }
        if let queue = try? await desktop.queueList() {
            queued = queue.jobs.filter { $0.state == "running" || $0.state == "waiting" }.count
        }
        if let found = try? await desktop.installedInventory() { models = found.count }
        if let library = try? await desktop.loraList() { hasKey = library.hasKey }
    }
}

/// The Civitai key some add-on downloads need. It is kept on the computer and never shown.
private struct CivitaiKeyPage: View {
    @ObservedObject private var desktop = Desktop.shared
    @State private var hasKey = false
    @State private var keyText = ""
    @State private var working = false
    @State private var notice: String?

    private var typed: String { keyText.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        FxPage("Civitai Key") {
            FxGroup {
                FxRow("Key", value: hasKey ? "Saved" : "None")
                FxFieldRow("New Key", text: $keyText, secure: true)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                FxButtonRow("Save", working: working) { save(typed) }
                    .disabled(typed.isEmpty)
                if hasKey {
                    FxButtonRow("Remove", tint: Fx.danger) { save("") }
                }
            }
        }
        .task {
            if let library = try? await desktop.loraList() { hasKey = library.hasKey }
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private func save(_ key: String) {
        working = true
        Task {
            do {
                hasKey = try await desktop.loraKey(key)
                keyText = ""
            } catch {
                notice = error.localizedDescription
            }
            working = false
        }
    }
}

/// The picture, video and chat models downloaded on the computer and the add-ons, each removable.
struct ModelsOnComputer: View {
    @ObservedObject private var desktop = Desktop.shared
    @State private var models: [InstalledModel] = []
    @State private var loras: [LoraEntry] = []
    @State private var lorasKnown = false          // false on an older computer that has no LoRA library
    @State private var loading = true
    @State private var failed: String?
    @State private var removing: InstalledModel?
    @State private var removingLora: LoraEntry?
    @State private var notice: String?

    private static let kinds = ["picture", "video", "chat"]

    private static func title(_ kind: String) -> String {
        switch kind {
        case "picture": return "Picture Models"
        case "video": return "Video"
        default: return "Chat Models"
        }
    }

    private var removingName: String { removing?.name ?? removingLora?.name ?? "this model" }

    private var askingToRemove: Binding<Bool> {
        Binding(get: { removing != nil || removingLora != nil },
                set: { if !$0 { removing = nil; removingLora = nil } })
    }

    var body: some View {
        FxPage("Installed Models") {
            if loading && models.isEmpty {
                FxLoading().padding(.top, Space.gap)
            }
            if let failed {
                FxErrorRow(failed) {
                    FxButton("Try Again", kind: .small) { Task { await load() } }
                }
            }
            ForEach(Self.kinds, id: \.self) { kind in
                modelGroup(kind)
            }
            if lorasKnown { loraList }
        }
        .task { await load() }
        .refreshable { await load() }
        .confirmationDialog("Remove \(removingName) from the computer?", isPresented: askingToRemove,
                            titleVisibility: .visible) {
            if let m = removing {
                Button("Remove from Computer", role: .destructive) { remove(model: m) }
            } else if let l = removingLora {
                Button("Remove from Computer", role: .destructive) { remove(lora: l) }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(removingLora != nil ? "Adding it again downloads it again."
                 : removing?.removeWarning ?? "Choosing it again downloads it again.")
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    @ViewBuilder private func modelGroup(_ kind: String) -> some View {
        let items = models.filter { $0.kind == kind }
        if !items.isEmpty {
            FxGroup(Self.title(kind)) {
                ForEach(items) { m in row(m) }
            }
        }
    }

    /// The downloaded LoRAs grouped by the model they are for, so each shows under its own model; anything the
    /// computer could not sort falls into a "Not Sorted" group at the end.
    private var loraGroups: [(family: String, name: String, items: [LoraEntry])] {
        let byFamily = Dictionary(grouping: loras) { LoraEntry.families.contains($0.family) ? $0.family : "unknown" }
        return (LoraEntry.families + ["unknown"]).compactMap { fam in
            guard let items = byFamily[fam], !items.isEmpty else { return nil }
            return (fam, fam == "unknown" ? "Not Sorted" : LoraEntry.familyName(fam), items)
        }
    }

    @ViewBuilder private var loraList: some View {
        if loras.isEmpty {
            FxGroup("Add-ons") { FxRow("None", tint: Fx.text3) }
        } else {
            ForEach(loraGroups, id: \.family) { g in
                FxGroup("Add-ons · \(g.name)") {
                    ForEach(g.items) { l in loraRow(l) }
                }
            }
        }
    }

    private func row(_ m: InstalledModel) -> some View {
        let removable = !m.inUse || m.kind == "chat"
        return FxRow(m.name, value: sizeText(m.sizeGB)) {
            if m.inUse { FxBadge("In Use", .good) }
        }
        .contextMenu {
            if removable {
                Button(role: .destructive) { removing = m } label: {
                    Label("Remove from Computer", systemImage: "trash")
                }
            } else {
                Button("In Use") {}.disabled(true)
            }
        }
        .swipeToDelete(m.name, enabled: removable) {
            if removable { removing = m }
        }
    }

    private func loraRow(_ l: LoraEntry) -> some View {
        FxRow(l.name, value: LoraEntry.sizeText(l.size)) {       // the group's label already names the model
            if l.alwaysOn { FxBadge("Always On") }
            if l.explicit { Text("18+").font(FxFont.tinyBold).foregroundStyle(Fx.adult) }
        }
        .contextMenu {
            Button(role: .destructive) { removingLora = l } label: {
                Label("Remove from Computer", systemImage: "trash")
            }
        }
        .swipeToDelete(l.name) { removingLora = l }
    }

    private func sizeText(_ gb: Double) -> String { gb >= 0.1 ? String(format: "%.1f GB", gb) : "Under 0.1 GB" }

    private func remove(model m: InstalledModel) {
        Task {
            do { notice = try await desktop.removeModel(m.id) }
            catch { notice = error.localizedDescription }
            await load()
            await ChatModels.shared.refresh()
        }
    }

    private func remove(lora l: LoraEntry) {
        Task {
            do { try await desktop.loraRemove(l.file) }
            catch { notice = error.localizedDescription }
            await load()
        }
    }

    private func load() async {
        guard desktop.isPaired else { failed = "Computer not connected."; loading = false; return }
        loading = true; failed = nil
        do { models = try await desktop.installedInventory() }
        catch { failed = "Can’t reach the computer." }
        if let library = try? await desktop.loraList() {
            loras = library.loras
            lorasKnown = true
        }
        loading = false
    }
}
