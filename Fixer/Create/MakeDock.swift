import PhotosUI
import SwiftUI

/// The compose-sheet building blocks: the recipe-chip row, the prompt box, the tile rows and the one wide Make
/// button (MakeCompose.swift arranges them). The explicit chips are coloured per chip here.
extension CreateScreen {
    /// The prompt box is two lines at rest, so the picture keeps the room, and grows while it is being typed in.
    var wordLines: ClosedRange<Int> { focus == .words ? 3...6 : 2...3 }

    // MARK: recipe row

    var hasRecipeRow: Bool {
        canChange || (effectiveTarget == .new && (!visibleStyles.isEmpty || applied != nil || (fixedSeed != nil && mode == "picture")))
    }

    /// 11-19: the styles under the picture. A "Style" row with the everyday ones, swiping left and right (the owner:
    /// the one place a long swipe row is fine), and, only while 18+ is on, its own flame row underneath with the 18+
    /// ones; with 18+ off that row goes and everything below moves up. (They used to share one row, the 18+ ones at
    /// its far end.) New / Change this sits above them: it chooses what the sheet does, it isn't a style.
    var recipeRow: some View {
        let everyday = visibleStyles.filter { !$0.explicit }
        let adult = visibleStyles.filter(\.explicit)
        return VStack(alignment: .leading, spacing: 2) {
            if canChange { targetSwitch }
            if effectiveTarget == .new {
                // 11-20: an 18+ model has no everyday styles, so its Style row can be empty: then it isn't shown.
                if !everyday.isEmpty || styleIsCustom || (mode == "picture" && fixedSeed != nil) {
                    HStack(spacing: 0) {
                        groupTag("Style")
                        styleStrip {
                            if styleIsCustom { customChip }
                            ForEach(everyday) { s in styleChip(s) }
                            if mode == "picture", let seed = fixedSeed { seedChip(seed) }
                        }
                    }
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel("Style")
                }
                if !adult.isEmpty {
                    // 11-20 (the owner): folded to the left until its + is tapped; folded, only the 18+ style in use
                    // shows, so you can still see and tap it off.
                    let inUse = adult.filter { applied?.id == $0.id && !styleIsCustom }
                    HStack(spacing: 0) {
                        flameTag
                        Button { withAnimation(Motion.pop) { adultStylesOpen.toggle() } } label: {
                            Image(systemName: adultStylesOpen ? "chevron.left" : "plus")
                                .font(.system(size: 12, weight: .bold))
                                .foregroundStyle(Fx.explicitText)
                                .frame(width: 40, height: 32)
                                .background(Capsule().fill(Fx.tile))
                                .overlay(Capsule().strokeBorder(Fx.explicitStroke.opacity(0.4), lineWidth: 1))
                                .frame(minHeight: 44)
                                .contentShape(Capsule())
                        }
                        .buttonStyle(.plain)
                        .padding(.trailing, 6)
                        .accessibilityLabel(adultStylesOpen ? "Hide 18+ styles" : "Show \(adult.count) 18+ styles")
                        if adultStylesOpen {
                            styleStrip { ForEach(adult) { s in styleChip(s) } }
                        } else {
                            ForEach(inUse) { s in styleChip(s) }
                            Spacer(minLength: 0)
                        }
                    }
                    .transition(.opacity.combined(with: .move(edge: .top)))
                    .accessibilityElement(children: .contain)
                    .accessibilityLabel("18+ style")
                }
            } else if let w = working {
                let list = store.results
                let index = (list.firstIndex(where: { $0.id == w.id }) ?? list.count - 1) + 1
                Text("Changing picture \(index) of \(list.count)")
                    .font(.footnote)
                    .foregroundStyle(Fx.secondaryText)
                    .padding(.horizontal, 6)
                    .frame(minHeight: 44)
            }
        }
        .fxAnimation(Motion.pop, value: makeExplicit)
    }

