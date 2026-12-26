import SwiftUI

/// Settings → Add-on roles: which installed LoRA each named role uses (the Realism look…), its strength and whether it
/// is on. Saved on the computer; macros are passed through untouched. The page itself has the everyday roles and add-ons;
/// behind its "18+" row, which is only there while 18+ is on, is the same page with all of them.
struct RolesMacros: View {
    /// The page with everything.
    var adultPage = false
    /// Called with the roles as saved, so the page that opened this one doesn't keep older ones.
    var onSaved: (([Desktop.Role]) -> Void)? = nil
    @ObservedObject private var desktop = Desktop.shared
    @ObservedObject private var modes = Modes.shared
    @Environment(\.dismiss) private var dismiss
    @State private var roles: [Desktop.Role] = []
    @State private var macros: [Desktop.Macro] = []
    @State private var library: [LoraEntry] = []
    @State private var loading = true
    @State private var saving = false
    @State private var failed: String?
    @State private var notice: String?

    /// The built-in roles, in the order shown, with their labels.
    private static let known: [(name: String, label: String)] = [
        ("realism", "Realism"),
        ("skin-detail", "Skin Detail"),
        ("undress-helper", "Undress Helper"),
    ]
    private static let adultRoles: Set<String> = ["undress-helper"]

    /// 18+ by its name or by the add-on in it; one the library doesn't tell about counts as 18+.
    private func isAdult(_ role: Desktop.Role) -> Bool {
        if Self.adultRoles.contains(role.name) { return true }
        return !role.file.isEmpty && (library.first { $0.file == role.file }?.explicit ?? true)
    }

    private var showsAll: Bool { adultPage && modes.settingsShowAdult }

    var body: some View {
        FxPage(adultPage ? "Add-on Roles · 18+" : "Add-on Roles") {
            content
        }
        // Once: coming back from a choice page must not reload over an unsaved choice.
        .task { if loading { await load() } }
        .onChange(of: modes.settingsShowAdult) { _, on in if adultPage, !on { dismiss() } }
    }

    @ViewBuilder private var content: some View {
        if loading {
            FxLoading().frame(maxWidth: .infinity)
        } else if let failed {
            FxErrorRow(failed) {
                FxButton("Try Again", kind: .small) { Task { await load() } }
            }
        } else {
            if !adultPage, modes.settingsShowAdult {
                FxGroup { FxLinkRow("18+") { RolesMacros(adultPage: true, onSaved: { roles = $0 }) } }
            }
            ForEach(Self.known, id: \.name) { item in
                if let i = roles.firstIndex(where: { $0.name == item.name }), showsAll || !isAdult(roles[i]) {
                    roleGroup(item.label, index: i)
                }
            }
            FxButton("Save", wide: true, working: saving) { Task { await save() } }
                .disabled(saving)
                .padding(.top, Space.group)
            if let notice {
                Text(notice).font(FxFont.sub).foregroundStyle(Fx.text2)
                    .frame(maxWidth: .infinity).padding(.top, Space.tight)
            }
        }
    }

    /// Installed LoRAs this role may use. The current choice is always kept so the picker never loses it (a role whose
    /// choice is 18+ is only on the page with everything).
    private func choices(for role: Desktop.Role) -> [LoraEntry] {
        var list = library.filter { showsAll || !$0.explicit }
        if !role.file.isEmpty, !list.contains(where: { $0.file == role.file }) {
            list.append(library.first { $0.file == role.file } ?? LoraEntry(file: role.file))
        }
        return list
    }

    private func roleGroup(_ label: String, index i: Int) -> some View {
        FxGroup(label) {
            FxChoiceRow("Add-on",
                        options: [FxOption("", "None")] + choices(for: roles[i]).map {
                            FxOption($0.file, "\($0.name) · \(LoraEntry.familyName($0.family))")
                        },
                        selection: $roles[i].file)
            FxNumberRow("Strength", value: $roles[i].strength, in: 0...2, step: 0.05,
                        show: { String(format: "%.2f", $0) })
            FxToggleRow("On", isOn: $roles[i].enabled)
        }
    }

    private func load() async {
        guard desktop.isPaired else { failed = "Computer not connected."; loading = false; return }
        loading = true; failed = nil          // Try Again shows the spinner
        do {
            let r = try await desktop.macrosGet()
            roles = r.roles; macros = r.macros; library = r.library
        } catch {
            failed = "Can’t reach the computer."
        }
        loading = false
    }

    private func save() async {
        saving = true; notice = nil
        do {
            let r = try await desktop.saveRoles(roles)
            roles = r.roles; macros = r.macros; library = r.library
            onSaved?(r.roles)
            notice = "Saved"
        } catch {
            notice = "Couldn’t Save"
        }
        saving = false
    }
}
