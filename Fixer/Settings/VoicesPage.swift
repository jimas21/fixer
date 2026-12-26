import SwiftUI

/// Settings > Voices: the voices on the computer. New ones come from a link, or are made from a description.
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
            if voices.links || voices.maker || !voices.makerWhy.isEmpty { new }
            group("Created", voices.list.filter { $0.made })
            ForEach(builtInGroups, id: \.self) { title in
                group(title.isEmpty ? "Built-In" : title, voices.list.filter { !$0.made && $0.group == title })
            }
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

    /// The headings of the built-in voices, in the computer's order.
    private var builtInGroups: [String] {
        var titles: [String] = []
        for voice in voices.list where !voice.made && !titles.contains(voice.group) { titles.append(voice.group) }
        return titles
    }

    private var new: some View {
        FxGroup {
            if voices.links {
                FxLinkRow("Add Voice") { AddVoicePage() }
            }
            if voices.maker {
                FxLinkRow("Make Voice") { MakeVoicePage() }
            } else if !voices.makerWhy.isEmpty {
                FxRow("Make Voice", tint: Fx.text3) {
                    Text(voices.makerWhy)
                        .font(FxFont.sub)
                        .foregroundStyle(Fx.text3)
                        .multilineTextAlignment(.trailing)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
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

/// A voice file from a link. The computer looks at the link, fetches the file and checks it.
private struct AddVoicePage: View {
    @Environment(\.dismiss) private var dismiss
    @State private var link = ""
    @State private var found: [VoiceFound] = []
    @State private var picked: String?
    @State private var finding = false
    @State private var adding = false
    @State private var status = ""
    @State private var failed: String?
    @State private var shown = false            // left meanwhile: there is nothing to go back from

    private var typed: String { link.trimmingCharacters(in: .whitespacesAndNewlines) }
    private var chosen: VoiceFound? { found.count == 1 ? found.first : found.first { $0.id == picked } }

    var body: some View {
        FxPage("Add Voice") {
            FxGroup {
                FxFieldRow("Link", text: $link, onSubmit: { find() })
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .keyboardType(.URL)
                    .disabled(adding)
                FxButtonRow("Find", working: finding) { find() }
                    .disabled(typed.isEmpty || adding)
            }
            if let failed { FxErrorRow(failed).padding(.top, Space.gap) }
            if found.count > 1 {
                FxGroup("Voices") {
                    ForEach(found) { voice in
                        FxPickRow(voice.name, on: voice.id == picked) { picked = voice.id }
                    }
                }
                .disabled(adding)
            }
            if let chosen {
                FxGroup("Found") {
                    FxRow("Name", value: chosen.name)
                    if !chosen.from.isEmpty { FxRow("From", value: chosen.from) }
                    if chosen.size > 0 {
                        FxRow("Size", value: ByteCountFormatter.string(fromByteCount: chosen.size, countStyle: .file))
                    }
                    FxButtonRow("Add", working: adding) { add(chosen) }
                }
            }
            if adding { FxLoading(status.isEmpty ? "Adding" : status).padding(.top, Space.gap) }
        }
        .onChange(of: link) { _, _ in
            found = []
            picked = nil
            failed = nil
        }
        .onAppear { shown = true }
        .onDisappear { shown = false }
    }

    private func find() {
        let asked = typed
        guard !asked.isEmpty, !finding, !adding else { return }
        finding = true
        found = []
        picked = nil
        failed = nil
        Task {
            do {
                let answer = try await Voices.shared.find(asked)
                if asked == typed { found = answer }
            } catch {
                if asked == typed { failed = error.localizedDescription }
            }
            finding = false
        }
    }

    private func add(_ voice: VoiceFound) {
        guard !adding, !finding else { return }
        adding = true
        status = ""
        failed = nil
        Task {
            do {
                try await Voices.shared.add(voice) { status = $0 }
                if shown { dismiss() }
            } catch {
                failed = error.localizedDescription
            }
            adding = false
        }
    }
}

/// A voice from a description: the takes as they come, one of them kept under a name.
private struct MakeVoicePage: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject private var maker = VoiceMaker.shared
    @ObservedObject private var modes = Modes.shared
    @ObservedObject private var speaker = Speaker.shared
    @State private var picked: UUID?
    @State private var name = ""
    @State private var saving = false
    @State private var notice: String?
    @State private var shown = false            // left meanwhile: there is nothing to go back from

    private var chosen: VoiceMaker.Take? { maker.takes.first { $0.id == picked } }
    private var typed: String { name.trimmingCharacters(in: .whitespacesAndNewlines) }

    var body: some View {
        FxPage("Make Voice") {
            FxGroup {
                FxFieldRow("Description", text: $maker.words, lines: 2...8)
                if maker.working {
                    FxButtonRow("Stop", tint: Fx.danger) { maker.stop() }
                } else {
                    FxButtonRow("Make") { maker.make() }
                        .disabled(maker.words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || saving)
                }
            }
            if maker.working {
                VStack(alignment: .leading, spacing: Space.tight) {
                    FxLoading(maker.status)
                    if maker.progress > 0 { FxProgressBar(maker.progress) }
                }
                .padding(.top, Space.gap)
            }
            if let failed = maker.failed { FxErrorRow(failed).padding(.top, Space.gap) }
            if !maker.takes.isEmpty {
                FxGroup("Takes") {
                    ForEach(maker.takes) { take in row(take) }
                }
            }
            if let chosen {
                FxGroup {
                    FxFieldRow("Name", text: $name, onSubmit: { save(chosen) })
                    FxButtonRow("Save", working: saving) { save(chosen) }
                        .disabled(typed.isEmpty)
                }
            }
        }
        .task(id: modes.room) { await maker.open() }
        .onAppear { shown = true }
        .onDisappear {
            shown = false
            speaker.stop()
        }
        .alert("Voices", isPresented: Binding(get: { notice != nil }, set: { if !$0 { notice = nil } })) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(notice ?? "")
        }
    }

    private func row(_ take: VoiceMaker.Take) -> some View {
        let playing = speaker.now == .take(take.id)
        return HStack(spacing: Space.tight) {
            FxPickRow("Take \(take.number)", on: take.id == picked) { picked = take.id }
            Text(Duration.seconds(take.seconds).formatted(.time(pattern: .minuteSecond)))
                .font(FxFont.sub)
                .monospacedDigit()
                .foregroundStyle(Fx.text3)
            FxRoundButton(playing ? "stop.fill" : "play.fill", playing ? .stop : .play, size: Size.step,
                          label: playing ? "Stop" : "Play Take \(take.number)") {
                if playing {
                    speaker.stop()
                } else {
                    speaker.play(take.id, sound: take.sound, rate: take.rate) { notice = $0 }
                }
            }
        }
    }

    private func save(_ take: VoiceMaker.Take) {
        let wanted = typed
        guard !wanted.isEmpty, !saving else { return }
        saving = true
        Task {
            do {
                try await maker.save(take, as: wanted)
                if shown { dismiss() }
            } catch {
                notice = error.localizedDescription
            }
            saving = false
        }
    }
}
