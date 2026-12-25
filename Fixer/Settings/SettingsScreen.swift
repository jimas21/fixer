import os
import SwiftUI

struct SettingsScreen: View {
    @ObservedObject var chat: Chat
    var inTab = true
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var favorites = Favorites.shared
    @ObservedObject private var chatModels = ChatModels.shared
    @Environment(\.dismiss) private var dismiss
    @State private var connection: String?
    @EnvironmentObject private var router: AppRouter
    @AppStorage("scan.pick") private var scanPick = false
    @AppStorage("scan.every") private var scanEvery = 0      // 12-20: 0 = Auto (1 s for a named video, 2 s to find things)   // 12-20: a checklist before a channel/search video scan
    @AppStorage("pc.freeAfterMinutes") private var freeAfter = 5     // 11-18: minutes after leaving the app (0 = never)

    private var chatSlot: ModelSlot { .phoneChat }
    /// "SFW · <model>": the slot the computer answers the chat with.
    private var activeChatSlot: String {
        guard let slot = chatModels.activeSlot else { return "" }
        return "\(slot.name) · \(chatModels.answering?.name ?? "no model")"
    }
    private var imageSlot: ModelSlot { ModelSlot.image() }

    private func name(_ slot: ModelSlot) -> String {
        slot.builtIn.first { $0.id == slot.current }?.name ?? ModelEntry.displayName(slot.current)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Quick") {
                    NavigationLink { InstructionsEditor() } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Custom instructions")
                            Text(rules.instructions.isEmpty ? "None" : rules.instructions)
                                .font(.footnote).foregroundStyle(.secondary).lineLimit(1)
                        }
                    }
                    NavigationLink { MemoryScreen() } label: { Text("Memory") }
                    NavigationLink { InstructionsPage() } label: { Text("All instructions") }
                    if desktop.isOn {
                        NavigationLink { ChatModelsScreen() } label: {
                            LabeledContent("Chat model", value: activeChatSlot)
                        }
                        NavigationLink("Skills") { SkillsScreen() }
                    } else {
                        NavigationLink { ModelPicker(slot: chatSlot) } label: {
                            LabeledContent("Chat model", value: name(chatSlot))
                        }
                    }
                    if let link = desktop.link {
                        Toggle("Use \(link.name)", isOn: $rules.usePC)
                    }
                    if desktop.isOn {
                        NavigationLink { QueueScreen(chat: chat) } label: { Label("Your computer's work", systemImage: "list.number") }
                    }
                }

                Section {
                    NavigationLink("Image quality") { ImageSettings() }
                    NavigationLink("Content filter") { FilterSettings() }
                } header: {
                    Text("Pictures and video")
                } footer: {
                    Text(desktop.isOn ? "Running on \(desktop.link?.name ?? "your computer")." : "Running on this iPhone.")
                }

                if desktop.isOn {
                    FreeAfterSection(minutes: $freeAfter)
                }

                Section {
                    Toggle("Explicit (18+) this session", isOn: $rules.explicitNow)
                    Toggle("Always explicit", isOn: $rules.alwaysExplicit)
                } footer: {
                    Text("18+ is off each time Fixer opens, and after 15 minutes away: pictures use only the everyday "
                         + "models, with no 18+ add-ons or chips. Turning it on allows explicit pictures on the models "
                         + "that make them (Kromoss, MOSS-Image) and 18+ add-ons. Tap the 18+ chip "
                         + "in the chat or at the top of Make for this session; Always explicit starts every session "
                         + "with it on.")
                }

                TidyFreeSection()
                TidyEraseSection(chat: chat, onClear: { router.clearedCount += 1 })
                RemoveEverywhereSection(chat: chat)

                Section {
                    NavigationLink("Responses") { ResponseSettings() }
                    NavigationLink("Web search") { SearchSettings() }
                    Toggle("Ask before making a video", isOn: $rules.askBeforeVideo)
                    Toggle("Let me pick the videos", isOn: $scanPick)   // 12-20: video scans of a channel or search
                    Picker("Video scans look every", selection: $scanEvery) {   // 12-20: survey spacing
                        Text("Auto").tag(0)
                        Text("1 s (thorough)").tag(1)
                        Text("2 s").tag(2)
                        Text("3 s (fastest)").tag(3)
                    }
                    if !desktop.isOn {
                        NavigationLink { ModelPicker(slot: imageSlot) } label: {
                            LabeledContent("iPhone image model", value: name(imageSlot))
                        }
                    }
                    if desktop.isOn {
                        NavigationLink { ModelPicker(slot: .desktopVideo) } label: {
                            LabeledContent("Video model", value: name(.desktopVideo))
                        }
                        NavigationLink { ModelsOnComputer() } label: {
                            Label("Models on your computer", systemImage: "externaldrive")
                        }
                        NavigationLink { LoraManager() } label: {            // 12-19
                            Label("Manage add-ons", systemImage: "trash.circle")
                        }
                        NavigationLink { RolesMacros() } label: {
                            Label("Add-on roles", systemImage: "slider.horizontal.3")
                        }
                        NavigationLink { MacroList() } label: {
                            Label("Macros", systemImage: "wand.and.stars")
                        }
                    }
                    desktopDetails
                    if !desktop.isOn {
                        NavigationLink("Storage") { StorageSettings() }
                    }
                } header: {
                    Text("Advanced")
                }

                if desktop.isOn { DeleteAllMacrosSection() }

                Section {
                    LabeledContent("Version", value: Self.version)
                }
            }
            .tabBarClearance()
            .navigationTitle("Settings")
            .toolbar {
                if !inTab { ToolbarItem(placement: .topBarTrailing) { Button("Done") { dismiss() } } }
            }
        }
    }

    /// Fixer Desktop: connection details. The on/off switch is under Quick.
    @ViewBuilder private var desktopDetails: some View {
        if desktop.link != nil {
            Button("Check connection") {
                connection = "Checking…"
                Task {
                    do { connection = try await desktop.status() } catch { connection = error.localizedDescription }
                }
            }
            if let connection { Text(connection).font(.footnote).foregroundStyle(.secondary) }
            Button("Disconnect from computer", role: .destructive) { desktop.unpair(); connection = nil }
        } else {
            VStack(alignment: .leading, spacing: 6) {
                Text("Fixer Desktop: not connected")
                Text("On your computer, open Fixer Desktop from the system tray, choose Pair a Phone, and scan the code with your iPhone camera. It runs chat and image models on your Windows PC; requests are end-to-end encrypted and nothing is stored on the computer.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }
    }

    static var version: String {
        let v = Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "1.0"
        let b = Bundle.main.infoDictionary?["CFBundleVersion"] as? String ?? ""
        return b.isEmpty ? v : "\(v) (\(b))"
    }
}

struct InstructionsEditor: View {
    @ObservedObject private var rules = Rules.shared
    var body: some View {
        Form {
            Section {
                TextEditor(text: $rules.instructions).frame(minHeight: 220)
            } footer: {
                Text("Tell Fixer how to respond: personality, tone, length, what to call you, anything it should always keep in mind.")
            }
            Section {
                Button("Reset to default personality") { rules.instructions = Rules.defaultPersonality }
                    .disabled(rules.instructions == Rules.defaultPersonality)
            }
        }
        .navigationTitle("Custom instructions")
    }
}

struct ResponseSettings: View {
    @ObservedObject private var rules = Rules.shared
    var body: some View {
        Form {
            Section {
                VStack(alignment: .leading) {
                    Slider(value: $rules.temperature, in: 0...1.5, step: 0.1)
                    HStack { Text("Precise"); Spacer(); Text("Creative") }.font(.caption).foregroundStyle(.secondary)
                }
            } header: { Text("Creativity") }

            Section {
                Picker("Length", selection: $rules.maxTokens) {
                    Text("Short").tag(400)
                    Text("Medium").tag(800)
                    Text("Long").tag(1600)
                    Text("Very long").tag(3200)
                    if ![400, 800, 1600, 3200].contains(rules.maxTokens) { Text("Custom").tag(rules.maxTokens) }
                }
            } header: { Text("Maximum response length") }

            Section {
                Toggle("Use my words for pictures", isOn: $rules.useMyWords)
            } footer: {
                Text("On: pictures and videos are described in your own words from the conversation, with nothing added. Off: Fixer adds detail to your words.")
            }

            Section {
                Toggle("Look at finished pictures", isOn: $rules.lookAtResults)
            } footer: {
                Text("On: when it helps, your computer's model looks at what it made and carries on by itself, for example to fix a clear miss. Needs your computer.")
            }
        }
        .navigationTitle("Responses")
    }
}

struct ImageSettings: View {
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    var body: some View {
        Form {
            if desktop.isOn {
                Section {
                    Stepper("Steps: \(rules.pcSteps)", value: $rules.pcSteps, in: 1...60)
                    Stepper("Prompt strength: \(rules.pcGuidance, specifier: "%.1f")", value: $rules.pcGuidance, in: 0...10, step: 0.5)
                    Picker("Size", selection: $rules.pcSize) {
                        Text("Small (768)").tag(768); Text("Standard (1024)").tag(1024); Text("Large (1536)").tag(1536)
                    }
                } footer: {
                    Text("Steps and prompt strength are set for each model when you choose it.")
                }
            } else {
                Section {
                    Stepper("Steps: \(rules.steps)", value: $rules.steps, in: 8...50)
                    Stepper("Prompt strength: \(rules.guidance, specifier: "%.1f")", value: $rules.guidance, in: 1...15, step: 0.5)
                }
            }
            Section {
                VStack(alignment: .leading) {
                    Slider(value: $rules.editStrength, in: 0.1...1, step: 0.05)
                    HStack { Text("Subtle"); Spacer(); Text("Bold") }.font(.caption).foregroundStyle(.secondary)
                }
            } header: {
                Text("Edit strength")
            } footer: {
                Text("How much a redraw changes the original photo.")
            }
        }
        .navigationTitle("Image quality")
    }
}

struct FilterSettings: View {
    @ObservedObject private var rules = Rules.shared
    var body: some View {
        Form {
            Section("Editing your photos") {
                ThresholdSlider(title: "Swimwear & lingerie", value: $rules.editRevealing, canTurnOff: true)
                ThresholdSlider(title: "Nudity", value: $rules.editExplicit, canTurnOff: true, cap: Rules.editExplicitCap)
            }
            Section {
                ThresholdSlider(title: "Swimwear & lingerie", value: $rules.newRevealing, canTurnOff: true)
                ThresholdSlider(title: "Nudity", value: $rules.newExplicit, canTurnOff: true)
            } header: {
                Text("Creating new images")
            } footer: {
                Text("Applies to everything Fixer makes or redraws, on this iPhone and on your computer, including Make and videos (3 frames checked). Remove, cut out and upscale make nothing new and aren't checked. Slide right to filter less; all the way right turns a filter off.")
            }
        }
        .navigationTitle("Content filter")
    }
}

struct SearchSettings: View {
    @ObservedObject private var rules = Rules.shared
    var body: some View {
        Form {
            Section {
                TextField("Server address", text: $rules.searchURL)
                    .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
                Stepper("Results to read: \(rules.searchResults)", value: $rules.searchResults, in: 3...15)
            } footer: {
                Text("Fixer searches the web when it needs current information, using your SearXNG server. With Fixer Desktop on, searches go through your computer.")
            }
        }
        .navigationTitle("Web search")
    }
}

struct StorageSettings: View {
    @ObservedObject private var store = ModelStore.shared
    @ObservedObject private var brain = Brain.shared
    @State private var error: String?

    var body: some View {
        Form {
            Section {
                HStack {
                    Text("Chat model")
                    Spacer()
                    switch brain.state {
                    case .downloading(let p): ProgressView(value: p).frame(width: 100)
                    case .loading: Text("Loading…").foregroundStyle(.secondary)
                    case .ready: Text("Ready").foregroundStyle(.secondary)
                    case .failed: Text("Failed").foregroundStyle(.red)
                    case .idle:
                        Button("Download") { Task { do { try await brain.load() } catch { self.error = error.localizedDescription } } }
                    }
                }
                ForEach(CoreModel.allCases) { m in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(m.title)
                            Text("\(m.approxMB) MB").font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        if let p = store.progress[m] {
                            ProgressView(value: p).frame(width: 100)
                        } else if store.isInstalled(m) {
                            Button("Delete", role: .destructive) { store.delete(m) }
                        } else {
                            Button("Download") {
                                Task { do { try await store.ensure(m) } catch { self.error = error.localizedDescription } }
                            }
                        }
                    }
                }
            } header: {
                Text("On this iPhone")
            } footer: {
                Text("Models download once and then work offline. Available memory: \(ByteCountFormatter.string(fromByteCount: Int64(os_proc_available_memory()), countStyle: .memory)).")
            }
        }
        .navigationTitle("Storage")
        .alert("Download failed", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(error ?? "") }
    }
}

/// Filter strength. Far right turns the filter off when `canTurnOff`.
struct ThresholdSlider: View {
    let title: String
    @Binding var value: Double
    let canTurnOff: Bool
    var cap: Double = 1.0

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack {
                Text(title)
                Spacer()
                Text(label).font(.footnote).foregroundStyle(.secondary)
            }
            Slider(value: Binding(get: { value }, set: { v in
                // The far right is exactly Off (1.0): step arithmetic can stop a hair short of it.
                value = canTurnOff && v >= cap - 0.025 ? cap : v
            }), in: 0.3...(canTurnOff ? cap : min(cap, 0.95)), step: 0.05)
        }
    }

    private var label: String {
        if canTurnOff && FilterSetting.off(value) { return "Off" }
        switch value {
        case ..<0.5: return "Strict"
        case ..<0.75: return "Standard"
        default: return "Relaxed"
        }
    }
}

