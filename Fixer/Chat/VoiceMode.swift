import AVFoundation
import Combine
import SwiftUI
import UIKit

/// Talking with the chat, hands-free: listen, send what was said, read the answer, listen again. Dictation hears, Speaker
/// reads, and every word goes through the chat as an ordinary message. The microphone is closed while the voice plays.
@MainActor
final class VoiceMode: ObservableObject {
    static let shared = VoiceMode()

    enum State { case starting, listening, thinking, speaking, paused }

    @Published private(set) var isOn = false
    @Published private(set) var state = State.starting
    /// What he is saying, or said last.
    @Published private(set) var words = "" { didSet { if !words.isEmpty { trouble = nil } } }
    /// Why the last answer or the microphone failed, until he speaks again.
    @Published private(set) var trouble: String?
    /// The microphone stays closed after this turn.
    @Published private(set) var held = false
    /// Something was said since it opened: what the chat answers is shown.
    @Published private(set) var asked = false

    private let dictation = Dictation()
    private weak var chat: Chat?
    private var conversation: UUID?
    private var deliver: ((String) -> Void)?
    private var skipped: UUID?                  // the answer he cut short: it is not read again
    private var watches: Set<AnyCancellable> = []
    private var run = 0                         // one per start and end: a later one overtakes the sound of an earlier one
    private var player: AVAudioPlayer?
    private var pausedSong = false
    private var cut = false                     // a call or Siri closed the microphone, not he

    private init() {}

    // MARK: start and end

    /// `send`: the chat screen's way to send words.
    func start(_ chat: Chat, send: @escaping (String) -> Void) {
        guard !isOn else { return }
        run += 1
        let mine = run
        self.chat = chat
        conversation = chat.conversation.id
        deliver = send
        state = .starting
        words = ""
        trouble = nil
        held = false
        cut = false
        asked = false
        skipped = nil
        Speaker.shared.stop()                   // before the song: a song it paused is playing again now
        if SongPlayer.shared.playing != nil, !SongPlayer.shared.paused {
            SongPlayer.shared.pause()
            pausedSong = true
        }
        isOn = true
        ScreenOn.hold("voice", true)
        AudioFocus.hold(true)
        watch(chat)
        keepWatch(mine)
        warm()
        let seconds = play([523.25, 783.99])
        Task {
            try? await Task.sleep(for: .seconds(seconds))       // the microphone must not hear it
            guard mine == run, isOn else { return }
            state = .thinking
            settle()                            // an answer may still be on its way from before
        }
    }

    /// Words not sent yet are sent, so the chat has everything he said. An answer on its way goes on in the chat, unread.
    func end() {
        guard isOn else { return }
        let left = state == .listening && chat?.conversation.id == conversation && !AppLock.shared.sessionHidden ? said : ""
        let send = deliver
        isOn = false                            // from here on no answer is read
        run += 1
        let mine = run
        watches = []
        dictation.cancel()
        Speaker.shared.stop()
        deliver = nil
        chat = nil
        conversation = nil
        ScreenOn.hold("voice", false)
        if !left.isEmpty { send?(left) }
        guard UIApplication.shared.applicationState != .background else { giveBack(); return }
        let seconds = play([783.99, 523.25])
        Task {
            try? await Task.sleep(for: .seconds(seconds))
            if mine == run { giveBack() }
        }
    }

    /// The audio goes back to whoever had it, unless something else of Fixer's uses it by now: that gives it back itself.
    private func giveBack() {
        player = nil
        AudioFocus.hold(false)
        let song = SongPlayer.shared
        let resumes = pausedSong
        pausedSong = false
        if Dictation.isOpen || Speaker.shared.now != nil || (song.playing != nil && !song.paused) { return }
        AudioFocus.release()
        if resumes { song.resume() }
    }

