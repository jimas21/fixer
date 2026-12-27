import AVFoundation
import Combine
import MediaPlayer
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

/// 11-20: a music maker inside Make that develops a song from prompts, with genre selections, a dynamic song
/// length and full albums. Make's third kind. An idea, a sound (picked genres, moods,
/// voices, instruments, eras, tempo; artists it should sound like; a style line), lyrics (written for you, your
/// own, or none) and a length (Auto or chosen) go to the computer; its chat model writes the song and ACE-Step sings
/// it. An album is a theme and a number of tracks: a tracklist with one shared sound and a cover, each track sent as
/// it is done. A recording (a file, one of your songs, or a link to your own on YouTube / SoundCloud) can be the
/// starting point: ACE-Step's cover mode re-performs it in the new sound. Songs stay in the app's own folder.

// MARK: - Model

struct ArtistPick: Codable, Hashable, Identifiable {
    var id: String
    var name: String
    var genres: [String] = []
    var detail: String?
}

struct SongItem: Codable, Identifiable, Hashable {
    var id = UUID()
    var title: String
    var idea: String
    var tags: String
    var lyrics: String
    var seconds: Int
    var made = Date()
    var file: String
    var album: String?
    var albumTitle: String?
    var track: Int?
    var bpm: Int?
    var key: String?
    var language: String?
    var seed: Int?
    var art: String?
    var mode: String?                  // the key of the mode it was made in; nil = older than that: Default's

    /// The key of its artwork file (cover-<key>.png): an album's id for album tracks, else its own.
    var artKey: String { album ?? art ?? id.uuidString }

    var displayTitle: String { title.isEmpty ? (idea.isEmpty ? "Song" : String(idea.prefix(40))) : title }
    var instrumental: Bool { lyrics.isEmpty || lyrics == "[Instrumental]" }
}

/// What the song form holds, in memory only (see fresh()).
struct SongDraft: Codable, Equatable {
    enum Lyrics: String, Codable, CaseIterable { case written, mine, none }
    var album = false
    var idea = ""
    var lyrics = ""
    var lyricMode = Lyrics.written
    var picks: [String: [String]] = [:]
    var style = ""
    var language = "en"
    var auto = true
    var seconds = 120
    var tracks = 6
    var artists: [ArtistPick] = []
    var link = ""
    var artwork = true                     // 11-20: paint artwork for a song as it is made (albums always get a cover)
    var explicitLyrics = false             // 11-20: swearing allowed (and adult themes while 18+ is on); saved
    var keep = "balanced"                  // 11-20: how close a song stays to its recording: loose, balanced, close

    /// 11-20: a full close of the app clears every field but keeps the produced material:
    /// the form lives in memory only. It survives switching apps; a full close starts it empty. The one saved choice
    /// is "Make artwork" (a preference, not a prompt). Anything an older build saved is dropped.
    static func fresh() -> SongDraft {
        UserDefaults.standard.removeObject(forKey: "song.draft")
        var d = SongDraft()
        d.artwork = UserDefaults.standard.object(forKey: "song.artwork") as? Bool ?? true
        d.explicitLyrics = UserDefaults.standard.bool(forKey: "song.explicitLyrics")
        return d
    }

    /// The picked sound as style tags, then the typed style line.
    var tags: String {
        let picked = SongPicks.groups.flatMap { g in (picks[g.id] ?? []).map { $0.lowercased() } }
        return (picked + [style.trimmingCharacters(in: .whitespacesAndNewlines)]).filter { !$0.isEmpty }
            .joined(separator: ", ")
    }
}

/// A recording to start from (cover mode).
struct SongReference: Equatable {
    var name: String
    var data: Data
    var ext: String
    var seconds: Int?
}

/// The sound pick groups (static on the phone so the form opens instantly).
enum SongPicks {
    struct Group: Identifiable, Hashable { let id: String; let title: String; let options: [String] }
    static let groups: [Group] = [
        Group(id: "genre", title: "Genre", options: [
            "Pop", "Rock", "Indie", "Alternative", "Hip hop", "Trap", "R&B", "Soul", "Funk", "Jazz", "Blues",
            "Country", "Folk", "Acoustic", "Singer-songwriter", "Electronic", "House", "Techno", "Drum and bass",
            "Dubstep", "EDM", "Synthwave", "Lo-fi", "Ambient", "Classical", "Cinematic", "Orchestral", "Metal",
            "Punk", "Grunge", "Emo", "Reggae", "Ska", "Latin", "Reggaeton", "Salsa", "Bossa nova", "K-pop", "J-pop",
            "Afrobeats", "Gospel", "Disco", "Musical theatre", "Chiptune", "Bluegrass", "Shoegaze", "Hyperpop",
        ]),
        Group(id: "mood", title: "Mood", options: [
            "Happy", "Upbeat", "Energetic", "Chill", "Dreamy", "Romantic", "Sensual", "Sad", "Melancholic", "Dark",
            "Angry", "Epic", "Hopeful", "Nostalgic", "Playful", "Mysterious", "Triumphant", "Peaceful", "Haunting",
        ]),
        Group(id: "voice", title: "Voice", options: [
            "Female vocal", "Male vocal", "Duet", "Choir", "Rap", "Soft breathy vocal", "Powerful belting",
            "Raspy vocal", "Falsetto", "Deep baritone", "Auto-tuned vocal", "Spoken word", "Harmonies", "Whispered",
        ]),
        Group(id: "instruments", title: "Instruments", options: [
            "Acoustic guitar", "Electric guitar", "Piano", "Synth", "808 bass", "Bass guitar", "Strings", "Brass",
            "Saxophone", "Violin", "Cello", "Live drums", "Drum machine", "Banjo", "Organ", "Harp", "Flute",
            "Ukulele", "Steel guitar", "Choir pads",
        ]),
        Group(id: "era", title: "Era", options: ["50s", "60s", "70s", "80s", "90s", "2000s", "2010s", "Modern"]),
        Group(id: "tempo", title: "Tempo", options: ["Slow", "Mid-tempo", "Fast", "Half-time", "Building"]),
        Group(id: "production", title: "Production", options: [
            "Polished", "Lo-fi", "Live band", "Stripped back", "Wall of sound", "Vinyl crackle", "Reverb-heavy",
            "Radio-ready", "Bedroom pop", "Big room",
        ]),
    ]
    static let languages: [(String, String)] = [
        ("en", "English"), ("es", "Spanish"), ("fr", "French"), ("de", "German"), ("it", "Italian"),
        ("pt", "Portuguese"), ("nl", "Dutch"), ("sv", "Swedish"), ("pl", "Polish"), ("ru", "Russian"),
        ("uk", "Ukrainian"), ("tr", "Turkish"), ("ar", "Arabic"), ("hi", "Hindi"), ("ja", "Japanese"),
        ("ko", "Korean"), ("zh", "Chinese"), ("yue", "Cantonese"), ("vi", "Vietnamese"), ("th", "Thai"),
        ("id", "Indonesian"), ("tl", "Tagalog"),
    ]
}

