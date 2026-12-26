import AVFoundation
import SwiftUI
import UIKit

/// Plays what the computer speaks. The sound comes in pieces, is played in order as it arrives and is kept nowhere.
/// One thing at a time: a tap replaces what is being spoken, a new reply waits until the one before has been sent.
@MainActor
final class Speaker: ObservableObject {
    static let shared = Speaker()

    enum Item: Hashable { case reply(UUID), sample(String), take(UUID) }

    /// What is being spoken, from the request to its last sound.
    @Published private(set) var now: Item? {
        didSet { if (now == nil) != (oldValue == nil) { ScreenOn.hold("speaker", now != nil) } }
    }

    /// The first sound has come.
    @Published private(set) var sounding = false
    /// The message bar has its Stop for it: from the tap, or for a reply that reads itself from its first sound. So a
    /// computer out of reach shows nothing.
    var showsStop: Bool { now != nil && (tapped || sounding) }

    /// Set by the chat screen. Off it no reply is read, and one being read ends.
    var chatOnScreen = true { didSet { if !chatOnScreen { stop() } } }

    private struct Ask {
        let item: Item
        let payload: [String: Any]
        let tapped: Bool                                // he asked for this one; otherwise a reply reads itself
        let words: @MainActor () -> String              // the reply's text, for when the computer no longer holds it
        let failed: @MainActor (String) -> Void
    }

    private var line: [Ask] = []
    private var request: Task<Void, Never>?
    private var round = 0                               // one per stop: whatever belongs to an earlier one is dropped
    private var tapped = false
    private var tell: (@MainActor (String) -> Void)?    // where to say that what is being spoken can't be heard
    private var trouble = ""                            // why the player did not open
    private var played = false                          // a piece was heard to its end
    private var format: AVAudioFormat?
    private var pieces: [AVAudioPCMBuffer] = []         // arrived and not yet heard to the end
    private var laying = 0                              // one per player: a late "heard" of an earlier one is dropped
    private var engine: AVAudioEngine?
    private var node: AVAudioPlayerNode?
    private var observers: [NSObjectProtocol] = []
    private var onHold = false                          // a phone call
    private var outside = false                         // heard in headphones, a car or another speaker
    private var holdsAudio = false
    private var pausedSong = false
    /// Goes up with every sign that the sound comes or is heard. Voice mode waits only while it does.
    private(set) var moves = 0
    private var between = false                         // the headphones went away a moment ago: maybe only on the way back
    private var watching: Task<Void, Never>?

    private init() {}

    // MARK: what to speak

    /// Voice mode: a new reply is read, after what is already being spoken. Never over the microphone, the lock or another screen.
    func follow(_ message: UUID, _ payload: [String: Any], words: @escaping @MainActor () -> String = { "" },
                failed: @escaping @MainActor (String) -> Void) {
        guard chatOnScreen, !Dictation.isOpen, !AppLock.shared.sessionHidden,
              UIApplication.shared.applicationState != .background else { return }
        // Asked for again under another number (the computer wanted the whole chat): only the later one is read.
        line.removeAll { $0.item == .reply(message) }
        if now == .reply(message), !sounding { stop() }
        line.append(Ask(item: .reply(message), payload: payload, tapped: false, words: words, failed: failed))
        next()
    }

    /// Speak, on a message.
    func say(_ text: String, message: UUID, failed: @escaping @MainActor (String) -> Void) {
        tap(.reply(message), ["text": text], failed)
    }

    /// The computer's own line in one voice.
    func sample(_ voice: String, failed: @escaping @MainActor (String) -> Void) {
        tap(.sample(voice), ["sample": true, "voice": voice], failed)
    }