/// One model on the computer, from the `installed` op.
struct InstalledModel: Identifiable, Hashable {
    let id: String
    let name: String
    let kind: String        // "picture", "video", "chat", "other"
    let sizeGB: Double
    let inUse: Bool
    let slots: [String]     // chat: the slots that use it
    let efforts: [String]   // chat: its own effort levels, lowest first
    let effort: String?     // chat: the level it is set to on the computer

    /// What removing it from the computer means, said before it happens.
    var removeWarning: String {
        guard kind == "chat" else { return "Frees its space on the computer. Choosing it again later downloads it again." }
        let gone = "The file is deleted from your computer for good. Choosing it doesn't download it again; you would have to put the file back yourself."
        return slots.isEmpty ? gone : gone + " These slots lose their model: \(slots.joined(separator: ", "))."
    }

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, !id.isEmpty else { return nil }
        self.id = id
        name = d["name"] as? String ?? id
        kind = d["kind"] as? String ?? "other"
        sizeGB = (d["size_gb"] as? NSNumber)?.doubleValue ?? 0
        inUse = d["in_use"] as? Bool ?? false
        slots = d["slots"] as? [String] ?? []
        efforts = d["efforts"] as? [String] ?? []
        effort = d["effort"] as? String
    }
}

/// Settings → Models on your computer: the picture, video and chat models downloaded on the PC and the LoRA
/// add-ons, each removable, plus the optional Civitai key some add-on downloads need.
struct ModelsOnComputer: View {
    @ObservedObject private var desktop = Desktop.shared
    @State private var models: [InstalledModel] = []
    @State private var loras: [LoraEntry] = []
    @State private var lorasKnown = false          // false on an older computer that has no LoRA library
    @State private var hasKey = false
    @State private var keyText = ""
    @State private var loading = true
    @State private var failed: String?
    @State private var removing: InstalledModel?
    @State private var removingLora: LoraEntry?
    @State private var notice: String?