/// Artist look-up on MusicBrainz (free, no account): name, a line about who they are, and their top genres.
enum MusicBrainz {
    static func search(_ query: String) async throws -> [ArtistPick] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard q.count >= 2 else { return [] }
        var c = URLComponents(string: "https://musicbrainz.org/ws/2/artist")!
        // MusicBrainz reads the query as Lucene: a name like AC/DC or an open bracket is a parse error unless escaped.
        let special = Set("+-&|!(){}[]^\"~*?:\\/")
        let escaped = q.map { special.contains($0) ? "\\\($0)" : String($0) }.joined()
        c.queryItems = [URLQueryItem(name: "query", value: escaped), URLQueryItem(name: "fmt", value: "json"),
                        URLQueryItem(name: "limit", value: "8")]
        guard let url = c.url else { return [] }
        let data: Data
        await Desktop.shared.askVPN()
        if RemoteConfig.vpnOn {             // the computer asks, through the VPN
            data = try await Desktop.shared.webLookup(what: "artists", query: c.queryItems ?? [])
        } else {
            var r = URLRequest(url: url)
            r.timeoutInterval = 8
            r.setValue("Fixer/1.0 (private iPhone app)", forHTTPHeaderField: "User-Agent")
            let (got, response) = try await URLSession.shared.data(for: r)
            if let http = response as? HTTPURLResponse, http.statusCode != 200 { throw URLError(.badServerResponse) }
            data = got
        }
        guard let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              let list = obj["artists"] as? [[String: Any]] else { return [] }
        return list.compactMap { a in
            guard let id = a["id"] as? String, let name = a["name"] as? String else { return nil }
            let tags = ((a["tags"] as? [[String: Any]]) ?? [])
                .sorted { ($0["count"] as? Int ?? 0) > ($1["count"] as? Int ?? 0) }
                .compactMap { $0["name"] as? String }
            let bits = [a["disambiguation"] as? String, a["country"] as? String, a["type"] as? String]
                .compactMap { $0 }.filter { !$0.isEmpty }
            return ArtistPick(id: id, name: name, genres: Array(tags.prefix(5)),
                              detail: bits.isEmpty ? nil : bits.joined(separator: " · "))
        }
    }
}

// MARK: - Store

@MainActor
final class SongStore: ObservableObject {
    static let shared = SongStore()

    /// The current mode's songs, newest first. None while the list is locked.
    @Published private(set) var songs: [SongItem] = []
    private var every: [SongItem] = [] { didSet { showSongs() } }       // every mode's
    @Published private(set) var status: String?
    @Published private(set) var progress: Double = 0
    @Published var note: String?
    @Published private(set) var albumPlan: (title: String, titles: [String])?
    /// Each mode's running job and what it says: it shows only there, and only there is it replaced or stopped.
    private struct Live {
        var token: UUID
        var job: Task<Void, Never>?
        var status: String?
        var progress = 0.0
        var plan: (title: String, titles: [String])?
    }
    private var lives: [String: Live] = [:] { didSet { showLive() } }
    private var room = Modes.defaultRoom                                 // the mode on screen
    private var drafts: [String: SongDraft] = [:]                        // the other modes' forms
    private var moves: AnyCancellable?
    @Published var draft = SongDraft.fresh() {
        didSet {
            if draft.artwork != oldValue.artwork { UserDefaults.standard.set(draft.artwork, forKey: "song.artwork") }
            if draft.explicitLyrics != oldValue.explicitLyrics {
                UserDefaults.standard.set(draft.explicitLyrics, forKey: "song.explicitLyrics")
            }
        }
    }
    @Published var writing = false
    /// True while the saved list exists but can't be read yet (sealed, and the Library hasn't been unlocked this run).
    @Published private(set) var locked = false { didSet { showSongs() } }
    /// True once the saved list has been read (or there is none). Until then `save()` refuses to write: the list is one
    /// file rewritten from `songs`, so writing it before it is read would replace every saved song with this run's few.
    private var indexLoaded = false
    private var unlockWatch: AnyCancellable?
    private var sealing: Task<Void, Never>?                     // upgrading an older build's plain files, one at a time
    private var artJobs: [String: Task<Void, Never>] = [:]      // artwork being painted, by key (Clear everything cancels them)

    var running: Bool { status != nil }

    static var folder: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = base.appendingPathComponent("Songs", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }
    private static var index: URL { folder.appendingPathComponent("songs.json") }

    private init() {
        room = Modes.shared.room
        moves = Modes.shared.moved.sink { [weak self] next in self?.enter(next) }
        reload()
        // The Library opening (Face ID or passcode) is what makes a sealed list readable.
        unlockWatch = LibraryStore.shared.$state.sink { [weak self] state in
            guard state == .unlocked else { return }
            Task { @MainActor in self?.reload() }          // after the state has changed, with the keys already in place
        }
    }

    // MARK: the mode wall

    private func showSongs() { songs = locked ? [] : every.filter { Modes.belongs($0.mode, to: room) } }

    private func showLive() {
        let mine = lives[room]
        status = mine?.status
        progress = mine?.progress ?? 0
        albumPlan = mine?.plan
    }

    private func enter(_ next: String) {
        guard next != room else { return }
        SongPlayer.shared.stop()                         // its Stop is in the list it leaves
        drafts[room] = draft
        room = next
        note = nil
        var d = drafts.removeValue(forKey: next) ?? SongDraft.fresh()
        d.artwork = draft.artwork                        // two saved switches, not words
        d.explicitLyrics = draft.explicitLyrics
        draft = d
        showSongs()
        showLive()
    }

    /// Fixer locked: the list, its covers and the keys leave memory (what is playing goes on).
    func lock() {
        SealedFiles.forgetKept(under: Self.folder, except: SongPlayer.shared.files)
        every = []
        covers.removeAllObjects()
        indexLoaded = false
        reload()                                         // finds the list shut, or finds there is none
    }