    private func styleStrip<C: View>(@ViewBuilder _ content: () -> C) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) { content() }
                .padding(.trailing, 12)
        }
        .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        .padding(.trailing, -12)
        .frame(minHeight: 44)
    }

    var targetSwitch: some View {
        HStack(spacing: 0) {
            targetSegment("New", .new)
            targetSegment("Change this", .change)
        }
        .padding(3)
        .frame(height: 38)
        .background(Capsule().fill(Fx.tile))
        .fxAnimation(Motion.pop, value: target)
    }

    private func targetSegment(_ title: String, _ value: MakeTarget) -> some View {
        Button { target = value } label: {
            Text(title)
                .font(.footnote.weight(.semibold))
                .foregroundStyle(effectiveTarget == value ? Color.primary : Fx.secondaryText)
                .padding(.horizontal, 12)
                .frame(maxHeight: .infinity)
                .background { if effectiveTarget == value { Capsule().fill(Fx.segment) } }
                .frame(minHeight: 44)
                .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(effectiveTarget == value ? .isSelected : [])
    }

    // The everyday (accent) colours. Explicit chips and explicit quick picks get their own warm colours, per chip,
    // so when "Explicit options in Make" is on they read as a distinct kind among the everyday ones (11-18).
    var styleTint: Color { Fx.accentSoftText }
    var styleFill: Color { Fx.onTintStrong }
    var styleStroke: Color { Fx.accent }

    private func recipeChipBody(_ title: String, on: Bool, check: Bool, explicit: Bool = false) -> some View {
        let tint = explicit ? Fx.explicitText : Fx.accentSoftText
        let fill = explicit ? Fx.explicitFill : Fx.onTintStrong
        let stroke = explicit ? Fx.explicitStroke : Fx.accent
        // An explicit chip keeps a faint warm outline even unselected, so it is recognisable in the row.
        let idleStroke = explicit ? Fx.explicitStroke.opacity(0.5) : Color.clear
        return HStack(spacing: 5) {
            if check { Image(systemName: "checkmark").font(.system(size: 12, weight: .bold)) }
            Text(title).font(.system(size: 14, weight: .semibold)).lineLimit(1)
        }
        .foregroundStyle(on ? tint : Color.primary)
        .padding(.horizontal, 13)
        .frame(height: 34)
        .background(Capsule().fill(on ? fill : Fx.tile))
        .overlay(Capsule().strokeBorder(on ? stroke : idleStroke, lineWidth: 1))
        .frame(minHeight: 44)
        .contentShape(Capsule())
    }

    private func styleChip(_ s: StyleRecipe) -> some View {
        let on = applied?.id == s.id && !styleIsCustom
        // Tapping the style in use lets it go (11-19); tapping another one switches to it.
        return Button { if on { removeStyle() } else { applyStyle(s) } } label: {
            recipeChipBody(s.name, on: on, check: on, explicit: s.explicit)
        }
            .buttonStyle(.plain)
            .accessibilityAddTraits(on ? .isSelected : [])
            .accessibilityHint(on ? "Tap to remove this style" : (s.explicit ? "Explicit. \(s.note ?? "")" : (s.note ?? "")))
    }

    /// The style was changed by hand after it was picked; tapping this lets go of it too.
    private var customChip: some View {
        Button { removeStyle() } label: {
            HStack(spacing: 5) {
                Text("Custom").font(.system(size: 14, weight: .semibold)).lineLimit(1)
                Image(systemName: "xmark").font(.system(size: 11, weight: .bold))
            }
            .foregroundStyle(Fx.accentSoftText)
            .padding(.horizontal, 13)
            .frame(height: 34)
            .background(Capsule().fill(Fx.onTintStrong))
            .overlay(Capsule().strokeBorder(Fx.accent, lineWidth: 1))
            .frame(minHeight: 44)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Custom")
        .accessibilityHint("Settings were changed by hand after the style. Tap to remove the style")
        .accessibilityAddTraits(.isSelected)
    }

    private func seedChip(_ seed: Int) -> some View {
        Button { fixedSeed = nil } label: {
            HStack(spacing: 5) {
                Text("Seed \(String(seed))").font(.system(size: 14, weight: .semibold)).lineLimit(1)
                Image(systemName: "xmark").font(.system(size: 11, weight: .bold))
            }
            .foregroundStyle(Color.primary)
            .padding(.horizontal, 13)
            .frame(height: 34)
            .background(Capsule().fill(Fx.tile))
            .frame(minHeight: 44)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Same seed \(String(seed))")
        .accessibilityHint("Use a random seed again")
    }

    // MARK: prompt box

    var promptBinding: Binding<String> {
        Binding(get: { texts["prompt"] ?? "" }, set: { texts["prompt"] = $0 })
    }

    var promptBox: some View {
        HStack(alignment: .top, spacing: 8) {
            VStack(alignment: .leading, spacing: 2) {
                if effectiveTarget == .change {
                    TextField("What’s off? “lower angle”, “bring back the street behind her”…", text: $changeText, axis: .vertical)
                        .lineLimit(2...5)
                        .submitLabel(.go)
                        .focused($focus, equals: .change)
                        .onSubmit { if let w = working { startChange(w) } }
                } else if mode == "video" {
                    if !videoPrefix.isEmpty {
                        TextField("", text: $videoPrefix, axis: .vertical)
                            .font(.system(size: 16))
                            .foregroundStyle(styleTint)
                            .focused($focus, equals: .prefix)
                    }
                    TextField("What should the video show?", text: $videoPrompt, axis: .vertical)
                        .lineLimit(wordLines)
                        .focused($focus, equals: .words)
                } else {
                    if !stylePrefix.isEmpty {
                        TextField("", text: $stylePrefix, axis: .vertical)
                            .font(.system(size: 16))
                            .foregroundStyle(styleTint)
                            .focused($focus, equals: .prefix)
                    }
                    TextField("What should the picture show?", text: promptBinding, axis: .vertical)
                        .lineLimit(wordLines)
                        .focused($focus, equals: .words)
                }
            }
            .font(.body)
            .frame(maxWidth: .infinity, alignment: .leading)
            // The photo lives in the Photo card below the words (compose layout, 11-18), where one or several can be
            // added at once; no separate photo button here.
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: Fx.promptRadius, style: .continuous).fill(Fx.fieldWell))
        .overlay(RoundedRectangle(cornerRadius: Fx.promptRadius, style: .continuous).strokeBorder(Fx.wellStroke, lineWidth: 0.5))
    }

    // MARK: quick picks

    /// One quick-pick group. 11-19: a row is now just the group's name, an add button, and the picks that are ON (no
    /// long strip of everything to hunt through). The add button, always first after the name, opens every option
    /// in a sheet with a search (`QuickPickSheet`). While 18+ is on, the group's 18+ options get their own flame row
    /// underneath with its own add button; with 18+ off that row isn't there and everything below moves up.
    func quickRow(_ g: QuickGroup) -> some View {
        let text = quickBinding.wrappedValue
        let everyday = g.options
        let shownEveryday = Set(everyday.map { $0.lowercased() })
        let adult = makeExplicit ? g.explicitOptions.filter { !shownEveryday.contains($0.lowercased()) } : []
        let pickedEveryday = everyday.filter { PhraseList.contains(text, $0) }
        let pickedAdult = adult.filter { PhraseList.contains(text, $0) }
        return VStack(alignment: .leading, spacing: 0) {
            if !everyday.isEmpty {
                HStack(spacing: 0) {
                    groupTag(g.label)
                    addButton(g.label, total: everyday.count) { sheetAdult = false; quickSheet = g }
                    chipStrip(pickedEveryday, explicit: false)
                }
            }
            if !adult.isEmpty {
                HStack(spacing: 0) {
                    if everyday.isEmpty {
                        groupTag(g.label, flame: true)                  // an 18+-only group: its name, with the flame
                    } else {
                        flameTag
                    }
                    addButton(g.label, total: adult.count, explicit: true) { sheetAdult = true; quickSheet = g }
                    chipStrip(pickedAdult, explicit: true)
                }
                .transition(.opacity.combined(with: .move(edge: .top)))
            }
        }
        .accessibilityElement(children: .contain)
    }

    /// The group's name, fixed at the left.
    func groupTag(_ label: String, flame: Bool = false) -> some View {
        HStack(spacing: 3) {
            if flame {
                Image(systemName: "flame.fill").font(.system(size: 10)).foregroundStyle(Fx.explicitText)
            }
            Text(label).font(.footnote).foregroundStyle(Fx.secondaryText).lineLimit(1)
        }
        // 11-19: never cut short ("Anatomy (F)" read "Anatom…"): at least the usual width, wider when the name needs it.
        .fixedSize(horizontal: true, vertical: false)
        .frame(minWidth: 66, alignment: .leading)
        .padding(.trailing, 6)
    }

    /// Always the first thing after the name: opens every option of the group (search, picks at the top).
    func addButton(_ label: String, total: Int, explicit: Bool = false, open: @escaping () -> Void) -> some View {
        Button(action: open) {
            HStack(spacing: 2) {
                Image(systemName: "square.grid.2x2").font(.system(size: 11, weight: .semibold))
                Image(systemName: "plus").font(.system(size: 9, weight: .bold))
            }
            .foregroundStyle(explicit ? Fx.explicitText : Fx.accentSoftText)
            .padding(.horizontal, 10)
            .frame(height: 32)
            .background(Capsule().fill(Fx.tile))
            .overlay(Capsule().strokeBorder(explicit ? Fx.explicitStroke.opacity(0.4) : Fx.hairline, lineWidth: 1))
            .frame(minHeight: 44)
            .contentShape(Capsule())
        }
        .buttonStyle(.plain)
        .padding(.trailing, 6)
        .accessibilityLabel("\(label): choose from all \(total)")
    }

    /// The tag in front of a group's own 18+ strip.
    var flameTag: some View {
        HStack(spacing: 3) {
            Image(systemName: "flame.fill").font(.system(size: 11))
            Text("18+").font(.system(size: 10, weight: .semibold))
        }
        .foregroundStyle(Fx.explicitText)
        .frame(width: 66, alignment: .leading)
        .accessibilityLabel("18+")
    }

    /// The picks that are on, as chips (everyday, or the warm 18+ colours); tapping one takes it off. It scrolls only
    /// when there are more than fit.
    func chipStrip(_ options: [String], explicit exp: Bool) -> some View {
        let text = quickBinding.wrappedValue
        let tint = exp ? Fx.explicitText : styleTint
        let fill = exp ? Fx.explicitFill : styleFill
        let stroke = exp ? Fx.explicitStroke : styleStroke
        let idleStroke = exp ? Fx.explicitStroke.opacity(0.4) : Color.clear
        return ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                ForEach(options, id: \.self) { o in
                    let on = PhraseList.contains(text, o)
                    let w = on ? PhraseList.weight(text, o) : 1
                    Button { tapQuick(o) } label: {
                        Text(abs(w - 1) < 0.001 ? o : "\(o) ×\(String(format: "%.1f", w))")
                            .font(.system(size: 14, weight: on ? .semibold : .regular))
                            .lineLimit(1)
                            .foregroundStyle(on ? tint : Color.primary)
                            .padding(.horizontal, 11)
                            .frame(height: 32)
                            .background(Capsule().fill(on ? fill : Fx.tile))
                            .overlay(Capsule().strokeBorder(on ? stroke : idleStroke, lineWidth: 1))
                            .frame(minHeight: 44)
                            .contentShape(Capsule())
                    }
                    .buttonStyle(.plain)
                    .contextMenu {                              // press and hold a pick that is on: more or less emphasis
                        if on {
                            Button { nudgeQuick(o, by: 0.1) } label: { Label("Stronger", systemImage: "plus") }
                                .disabled(w >= 1.5)
                            Button { nudgeQuick(o, by: -0.1) } label: { Label("Weaker", systemImage: "minus") }
                                .disabled(w <= 0.8)
                            if abs(w - 1) >= 0.001 {
                                Button { nudgeQuick(o, by: 1 - w) } label: { Label("Back to normal", systemImage: "arrow.uturn.backward") }
                            }
                        }
                    }
                    .accessibilityAddTraits(on ? .isSelected : [])
                    .accessibilityHint(exp ? "Explicit" : "")
                }
            }
            .padding(.trailing, 12)
        }
        .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        .padding(.trailing, -12)
    }

    // MARK: tiles

    func pictureTiles(_ r: CreateRecipe) -> some View {
        let enhanceOn = promptEnhance.wrappedValue
        return TileRow(weights: [1.6, 1, 1, 1]) {
            Button { if recipes.count > 1 { showModels = true } } label: {
                MakeTile(caption: "Model", value: r.name)
            }
            .buttonStyle(.plain)
            .contextMenu {                                  // press and hold the Model tile
                Button {
                    macroName = "My macro"
                    askMacroName = true
                } label: { Label("Save as macro", systemImage: "square.and.arrow.down") }
                .disabled(!canSaveMacro)
            }
            .accessibilityLabel("Model: \(r.name)")
            .accessibilityHint(recipes.count > 1 ? "Opens the list of models" : "")
            Menu {
                Picker("Shape", selection: $shape) {
                    ForEach(shapeOptions, id: \.self) { o in Text(o.capitalized).tag(o) }
                }
            } label: { MakeTile(caption: "Shape", value: shape.capitalized) }
                .accessibilityLabel("Shape: \(shape)")
            Menu {
                Picker("How many", selection: pictureCount) {
                    ForEach(Array(countRange), id: \.self) { n in Text(String(n)).tag(n) }
                }
            } label: { MakeTile(caption: "Pictures", value: String(pictureCount.wrappedValue)) }
                .accessibilityLabel("Pictures: \(pictureCount.wrappedValue)")
            Button { promptEnhance.wrappedValue.toggle() } label: {
                MakeTile(caption: "Enhance", value: exactWords ? "Exact" : enhanceOn ? "On" : "Off",
                         systemImage: "sparkles", on: enhanceOn && !exactWords)
            }
            .buttonStyle(.plain)
            .disabled(exactWords)                    // the same seed: the words in the box are drawn exactly as they are
            .accessibilityLabel("Enhance my prompt")
            .accessibilityValue(exactWords ? "Exact words" : enhanceOn ? "On" : "Off")
            .accessibilityHint(enhanceHint)
        }
    }

    /// 12-17: the look afterwards, two saved switches for new pictures. Both off = nothing extra happens and no time
    /// is added. Check compares the picture with your words and fixes one clear miss (you get both pictures); Faces
    /// redraws faces that came out too small to be sharp.
    var afterTiles: some View {
        TileRow(weights: [1, 1]) {
            Button { checkOn.toggle() } label: {
                MakeTile(caption: "Check against my words", value: checkOn ? "On" : "Off", systemImage: "checkmark.seal",
                         on: checkOn)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Check the picture against my words")
            .accessibilityValue(checkOn ? "On" : "Off")
            .accessibilityHint("Your computer looks at the finished picture and fixes one thing that is missing or wrong. Takes longer.")
            Button { facesOn.toggle() } label: {
                MakeTile(caption: "Sharpen small faces", value: facesOn ? "On" : "Off", systemImage: "face.smiling",
                         on: facesOn)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Sharpen small faces")
            .accessibilityValue(facesOn ? "On" : "Off")
            .accessibilityHint("Faces too small to come out well are drawn again on their own. Takes longer when there is one.")
        }
    }

    func moreLike(_ r: CreateResult, strong: Bool) {
        store.revise(baseID: r.id, change: "More like this", mode: strong ? "vary-strong" : "vary-subtle",
                     mask: nil, strength: nil)
    }

    /// "Save as macro" needs the computer and something worth keeping: the user's words or an add-on.
    var canSaveMacro: Bool {
        guard desktop.isOn, mode == "picture" else { return false }
        let words = (texts["prompt"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return !words.isEmpty || !activeLoras.isEmpty
    }

    /// 11-22: pinned macros as one-tap favorite chips, right above the Macros row. Tap one to load it (recipe-replace);
    /// the one currently loaded is highlighted. Pin/unpin from the manager. Hidden when nothing is pinned.
    @ViewBuilder var pinnedMacrosStrip: some View {
        let pins = savedMacros.filter(\.pinned)
        if !pins.isEmpty {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(pins) { m in
                        Button { router.useMacro = m.forMake(roles: macroRoles) } label: {
                            HStack(spacing: 5) {
                                Image(systemName: "pin.fill").font(.system(size: 9))
                                Text(m.name.isEmpty ? "Untitled" : m.name).font(.caption.weight(.semibold)).lineLimit(1)
                            }
                            .padding(.horizontal, 10).padding(.vertical, 7)
                            .background(Capsule().fill(appliedMacroID == m.id ? Fx.onTintStrong : Fx.tile))
                            .foregroundStyle(appliedMacroID == m.id ? Fx.accentSoftText : Fx.secondaryText)
                            .overlay(Capsule().strokeBorder(Fx.hairline, lineWidth: 0.5))
                            .contentShape(Capsule())
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Macro \(m.name.isEmpty ? "untitled" : m.name)")
                        .accessibilityHint("Load this macro")
                    }
                }
                .padding(.horizontal, 1)
            }
        }
    }

    /// 11-22: a compact Macros row, right in Make. One tap opens the full macro manager as a sheet — use, edit,
    /// delete, suggest and make a new one, all from one menu — so the saved list never grows down the form and
    /// pushes the rest of the controls off-screen. (The owner, 11-22: "their list becomes long fast and it pushes
    /// everything down… edit, delete, suggest, make all from a single menu in make.") The old always-open inline
    /// list lived here before; the manager it opens is `MacroList` (Settings → Macros), reused as a sheet.
    @ViewBuilder var macrosCard: some View {
      VStack(spacing: 8) {
        pinnedMacrosStrip
        Button { showMacroManager = true } label: {
            HStack(spacing: 8) {
                Image(systemName: "wand.and.stars")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Fx.secondaryText)
                Text("Macros").font(.footnote.weight(.semibold)).foregroundStyle(Fx.secondaryText)
                if !savedMacros.isEmpty {
                    Text(String(savedMacros.count))
                        .font(.caption2.weight(.bold))
                        .foregroundStyle(Fx.accentSoftText)
                        .frame(minWidth: 18, minHeight: 18)
                        .padding(.horizontal, 4)
                        .background(Capsule().fill(Fx.onTintStrong))
                }
                Spacer(minLength: 8)
                Text(savedMacros.isEmpty ? "Set up & suggest" : "Use · edit · suggest")
                    .font(.caption).foregroundStyle(Fx.secondaryText).lineLimit(1)
                Image(systemName: "chevron.right")
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundStyle(Fx.secondaryText)
            }
            .frame(minHeight: 32)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Fx.tile))
        .accessibilityElement(children: .combine)
        .accessibilityLabel(savedMacros.isEmpty ? "Macros, none saved" : "Macros, \(savedMacros.count) saved")
        .accessibilityHint("Opens the macro manager to use, edit, delete or suggest macros")
        .accessibilityAddTraits(.isButton)
        if let id = appliedMacroID, savedMacros.contains(where: { $0.id == id }) {
            Button { updateCurrentMacro() } label: {
                Label("Update this macro", systemImage: "arrow.triangle.2.circlepath")
                    .font(.footnote.weight(.semibold))
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 9)
                    .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Fx.accent.opacity(0.15)))
                    .foregroundStyle(Fx.accent)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint("Saves your current words, add-ons and settings back onto the loaded macro")
        }
      }
    }

    /// Builds a macro from the form as it is now (the user's own words, not the recipe's prefix/suffix) and saves it.
    func saveCurrentAsMacro() {
        let typed = macroName.trimmingCharacters(in: .whitespacesAndNewlines)
        var macro = Desktop.Macro()
        macro.name = typed.isEmpty ? "My macro" : typed
        macro.promptAdd = (texts["prompt"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        macro.negativeAdd = (texts["negative"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        macro.loras = activeLoras.map { Desktop.MacroLora(file: $0.name, strength: $0.strength) }
        macro.cfg = numbers["cfg"]
        macro.steps = numbers["steps"]
        macro.model = recipeID.isEmpty ? nil : recipeID
        macro.explicit = makeExplicit
        let toSave = macro
        Task {
            do {
                savedMacros = try await Desktop.shared.saveMacro(toSave)   // 11-21: show it in the Macros card at once
                macroResult = "Saved as a macro"
            } catch {
                macroResult = "Couldn't save the macro. Check that your computer is on."
            }
        }
    }

    /// 11-22 (the owner: "then I should be able to update the macro with the new settings"): push the current form
    /// back onto the macro it was loaded from, keeping its id and name. Only meaningful while a macro is loaded.
    func updateCurrentMacro() {
        guard let id = appliedMacroID, var macro = savedMacros.first(where: { $0.id == id }) else { return }
        macro.promptAdd = (texts["prompt"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        macro.negativeAdd = (texts["negative"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        macro.loras = activeLoras.map { Desktop.MacroLora(file: $0.name, strength: $0.strength) }
        macro.cfg = numbers["cfg"]
        macro.steps = numbers["steps"]
        macro.model = recipeID.isEmpty ? nil : recipeID
        macro.explicit = makeExplicit
        let toSave = macro
        Task {
            do {
                savedMacros = try await Desktop.shared.saveMacro(toSave)
                macroResult = "Updated “\(toSave.name.isEmpty ? "macro" : toSave.name)”"
            } catch {
                macroResult = "Couldn't update the macro. Check that your computer is on."
            }
        }
    }

    var enhanceHint: String {
        promptEnhance.wrappedValue
            ? "Detailed words are drawn as you wrote them. Short ones stay word for word, with a little added after them."
            : "Your words go to the picture model exactly as you wrote them."
    }

    var countRange: ClosedRange<Int> {
        let c = countControl
        let lo = Int(c?.min ?? 1), hi = Int(c?.max ?? 4)
        return lo...Swift.max(lo, hi)
    }

    var pictureCount: Binding<Int> {
        Binding(get: { Int(numbers["count"] ?? countControl?.defaultNumber ?? 1) },
                set: { numbers["count"] = Double($0) })
    }

    var videoTiles: some View {
        TileRow(weights: [1.6, 1, 1]) {
            MakeTile(caption: "Model", value: "Wan 2.2 14B")
                .accessibilityLabel("Video model: Wan 2.2 14B")
                .accessibilityHint("The explicit add-on is decided by your words")
            // The start photo comes from what was just made here as readily as from Photos: nothing has to be
            // saved to the phone first.
            Menu {
                if let w = working, w.videoURL == nil {
                    Button { useForVideo(w) } label: { Label("Use the picture showing", systemImage: "photo") }
                }
                // Picking from this session's pictures is on the video Photo card just below, which is always in view.
                Button { showVideoPhotos = true } label: {
                    Label("Pick from Photos", systemImage: "photo.on.rectangle")
                }
                if videoPhoto != nil {
                    Button(role: .destructive) { videoPhoto = nil; videoPhotoID = nil } label: {
                        Label("Remove the photo", systemImage: "xmark")
                    }
                }
            } label: {
                MakeTile(caption: "Photo", value: videoPhoto == nil ? "None" : "Added", systemImage: "photo")
            }
            .photosPicker(isPresented: $showVideoPhotos, selection: $videoPhotoPick, matching: .images)
            .accessibilityLabel("Start photo: \(videoPhoto == nil ? "none" : "added")")
            Menu {
                if makeExplicit {
                    Picker("Explicit videos", selection: $rules.explicitVideo) {
                        Text("Off").tag("off")
                        Text("On").tag("on")
                        Text("Auto").tag("auto")
                    }
                } else {
                    Text("18+ is off for this session")
                    Button { rules.explicitNow = true } label: { Text("Turn on 18+") }
                }
            } label: { MakeTile(caption: "Explicit", value: rules.videoExplicitNow.capitalized) }
                .accessibilityLabel("Explicit videos: \(rules.videoExplicitNow)")
        }
    }

    var changeTiles: some View {
        let redraw = changeMode == "redraw"
        return TileRow(weights: [1.6, 1, 1]) {
            Menu {
                Picker("Editor", selection: $editor) {
                    Text("Auto").tag("auto")
                    Text("Qwen Edit").tag("qwen")
                    if makeExplicit { Text("Qwen Edit Explicit").tag("qwen-explicit") }
                    if hasQwen21 { Text("Qwen-Image 2.1").tag("qwen21") }
                    if hasKlein { Text("FLUX 3 klein").tag("klein") }
                }
                if editor == "qwen21", makeExplicit, qwen21HasAddon {
                    if addonOptions.count > 1 {
                        Picker("Explicit add-on", selection: Binding(get: { addonValue }, set: { explicitAddon = $0 })) {
                            ForEach(addonOptions, id: \.self) { Text($0).tag($0) }
                        }
                    } else {
                        Text("The explicit add-on isn't on your computer yet")
                    }
                }
            } label: {
                MakeTile(caption: "Editor", value: redraw ? "Its own model" : editorName)
            }
            .disabled(redraw)
            .accessibilityLabel("Editor: \(redraw ? "the picture's own model" : editorName)")
            .accessibilityHint(editorHelp)
            Menu {
                Picker("How", selection: $changeMode) {
                    Text("Auto").tag("auto")
                    Text("Keep the rest").tag("edit")
                    Text("Redraw it").tag("redraw")
                }
            } label: { MakeTile(caption: "How", value: howName) }
                .accessibilityLabel("How: \(howName)")
            Button { useOriginalLoras.toggle() } label: {
                MakeTile(caption: "Add-ons", value: useOriginalLoras ? "Original's" : "None", on: useOriginalLoras)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Use the original's add-ons")
            .accessibilityValue(useOriginalLoras ? "On" : "Off")
        }
    }

    var howName: String {
        switch changeMode {
        case "edit": "Keep the rest"
        case "redraw": "Redraw it"
        default: "Auto"
        }
    }

    var editorName: String {
        switch editor {
        case "qwen": "Qwen Edit"
        case "qwen-explicit": "Qwen Edit Explicit"
        case "qwen21": "Qwen-Image 2.1"
        case "klein": "FLUX 3 klein"
        default: "Auto"
        }
    }

    // MARK: the one wide button

    private enum MainStyle { case go, stop }

    private struct MainSpec {
        var title: String
        var systemImage: String
        var style: MainStyle
        var enabled: Bool
        var action: () -> Void
    }

    private var mainSpec: MainSpec {
        if effectiveTarget == .change, let w = working {
            let empty = changeText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            if !changeRunning {
                return MainSpec(title: "Change it", systemImage: "wand.and.rays", style: .go, enabled: !empty,
                                action: { startChange(w) })
            }
            if empty || changeFormSignature == reviseSignature {
                return MainSpec(title: "Stop changing", systemImage: "stop.fill", style: .stop, enabled: true,
                                action: { stopTick += 1; store.cancelChange() })
            }
            return MainSpec(title: "Change it instead", systemImage: "wand.and.rays", style: .go, enabled: true,
                            action: { startChange(w) })
        }
        if mode == "video" {
            let empty = videoPrompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty && videoPhoto == nil
            if !store.videoRunning {
                return MainSpec(title: "Make video", systemImage: "film", style: .go, enabled: !empty,
                                action: { startVideoNow() })
            }
            if videoFormSignature == videoSignature {
                return MainSpec(title: "Stop video", systemImage: "stop.fill", style: .stop, enabled: true,
                                action: { stopTick += 1; store.cancelVideo() })
            }
            return MainSpec(title: "Make video instead", systemImage: "film", style: .go, enabled: !empty,
                            action: { startVideoNow() })
        }
        let empty = (texts["prompt"] ?? "").trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        if !createRunning {
            return MainSpec(title: "Create", systemImage: "wand.and.stars", style: .go, enabled: !empty && recipe != nil,
                            action: { if let r = recipe { generate(r) } })
        }
        if formSignature == createSignature {
            return MainSpec(title: "Stop drawing", systemImage: "stop.fill", style: .stop, enabled: true,
                            action: { stopWhatRuns() })
        }
        return MainSpec(title: "Create instead", systemImage: "wand.and.stars", style: .go, enabled: !empty && recipe != nil,
                        action: { if let r = recipe { generate(r) } })
    }

    var mainButton: some View {
        let spec = mainSpec
        return Button(action: spec.action) {
            HStack(spacing: 8) {
                Image(systemName: spec.systemImage).font(.system(size: spec.style == .stop ? 12 : 16, weight: .semibold))
                Text(spec.title).font(.body.weight(.semibold))
            }
            .foregroundStyle(spec.style == .stop ? Color.primary : Fx.onSolid)
            .frame(maxWidth: .infinity, minHeight: 50)
            .background(Capsule().fill(spec.style == .stop ? Fx.solidSoft : Fx.solid))
            .opacity(spec.enabled ? 1 : 0.4)
            .contentShape(Capsule())
            .fxAnimation(Motion.fade, value: spec.title)
        }
        .buttonStyle(.plain)
        .disabled(!spec.enabled)
        .accessibilityLabel(spec.title)
    }

    func startChange(_ w: CreateResult) {
        reviseSignature = changeFormSignature
        startTick += 1
        applyChange(w)
    }

    func startVideoNow() {
        videoSignature = videoFormSignature
        startTick += 1
        Self.hideKeyboard()
        let style = applied?.kind == "video" ? applied?.id : nil
        store.startVideo(prompt: assembledVideoPrompt, start: videoPhoto, explicit: rules.videoExplicitNow,
                         parent: videoPhotoID, action: videoPhoto == nil ? "video" : "animate",
                         style: style,
                         loras: activeLoras.map { LoraSetting(name: $0.name, strength: $0.strength, triggers: loraSendTriggers($0.name)) },
                         seconds: videoSeconds)
    }
}

// MARK: - Tiles

/// One of the dock's small boxes: a caption over a value.
struct MakeTile: View {
    let caption: String
    let value: String
    var systemImage: String? = nil
    var on = false

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(caption).font(.caption2).foregroundStyle(on ? Fx.accentSoftText : Fx.secondaryText).lineLimit(1)
            HStack(spacing: 3) {
                if let systemImage { Image(systemName: systemImage).font(.system(size: 12, weight: .semibold)) }
                Text(value).font(.footnote.weight(.semibold)).lineLimit(1).minimumScaleFactor(0.8)
            }
            .foregroundStyle(on ? Fx.accentText : Color.primary)
        }
        .padding(8)
        .frame(maxWidth: .infinity, minHeight: 52, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Fx.tileRadius, style: .continuous).fill(on ? Fx.onTint : Fx.tile))
        .contentShape(RoundedRectangle(cornerRadius: Fx.tileRadius, style: .continuous))
    }
}

/// Four boxes in a row, widths 1.6 : 1 : 1 : 1. At the biggest text sizes they become two by two.
struct TileRow<Content: View>: View {
    let weights: [CGFloat]
    let content: Content
    @Environment(\.dynamicTypeSize) private var dynamicType

    init(weights: [CGFloat], @ViewBuilder content: () -> Content) {
        self.weights = weights
        self.content = content()
    }

    var body: some View {
        if dynamicType >= .accessibility1 {
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 6), GridItem(.flexible(), spacing: 6)], spacing: 6) {
                content
            }
        } else {
            WeightedRow(weights: weights) { content }
        }
    }
}

/// Lays children side by side, dividing the width by `weights`.
struct WeightedRow: Layout {
    var weights: [CGFloat]
    var spacing: CGFloat = 6

    private func widths(_ total: CGFloat, count: Int) -> [CGFloat] {
        var w = Array(weights.prefix(count))
        while w.count < count { w.append(1) }              // a child without a weight still gets placed
        let sum = w.reduce(0, +)
        guard sum > 0 else { return [] }
        let inner = total - spacing * CGFloat(Swift.max(0, count - 1))
        return w.map { inner * $0 / sum }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let total = proposal.width ?? 320
        let ws = widths(total, count: subviews.count)
        var height: CGFloat = 0
        for (i, s) in subviews.enumerated() where i < ws.count {
            height = Swift.max(height, s.sizeThatFits(ProposedViewSize(width: ws[i], height: nil)).height)
        }
        return CGSize(width: total, height: height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let ws = widths(bounds.width, count: subviews.count)
        var x = bounds.minX
        for (i, s) in subviews.enumerated() where i < ws.count {
            s.place(at: CGPoint(x: x, y: bounds.minY), anchor: .topLeading,
                    proposal: ProposedViewSize(width: ws[i], height: bounds.height))
            x += ws[i] + spacing
        }
    }
}