    private static let kinds = ["picture", "video", "chat"]

    private static func title(_ kind: String) -> String {
        switch kind {
        case "picture": return "Picture models"
        case "video": return "Video"
        default: return "Chat models"
        }
    }

    private var removingName: String { removing?.name ?? removingLora?.name ?? "it" }

    private var askingToRemove: Binding<Bool> {
        Binding(get: { removing != nil || removingLora != nil },
                set: { if !$0 { removing = nil; removingLora = nil } })
    }

    var body: some View {
        List {
            if loading && models.isEmpty {
                HStack { ProgressView(); Text("Reading your computer…").foregroundStyle(.secondary) }
            }
            if let failed { Text(failed).font(.footnote).foregroundStyle(.secondary) }
            ForEach(Self.kinds, id: \.self) { kind in
                modelSection(kind)
            }
            if lorasKnown {
                loraSection
                keySection
            }
        }
        .navigationTitle("Models on your computer")
        .task { await load() }
        .refreshable { await load() }
        .confirmationDialog("Remove \(removingName) from your computer?", isPresented: askingToRemove,
                            titleVisibility: .visible) {
            if let m = removing {
                Button("Remove from computer", role: .destructive) { remove(model: m) }
            } else if let l = removingLora {
                Button("Remove from computer", role: .destructive) { remove(lora: l) }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(removingLora != nil
                 ? "Frees its space on the computer. Adding it again later downloads it again."
                 : removing?.removeWarning ?? "Frees its space on the computer. Choosing it again later downloads it again.")
        }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    @ViewBuilder private func modelSection(_ kind: String) -> some View {
        let items = models.filter { $0.kind == kind }
        if !items.isEmpty {
            Section(Self.title(kind)) {
                ForEach(items) { m in row(m) }
            }
        }
    }

    /// The downloaded LoRAs grouped by the model they are for, so each shows under its own model; anything the
    /// computer could not sort falls into a "Not sorted yet" group at the end.
    private var loraGroups: [(family: String, name: String, items: [LoraEntry])] {
        let byFamily = Dictionary(grouping: loras) { LoraEntry.families.contains($0.family) ? $0.family : "unknown" }
        return (LoraEntry.families + ["unknown"]).compactMap { fam in
            guard let items = byFamily[fam], !items.isEmpty else { return nil }
            return (fam, fam == "unknown" ? "Not sorted yet" : LoraEntry.familyName(fam), items)
        }
    }

    @ViewBuilder private var loraSection: some View {
        if loras.isEmpty {
            Section("Add-ons (LoRAs)") {
                Text("None yet. Add one in Make, on the Add-ons page.").font(.footnote).foregroundStyle(.secondary)
            }
        } else {
            ForEach(loraGroups, id: \.family) { g in
                Section("Add-ons · \(g.name)") {
                    ForEach(g.items) { l in loraRow(l) }
                }
            }
        }
    }

    private var keySection: some View {
        let typed = keyText.trimmingCharacters(in: .whitespacesAndNewlines)
        return Section {
            if hasKey {
                Label("A key is saved on your computer.", systemImage: "checkmark.circle")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            SecureField(hasKey ? "Replace the key" : "Civitai key (optional)", text: $keyText)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button("Save key") { saveKey(typed) }
                .disabled(typed.isEmpty)
            if hasKey {
                Button("Remove the key", role: .destructive) { saveKey("") }
            }
        } header: {
            Text("Civitai key")
        } footer: {
            Text("Only some add-ons on Civitai need a key to download. A free one from your Civitai account settings is enough. It is kept on your computer and never shown again.")
        }
    }

    @ViewBuilder private func row(_ m: InstalledModel) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(m.name)
                Text(m.inUse ? "In use · \(sizeText(m.sizeGB))" : sizeText(m.sizeGB))
                    .font(.footnote).foregroundStyle(.secondary)
            }
            Spacer()
        }
        .contextMenu {
            if m.inUse && m.kind != "chat" {
                Text("In use: switch to another model before removing this one")
            } else {
                Button(role: .destructive) { removing = m } label: {
                    Label("Remove from computer", systemImage: "trash")
                }
            }
        }
        .swipeActions {
            if !m.inUse || m.kind == "chat" {
                Button(role: .destructive) { removing = m } label: { Label("Remove", systemImage: "trash") }
            }
        }
    }