    /// The songs on disk, every mode's, by their names alone (known while locked).
    static var count: Int {
        ((try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? [])
            .filter { $0.pathExtension == "mp3" }.count
    }

    /// Erase Everything: what is typed in every mode goes.
    func clearForms() {
        drafts = [:]
        draft = SongDraft.fresh()
    }

    // MARK: the saved list (sealed)

    /// The saved list: [] when there is none yet, nil when it is there but can't be read now (sealed and shut).
    private func readIndex() -> [SongItem]? {
        let fm = FileManager.default
        guard fm.fileExists(atPath: Self.index.path) else { return [] }
        guard let d = SealedFiles.read(Self.index) else { return nil }
        if let list = try? JSONDecoder().decode([SongItem].self, from: d) { return list }
        // Readable but not a song list: set it aside rather than write over it.
        let aside = Self.folder.appendingPathComponent("songs-damaged-\(Int(Date().timeIntervalSince1970)).json")
        try? fm.moveItem(at: Self.index, to: aside)
        return fm.fileExists(atPath: Self.index.path) ? nil : []
    }

    /// Reads the saved list when it can be read, folds in songs made while it couldn't, and picks up side files left
    /// by an earlier run. Called at launch and every time the Library opens. Never writes the list before it is read.
    func reload() {
        if !indexLoaded {
            let fm = FileManager.default
            let legacy = fm.fileExists(atPath: Self.index.path) && !SealedFiles.isSealed(Self.index)
            guard let stored = readIndex() else { locked = true; return }
            let known = Set(stored.map(\.id))
            let fresh = every.filter { !known.contains($0.id) }          // made this run while the list was shut
            let alive = stored.filter { fm.fileExists(atPath: url(of: $0).path) }
            every = fresh + alive
            indexLoaded = true
            locked = false
            artVersion += 1
            if legacy || !fresh.isEmpty { save() }                       // seals an older build's plain list at once
            SealedFiles.keep(Self.index)
            let folder = Self.folder
            Task.detached(priority: .utility) { SealedFiles.keep(folder: folder) }   // files stay readable after a re-lock
            sealOlderFiles()
        }
        mergePending()
    }

    /// An older build left every file in the clear: seal each one (this run keeps their keys, so they keep playing).
    /// Never deletes. Runs on the main actor one file at a time, so it can't race a save, a delete or a new cover.
    private func sealOlderFiles() {
        let urls = (try? FileManager.default.contentsOfDirectory(at: Self.folder, includingPropertiesForKeys: nil)) ?? []
        guard urls.contains(where: { !SealedFiles.isSealed($0) }) else { return }
        sealing?.cancel()
        sealing = Task(priority: .utility) {
            for u in urls {
                if Task.isCancelled { return }
                if FileManager.default.fileExists(atPath: u.path), !SealedFiles.isSealed(u) {
                    SealedFiles.seal(inPlace: u, keepKey: true)
                }
                await Task.yield()
            }
        }
    }

    /// Songs made while the list was shut each sit in their own sealed `pending-<id>.json`. Once the list is loaded
    /// they join it, the list is saved, and only then are the side files deleted.
    private func mergePending() {
        guard indexLoaded else { return }
        let fm = FileManager.default
        var read: [URL] = []
        var added: [SongItem] = []
        for u in (try? fm.contentsOfDirectory(at: Self.folder, includingPropertiesForKeys: nil)) ?? []
        where u.lastPathComponent.hasPrefix("pending-") && u.pathExtension == "json" {
            guard let d = SealedFiles.read(u), let s = try? JSONDecoder().decode(SongItem.self, from: d) else { continue }
            read.append(u)
            if !every.contains(where: { $0.id == s.id }), fm.fileExists(atPath: url(of: s).path) { added.append(s) }
        }
        guard !read.isEmpty else { return }
        if !added.isEmpty { every = (every + added).sorted { $0.made > $1.made } }   // newest first, as ever
        guard save() else { return }                                     // keep the side files until the list has them
        for u in read { try? fm.removeItem(at: u); SealedFiles.forget(u) }
    }

    private func pendingURL(_ s: SongItem) -> URL { Self.folder.appendingPathComponent("pending-\(s.id.uuidString).json") }

    func url(of s: SongItem) -> URL { Self.folder.appendingPathComponent(s.file) }
    func coverURL(_ key: String) -> URL { Self.folder.appendingPathComponent("cover-\(key).png") }
    /// The song's audio, or nil when it can't be read now.
    func audio(of s: SongItem) -> Data? { SealedFiles.read(url(of: s)) }
    /// Decoded covers, by key and artVersion: the list asks for every cover on each redraw (a song plays 4 times a second).
    private let covers = NSCache<NSString, UIImage>()
    func cover(_ key: String) -> UIImage? {
        guard artVersion >= 0 else { return nil }
        let k = "\(key)|\(artVersion)" as NSString
        if let hit = covers.object(forKey: k) { return hit }
        guard let d = SealedFiles.read(coverURL(key)), let img = UIImage(data: d) else { return nil }
        covers.setObject(img, forKey: k)
        return img
    }
    /// Bumped whenever a cover file changes, so the list redraws its pictures.
    @Published private(set) var artVersion = 0
    /// Bumped by deleteAll(), so the screen can drop what it holds in memory (a loaded recording).
    @Published private(set) var erased = 0
    /// Artwork being painted on the computer, by key.
    @Published private(set) var painting: Set<String> = []

    func setArt(_ key: String, png: Data) {
        SealedFiles.write(png, to: coverURL(key))
        artVersion += 1
    }

    /// A photo from the library as the artwork: square-cropped to 1024.
    func setArt(_ key: String, image: UIImage) {
        let side = min(image.size.width, image.size.height)
        guard side > 0 else { return }
        let target = CGSize(width: 1024, height: 1024)
        let out = UIGraphicsImageRenderer(size: target).image { _ in
            let scale = 1024 / side
            let w = image.size.width * scale, h = image.size.height * scale
            image.draw(in: CGRect(x: (1024 - w) / 2, y: (1024 - h) / 2, width: w, height: h))
        }
        if let d = out.jpegData(compressionQuality: 0.9) { setArt(key, png: d) }
    }

    func removeArt(_ key: String) {
        try? FileManager.default.removeItem(at: coverURL(key))
        SealedFiles.forget(coverURL(key))
        artVersion += 1
    }

    /// Paints new artwork on the computer for a song or an album (its own job: it never stops a song being made).
    func paintArt(key: String, title: String, tags: String, lyrics: String, idea: String, wish: String) {
        guard !painting.contains(key) else { return }
        painting.insert(key)
        let p: [String: Any] = ["art_id": key, "title": title, "tags": tags, "lyrics": String(lyrics.prefix(1500)),
                                "idea": idea, "prompt": wish, "label": "Artwork: " + (title.isEmpty ? "song" : title)]
        let home = Modes.shared.current
        artJobs[key] = Task {
            do {
                try await Desktop.shared.music("artwork", p, mode: home, slot: "make:art:" + key) { [weak self] f in
                    // painting no longer holds the key once Clear everything has cancelled it: a late cover is dropped.
                    guard let self, self.painting.contains(key) else { return }
                    if f["t"] as? String == "cover" { self.handle(f, idea: idea, mode: home.room) }
                }
            } catch is CancellationError {
            } catch {
                if painting.contains(key), home.room == room {
                    note = (error as? LocalizedError)?.errorDescription ?? "The artwork couldn't be painted."
                }
            }
            if !Task.isCancelled { painting.remove(key); artJobs[key] = nil }
        }
    }

    /// The only place that writes songs.json. Refuses until the saved list has been read (see `indexLoaded`).
    @discardableResult
    private func save() -> Bool {
        guard indexLoaded, let d = try? JSONEncoder().encode(every) else { return false }
        return SealedFiles.write(d, to: Self.index)
    }

    /// Songs and albums for the list, newest first; an album's tracks in running order.
    enum Entry: Identifiable {
        case song(SongItem)
        case album(id: String, title: String, tracks: [SongItem])
        var id: String {
            switch self {
            case .song(let s): return s.id.uuidString
            case .album(let id, _, _): return "album:" + id
            }
        }
    }
    var entries: [Entry] {
        var out: [Entry] = []
        var seen = Set<String>()
        for s in songs {
            if let a = s.album {
                guard !seen.contains(a) else { continue }
                seen.insert(a)
                let tracks = songs.filter { $0.album == a }.sorted { ($0.track ?? 0) < ($1.track ?? 0) }
                out.append(.album(id: a, title: s.albumTitle ?? "Album", tracks: tracks))
            } else {
                out.append(.song(s))
            }
        }
        return out
    }

    // MARK: making

    private func payload(_ d: SongDraft, ref: SongReference?) -> [String: Any] {
        var p: [String: Any] = ["prompt": d.idea.trimmingCharacters(in: .whitespacesAndNewlines),
                                "tags": d.tags, "language": d.language, "seconds": d.auto ? 0 : d.seconds,
                                "instrumental": d.lyricMode == .none,
                                "artists": d.artists.map { ["name": $0.name, "genres": $0.genres] },
                                "artwork": !d.album && d.artwork,
                                "explicit_lyrics": d.explicitLyrics]
        if !d.album, d.lyricMode == .mine { p["lyrics"] = d.lyrics.trimmingCharacters(in: .whitespacesAndNewlines) }
        if d.album {
            p["tracks"] = d.tracks
        } else if let ref {
            p["reference"] = ref.data.base64EncodedString()
            p["reference_ext"] = ref.ext
            p["reference_keep"] = d.keep
            refUse(d, into: &p)
            if let s = ref.seconds { p["reference_seconds"] = s }
        } else {
            let link = d.link.trimmingCharacters(in: .whitespacesAndNewlines)
            if !link.isEmpty { p["reference_url"] = link; p["reference_keep"] = d.keep; refUse(d, into: &p) }
        }
        let label = d.idea.isEmpty ? (d.album ? "Album" : "Song") : d.idea
        p["label"] = String(label.prefix(60))
        return p
    }

    /// 11-20: "Match its voice" is a two-pass song: sung from the lyrics first, then re-voiced from the recording.
    private func refUse(_ d: SongDraft, into p: inout [String: Any]) {
        p["reference_match"] = "start"
    }

    func make(_ d: SongDraft, ref: SongReference?) {
        run(d.album ? "album" : "song", payload(d, ref: ref), idea: d.idea)
    }

    /// The same song again with a new performance: no writing, same style, lyrics, length, tempo and key.
    func anotherTake(_ s: SongItem) {
        var p: [String: Any] = ["prompt": s.idea, "tags": s.tags, "lyrics": s.lyrics, "write": false,
                                "seconds": s.seconds, "title": s.title, "instrumental": s.instrumental,
                                "label": "Another take: " + s.displayTitle]
        if let b = s.bpm { p["bpm"] = b }
        if let k = s.key { p["key"] = k }
        if let l = s.language { p["language"] = l }
        p["explicit_lyrics"] = draft.explicitLyrics
        run("song", p, idea: s.idea)
    }

    private func run(_ op: String, _ p: [String: Any], idea: String) {
        let t = UUID()
        note = nil
        let home = Modes.shared.current
        lives[home.room]?.job?.cancel()
        lives[home.room] = Live(token: t, status: "Sending to your computer…")
        let work: Task<Void, Never> = Task {
            do {
                try await Desktop.shared.music(op, p, mode: home, slot: MakeSlot.of("song", home.room)) { [weak self] f in
                    guard let self, self.lives[home.room]?.token == t else { return }
                    self.handle(f, idea: idea, mode: home.room)
                }
            } catch is CancellationError {
            } catch {
                if lives[home.room]?.token == t, home.room == room, !Task.isCancelled {
                    note = (error as? LocalizedError)?.errorDescription ?? "That didn't work. Try again."
                }
            }
            if lives[home.room]?.token == t { lives[home.room] = nil }
        }
        lives[home.room]?.job = work
    }

    private func handle(_ f: [String: Any], idea: String, mode: String) {
        switch f["t"] as? String {
        case "status": if let v = f["v"] as? String { lives[mode]?.status = v }
        case "progress": if let v = f["v"] as? Double { lives[mode]?.progress = v }
        case "note": if mode == room { note = f["v"] as? String }
        case "album":
            lives[mode]?.plan = (title: f["album_title"] as? String ?? "Album", titles: f["titles"] as? [String] ?? [])
        case "cover":
            if let key = (f["album_id"] as? String) ?? (f["art_id"] as? String), let b64 = f["v"] as? String,
               let d = Data(base64Encoded: b64) {
                setArt(key, png: d)
            }
        case "audio":
            if let b64 = f["v"] as? String, let d = Data(base64Encoded: b64) { add(d, meta: f, idea: idea, mode: mode) }
        default: break
        }
    }

    /// The Stop on screen: this mode's song only.
    func cancel() {
        lives[room]?.job?.cancel()
        lives[room] = nil
        Desktop.shared.cancel(slot: MakeSlot.of("song", room))
    }

    /// Clearing: every mode's.
    func cancelAll() {
        let rooms = Set(lives.keys).union(Modes.shared.list.map(\.room)).union([room])
        for run in lives.values { run.job?.cancel() }
        lives = [:]
        for r in rooms { Desktop.shared.cancel(slot: MakeSlot.of("song", r)) }
    }

    /// "Write the lyrics first": fills the form with the computer's title, style and lyrics to read and change.
    func writeFirst() async {
        guard !writing else { return }
        let mine = room
        writing = true
        note = nil
        defer { writing = false }
        do {
            var p = payload(draft, ref: nil)
            p["reference_url"] = nil
            let plan = try await Desktop.shared.songWrite(p)
            guard mine == room else { return }           // another mode's form is shown now: nothing goes into it
            if let ly = plan["lyrics"] as? String, !ly.isEmpty, ly != "[Instrumental]" {
                draft.lyrics = ly
                draft.lyricMode = .mine
            }
            if let tags = plan["tags"] as? String, !tags.isEmpty { draft.style = tags; draft.picks = [:] }
            if let title = plan["title"] as? String, !title.isEmpty, draft.idea.isEmpty { draft.idea = title }
        } catch {
            if mine == room { note = (error as? LocalizedError)?.errorDescription ?? "Nothing was written. Try again." }
        }
    }

    /// A finished song: written to the app's folder and put first in the list.
    func add(_ data: Data, meta: [String: Any], idea: String, mode: String) {
        func int(_ k: String) -> Int? { (meta[k] as? NSNumber)?.intValue }
        let s = SongItem(title: meta["title"] as? String ?? "", idea: idea, tags: meta["tags"] as? String ?? "",
                         lyrics: meta["lyrics"] as? String ?? "", seconds: int("seconds") ?? 0,
                         file: UUID().uuidString + ".mp3", album: meta["album_id"] as? String,
                         albumTitle: meta["album_title"] as? String, track: int("track"), bpm: int("bpm"),
                         key: meta["key"] as? String, language: meta["language"] as? String, seed: int("seed"),
                         art: meta["art_id"] as? String, mode: mode)
        guard SealedFiles.write(data, to: url(of: s)) else {
            if mode == room { note = "The song couldn't be saved." }
            return
        }
        if indexLoaded {
            every.insert(s, at: 0)
            save()
        } else {
            // The saved list is sealed and unread: it must not be rewritten from this run's songs alone. The song gets
            // its own sealed side file instead, and joins the list when it can be read (`mergePending`).
            guard let d = try? JSONEncoder().encode(s), SealedFiles.write(d, to: pendingURL(s)) else {
                try? FileManager.default.removeItem(at: url(of: s))
                SealedFiles.forget(url(of: s))
                if mode == room { note = "The song couldn't be saved." }
                return
            }
            every.insert(s, at: 0)
        }
    }

    /// Finished while Fixer was closed: filed by JobInbox.
    func adopt(words: String, mode: String, frames: [[String: Any]]) {
        for f in frames where f["t"] as? String == "cover" || f["t"] as? String == "audio" {
            handle(f, idea: words, mode: mode)
        }
    }

    func delete(_ s: SongItem) { delete(Set([s.id])) }

    func deleteAlbum(_ id: String) { delete(Set(songs.filter { $0.album == id }.map(\.id))) }

    /// Many at once: the list is written once, and artwork goes with the last song that uses it. Returns how many went.
    @discardableResult
    func delete(_ ids: Set<UUID>) -> Int {
        guard indexLoaded else { note = "Unlock to see your songs first."; return 0 }     // the list is rewritten from `every`
        let out = every.filter { ids.contains($0.id) }
        guard !out.isEmpty else { return 0 }
        if let playing = SongPlayer.shared.playing, ids.contains(playing) { SongPlayer.shared.stop() }
        for s in out {
            try? FileManager.default.removeItem(at: url(of: s))
            SealedFiles.forget(url(of: s))
        }
        every.removeAll { ids.contains($0.id) }
        let kept = Set(every.map(\.artKey))
        for key in Set(out.map(\.artKey)) where !kept.contains(key) {
            if painting.remove(key) != nil {                       // artwork still being painted would recreate its cover
                artJobs[key]?.cancel()
                artJobs[key] = nil
                Desktop.shared.cancel(slot: "make:art:" + key)
            }
            try? FileManager.default.removeItem(at: coverURL(key))
            SealedFiles.forget(coverURL(key))
        }
        covers.removeAllObjects()
        save()
        return out.count
    }

    /// Erase everything with "songs too": every song, cover and the list.
    @discardableResult
    func deleteAll() -> Int {
        let n = Self.count
        SongPlayer.shared.stop()
        cancelAll()
        for (key, t) in artJobs {                              // artwork still being painted would recreate its cover
            t.cancel()
            Desktop.shared.cancel(slot: "make:art:" + key)
        }
        artJobs = [:]
        painting = []
        covers.removeAllObjects()
        sealing?.cancel(); sealing = nil
        try? FileManager.default.removeItem(at: Self.folder)    // removes files; needs nothing readable, so works while locked
        every = []
        if !FileManager.default.fileExists(atPath: Self.index.path) {
            indexLoaded = true                                 // nothing is left to protect: the next save starts a new list
            locked = false
        }
        clearForms()                                           // the typed idea, lyrics, link and artists
        erased += 1                                            // the screen drops its loaded recording
        return n
    }
}

/// 11-20 (the owner: opening Fixer silenced his music and podcasts; Fixer songs stopped when he left the app).
/// Fixer mixes with other apps' audio and never interrupts it, except while one of its own songs is playing; when
/// that stops, the other app is told it can carry on.
enum AudioFocus {
    /// The everyday setting (set at launch): mix with whatever else is playing, never take over.
    static func mix() {
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.ambient, mode: .default, options: [.mixWithOthers])
    }

