import SwiftUI

/// Settings > Pictures.
struct PicturesPage: View {
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @State private var compare = false           // the computer has a blind comparison to judge
    @State private var workflows = false         // the computer can run my saved workflows
    @State private var workflowsOn = false

    /// Standard: what the chosen picture model (or this iPhone) starts with.
    private var quality: String {
        let usual = abs(rules.editStrength - 0.6) < 0.001
        if desktop.isOn {
            let preset = Rules.pcImagePresets.first { $0.id == rules.pcImageID }
            let steps = preset.map { $0.steps == rules.pcSteps } ?? true
            let guidance = preset.map { abs($0.guidance - rules.pcGuidance) < 0.001 } ?? true
            return usual && steps && guidance && rules.pcSize == 1024 ? "Standard" : "Custom"
        }
        return usual && rules.steps == 20 && abs(rules.guidance - 7.5) < 0.001 ? "Standard" : "Custom"
    }

    private var filtered: Bool { !rules.editFilter.isOff || !rules.newFilter.isOff }

    var body: some View {
        FxPage("Pictures") {
            FxGroup("Pictures") {
                FxLinkRow("Image Quality", value: quality) { ImageSettings() }
                FxLinkRow("Content Filter", value: filtered ? "On" : "Off") { FilterSettings() }
                FxToggleRow("Auto-Fix Pictures", isOn: $rules.lookAtResults)
                FxToggleRow("Exact Wording", isOn: $rules.useMyWords)
                if desktop.isOn, workflows {
                    FxLinkRow("Saved Workflows", value: workflowsOn ? "On" : "Off") { WorkflowsPage() }
                }
                if desktop.isOn, compare {
                    FxLinkRow("Compare") { ComparePage() }
                }
            }
            if desktop.isOn {
                FxGroup("Add-ons") {
                    FxLinkRow("Add-ons") { LoraManager() }
                    FxLinkRow("Add-on Roles") { RolesMacros() }
                    FxLinkRow("Macros") { MacroList() }
                }
            }
        }
        .onAppear {
            compare = Desktop.keepsCompare
            workflows = Desktop.keepsWorkflows
            workflowsOn = Desktop.workflowsOn
        }
    }
}

struct ImageSettings: View {
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared

    private var pcSteps: Binding<Double> {
        Binding(get: { Double(rules.pcSteps) }, set: { rules.pcSteps = Int($0.rounded()) })
    }
    private var steps: Binding<Double> {
        Binding(get: { Double(rules.steps) }, set: { rules.steps = Int($0.rounded()) })
    }

    var body: some View {
        FxPage("Image Quality") {
            FxGroup {
                if desktop.isOn {
                    FxNumberRow("Steps", value: pcSteps, in: 1...60, step: 1, show: { "\(Int($0.rounded()))" })
                    FxNumberRow("Prompt Strength", value: $rules.pcGuidance, in: 0...10, step: 0.5,
                                show: { String(format: "%.1f", $0) })
                    FxChoiceRow("Size", options: [FxOption(768, "Small"), FxOption(1024, "Standard"), FxOption(1536, "Large")],
                                selection: $rules.pcSize)
                } else {
                    FxNumberRow("Steps", value: steps, in: 8...50, step: 1, show: { "\(Int($0.rounded()))" })
                    FxNumberRow("Prompt Strength", value: $rules.guidance, in: 1...15, step: 0.5,
                                show: { String(format: "%.1f", $0) })
                }
                FxNumberRow("Edit Strength", value: $rules.editStrength, in: 0.1...1, step: 0.05,
                            show: { "\(Int(($0 * 100).rounded()))%" })
            }
        }
    }
}

struct FilterSettings: View {
    @ObservedObject private var rules = Rules.shared

    var body: some View {
        FxPage("Content Filter") {
            FxGroup("Edited Photos") {
                ThresholdSlider(title: "Swimwear and Lingerie", value: $rules.editRevealing, canTurnOff: true)
                ThresholdSlider(title: "Nudity", value: $rules.editExplicit, canTurnOff: true, cap: Rules.editExplicitCap)
            }
            FxGroup("Created Pictures") {
                ThresholdSlider(title: "Swimwear and Lingerie", value: $rules.newRevealing, canTurnOff: true)
                ThresholdSlider(title: "Nudity", value: $rules.newExplicit, canTurnOff: true)
            }
        }
    }
}

/// Filter strength. Far right turns the filter off when `canTurnOff`.
struct ThresholdSlider: View {
    let title: String
    @Binding var value: Double
    let canTurnOff: Bool
    var cap: Double = 1.0

    private var snapped: Binding<Double> {
        Binding(get: { value }, set: { v in
            // The far right is exactly Off (1.0): step arithmetic can stop a hair short of it.
            value = canTurnOff && v >= cap - 0.025 ? cap : v
        })
    }

    var body: some View {
        FxNumberRow(title, value: snapped, in: 0.3...(canTurnOff ? cap : min(cap, 0.95)), step: 0.05,
                    show: { label($0) })
    }

    private func label(_ v: Double) -> String {
        if canTurnOff && FilterSetting.off(v) { return "Off" }
        switch v {
        case ..<0.5: return "Strict"
        case ..<0.75: return "Standard"
        default: return "Relaxed"
        }
    }
}

/// Settings > Video: making videos, and looking through them.
struct VideoSettings: View {
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var desktop = Desktop.shared
    @AppStorage("scan.pick") private var scanPick = false      // 12-20: a checklist before a channel/search video scan
    @AppStorage("scan.every") private var scanEvery = 0        // 12-20: 0 = Auto (1 s for a named video, 2 s to find things)

    var body: some View {
        FxPage("Video") {
            FxGroup("Video") {
                if desktop.isOn {
                    FxLinkRow("Model", value: ModelSlot.desktopVideo.currentName) { ModelPicker(slot: .desktopVideo) }
                }
                FxToggleRow("Ask Before Making", isOn: $rules.askBeforeVideo)
            }
            FxGroup("Video Scan") {
                FxToggleRow("Choose Videos", isOn: $scanPick)
                FxChoiceRow("Scan Interval",
                            options: [FxOption(0, "Auto"), FxOption(1, "1 s"), FxOption(2, "2 s"), FxOption(3, "3 s")],
                            selection: $scanEvery)
            }
        }
    }
}