    private func loraRow(_ l: LoraEntry) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(l.name)
                Text(loraDetail(l)).font(.footnote).foregroundStyle(.secondary)
            }
            Spacer()
        }
        .contextMenu {
            Button(role: .destructive) { removingLora = l } label: {
                Label("Remove from computer", systemImage: "trash")
            }
        }
        .swipeActions {
            Button(role: .destructive) { removingLora = l } label: { Label("Remove", systemImage: "trash") }
        }
    }

    private func loraDetail(_ l: LoraEntry) -> String {
        var parts = [LoraEntry.sizeText(l.size)]            // the section header already names the model
        if l.alwaysOn { parts.append("Always on") }
        if l.explicit { parts.append("18+") }
        return parts.joined(separator: " · ")
    }

    private func sizeText(_ gb: Double) -> String { gb >= 0.1 ? String(format: "%.1f GB", gb) : "small" }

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

    private func saveKey(_ key: String) {
        Task {
            do {
                hasKey = try await desktop.loraKey(key)
                keyText = ""
            } catch {
                notice = error.localizedDescription
            }
        }
    }

    private func load() async {
        guard desktop.isPaired else { failed = "Your computer isn't connected."; loading = false; return }
        loading = true; failed = nil
        do { models = try await desktop.installedInventory() }
        catch { failed = "Couldn't reach your computer. Pull down to try again." }
        if let library = try? await desktop.loraList() {
            loras = library.loras
            hasKey = library.hasKey
            lorasKnown = true
        }
        loading = false
    }
}

/// 11-18: how long after the owner leaves the app the computer frees itself. The computer reads it from the next
/// "leave" or app-open message, so a change is sent at once.
private struct FreeAfterSection: View {
    @Binding var minutes: Int
    var body: some View {
        Section {
            Picker("Free up my computer after I leave", selection: $minutes) {
                Text("1 minute").tag(1)
                Text("3 minutes").tag(3)
                Text("5 minutes").tag(5)
                Text("10 minutes").tag(10)
                Text("20 minutes").tag(20)
                Text("1 hour").tag(60)
                Text("Never").tag(0)
            }
            .onChange(of: minutes) { _, _ in Desktop.shared.sendFreeAfter() }
        } header: {
            Text("Your computer")
        } footer: {
            Text("Once nothing is running. Shorter gives your computer back sooner; longer means no reload wait when you return.")
        }
    }
}
