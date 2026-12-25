import SwiftUI

/// Make's Options: what is changed from normal, the switches for pictures, the form, and the computer.
/// Normal: Enhance Prompt on for new pictures and off for changes; Match Prompt and Sharpen Faces off.
extension CreateScreen {
    /// The names of the options that aren't normal (the header's dot, and the line with Back to Normal).
    var optionsChanged: [String] {
        guard mode == "picture" else { return [] }
        var out: [String] = []
        if !enhanceNew || enhanceEdits { out.append("Enhance Prompt") }
        if checkOn { out.append("Match Prompt") }
        if facesOn { out.append("Sharpen Faces") }
        return out
    }

    var optionsSheetPage: some View {
        FxSheet("Options") {
            if !optionsChanged.isEmpty {
                FxChangedSummary(names: optionsChanged) {
                    enhanceNew = true
                    enhanceEdits = false
                    checkOn = false
                    facesOn = false
                }
            }
            if mode == "picture" { pictureOptionRows }
            if mode != "song" { formOptionRows }
            if desktop.isOn { computerOptionRows }
        }
        .task { await countQueue() }
        .tidyFlow($tidyAsk, chat: chat, onDone: { words in
            makePage = nil
            makeToast = FxToast(words)
        })
        .sheet(isPresented: $optionsQueue, onDismiss: { Task { await countQueue() } }) {
            FxSheetStack { QueueScreen(inSheet: true, chat: chat) }
        }
        .modifier(macroAlerts(active: makePage == .options))
    }

    private var pictureOptionRows: some View {
        FxSheetRows("Pictures") {
            // With a picture's seed in the form the words are drawn exactly as they are.
            FxToggleRow("Enhance Prompt",
                        isOn: Binding(get: { !exactWords && promptEnhance.wrappedValue },
                                      set: { promptEnhance.wrappedValue = $0 }),
                        changed: !enhanceNew || enhanceEdits)
                .disabled(exactWords)
                .accessibilityHint(enhanceHint)
            FxToggleRow("Match Prompt", isOn: $checkOn, changed: checkOn)
                .accessibilityHint("Your computer looks at the finished picture and fixes one thing that is missing or wrong")
            FxToggleRow("Sharpen Faces", isOn: $facesOn, changed: facesOn)
                .accessibilityHint("Faces too small to come out well are drawn again on their own")
        }
    }

    private var formOptionRows: some View {
        FxSheetRows("Form") {
            FxButtonRow("New Prompt", icon: "square.and.pencil") {
                clearForNewPrompt()
                makePage = nil
            }
            if mode == "picture" {
                FxButtonRow("Save as Macro", icon: "wand.and.stars") {
                    macroName = "My macro"
                    askMacroName = true
                }
                .disabled(!canSaveMacro)
            }
        }
    }

    private var computerOptionRows: some View {
        FxSheetRows("Computer") {
            FxButtonRow("Queue", icon: "list.bullet", value: queueCount.map { String($0) }, chevron: true) {
                optionsQueue = true
            }
            FxButtonRow("Free Up Computer", icon: "memorychip") { tidyAsk = .free }
        }
    }

    private func countQueue() async {
        guard desktop.isOn, let queue = try? await desktop.queueList() else { queueCount = nil; return }
        queueCount = queue.jobs.filter { $0.state == "running" || $0.state == "waiting" }.count
    }

    /// The name prompt for "Save as Macro" and its outcome. One sheet or screen at a time may show them: `active` is
    /// true for the one in front.
    func macroAlerts(active: Bool) -> MakeMacroAlerts {
        MakeMacroAlerts(active: active, asking: $askMacroName, name: $macroName, result: $macroResult,
                        save: { saveCurrentAsMacro() })
    }
}

/// The line at the top of an Options sheet: what isn't normal, and Back to Normal.
struct FxChangedSummary: View {
    let names: [String]
    let reset: () -> Void

    var body: some View {
        HStack(spacing: Space.tight) {
            FxDot(Fx.accent)
            Text(names.joined(separator: ", ")).font(FxFont.small).foregroundStyle(Fx.text2)
            Spacer(minLength: 0)
            Button(action: reset) {
                Text("Back to Normal").font(FxFont.subBold).foregroundStyle(Fx.accentText).lineLimit(1)
                    .iconButton()
            }
            .buttonStyle(FxPressStyle())
        }
    }
}

struct MakeMacroAlerts: ViewModifier {
    let active: Bool
    @Binding var asking: Bool
    @Binding var name: String
    @Binding var result: String?
    let save: () -> Void

    func body(content: Content) -> some View {
        content
            .alert("Save as Macro", isPresented: Binding(get: { active && asking },
                                                         set: { if !$0, active { asking = false } })) {
                TextField("Name", text: $name)
                Button("Cancel", role: .cancel) {}
                Button("Save") { save() }
            }
            .alert(result ?? "", isPresented: Binding(get: { active && result != nil },
                                                      set: { if !$0, active { result = nil } })) {
                Button("OK", role: .cancel) {}
            }
    }
}