    /// A song is playing: Fixer is the music now (keeps playing in the background and on the lock screen).
    static func take() {
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playback, mode: .default, options: [])
        try? s.setActive(true)
    }

    /// Fixer speaks; the music or podcast waits and goes on after `release`. A reply that reads itself follows the
    /// silent switch. One he asked for with a tap is heard anyway.
    static func speak(tapped: Bool) throws {
        let s = AVAudioSession.sharedInstance()
        if tapped {
            try s.setCategory(.playback, mode: .spokenAudio, options: [])
        } else {
            try s.setCategory(.soloAmbient, mode: .default, options: [])
        }
        try s.setActive(true)
    }

    /// Voice mode is open: the audio stays Fixer's between listening and speaking, so his music doesn't start and stop with
    /// every turn.
    private static var held = false

    static func hold(_ on: Bool) { held = on }

    /// Done: hand the audio back, so the music or podcast that was playing resumes.
    static func release() {
        guard !held else { return }
        try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
        mix()
    }
}

@MainActor
final class SongPlayer: NSObject, ObservableObject, AVAudioPlayerDelegate {
    static let shared = SongPlayer()
    @Published private(set) var playing: UUID?
    @Published private(set) var paused = false
    @Published var position: Double = 0
    private var player: AVAudioPlayer?
    private var timer: Timer?
    private var queue: [SongItem] = []
    private var played: [SongItem] = []                       // for "previous track"
    private var current: SongItem?
    private var commandsReady = false