    /// A take of a new voice, from the chat's own sealed file.
    func play(_ message: UUID, file: String, in conversation: UUID, rate: Double) {
        stop()
        guard !Dictation.isOpen else { return }         // a tap must not take the audio from the open microphone
        now = .take(message)
        tapped = true
        let mine = round
        request = Task {
            let sound = await Task.detached(priority: .userInitiated) {
                SealedFiles.read(History.folder(conversation).appendingPathComponent(file))
            }.value
            guard mine == round else { return }
            request = nil
            guard let sound else { stop(); return }
            pour(sound, rate)
        }
    }

    /// A take that is in no chat, from memory.
    func play(_ take: UUID, sound: Data, rate: Double, failed: @escaping @MainActor (String) -> Void) {
        stop()
        guard !Dictation.isOpen else { failed("Stop dictation first."); return }
        now = .take(take)
        tapped = true
        tell = failed
        pour(sound, rate)
    }

    /// A whole sound at once, laid a second at a time.
    private func pour(_ sound: Data, _ rate: Double) {
        guard rate >= 8000, let mono = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1) else {
            stop()
            return
        }
        let mine = round
        format = mono
        let second = Int(rate) * 2
        for start in stride(from: 0, to: sound.count, by: second) {
            guard mine == round else { return }
            add(Data(sound.dropFirst(start).prefix(second)))
        }
        next()
    }

    /// Silent at once. The request is closed too, so the computer stops speaking.
    func stop() {
        line = []
        guard now != nil else { return }
        round += 1
        request?.cancel()
        request = nil
        pieces = []
        onHold = false
        between = false
        tell = nil
        close()
        now = nil
    }

    /// Ends what can't be heard, and says why.
    private func fail(_ why: String) {
        let say = tell
        stop()
        say?(why)
    }

    private func tap(_ item: Item, _ payload: [String: Any], _ failed: @escaping @MainActor (String) -> Void) {
        stop()
        guard !Dictation.isOpen else { failed("Stop dictation first."); return }
        line = [Ask(item: item, payload: payload, tapped: true, words: { "" }, failed: failed)]
        next()
    }

    // MARK: the computer's sound

    /// The next request, once the one before has been sent whole: the computer ends an earlier one for a later one.
    /// A tapped sound and a reply that reads itself never share the player: only the tapped one is heard on silent, so
    /// the other kind waits until the sound before it has been heard.
    private func next() {
        guard request == nil else { return }
        guard !line.isEmpty else { finishIfHeard(); return }
        guard pieces.isEmpty || line[0].tapped == tapped else { return }
        guard Desktop.shared.isOn, let link = Desktop.shared.link else {
            let first = line[0]
            stop()
            first.failed(PCError.notPaired.localizedDescription)
            return
        }
        let ask = line.removeFirst()
        let mine = round
        now = ask.item
        tapped = ask.tapped
        tell = ask.failed
        moves += 1
        request = Task {
            var gone = false
            var came = false
            var failure: Error?
            do {
                for try await f in Desktop.shared.call("speak", ask.payload, link: link) {
                    guard mine == round else { return }
                    switch f["t"] as? String {
                    case "speech":
                        guard begin(f) else { throw PCError.bad }
                    case "sound":
                        if let v = f["v"] as? String, let sound = Data(base64Encoded: v), sound.count > 1 {
                            came = true
                            add(sound)
                        }
                    case "info":
                        if f["gone"] != nil { gone = true }
                    default: break
                    }
                }
            } catch {
                failure = error
            }
            guard mine == round else { return }
            request = nil
            if gone {
                let words = ask.words()
                if !words.isEmpty {
                    line.insert(Ask(item: ask.item, payload: ["text": words], tapped: ask.tapped, words: { words },
                                    failed: ask.failed), at: 0)
                }
            }
            if let failure { ask.failed(failure.localizedDescription) }
            // An answer without words (only a picture) has nothing to read.
            if failure == nil, !came, !gone, ask.tapped || !ask.words().isEmpty { ask.failed("No sound received.") }
            next()
        }
    }

    /// What the sound that follows is made of. False: nothing this version can play.
    private func begin(_ f: [String: Any]) -> Bool {
        guard f["format"] as? String == "pcm16", (f["channels"] as? NSNumber)?.intValue == 1,
              let rate = (f["rate"] as? NSNumber)?.doubleValue, rate >= 8000,
              let mono = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1) else { return false }
        if pieces.isEmpty { closeEngine() } else if let format, format.sampleRate != rate { return false }
        format = mono
        return true
    }

    private func add(_ sound: Data) {
        guard let format, let piece = Self.buffer(sound, format) else { return }
        pieces.append(piece)
        moves += 1
        if onHold || between { return }
        if let node {
            Self.lay(piece, on: node, laying, self)
        } else if !openEngine() {
            fail(trouble)
        }
    }

    private func heard(_ mine: Int) {
        // An engine the system stopped reports its pieces too: they were not heard, and are laid again when it reopens.
        guard mine == laying, !pieces.isEmpty, engine?.isRunning == true else { return }
        played = true
        moves += 1
        pieces.removeFirst()
        if pieces.isEmpty { next() }                    // also starts what waited for this sound
    }

    private func finishIfHeard() {
        guard now != nil, request == nil, line.isEmpty, pieces.isEmpty else { return }
        tell = nil
        close()
        now = nil
    }

    // MARK: the player

    /// Opened with the first piece, so a reply with nothing to say never stops his music. Lays every piece not yet heard.
    private func openEngine() -> Bool {
        trouble = "Couldn't play the sound."
        guard let format else { return false }
        let song = SongPlayer.shared
        if !holdsAudio, song.playing != nil, !song.paused {
            song.pause()
            pausedSong = true
        }
        holdsAudio = true
        let engine = AVAudioEngine()
        let node = AVAudioPlayerNode()
        observe()                                       // before it starts: right after the microphone, the change of output can stop it at once
        do {
            try AudioFocus.speak(tapped: tapped || VoiceMode.shared.isOn)
            // Without an output AVFoundation raises an error Swift cannot catch: silent then, not a crash.
            guard engine.outputNode.outputFormat(forBus: 0).sampleRate > 0 else { return false }
            engine.attach(node)
            engine.connect(node, to: engine.mainMixerNode, format: format)
            engine.prepare()
            try engine.start()
        } catch {
            trouble = "Couldn't play the sound (\((error as NSError).code))."
            return false
        }
        self.engine = engine
        self.node = node
        laying += 1
        for piece in pieces { Self.lay(piece, on: node, laying, self) }
        node.play()
        sounding = true
        outside = Self.isOutside()
        moves += 1
        keepWatch()
        return true
    }

    /// The system can stop an engine without a word that reaches Fixer. Pieces that are not heard are laid again on a new one,
    /// twice, and then it has failed: nothing waits for them for ever.
    private func keepWatch() {
        guard watching == nil else { return }
        watching = Task { [weak self] in
            var last = -1, still = 0, tries = 0
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                guard !Task.isCancelled, let self else { return }
                if self.moves != last || self.pieces.isEmpty || self.onHold || self.between {
                    last = self.moves
                    still = 0
                    continue
                }
                still += 1
                guard still >= 3 else { continue }          // a piece is a second long
                still = 0
                tries += 1
                self.closeEngine()
                if tries > 2 {
                    self.fail("Couldn't play the sound.")
                } else if !self.openEngine() {
                    self.fail(self.trouble)
                }
                last = self.moves
            }
        }
    }

    private func closeEngine() {
        laying += 1
        node?.stop()
        engine?.stop()
        node = nil
        engine = nil
    }

    /// Gives the audio back, so songs and other apps go on.
    private func close() {
        closeEngine()
        watching?.cancel()
        watching = nil
        for observer in observers { NotificationCenter.default.removeObserver(observer) }
        observers = []
        sounding = false
        played = false
        guard holdsAudio else { return }
        holdsAudio = false
        let song = SongPlayer.shared
        let resumes = pausedSong
        pausedSong = false
        if song.playing != nil, !song.paused { return }         // he started a song meanwhile: the audio is the song's
        AudioFocus.release()
        if resumes { song.resume() }
    }

    private func observe() {
        guard observers.isEmpty else { return }
        let center = NotificationCenter.default
        observers = [
            center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
                let type = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
                let options = note.userInfo?[AVAudioSessionInterruptionOptionKey] as? UInt ?? 0
                let began = type == AVAudioSession.InterruptionType.began.rawValue
                let resumes = AVAudioSession.InterruptionOptions(rawValue: options).contains(.shouldResume)
                Task { @MainActor in self?.interrupted(began: began, resumes: resumes) }
            },
            center.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.routeChanged() }
            },
            center.addObserver(forName: .AVAudioEngineConfigurationChange, object: nil, queue: .main) { [weak self] _ in
                Task { @MainActor in self?.routeChanged() }
            },
        ]
    }

    /// A phone call: it waits, and goes on when the phone says it may. Answered full screen, Fixer leaves the screen and
    /// that ends it.
    private func interrupted(began: Bool, resumes: Bool) {
        guard now != nil else { return }
        if began {
            onHold = true
            closeEngine()
        } else if resumes {
            onHold = false
            if !between, !pieces.isEmpty, !openEngine() { fail(trouble) }
        } else if onHold {
            stop()
        }
    }

    /// Headphones taken out: silent, never on to the loudspeaker. Any other change stops the engine: it is opened again.
    private func routeChanged() {
        // Between two outputs there is none for a moment: the change to the new one says what to do.
        guard let engine, !AVAudioSession.sharedInstance().currentRoute.outputs.isEmpty else { return }
        let was = outside
        outside = Self.isOutside()
        if was, !outside {
            // From the microphone back to headphones the loudspeaker can come up for a moment: silent until it is clear.
            closeEngine()
            between = true
            let mine = round
            Task {
                try? await Task.sleep(for: .seconds(1))
                guard mine == round, between else { return }
                between = false
                if Self.isOutside() {
                    if !onHold, !pieces.isEmpty, !openEngine() { fail(trouble) }
                } else if played {
                    stop()
                } else {
                    fail("Headphones disconnected.")
                }
            }
            return
        }
        guard !engine.isRunning else { return }
        closeEngine()
        if !pieces.isEmpty, !openEngine() { fail(trouble) }
    }

    private static func isOutside() -> Bool {
        AVAudioSession.sharedInstance().currentRoute.outputs.contains {
            $0.portType != .builtInSpeaker && $0.portType != .builtInReceiver
        }
    }

    // Made outside the main actor on purpose: the player calls back from its own thread.
    nonisolated private static func lay(_ piece: AVAudioPCMBuffer, on node: AVAudioPlayerNode, _ mine: Int, _ owner: Speaker) {
        node.scheduleBuffer(piece, completionCallbackType: .dataPlayedBack) { [weak owner] _ in
            Task { @MainActor in owner?.heard(mine) }
        }
    }

    /// 16-bit samples as the floating point ones the mixer takes.
    nonisolated private static func buffer(_ sound: Data, _ format: AVAudioFormat) -> AVAudioPCMBuffer? {
        let count = sound.count / 2
        guard count > 0, let piece = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count)),
              let out = piece.floatChannelData?[0] else { return nil }
        piece.frameLength = AVAudioFrameCount(count)
        sound.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
            for i in 0..<count {
                out[i] = Float(Int16(littleEndian: raw.loadUnaligned(fromByteOffset: i * 2, as: Int16.self))) / 32768
            }
        }
        return piece
    }
}

/// The screen stays on while a reply is written or read: when it goes dark, both are cut off.
@MainActor
enum ScreenOn {
    private static var reasons: Set<String> = []

    static func hold(_ reason: String, _ on: Bool) {
        if on { reasons.insert(reason) } else { reasons.remove(reason) }
        UIApplication.shared.isIdleTimerDisabled = !reasons.isEmpty
    }
}