    private func watch(_ chat: Chat) {
        // Each is told just before its value changes, so all are looked at a moment later.
        let turn: [AnyPublisher<Void, Never>] = [
            chat.$busy.map { _ in () }.eraseToAnyPublisher(),
            chat.$waiting.map { _ in () }.eraseToAnyPublisher(),
            Speaker.shared.$now.map { _ in () }.eraseToAnyPublisher(),
            Speaker.shared.$sounding.map { _ in () }.eraseToAnyPublisher(),
        ]
        Publishers.MergeMany(turn)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.settle() }
            .store(in: &watches)
        chat.$conversation.map(\.id).removeDuplicates()
            .receive(on: DispatchQueue.main)
            .sink { [weak self] id in self?.shown(id) }
            .store(in: &watches)
        NotificationCenter.default.publisher(for: UIApplication.didEnterBackgroundNotification)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in self?.end() }
            .store(in: &watches)
        NotificationCenter.default.publisher(for: AVAudioSession.interruptionNotification)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] note in
                let type = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
                self?.interrupted(type == AVAudioSession.InterruptionType.began.rawValue)
            }
            .store(in: &watches)
    }

    private func interrupted(_ began: Bool) {
        if began {
            guard !held else { return }
            pause()
            cut = held
        } else if cut {
            resume()
        }
    }

    /// Once a second: when the answer is there and its sound does not come or stands still, the text stands and it is his
    /// turn. What went wrong is said for a moment.
    private func keepWatch(_ mine: Int) {
        Task {
            var last = -1, still = 0, told = 0
            while true {
                try? await Task.sleep(for: .seconds(1))
                guard mine == run, isOn else { return }
                let speaker = Speaker.shared
                if speaker.now != nil, chat?.busy == nil, speaker.moves == last { still += 1 } else { still = 0 }
                last = speaker.moves
                if still >= 8 {
                    still = 0
                    trouble = speaker.sounding ? "Couldn't play the sound." : "No sound received."
                    speaker.stop()                      // its end opens the microphone
                }
                told = state == .listening && trouble != nil ? told + 1 : 0
                if told > 5 { trouble = nil }
            }
        }
    }

    /// Another chat came on screen.
    private func shown(_ id: UUID) {
        if id != conversation { end() }
    }

    /// The speaker loads now, not with the first answer: an empty text is a request with nothing to say.
    private func warm() {
        guard let link = Desktop.shared.link else { return }
        Task {
            do {
                for try await _ in Desktop.shared.call("speak", ["text": ""], link: link) {}
            } catch {}                          // the first answer says what is wrong
        }
    }

    // MARK: the turns

    private var said: String { words.trimmingCharacters(in: .whitespacesAndNewlines) }

    private func listen() {
        guard isOn else { return }
        words = ""
        if held { state = .paused; return }
        state = .listening
        dictation.listen(into: Binding(get: { self.words }, set: { self.words = $0 }), first: 120, then: 1.5,
                         notice: { [weak self] line in self?.deaf(line) },
                         ended: { [weak self] in self?.heard() })
    }

    /// He stopped talking, or said nothing for two minutes.
    private func heard() {
        guard isOn, state == .listening else { return }
        if said.isEmpty { end() } else { pass(said) }
    }

    /// The microphone can't be used: its line stays until he resumes.
    private func deaf(_ line: String) {
        guard isOn, state == .listening else { return }
        pause()
        trouble = line
    }

    private func pass(_ text: String) {
        trouble = nil
        asked = true
        state = .thinking
        deliver?(text)
        settle()
    }

    /// Where the turn stands now. Once it is answered and read to its end, the microphone opens again.
    private func settle() {
        guard isOn, let chat, state == .thinking || state == .speaking else { return }
        if Speaker.shared.now != nil {
            state = Speaker.shared.sounding ? .speaking : .thinking
            return
        }
        if chat.busy != nil { state = .thinking; return }
        if chat.pendingPlan != nil, chat.pendingPlanChat == conversation { end(); return }     // its question is in the chat
        if !chat.waitingHere.isEmpty, !chat.isHeld { state = .thinking; return }
        if asked, let last = chat.messages.last, last.error == true { trouble = last.text }
        listen()
    }

    /// Asked by the chat as an answer begins: whether it is read. Not while he is saying something.
    func reads(_ message: UUID, in conv: UUID) -> Bool {
        guard isOn, conversation == conv, message != skipped else { return false }
        switch state {
        case .starting: return false
        case .thinking, .speaking: return true
        case .listening:
            guard said.isEmpty else { return false }
            dictation.cancel()
            state = .thinking
            return true
        case .paused:
            state = .thinking
            return true
        }
    }

    /// An answer could not be read.
    func failed(_ line: String) {
        if isOn { trouble = line }
    }

    // MARK: buttons

    /// The microphone closes, now or after this turn. What he had said is sent.
    func pause() {
        guard isOn else { return }
        held = true
        guard state == .listening else { return }
        dictation.cancel()
        if said.isEmpty { state = .paused } else { pass(said) }
    }

    func resume() {
        guard isOn else { return }
        held = false
        cut = false
        guard state == .paused else { return }
        trouble = nil
        listen()
    }

    /// A tap while it speaks: silent, and his turn.
    func interrupt() {
        guard isOn, state == .speaking else { return }
        if case .reply(let message)? = Speaker.shared.now { skipped = message }
        Speaker.shared.stop()
        held = false
        cut = false
        listen()
    }

    // MARK: the sounds

    /// Plays soft notes, heard on silent too: he tapped. How long they take.
    private func play(_ notes: [Double]) -> Double {
        do {
            try AudioFocus.speak(tapped: true)
            let next = try AVAudioPlayer(data: Self.sound(notes))
            player = next
            guard next.play() else { return 0 }
            return next.duration + 0.15
        } catch {
            return 0
        }
    }

    /// The notes one after another as a small WAV, made here.
    private static func sound(_ notes: [Double]) -> Data {
        let rate = 44_100.0
        let apart = 0.16
        let long = 0.32
        let count = Int((Double(notes.count - 1) * apart + long) * rate)
        var wav = Data()
        func put32(_ value: Int) { withUnsafeBytes(of: UInt32(value).littleEndian) { wav.append(contentsOf: $0) } }
        func put16(_ value: Int) { withUnsafeBytes(of: Int16(value).littleEndian) { wav.append(contentsOf: $0) } }
        wav.append(contentsOf: Array("RIFF".utf8))
        put32(36 + count * 2)
        wav.append(contentsOf: Array("WAVEfmt ".utf8))
        put32(16)
        put16(1)                                // plain samples
        put16(1)                                // one channel
        put32(Int(rate))
        put32(Int(rate) * 2)
        put16(2)
        put16(16)
        wav.append(contentsOf: Array("data".utf8))
        put32(count * 2)
        for i in 0..<count {
            var level = 0.0
            for (n, pitch) in notes.enumerated() {
                let t = Double(i) / rate - Double(n) * apart
                guard t >= 0, t < long else { continue }
                let rise: Double = min(1.0, t / 0.012)
                let fall: Double = min(1.0, (long - t) / 0.04)
                let fade: Double = exp(-9.0 * t)
                let wave: Double = sin(2.0 * Double.pi * pitch * t)
                level += 0.25 * rise * fall * fade * wave
            }
            put16(Int(level * 32_000))
        }
        return wav
    }
}