    /// What is playing, what comes next and what came before: the music goes on while Fixer is locked.
    var files: [URL] {
        ([current].compactMap { $0 } + queue + played)
            .flatMap { [SongStore.shared.url(of: $0), SongStore.shared.coverURL($0.artKey)] }
    }

    func toggle(_ s: SongItem) {
        if playing == s.id { if paused { resume() } else { stop() }; return }
        play([s])
    }

    /// Plays the songs one after another (an album's Play all).
    func play(_ list: [SongItem]) {
        Speaker.shared.stop()
        stop(release: false)
        queue = list
        played = []
        next()
    }

    private func next() {
        guard !queue.isEmpty else { stop(); return }
        if let c = current { played.append(c) }
        start(queue.removeFirst())
    }

    private func previous() {
        if let p = player, p.currentTime > 3 { p.currentTime = 0; updateNowPlaying(); return }
        guard let last = played.popLast() else { player?.currentTime = 0; return }
        if let c = current { queue.insert(c, at: 0) }
        start(last)
    }

    private func start(_ s: SongItem) {
        player?.stop()
        AudioFocus.take()
        setUpCommands()
        guard let data = SongStore.shared.audio(of: s), let p = try? AVAudioPlayer(data: data) else {
            if SealedFiles.isLocked(SongStore.shared.url(of: s)) {          // shut since the list was read: ask again
                SongStore.shared.note = "Unlock to play your songs."
                Task { await LibraryStore.shared.unlock() }
            }
            current = nil; next(); return
        }
        p.delegate = self
        p.play()
        player = p
        current = s
        playing = s.id
        paused = false
        position = 0
        updateNowPlaying()
        if timer == nil {
            timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
                Task { @MainActor in
                    guard let self, let p = self.player, p.duration > 0 else { return }
                    self.position = p.currentTime / p.duration
                }
            }
        }
    }

    func pause() {
        guard let p = player, !paused else { return }
        p.pause()
        paused = true
        updateNowPlaying()
    }

    func resume() {
        guard let p = player, paused else { return }
        AudioFocus.take()
        p.play()
        paused = false
        updateNowPlaying()
    }

    func stop() { stop(release: true) }

    private func stop(release: Bool) {
        let wasPlaying = player != nil
        queue = []
        played = []
        current = nil
        player?.stop(); player = nil
        timer?.invalidate(); timer = nil
        playing = nil; paused = false; position = 0
        MPNowPlayingInfoCenter.default().nowPlayingInfo = nil
        if release && wasPlaying { AudioFocus.release() }
    }

    // MARK: lock screen and Control Center

    private func updateNowPlaying() {
        guard let s = current, let p = player else { return }
        // A sealed mode's song shows no name and no picture outside Fixer; no song shows the words of its idea there.
        let plain = Modes.belongs(s.mode, to: Modes.defaultRoom)
        var info: [String: Any] = [
            MPMediaItemPropertyTitle: plain && !s.title.isEmpty ? s.title : "Song",
            MPMediaItemPropertyArtist: "Fixer",
            MPMediaItemPropertyPlaybackDuration: p.duration,
            MPNowPlayingInfoPropertyElapsedPlaybackTime: p.currentTime,
            MPNowPlayingInfoPropertyPlaybackRate: paused ? 0.0 : 1.0,
        ]
        if plain {
            if let a = s.albumTitle { info[MPMediaItemPropertyAlbumTitle] = a }
            if let n = s.track { info[MPMediaItemPropertyAlbumTrackNumber] = n }
            if let img = SongStore.shared.cover(s.artKey) {
                info[MPMediaItemPropertyArtwork] = MPMediaItemArtwork(boundsSize: img.size) { _ in img }
            }
        }
        MPNowPlayingInfoCenter.default().nowPlayingInfo = info
    }

    private func setUpCommands() {
        guard !commandsReady else { return }
        commandsReady = true
        let c = MPRemoteCommandCenter.shared()
        c.playCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { self?.resume() }
            return .success
        }
        c.pauseCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { self?.pause() }
            return .success
        }
        c.togglePlayPauseCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { if self?.paused == true { self?.resume() } else { self?.pause() } }
            return .success
        }
        c.nextTrackCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { self?.next() }
            return .success
        }
        c.previousTrackCommand.addTarget { [weak self] _ in
            MainActor.assumeIsolated { self?.previous() }
            return .success
        }
        c.changePlaybackPositionCommand.addTarget { [weak self] e in
            guard let e = e as? MPChangePlaybackPositionCommandEvent else { return .commandFailed }
            MainActor.assumeIsolated {
                self?.player?.currentTime = e.positionTime
                self?.updateNowPlaying()
            }
            return .success
        }
    }

    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        Task { @MainActor in self.next() }
    }
}

