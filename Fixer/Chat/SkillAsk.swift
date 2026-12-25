import SwiftUI

/// A skill the computer showed him in a chat answer, waiting for his yes. Kept with the message.
struct SkillAsk: Codable, Equatable {
    var name: String
    var source: String
    var says: String                // the check's result, in the computer's words
    var reason: String              // why the model thinks it fits
    var summary: String             // what its author says it does
    var needs: [String]
    var flagged: [String]
    var text: String                // the whole instruction text
    var answered: Bool? = nil

    /// The computer's question lapses after this.
    static let lasts: TimeInterval = 30 * 60

    /// From a `skill_request` frame.
    init?(frame: [String: Any]) {
        guard let d = frame["skill"] as? [String: Any], let name = d["name"] as? String else { return nil }
        let card = SkillDetail(d)
        self.name = name
        source = card.source.isEmpty ? "" : card.source + " · " + FoundSkill.trustLabel(card.trust)
        says = card.says
        reason = frame["reason"] as? String ?? ""
        summary = card.description
        needs = card.needs
        flagged = card.findings.filter { $0.serious }.map { "\($0.file) line \($0.line): \($0.kind)\n\($0.text)" }
        text = card.text
    }

    /// The answer's words without the computer's written question (older apps show that instead of this card). The end
    /// is looked for from the back, so the skill's own text can't cut it short.
    static func without(_ words: String) -> String {
        guard let start = words.range(of: "**Add the skill \""),
              let end = words.range(of: "Reply **yes** to add it, or **no**.", options: .backwards),
              end.lowerBound >= start.upperBound else { return words }
        var out = words
        out.removeSubrange(start.lowerBound..<end.upperBound)
        return out.trimmingCharacters(in: .whitespacesAndNewlines)
    }
}

/// The question as a card: what it is, what the check found, its text folded away, and No / Get.
struct SkillAskCard: View {
    let ask: SkillAsk
    let open: Bool                  // still the question being asked
    let canAnswer: Bool
    let onAnswer: (Bool) -> Void
    @State private var reading = false

    var body: some View {
        if let yes = ask.answered {
            VStack(alignment: .leading, spacing: 0) {
                Text(yes ? "Added" : "Not Added").font(FxFont.small).foregroundStyle(Fx.text3)
            }
        } else {
            card
        }
    }

    private var card: some View {
        FxCard {
            VStack(alignment: .leading, spacing: 6) {
                about
                checked
                instructions
                if open { answers }
            }
        }
    }

    @ViewBuilder private var about: some View {
        Text(verbatim: ask.name).font(FxFont.title).foregroundStyle(Fx.text)
        if !ask.reason.isEmpty { Text(verbatim: ask.reason).font(FxFont.sub).foregroundStyle(Fx.text) }
        if !ask.summary.isEmpty { Text(verbatim: ask.summary).font(FxFont.small).foregroundStyle(Fx.text2) }
        if !ask.source.isEmpty { Text(verbatim: ask.source).font(FxFont.micro).foregroundStyle(Fx.text3) }
    }

    @ViewBuilder private var checked: some View {
        Text(verbatim: ask.says).font(FxFont.smallBold).foregroundStyle(Fx.text)
        ForEach(Array(ask.flagged.enumerated()), id: \.offset) { _, line in
            Text(verbatim: line).font(FxFont.code).foregroundStyle(Fx.danger)
        }
        if !ask.needs.isEmpty {
            Text("Needs").font(FxFont.smallBold).foregroundStyle(Fx.pending)
            Text(verbatim: ask.needs.joined(separator: "\n")).font(FxFont.small).foregroundStyle(Fx.pending)
        }
    }

    private var instructions: some View {
        DisclosureGroup("Instructions", isExpanded: $reading) {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0) {
                    ForEach(Array(ask.text.components(separatedBy: "\n").enumerated()), id: \.offset) { _, line in
                        Text(verbatim: line.isEmpty ? " " : line)
                            .font(FxFont.code)
                            .foregroundStyle(Fx.text2)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
            }
            .frame(height: 260)
        }
        .font(FxFont.small)
        .tint(Fx.text2)
    }

    private var answers: some View {
        HStack(spacing: Space.tight) {
            FxButton("No", kind: .text) { onAnswer(false) }
            FxButton("Get") { onAnswer(true) }
        }
        .disabled(!canAnswer)
        .frame(maxWidth: .infinity, alignment: .trailing)
    }
}