/// Voice mode over the chat: where the turn stands, the words, Pause and End.
struct VoiceScreen: View {
    @ObservedObject var chat: Chat
    let send: (String) -> Void
    let close: () -> Void
    @ObservedObject private var voice = VoiceMode.shared

    private var title: String {
        if let trouble = voice.trouble { return trouble }
        switch voice.state {
        case .starting: return "Starting"
        case .listening: return "Listening"
        case .thinking: return "Working"
        case .speaking: return "Speaking"
        case .paused: return "Paused"
        }
    }

    /// The answer to what was said last, once it has words.
    private var answer: String {
        guard voice.asked, chat.waitingHere.isEmpty, let mine = chat.messages.lastIndex(where: { $0.role == .me }) else { return "" }
        let words = chat.messages.suffix(from: mine)
            .filter { $0.role == .fixer && $0.error != true && !$0.text.isEmpty && $0.text != "…" }
            .map { SkillAsk.without($0.text) }
        return ReplyText.plain(words.joined(separator: "\n\n"))
    }

    private var shown: String {
        if voice.state == .listening, !voice.words.isEmpty { return voice.words }
        return answer.isEmpty ? voice.words : answer
    }

    var body: some View {
        VStack(spacing: Space.group) {
            talk
            FxRoundButton(voice.held ? "mic.fill" : "pause.fill", voice.held ? .plus : .listening, size: 72,
                          label: voice.held ? "Resume" : "Pause") {
                if voice.held { voice.resume() } else { voice.pause() }
            }
            FxButton("End", kind: .text) { voice.end() }
        }
        .padding(.horizontal, Space.page)
        .padding(.bottom, Space.page)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Fx.canvas.ignoresSafeArea())
        .onAppear { voice.start(chat, send: send) }
        .onChange(of: voice.isOn) { _, on in if !on { close() } }
        .onDisappear { voice.end() }
    }

    /// The big area: a tap while it speaks stops the voice.
    private var talk: some View {
        VStack(spacing: Space.group) {
            Text(title)
                .font(FxFont.state)
                .foregroundStyle(Fx.text)
                .multilineTextAlignment(.center)
                .lineLimit(4)
                .minimumScaleFactor(0.5)
                .padding(.top, 72)
                .accessibilityAddTraits(.updatesFrequently)
            ScrollView {
                Text(shown)
                    .font(FxFont.body)
                    .foregroundStyle(Fx.text2)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity)
            }
            .scrollBounceBehavior(.basedOnSize)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .contentShape(Rectangle())
        .simultaneousGesture(TapGesture().onEnded { voice.interrupt() })
        .accessibilityAction(named: "Stop Speaking") { voice.interrupt() }
    }
}
