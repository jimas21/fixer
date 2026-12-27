import SwiftUI

/// The bar of Select mode: Select All on the left, Delete on the right.
struct SelectBar: View {
    let all: Bool                      // everything on offer is picked
    let count: Int
    var working = false
    let selectAll: () -> Void
    let delete: () -> Void
    @Environment(\.fxInSheet) private var inSheet

    var body: some View {
        HStack {
            FxButton(all ? "Deselect All" : "Select All", kind: .quiet, action: selectAll)
            Spacer(minLength: 0)
            FxButton("Delete", kind: .dangerText, working: working, action: delete)
                .disabled(count == 0 || working)
        }
        .padding(.horizontal, Space.page)
        .frame(minHeight: Size.primary)
        .background(Fx.canvas)
        .padding(.bottom, inSheet ? 8 : FloatingTabBar.clearance + 8)
    }
}

/// The circle of a row or picture in Select mode.
struct PickMark: View {
    let on: Bool

    var body: some View {
        FxIcon(on ? "checkmark.circle.fill" : "circle")
            .foregroundStyle(on ? Fx.accent : Fx.text2)
            .accessibilityHidden(true)
    }
}
