import SwiftUI

struct SettingsScreen: View {
    @ObservedObject var chat: Chat
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var memory = MemoryStore.shared
    @ObservedObject private var skills = Skills.shared
    @ObservedObject private var voices = Voices.shared
    @EnvironmentObject private var router: AppRouter
    @State private var stored: String?          // what Fixer keeps on this iPhone

    var body: some View {
        NavigationStack {
            FxPage("Settings", leading: .none) {
                computerGroup
                chatGroup
                picturesGroup
                generalGroup
            }
            .navigationDestination(item: $router.settingsPage) { page($0) }
            .task { await refresh() }
        }
    }

    private var computerGroup: some View {
        FxGroup("Computer") {
            if let link = desktop.link {
                FxToggleRow("Use \(link.name)", isOn: $rules.usePC, dot: desktop.isOn ? Fx.online : Fx.offDot)
            }
            open(.computer, "Computer", value: desktop.link == nil ? "Not Connected" : desktop.isOn ? "Connected" : "Off")
        }
    }

    private var chatGroup: some View {
        FxGroup("Chat") {
            open(.modes, "Modes", value: modes.current.title)
            open(.instructions, "Custom Instructions", value: rules.instructions.isEmpty ? "Off" : "On")
            open(.memory, "Memory", value: memory.use ? "On" : "Off")
            if desktop.isOn {
                open(.skills, "Skills", value: skills.loaded ? "\(skills.rows.filter { $0.on }.count)" : nil)
            }
            if desktop.isOn, voices.here {
                open(.voices, "Voices", value: voices.name)
            }
            open(.responses, "Responses")
        }
    }

    private var picturesGroup: some View {
        FxGroup("Pictures and Video") {
            open(.pictures, "Pictures")
            open(.video, "Video")
        }
    }

    private var generalGroup: some View {
        FxGroup("General") {
            open(.privacy, "Privacy")
            open(.storage, "Storage", value: stored)
            open(.about, "About")
        }
    }

    /// A first-level row. The router opens the page, so other screens can open the same ones.
    private func open(_ page: SettingsPage, _ title: String, value: String? = nil) -> some View {
        FxButtonRow(title, value: value, chevron: true) { router.settingsPage = page }
    }

    @ViewBuilder private func page(_ page: SettingsPage) -> some View {
        switch page {
        case .computer: ComputerPage(chat: chat)
        case .modes: ModesPage()
        case .instructions: InstructionsEditor()
        case .memory: MemoryScreen()
        case .skills: SkillsScreen()
        case .voices: VoicesPage()
        case .responses: ResponseSettings()
        case .pictures: PicturesPage()
        case .video: VideoSettings()
        case .privacy: PrivacyPage(chat: chat)
        case .storage: StoragePage()
        case .about: AboutPage()
        }
    }

    private func refresh() async {
        let bytes = await Task.detached(priority: .utility) { SettingsScreen.bytesOnPhone() }.value
        stored = ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
        if desktop.isOn { await skills.refresh() }
        if desktop.isOn, voices.here { await voices.refresh() }
    }

    private nonisolated static func bytesOnPhone() -> Int64 {
        let fm = FileManager.default
        var total: Int64 = 0
        for directory in [FileManager.SearchPathDirectory.documentDirectory, .applicationSupportDirectory, .cachesDirectory] {
            for root in fm.urls(for: directory, in: .userDomainMask) {
                guard let walk = fm.enumerator(at: root, includingPropertiesForKeys: [.totalFileAllocatedSizeKey]) else { continue }
                for case let url as URL in walk {
                    let values = try? url.resourceValues(forKeys: [.totalFileAllocatedSizeKey])
                    total += Int64(values?.totalFileAllocatedSize ?? 0)
                }
            }
        }
        return total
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
        FxPage("Custom Instructions") {
            FxBox(minHeight: 220) {
                TextEditor(text: $rules.instructions)
                    .scrollContentBackground(.hidden)
                    .font(FxFont.body)
                    .foregroundStyle(Fx.text)
                    .tint(Fx.accentText)
                    .frame(minHeight: 190, maxHeight: 360)
                    .accessibilityLabel("Custom Instructions")
            }
            FxGroup {
                FxButtonRow("Reset") { rules.instructions = Rules.defaultPersonality }
                    .disabled(rules.instructions == Rules.defaultPersonality)
            }
        }
    }
}

struct ResponseSettings: View {
    @ObservedObject private var rules = Rules.shared

    private var lengths: [FxOption<Int>] {
        var out = [FxOption(400, "Short"), FxOption(800, "Medium"), FxOption(1600, "Long"), FxOption(3200, "Very Long")]
        if ![400, 800, 1600, 3200].contains(rules.maxTokens) { out.append(FxOption(rules.maxTokens, "Custom")) }
        return out
    }

    private var results: Binding<Double> {
        Binding(get: { Double(rules.searchResults) }, set: { rules.searchResults = Int($0.rounded()) })
    }

    var body: some View {
        FxPage("Responses") {
            FxGroup("Responses") {
                FxNumberRow("Creativity", value: $rules.temperature, in: 0...1.5, step: 0.1,
                            show: { String(format: "%.1f", $0) })
                FxChoiceRow("Length", options: lengths, selection: $rules.maxTokens)
                FxLinkRow("All Instructions") { InstructionsPage() }
            }
            FxGroup("Web Search") {
                FxLinkRow("Server", value: rules.searchURL.isEmpty ? "Automatic" : rules.searchURL) { SearchServerPage() }
                FxNumberRow("Results", value: results, in: 3...15, step: 1, show: { "\(Int($0.rounded()))" })
            }
        }
    }
}

/// The SearXNG server the phone searches with when the computer is off. Empty: the address the computer sends.
private struct SearchServerPage: View {
    @ObservedObject private var rules = Rules.shared

    var body: some View {
        FxPage("Server") {
            FxGroup {
                FxFieldRow("Automatic", text: $rules.searchURL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
            }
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
        guard kind == "chat" else { return "Choosing it again downloads it again." }
        let gone = "The file is deleted for good and isn’t downloaded again."
        return slots.isEmpty ? gone : gone + " These modes lose their model: \(slots.joined(separator: ", "))."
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