/// A song for the share sheet. The file on disk is sealed, so it is decrypted into a temporary copy only when it is
/// actually shared (the copy is removed on lock, at launch and by Clear everything).
struct SongShare: Transferable {
    let url: URL
    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(exportedContentType: .mp3) { item in
            guard let copy = SealedFiles.tempCopy(of: item.url) else { throw CocoaError(.fileReadNoPermission) }
            return SentTransferredFile(copy)
        }
    }
}

/// MARK: - Screen

/// Make's Song part: New Song, New Album and the saved Songs. The header above it is Make's own; this view owns the
/// scroll under it and the Make Song button.
struct SongMakerView: View {
    private enum SongPage: Hashable { case song, album, songs }

    @ObservedObject private var store = SongStore.shared
    @ObservedObject private var desktop = Desktop.shared
    @EnvironmentObject private var router: AppRouter
    @State private var page = SongPage.song
    @State private var pickGroup: SongPicks.Group?
    @State private var artistQuery = ""
    @State private var artistHits: [ArtistPick] = []
    @State private var artistNote: String?
    @State private var reference: SongReference?
    @State private var importing = false
    @State private var songQuery = ""
    @FocusState private var focus: Bool

    private var d: Binding<SongDraft> { $store.draft }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Space.compact) {
                chips
                pageBody
            }
            .padding(.horizontal, Space.page)
            .padding(.top, 4)
            .padding(.bottom, 16)
            .containerRelativeFrame(.horizontal)
            .clipped()
        }
        .scrollDismissesKeyboard(.interactively)
        .scrollIndicators(.hidden)
        .scrollBounceBehavior(.basedOnSize, axes: .horizontal)
        .safeAreaInset(edge: .top, spacing: 0) {
            Color.clear.frame(height: 0).fxToast(toast)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { dock }
        .sheet(item: $pickGroup) { g in
            QuickPickSheet(title: g.title,
                           options: g.options.map { PickOption(id: $0, label: $0, asset: nil, explicit: false) },
                           isOn: { (store.draft.picks[g.id] ?? []).contains($0) },
                           toggle: { togglePick(g.id, $0) })
        }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.audio]) { result in
            if case .success(let url) = result { Task { await loadReference(url) } }
        }
        .task(id: artistQuery) { await searchArtists() }
        .task { if store.locked { await LibraryStore.shared.unlock(automatic: true) } }   // once, when Song appears
        .onChange(of: store.erased) { _, _ in reference = nil; artistQuery = ""; artistHits = []; artistNote = nil }
        .onAppear {
            if page != .songs { page = store.draft.album ? .album : .song }
            takeRequest()
        }
        .onChange(of: router.songRequest) { _, _ in takeRequest() }
    }

    /// What the last run had to say, as one line under the header.
    private var toast: Binding<FxToast?> {
        Binding(get: { store.note.map { FxToast($0) } }, set: { if $0 == nil { store.note = nil } })
    }

    private var chips: some View {
        FxChipRow {
            FxChip("New Song", on: page == .song) { show(.song) }
            FxChip("New Album", on: page == .album) { show(.album) }
            FxChip("Songs", on: page == .songs, count: store.locked ? nil : store.songs.count) { show(.songs) }
        }
    }

    private func show(_ next: SongPage) {
        focus = false
        page = next
        if next != .songs { store.draft.album = next == .album }
    }

    @ViewBuilder private var pageBody: some View {
        switch page {
        case .song: songForm
        case .album: albumForm
        case .songs: songsPage
        }
    }

    // MARK: form

    private var songForm: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            ideaBox("Describe the song")
            artistsSection
            soundSection
            lyricsSection
            referenceSection
            lastGroup(artwork: true)
        }
    }

    private var albumForm: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            ideaBox("Describe the album")
            artistsSection
            soundSection
            albumOptions
            lastGroup(artwork: false)
        }
    }

    private func ideaBox(_ prompt: String) -> some View {
        FxBox {
            TextField(prompt, text: d.idea, prompt: Text(prompt).foregroundStyle(Fx.text4), axis: .vertical)
                .lineLimit(2...6)
                .focused($focus)
                .font(FxFont.body)
                .foregroundStyle(Fx.text)
                .tint(Fx.accentText)
        }
    }

    // Sounds like (MusicBrainz)
    private var artistsSection: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            FxLabel("Sounds Like")
            if !store.draft.artists.isEmpty {
                FlowRows(spacing: 6) {
                    ForEach(store.draft.artists) { a in
                        FxWrapChip(a.name, on: true, removable: true) {
                            store.draft.artists.removeAll { $0.id == a.id }
                        }
                    }
                }
            }
            if store.draft.artists.count < 5 {
                FxSearch("Search Artists", text: $artistQuery)
                artistResults
            }
        }
    }

    private var artistResults: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(artistHits) { a in
                Button { addArtist(a) } label: { artistRow(a) }
                    .buttonStyle(FxPressStyle())
            }
            if let n = artistNote {
                Text(n).font(FxFont.sub).foregroundStyle(Fx.text3).padding(.leading, 16)
            }
        }
    }

    private func artistRow(_ a: ArtistPick) -> some View {
        let line = ([a.detail].compactMap { $0 } + [a.genres.prefix(3).joined(separator: ", ")])
            .filter { !$0.isEmpty }.joined(separator: " · ")
        return FxPlainRow(a.name, detail: line.isEmpty ? nil : line, leading: { EmptyView() },
                          trailing: { FxIcon("plus", .s).foregroundStyle(Fx.text2) })
    }

    private func addArtist(_ a: ArtistPick) {
        if !store.draft.artists.contains(where: { $0.id == a.id }) { store.draft.artists.append(a) }
        artistQuery = ""
        artistHits = []
    }

    private func searchArtists() async {
        let q = artistQuery
        guard q.trimmingCharacters(in: .whitespaces).count >= 2 else { artistHits = []; artistNote = nil; return }
        try? await Task.sleep(nanoseconds: 450_000_000)        // typing pause (MusicBrainz asks for 1 a second)
        guard !Task.isCancelled else { return }
        do {
            let hits = try await MusicBrainz.search(q)
            guard !Task.isCancelled, q == artistQuery else { return }
            artistHits = hits
            artistNote = hits.isEmpty ? "No Artists" : nil
        } catch {
            if !Task.isCancelled { artistNote = "Can’t reach MusicBrainz." }
        }
    }

    // Sound picks
    private var soundSection: some View {
        FxGroup("Sound") {
            ForEach(SongPicks.groups) { g in soundRow(g) }
        }
    }

    private func soundRow(_ g: SongPicks.Group) -> some View {
        let picked = store.draft.picks[g.id] ?? []
        return HStack(alignment: .top, spacing: Space.tight) {
            Text(g.title)
                .font(FxFont.sub)
                .foregroundStyle(Fx.text2)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .frame(width: 92, alignment: .leading)
                .frame(minHeight: Size.wrapChip)
            FlowRows(spacing: 6) {
                FxRoundButton("plus", .plus, size: Size.wrapChip, label: "Choose \(g.title)") { pickGroup = g }
                ForEach(picked, id: \.self) { o in
                    FxWrapChip(o, on: true, removable: true) { togglePick(g.id, o) }
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(.vertical, 9)
    }

    private func togglePick(_ group: String, _ o: String) {
        var list = store.draft.picks[group] ?? []
        if let i = list.firstIndex(of: o) { list.remove(at: i) } else { list.append(o) }
        store.draft.picks[group] = list.isEmpty ? nil : list
    }

    // Lyrics
    private var lyricsSection: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            FxLabel("Lyrics")
            FxSegmented("Lyrics", [FxOption(SongDraft.Lyrics.written, "Auto"), FxOption(SongDraft.Lyrics.mine, "Custom"),
                                   FxOption(SongDraft.Lyrics.none, "Instrumental")], selection: d.lyricMode)
            if store.draft.lyricMode == .mine { lyricsBox }
            if store.draft.lyricMode != .none { lyricsRows }
        }
    }

    private var lyricsBox: some View {
        FxBox {
            TextField("Lyrics", text: d.lyrics, prompt: Text("Lyrics").foregroundStyle(Fx.text4), axis: .vertical)
                .lineLimit(4...16)
                .focused($focus)
                .font(FxFont.body)
                .foregroundStyle(Fx.text)
                .tint(Fx.accentText)
                .accessibilityHint("Section labels like [Verse], [Chorus], [Bridge] help.")
        }
    }

    private var lyricsRows: some View {
        FxGroup {
            if store.draft.lyricMode == .written {
                FxButtonRow("Write Lyrics", icon: "pencil", working: store.writing) {
                    Task { await store.writeFirst() }
                }
                .disabled(store.draft.idea.isEmpty && store.draft.tags.isEmpty)
                .accessibilityHint("Writes them now, to read and change first")
            }
            explicitToggle
        }
    }

    /// 11-20: written lyrics may swear (and, while 18+ is on, go adult). One saved switch.
    private var explicitToggle: some View {
        FxToggleRow("Explicit Lyrics", isOn: d.explicitLyrics)
            .accessibilityHint("Off keeps written lyrics clean")
    }

    // Start from a recording
    private var referenceSection: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            FxLabel("Start From")
            if let r = reference {
                FlowRows(spacing: 6) {
                    FxWrapChip("\(r.name)\(r.seconds.map { " · \(Self.length($0))" } ?? "")", on: true, removable: true) {
                        reference = nil
                    }
                }
            } else {
                referencePickers
            }
            if reference != nil || !store.draft.link.trimmingCharacters(in: .whitespaces).isEmpty {
                // 11-20: "Match its voice" was tried and taken out: the owner heard all three strengths come out as a
                // different (male) singer from a female recording. The model can't copy a voice from audio here.
                FxSegmented("How Close", [FxOption("loose", "Loose"), FxOption("balanced", "Balanced"),
                                          FxOption("close", "Keep Singer")], selection: d.keep)
                    .accessibilityHint("Keep Singer keeps the recording's own voice. The recording is used for this "
                                       + "song only and deleted from your computer after.")
            }
        }
    }

    private var referencePickers: some View {
        VStack(alignment: .leading, spacing: Space.tight) {
            HStack(spacing: Space.tight) {
                FxButton("File", icon: "folder", kind: .quiet, wide: true) { importing = true }
                Menu {
                    ForEach(store.songs.prefix(30)) { s in
                        Button(s.displayTitle) { useSong(s) }
                    }
                } label: {
                    FxButtonLabel("Song", icon: "music.note", kind: .quiet, wide: true)
                }
                .disabled(store.songs.isEmpty)
            }
            FxSearch("Paste Link", text: d.link, icon: "globe")
                .keyboardType(.URL)
        }
    }

    private func useSong(_ s: SongItem) {
        guard let data = store.audio(of: s) else { store.note = "Unlock to use your songs."; return }
        reference = SongReference(name: s.displayTitle, data: data, ext: "mp3", seconds: s.seconds > 0 ? s.seconds : nil)
        store.draft.link = ""
        store.draft.album = false
    }

    private func loadReference(_ url: URL) async {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else { store.note = "That file couldn't be read."; return }
        // It travels as base64 (a third larger) and the computer takes 40 MiB a request, so 28 MiB is the most that fits.
        guard data.count <= 28 * 1024 * 1024 else { store.note = "That recording is too large (28 MB at most)."; return }
        let secs = try? await AVURLAsset(url: url).load(.duration).seconds
        reference = SongReference(name: url.deletingPathExtension().lastPathComponent, data: data,
                                  ext: url.pathExtension.lowercased(),
                                  seconds: secs.flatMap { $0.isFinite && $0 > 0 ? Int($0) : nil })
        store.draft.link = ""
    }

    /// The song's style and lyrics back in the form, to change and make again.
    private func editAndRemake(_ s: SongItem) {
        var dr = store.draft
        dr.album = false
        dr.idea = s.idea
        dr.style = s.tags
        dr.picks = [:]
        if s.instrumental { dr.lyricMode = .none } else { dr.lyrics = s.lyrics; dr.lyricMode = .mine }
        dr.auto = false
        dr.seconds = max(15, min(360, s.seconds))
        if let l = s.language { dr.language = l }
        store.draft = dr
    }

    /// Edit and Remake / Start New Song, asked for from a song's menu here or in the Library.
    private func takeRequest() {
        guard let request = router.songRequest else { return }
        router.songRequest = nil
        switch request {
        case .edit(let s): editAndRemake(s)
        case .startFrom(let s): useSong(s)
        }
        page = .song
        store.draft.album = false
    }

    // Album
    private var albumOptions: some View {
        FxGroup {
            FxNumberRow("Tracks",
                        value: Binding(get: { Double(store.draft.tracks) }, set: { store.draft.tracks = Int($0.rounded()) }),
                        in: 2...12, step: 1, show: { v in String(Int(v.rounded())) })
            FxToggleRow("Instrumental", isOn: Binding(get: { store.draft.lyricMode == .none },
                                                      set: { store.draft.lyricMode = $0 ? .none : .written }))
            if store.draft.lyricMode != .none { explicitToggle }
        }
    }

    // Artwork, length, language, style line
    private func lastGroup(artwork: Bool) -> some View {
        FxGroup {
            if artwork { FxToggleRow("Artwork", isOn: d.artwork) }
            FxLinkRow("Length", value: store.draft.auto ? "Auto" : Self.length(store.draft.seconds)) {
                SongLengthPage()
            }
            FxChoiceRow("Language", options: SongPicks.languages.map { FxOption($0.0, $0.1) }, selection: d.language)
            FxLinkRow("Style", value: store.draft.style.isEmpty ? "Auto" : store.draft.style) {
                SongStylePage()
            }
        }
    }

    // MARK: songs

    private var songsPage: some View {
        VStack(alignment: .leading, spacing: Space.compact) {
            FxSearch("Search Songs", text: $songQuery)
            if let s = store.status { runningCard(s, titles: true) }
            SongList(query: songQuery)
        }
    }

    /// The song being made: what it is doing, Stop (not in the dock, which has the round one), how far it is, and an album's track titles.
    private func runningCard(_ status: String, titles: Bool, stop: Bool = true) -> some View {
        FxCard {
            VStack(alignment: .leading, spacing: Space.tight) {
                HStack(spacing: Space.tight) {
                    FxSpinner()
                    Text(store.albumPlan?.title ?? status).font(FxFont.subBold).foregroundStyle(Fx.text).lineLimit(2)
                    Spacer(minLength: 0)
                    if stop { FxButton("Stop", kind: .quiet) { store.cancel() } }
                }
                if let plan = store.albumPlan {
                    Text(status).font(FxFont.small).foregroundStyle(Fx.text3).lineLimit(1)
                    if titles { trackTitles(plan.titles) }
                }
                if store.progress > 0 { FxProgressBar(store.progress) }
            }
        }
    }

    private func trackTitles(_ titles: [String]) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            ForEach(Array(titles.enumerated()), id: \.offset) { i, t in
                Text("\(i + 1). \(t)").font(FxFont.tiny).foregroundStyle(Fx.text3)
            }
        }
    }

    static func length(_ s: Int) -> String { s >= 60 ? "\(s / 60):" + String(format: "%02d", s % 60) : "\(s) s" }

    // MARK: button

    @ViewBuilder private var dock: some View {
        if page != .songs {
            FxDock {
                VStack(spacing: Space.tight) {
                    if let s = store.status { runningCard(s, titles: false, stop: false) }
                    makeRow
                }
            }
        }
    }

    private var makeRow: some View {
        let dr = store.draft
        let ready = !dr.idea.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !dr.tags.isEmpty
            || !dr.artists.isEmpty || (!dr.album && dr.lyricMode == .mine && !dr.lyrics.isEmpty)
        return HStack(spacing: 10) {
            FxButton(dr.album ? "Make Album" : "Make Song", icon: "music.note", kind: .primary, wide: true) {
                focus = false
                store.make(store.draft, ref: store.draft.album ? nil : reference)
            }
            .disabled(!ready || !desktop.isOn)
            if store.running {
                FxStopButton(size: Size.primary) { store.cancel() }
            }
        }
    }
}

/// Length: Auto, or a number of minutes and seconds.
private struct SongLengthPage: View {
    @ObservedObject private var store = SongStore.shared

    var body: some View {
        FxPage("Length") {
            FxGroup {
                FxToggleRow("Auto", isOn: $store.draft.auto)
                if !store.draft.auto {
                    FxNumberRow("Length",
                                value: Binding(get: { Double(store.draft.seconds) },
                                               set: { store.draft.seconds = Int(($0 / 15).rounded()) * 15 }),
                                in: 15...360, step: 15, show: { v in SongMakerView.length(Int(v)) })
                }
            }
        }
    }
}

/// The style, in your own words.
private struct SongStylePage: View {
    @ObservedObject private var store = SongStore.shared

    var body: some View {
        FxPage("Style") {
            FxGroup {
                FxFieldRow("Style", text: $store.draft.style, lines: 1...4)
            }
        }
    }
}
