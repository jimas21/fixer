import SwiftUI

/// Settings > Voices: the voices on the computer. New ones are made by asking in the chat.
struct VoicesPage: View {
    @ObservedObject private var voices = Voices.shared
    @ObservedObject private var speaker = Speaker.shared
    @State private var renaming: Voice?
    @State private var newName = ""
    @State private var removing: Voice?
    @State private var notice: String?

    var body: some View {
        FxPage("Voices") {
            if let failed = voices.failed {
                FxErrorRow(failed) {
                    FxButton("Try Again", kind: .small) { Task { await voices.refresh() } }
                }
            } else if !voices.loaded {
                FxLoading().padding(.top, Space.gap)
            }
            group("Created", voices.list.filter { $0.made })
            group("Built-In", voices.list.filter { !$0.made })
        }
        .task { await voices.refresh() }
        .refreshable { await voices.refresh() }
        .onDisappear { speaker.stop() }
        .alert("Rename", isPresented: Binding(get: { renaming != nil }, set: { if !$0 { renaming = nil } }),
               presenting: renaming) { voice in
            TextField("Name", text: $newName)
            Button("Cancel", role: .cancel) {}
            Button("Save") { rename(voice) }
        }
        .confirmationDialog("Remove \(removing?.name ?? "")?",
                            isPresented: Binding(get: { removing != nil }, set: { if !$0 { removing = nil } }),
                            titleVisibility: .visible, presenting: removing) { voice in
            Button("Remove", role: .destructive) { run { try await voices.remove(voice.id) } }
            Button("Cancel", role: .cancel) {}
        }
        .alert("Voices", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(notice ?? "")
        }
    }

    @ViewBuilder private func group(_ title: String, _ rows: [Voice]) -> some View {
        if !rows.isEmpty {
            FxGroup(title) {
                ForEach(rows) { voice in row(voice) }
            }
        }
    }

    private func row(_ voice: Voice) -> some View {
        let playing = speaker.now == .sample(voice.id)
        return HStack(spacing: Space.tight) {
            FxPickRow(voice.name, on: voice.id == voices.current) { run { try await voices.choose(voice.id) } }
            FxRoundButton(playing ? "stop.fill" : "play.fill", playing ? .stop : .play, size: Size.step,
                          label: playing ? "Stop" : "Play \(voice.name)") {
                if playing { speaker.stop() } else { speaker.sample(voice.id) { notice = $0 } }
            }
        }
        .contextMenu {
            if voice.made {
                Button {
                    newName = voice.name
                    renaming = voice
                } label: {
                    Label("Rename", systemImage: "pencil")
                }
                Button(role: .destructive) { removing = voice } label: { Label("Remove", systemImage: "trash") }
            }
        }
        .swipeToDelete(voice.name, enabled: voice.made) { if voice.made { removing = voice } }
    }

    private func rename(_ voice: Voice) {
        let name = newName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, name != voice.name else { return }
        run { try await voices.rename(voice.id, to: name) }
    }

    private func run(_ work: @escaping @MainActor () async throws -> Void) {
        Task {
            do { try await work() } catch { notice = error.localizedDescription }
        }
    }
}
