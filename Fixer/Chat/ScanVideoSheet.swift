import SwiftUI

/// "Scan Video" from the + menu: a link and what to look for. It is sent as a message like any other, in words that
/// `Plan.mayWatch` accepts.
struct ScanVideoSheet: View {
    let onSend: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var link = ""
    @State private var wanted = ""

    private var address: String { link.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        FxSheet("Scan Video", done: "Cancel") {
            FxSheetRows {
                FxFieldRow("Link", text: $link)
                    .keyboardType(.URL)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                FxFieldRow("Look For", text: $wanted, lines: 1...4)
            }
            FxButton("Scan", wide: true) { scan() }
                .disabled(address.isEmpty)
                .padding(.top, Space.page)
        }
    }

    private func scan() {
        let looking = wanted.trimmingCharacters(in: .whitespacesAndNewlines)
        var words = "Watch this video: " + address
        if !looking.isEmpty { words += " and look for " + looking }
        dismiss()
        onSend(words)
    }
}
