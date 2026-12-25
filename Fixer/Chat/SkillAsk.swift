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

/// The question as a card: what it is, what the check found, its text folded away, and Get it / No thanks.
struct SkillAskCard: View {
    let ask: SkillAsk
    let open: Bool                  // still the question being asked
    let canAnswer: Bool
    let onAnswer: (Bool) -> Void
    @State private var reading = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(verbatim: ask.name).font(.headline)
            if !ask.reason.isEmpty { Text(verbatim: ask.reason).font(.subheadline) }
            if !ask.summary.isEmpty { Text(verbatim: ask.summary).font(.footnote).foregroundStyle(.secondary) }
            if !ask.source.isEmpty { Text(verbatim: ask.source).font(.caption2).foregroundStyle(.secondary) }
            Text(verbatim: ask.says).font(.footnote.weight(.semibold))
            ForEach(Array(ask.flagged.enumerated()), id: \.offset) { _, line in
                Text(verbatim: line).font(.caption.monospaced()).foregroundStyle(Fx.danger)
            }
            if !ask.needs.isEmpty {
                Text("Needs things Fixer doesn't have").font(.footnote.weight(.semibold)).foregroundStyle(.orange)
                Text(verbatim: ask.needs.joined(separator: "\n")).font(.footnote)
            }
            DisclosureGroup("Read it", isExpanded: $reading) {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        ForEach(Array(ask.text.components(separatedBy: "\n").enumerated()), id: \.offset) { _, line in
                            Text(verbatim: line.isEmpty ? " " : line)
                                .font(.caption.monospaced())
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }
                .frame(height: 260)
            }
            .font(.footnote)
            if let yes = ask.answered {
                Text(yes ? "You said yes." : "You said no.").font(.footnote).foregroundStyle(.secondary)
            } else if open {
                HStack(spacing: 12) {
                    Button("Get it") { onAnswer(true) }.buttonStyle(.borderedProminent)
                    Button("No thanks") { onAnswer(false) }.buttonStyle(.bordered)
                }
                .disabled(!canAnswer)
                .frame(minHeight: 44)
            }
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: Fx.cardRadius, style: .continuous).fill(Fx.card))
    }
}
