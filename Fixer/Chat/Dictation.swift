import AVFoundation
import Speech
import SwiftUI
import UIKit

/// Speech to words for the message box and for voice mode, on this iPhone only: the microphone's sound goes straight to
/// the on-device recogniser, is never saved and never sent anywhere, and there is no fallback to a server. Words are added after
/// what is already in the box. Nothing is sent from here.
@MainActor
final class Dictation: ObservableObject {
    @Published private(set) var isListening = false

    private var text: Binding<String>?
    private var notice: ((String) -> Void)?
    private var ended: (() -> Void)?    // it stopped by itself or by `stop`, and the last words are in
    private var first = 10.0            // seconds to wait for the first word
    private var then = 5.0              // and after the last one
    private var before = ""             // what was in the box when dictation began
    private var kept = ""               // words of finished stretches of speech
    private var current = ""            // words of the stretch being heard
    private var closed = false          // the recogniser ended a stretch: its next words may start over
    private var written = ""            // what this put in the box last: anything else there is the owner's edit

    private var run = 0                 // one per start: a start that was overtaken gives up
    private var generation = 0          // one per recogniser request: late results of an older one are dropped
    private var recognizer: SFSpeechRecognizer?
    private var task: SFSpeechRecognitionTask?
    private var engine: AVAudioEngine?
    private let feed = AudioFeed()
    private var silence: Task<Void, Never>?
    private var watching: Task<Void, Never>?
    private var failures = 0
    private var asked = Date()          // when the present request began
    private var observers: [NSObjectProtocol] = []
    private var holdsAudio = false { didSet { Self.isOpen = holdsAudio } }
    /// The microphone is open: nothing is spoken over it.
    private(set) static var isOpen = false
    private var pausedSong = false

    func start(into text: Binding<String>, notice: @escaping (String) -> Void) {
        listen(into: text, first: 10, then: 5, notice: notice, ended: nil)
    }

    /// The same with other waits. `ended` comes once, after the last words; not after `cancel` or a `notice`.
    func listen(into text: Binding<String>, first: Double, then: Double, notice: @escaping (String) -> Void,
                ended: (() -> Void)?) {
        cancel()                        // an earlier one may still be waiting for its last words
        self.text = text
        self.first = first
        self.then = then
        self.notice = notice
        self.ended = ended
        let mine = run
        Task { await begin(mine) }
    }

    /// Closes the microphone. The last words may still arrive, for a moment.
    func stop() {
        guard isListening else { return }
        feed.end()
        closeMicrophone()
        let mine = generation
        Task { [weak self] in
            try? await Task.sleep(for: .seconds(2))
            if self?.generation == mine { self?.finish() }
        }
    }

    private func finish() {
        let tell = ended
        cancel()
        tell?()
    }

    /// Closes the microphone and drops anything still to come.
    func cancel() {
        run += 1
        generation += 1
        closeMicrophone()
        task?.cancel()
        task = nil
        feed.use(nil)
        recognizer = nil
        text = nil
        notice = nil
        ended = nil
    }

    /// The box changed: if not by dictation (typed, sent, cleared), dictation is over.
    func boxChanged(_ now: String) {
        if text != nil, isListening || task != nil, now != written { cancel() }
    }

    // MARK: starting

    private func begin(_ mine: Int) async {
        let speech = await Self.askSpeech()
        guard mine == run else { return }
        guard speech else { fail("Turn on Speech Recognition for Fixer in Settings"); return }
        let microphone = await AVAudioApplication.requestRecordPermission()
        guard mine == run else { return }
        guard microphone else { fail("Turn on Microphone for Fixer in Settings"); return }
        guard UIApplication.shared.applicationState != .background, let text else { return }
        guard let recognizer = SFSpeechRecognizer(), recognizer.supportsOnDeviceRecognition else {
            fail("Dictation needs the on-device language: Settings > General > Keyboard")
            return
        }
        guard recognizer.isAvailable else { fail("Dictation isn't available right now"); return }
        self.recognizer = recognizer
        before = text.wrappedValue
        written = before
        kept = ""
        current = ""
        closed = false
        failures = 0

        Speaker.shared.stop()                   // before the song: a song it paused is playing again now
        if SongPlayer.shared.playing != nil && !SongPlayer.shared.paused {
            SongPlayer.shared.pause()
            pausedSong = true
        }
        holdsAudio = true
        observe()
        // Right after something was played the microphone can still be on its way: a few tries before it counts as missing.
        var tries = 0
        while true {
            tries += 1
            do {
                if try openMicrophone() { break }
                if tries > 3 { fail("No microphone"); return }
            } catch {
                if tries > 3 { fail("Dictation couldn't start"); return }
            }
            try? await Task.sleep(for: .seconds(0.4))
            guard mine == run else { return }
            guard UIApplication.shared.applicationState != .background else { cancel(); return }
        }
        isListening = true
        newRequest()
        waitForSilence()
        keepWatch()
    }

