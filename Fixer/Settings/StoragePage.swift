import os
import SwiftUI

/// Settings → Storage: the models that run on this iPhone, and the ones it has downloaded.
struct StoragePage: View {
    @ObservedObject private var rules = Rules.shared
    @ObservedObject private var store = ModelStore.shared
    @ObservedObject private var brain = Brain.shared
    @State private var error: String?

    var body: some View {
        FxPage("Storage") {
            onPhone
            downloads
        }
        .alert("Download Failed", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(error ?? "") }
    }

    private func name(_ slot: ModelSlot) -> String {
        slot.builtIn.first { $0.id == slot.current }?.name ?? ModelEntry.displayName(slot.current)
    }

    private var steps: Binding<Double> {
        Binding(get: { Double(rules.steps) }, set: { rules.steps = Int($0.rounded()) })
    }

    private var onPhone: some View {
        FxGroup("On This iPhone") {
            FxLinkRow("Chat Model", value: name(.phoneChat)) { ModelPicker(slot: .phoneChat) }
            FxLinkRow("Picture Model", value: name(.phoneImage)) { ModelPicker(slot: .phoneImage) }
            FxNumberRow("Steps", value: steps, in: 8...50, step: 1, show: { String(Int($0.rounded())) })
            FxNumberRow("Prompt Strength", value: $rules.guidance, in: 1...15, step: 0.5,
                        show: { String(format: "%.1f", $0) })
        }
    }

    private var downloads: some View {
        FxGroup("Downloads") {
            chatDownload
            ForEach(CoreModel.allCases) { m in row(m) }
            FxRow("Available Memory", value: Self.availableMemory)
        }
    }

    private static var availableMemory: String {
        ByteCountFormatter.string(fromByteCount: Int64(os_proc_available_memory()), countStyle: .memory)
    }

    @ViewBuilder private var chatDownload: some View {
        switch brain.state {
        case .downloading(let p):
            progress("Chat Model", p)
        case .loading:
            FxRow("Chat Model", value: "Loading…")
        case .ready:
            FxRow("Chat Model", value: "Ready")
        case .failed:
            FxRow("Chat Model", value: "Failed", tint: Fx.danger)
        case .idle:
            FxButtonRow("Chat Model", value: "Download") {
                Task { do { try await brain.load() } catch { self.error = error.localizedDescription } }
            }
        }
    }

    private func progress(_ title: String, _ value: Double) -> some View {
        FxRow(title) { FxProgressBar(value).frame(width: 100) }
    }

    private static func title(_ m: CoreModel) -> String {
        switch m {
        case .remover: return "Remove Tool"
        case .upscaler: return "Upscaler"
        case .generator: return "Image Model"
        }
    }

    @ViewBuilder private func row(_ m: CoreModel) -> some View {
        if let p = store.progress[m] {
            progress(Self.title(m), p)
        } else if store.isInstalled(m) {
            Menu {
                Button(role: .destructive) { store.delete(m) } label: { Label("Delete", systemImage: "trash") }
            } label: {
                FxRow(Self.title(m), value: ByteCountFormatter.string(fromByteCount: Int64(m.approxMB) * 1_000_000,
                                                                      countStyle: .file), chevron: true)
            }
        } else {
            FxButtonRow(Self.title(m), value: "Download") {
                Task { do { try await store.ensure(m) } catch { self.error = error.localizedDescription } }
            }
        }
    }
}
