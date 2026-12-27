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
    @State private var vpn: VPNState?           // nil on an older computer that has no VPN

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
            if desktop.isOn, let vpn {
                FxLinkRow("VPN", value: vpnWord(vpn)) { VPNPage() }
            }
            FxButtonRow("Disconnect", tint: Fx.danger) { disconnecting = true }
        }
    }

    private func vpnWord(_ now: VPNState) -> String {
        if !now.on { return "Off" }
        return now.state == "failed" ? "Not Connected" : "On"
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
        vpn = try? await desktop.vpnState()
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

/// Fixer's own VPN, on the computer. The sign-in is held here only until it is sent, and is never shown again.
private struct VPNPage: View {
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var lock = AppLock.shared
    @Environment(\.scenePhase) private var phase
    @State private var vpn: VPNState?
    @State private var reached = true           // the last time it was asked, the computer answered
    @State private var user = ""
    @State private var password = ""
    @State private var signing = false
    @State private var checking = false
    @State private var turn = 0                 // moves with each tap and its answer: a state asked before is old
    @State private var notice: String?

    private var name: String { user.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        FxPage("VPN") {
            if let vpn {
                switches(vpn)
                account(vpn)
            } else if reached {
                FxLoading().padding(.top, Space.gap)
            } else {
                FxGroup { FxRow("Status", value: "Not Connected") }
            }
        }
        .task { await watch() }
        .onDisappear { clearLogin() }
        .onChange(of: phase) { _, now in if now == .background { clearLogin() } }
        .onChange(of: lock.sessionHidden) { _, hidden in if hidden { clearLogin() } }
        .alert("Fixer", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(notice ?? "") }
    }

    private func switches(_ now: VPNState) -> some View {
        FxGroup {
            FxToggleRow("Use VPN", isOn: use(now))
                .disabled(!now.offer || !now.signedIn)
            if !now.regions.isEmpty {
                FxChoiceRow("Region", options: places(now), selection: region(now))
            }
            FxRow("Status", value: status(now))
            FxRow("Search", value: now.searchReady ? "Ready" : "Not Set Up")
        }
    }

    private func account(_ now: VPNState) -> some View {
        FxGroup {
            FxRow("Account", value: now.signedIn ? "Signed In" : "None")
            if !now.signedIn {
                FxFieldRow("Username", text: $user)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                FxFieldRow("Password", text: $password, secure: true)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                FxButtonRow("Sign In", working: signing) { signIn() }
                    .disabled(name.isEmpty || password.isEmpty)
            } else {
                FxButtonRow("Sign Out", tint: Fx.danger) { send({ try await desktop.vpnSignOut() }) }
            }
            FxButtonRow("Check", working: checking) { check() }
        }
    }

    private func use(_ now: VPNState) -> Binding<Bool> {
        Binding(get: { now.on }, set: { on in send({ try await desktop.vpnSet(on: on) }) })
    }

    private func region(_ now: VPNState) -> Binding<String> {
        Binding(get: { now.region }, set: { place in send({ try await desktop.vpnSet(region: place) }) })
    }

    private func places(_ now: VPNState) -> [FxOption<String>] {
        [FxOption("auto", "Automatic")] + now.regions.map { FxOption($0.id, $0.name) }
    }

    private func status(_ now: VPNState) -> String {
        if !reached { return "Not Connected" }
        if !now.why.isEmpty { return now.why }
        switch now.state {
        case "off": return "Off"
        case "resting": return "Resting"
        case "connecting": return "Connecting"
        case "up": return "Connected"
        default: return "Not Connected"
        }
    }

    private func clearLogin() {
        user = ""
        password = ""
    }

    private func signIn() {
        let typedName = name, typedPassword = password
        clearLogin()
        signing = true
        send({ try await desktop.vpnSignIn(user: typedName, password: typedPassword) }, done: { signing = false })
    }

    private func check() {
        checking = true
        send({ try await desktop.vpnCheck() }, done: { checking = false })
    }

    /// One tap to the computer. Its answer is what the page then shows.
    private func send(_ tap: @escaping @MainActor () async throws -> VPNState,
                      done: @escaping @MainActor () -> Void = {}) {
        turn += 1
        Task {
            do {
                let now = try await tap()
                turn += 1
                vpn = now
                reached = true
                if now.stopped > 0 {
                    notice = now.stopped == 1 ? "1 program was stopped." : "\(now.stopped) programs were stopped."
                } else if !now.why.isEmpty {
                    notice = now.why
                }
            } catch {
                notice = error.localizedDescription
            }
            done()
        }
    }

    /// Asks for the state every 2 s while the page is open.
    private func watch() async {
        while !Task.isCancelled {
            let asked = turn
            do {
                let now = try await desktop.vpnState()
                if asked == turn { vpn = now; reached = true }
            } catch {
                if asked == turn, !Task.isCancelled { reached = false }
            }
            try? await Task.sleep(for: .seconds(2))
        }
    }
}

/// The picture, video and chat models downloaded on the computer, each removable. Add-ons have their own page.
struct ModelsOnComputer: View {
    @ObservedObject private var desktop = Desktop.shared
    @State private var models: [InstalledModel] = []
    @State private var loading = true
    @State private var failed: String?
    @State private var removing: InstalledModel?
    @State private var notice: String?

    private static let kinds = ["picture", "video", "chat"]

    private static func title(_ kind: String) -> String {
        switch kind {
        case "picture": return "Picture Models"
        case "video": return "Video"
        default: return "Chat Models"
        }
    }

    private var removingName: String { removing?.name ?? "this model" }

    private var askingToRemove: Binding<Bool> {
        Binding(get: { removing != nil }, set: { if !$0 { removing = nil } })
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
            FxGroup { FxLinkRow("Add-ons") { LoraManager() } }
        }
        .task { await load() }
        .refreshable { await load() }
        .confirmationDialog("Remove \(removingName) from the computer?", isPresented: askingToRemove,
                            titleVisibility: .visible) {
            if let m = removing {
                Button("Remove from Computer", role: .destructive) { remove(model: m) }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text(removing?.removeWarning ?? "Choosing it again downloads it again.")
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

    private func sizeText(_ gb: Double) -> String { gb >= 0.1 ? String(format: "%.1f GB", gb) : "Under 0.1 GB" }

    private func remove(model m: InstalledModel) {
        Task {
            do { notice = try await desktop.removeModel(m.id) }
            catch { notice = error.localizedDescription }
            await load()
            await ChatModels.shared.refresh()
        }
    }

    private func load() async {
        guard desktop.isPaired else { failed = "Computer not connected."; loading = false; return }
        loading = true; failed = nil
        do { models = try await desktop.installedInventory() }
        catch { failed = "Can’t reach the computer." }
        loading = false
    }
}