    /// False where there is no microphone to read (the simulator can be one such place).
    private func openMicrophone() throws -> Bool {
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .measurement,
                                options: [.duckOthers, .defaultToSpeaker, .allowBluetooth])
        try session.setActive(true)
        guard session.isInputAvailable else { return false }
        let engine = AVAudioEngine()
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        // A tap whose rate differs from the microphone's own (a headset just connected) makes AVFoundation raise an
        // error Swift cannot catch: the app would close. Then there is no dictation this time, not a crash.
        guard format.sampleRate > 0, format.channelCount > 0,
              input.inputFormat(forBus: 0).sampleRate == format.sampleRate else { return false }
        Self.tap(input, format: format, into: feed)
        engine.prepare()
        try engine.start()
        self.engine = engine
        return true
    }

    /// The system can stop the microphone without a word that reaches Fixer: when no sound comes for two seconds it is opened
    /// again, three times at most.
    private func keepWatch() {
        watching?.cancel()
        watching = Task { [weak self] in
            var last = -1, still = 0, tries = 0
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(1))
                guard !Task.isCancelled, let self, self.isListening else { return }
                let now = self.feed.pieces
                if now != last { last = now; still = 0; continue }
                still += 1
                guard still >= 2 else { continue }
                still = 0
                tries += 1
                if tries > 3 { self.fail("No microphone"); return }
                self.reopen()
            }
        }
    }

    private func reopen() {
        if let old = engine {
            old.inputNode.removeTap(onBus: 0)
            old.stop()
        }
        engine = nil
        keep()
        generation += 1                      // late words of the old request are in `kept` already
        task?.cancel()
        task = nil
        feed.use(nil)                        // nothing from the new microphone goes to the old request
        if (try? openMicrophone()) == true { newRequest() }         // otherwise the watch tries again
    }

    private func newRequest() {
        guard let recognizer else { return }
        generation += 1
        asked = Date()
        task?.cancel()
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = true
        request.addsPunctuation = true
        request.taskHint = .dictation
        feed.use(request)
        task = recognizer.recognitionTask(with: request, resultHandler: Self.handler(self, generation))
    }

    // MARK: words

    private func heard(_ mine: Int, _ words: String?, done: Bool, ended: Bool, failed: Bool) {
        guard mine == generation else { return }
        if let words, !words.isEmpty {
            failures = 0
            take(words)
            guard mine == generation else { return }
        }
        if ended { closed = true }
        guard done || failed else { return }
        guard isListening else { finish(); return }
        // A request ends by itself (about a minute, or a long pause): keep its words and carry on with a new one.
        keep()
        // One that ran for a while and heard nothing has not failed.
        let quick = failed && Date().timeIntervalSince(asked) < 3
        if quick { failures += 1 }
        if failures > 3 {
            fail("Dictation stopped. Check Dictation in Settings > General > Keyboard")
        } else if quick {
            // Tried again at once, all the tries were gone in the moment the recogniser needs after the one before.
            feed.use(nil)
            let wait = 0.3 * Double(failures)
            Task { [weak self] in
                try? await Task.sleep(for: .seconds(wait))
                guard let self, mine == self.generation, self.isListening else { return }
                self.newRequest()
            }
        } else {
            newRequest()
        }
    }

    private func take(_ words: String) {
        // After a pause the recogniser may start its text over: keep what it had said.
        if closed && !Self.continues(current, words) { keep() }
        closed = false
        let changed = words != current
        current = words
        write()
        if changed && isListening { waitForSilence() }
    }

    private func keep() {
        kept = Self.joined(kept, current)
        current = ""
        closed = false
    }

    private func write() {
        guard let text else { return }
        guard text.wrappedValue == written else { cancel(); return }
        written = Self.joined(before, Self.joined(kept, current))
        text.wrappedValue = written
    }

    private static func joined(_ first: String, _ second: String) -> String {
        if first.isEmpty { return second }
        if second.isEmpty { return first }
        if first.last?.isWhitespace == true { return first + second }
        return first + " " + second
    }

    /// Whether `new` is the same stretch of speech as `old`, only longer or corrected.
    private static func continues(_ old: String, _ new: String) -> Bool {
        let a = old.lowercased().filter { $0.isLetter || $0.isNumber }
        let b = new.lowercased().filter { $0.isLetter || $0.isNumber }
        return b.count >= a.count && b.hasPrefix(String(a.prefix(12)))
    }

    // MARK: ending

    /// Stops by itself once nothing new has been said for a while (longer before the first word).
    private func waitForSilence() {
        silence?.cancel()
        let seconds = kept.isEmpty && current.isEmpty ? first : then
        silence = Task { [weak self] in
            try? await Task.sleep(for: .seconds(seconds))
            if !Task.isCancelled { self?.stop() }
        }
    }

    private func fail(_ line: String) {
        let say = notice
        cancel()
        say?(line)
    }

    /// Gives the audio back, so songs and videos play as before.
    private func closeMicrophone() {
        isListening = false
        silence?.cancel()
        silence = nil
        watching?.cancel()
        watching = nil
        for observer in observers { NotificationCenter.default.removeObserver(observer) }
        observers = []
        if let engine {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        engine = nil
        guard holdsAudio else { return }
        holdsAudio = false
        AudioFocus.release()
        if pausedSong { SongPlayer.shared.resume() }
        pausedSong = false
    }

    private func observe() {
        let center = NotificationCenter.default
        observers = [
            center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
                let type = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt
                guard type == AVAudioSession.InterruptionType.began.rawValue else { return }
                MainActor.assumeIsolated { self?.interrupted() }
            },
            center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.stop() }
            },
            center.addObserver(forName: .AVAudioEngineConfigurationChange, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.routeChanged() }
            },
        ]
    }

    private func interrupted() {
        pausedSong = false              // a call: the song stays paused
        stop()
    }

    /// Headphones connected or taken out: the engine stops itself, so open the microphone again.
    private func routeChanged() {
        guard isListening, let old = engine, !old.isRunning else { return }
        reopen()
    }

    // MARK: off the main actor

    // Made outside the main actor on purpose: the system calls these from its own threads.

    nonisolated private static func askSpeech() async -> Bool {
        await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { status in
                continuation.resume(returning: status == .authorized)
            }
        }
    }

    nonisolated private static func tap(_ node: AVAudioInputNode, format: AVAudioFormat, into feed: AudioFeed) {
        node.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            feed.append(buffer)
        }
    }

    nonisolated private static func handler(_ owner: Dictation, _ mine: Int)
        -> (SFSpeechRecognitionResult?, Error?) -> Void {
        { [weak owner] result, error in
            let words = result?.bestTranscription.formattedString
            let done = result?.isFinal ?? false
            let ended = result?.speechRecognitionMetadata != nil
            let failed = error != nil
            DispatchQueue.main.async { [weak owner] in
                MainActor.assumeIsolated {
                    owner?.heard(mine, words, done: done, ended: ended, failed: failed)
                }
            }
        }
    }
}

/// The request the microphone's sound goes to, shared with the audio thread.
private final class AudioFeed: @unchecked Sendable {
    private let lock = NSLock()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var came = 0

    /// How many pieces of sound the microphone has given.
    var pieces: Int {
        lock.lock()
        defer { lock.unlock() }
        return came
    }

    func use(_ next: SFSpeechAudioBufferRecognitionRequest?) {
        lock.lock()
        defer { lock.unlock() }
        request = next
    }

    func append(_ buffer: AVAudioPCMBuffer) {
        lock.lock()
        defer { lock.unlock() }
        came += 1
        request?.append(buffer)
    }

    func end() {
        lock.lock()
        defer { lock.unlock() }
        request?.endAudio()
        request = nil
    }
}
