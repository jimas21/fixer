import Foundation

/// Texts, word lists and defaults that Fixer Desktop can change without an app update (its phone_config.json):
/// the chat model's tool instructions, the default personality, the words that make a message a picture request,
/// the clothing check. Fetched when the app opens; the last copy is kept, so it applies when the computer is off.
/// Anything missing falls back to the text built into the app.
enum RemoteConfig {
    private static let key = "remote.config"
    private static let secret = "default_personality"      // his own words: not in the plain settings

    nonisolated static func string(_ name: String) -> String? {
        if name == secret { return SecretPrefs.string("remote." + secret).flatMap { $0.isEmpty ? nil : $0 } }
        guard let s = UserDefaults.standard.dictionary(forKey: key)?[name] as? String, !s.isEmpty else { return nil }
        return s
    }

    nonisolated static func list(_ name: String) -> [String]? {
        guard let l = UserDefaults.standard.dictionary(forKey: key)?[name] as? [String], !l.isEmpty else { return nil }
        return l
    }

    /// This start of the app. The VPN switch counts as known once the computer has said it since this start and since
    /// pairing.
    private static let started = UUID().uuidString
    private static let heard = "remote.vpnHeard"

    /// The VPN switch as the computer last said it. While on, this iPhone looks nothing up on the web by itself. Before a
    /// lookup the computer is asked first (Desktop.askVPN); one that can't be reached leaves what it last said.
    nonisolated static var vpnOn: Bool { string("vpn") == "on" }

    nonisolated static var vpnKnown: Bool { UserDefaults.standard.string(forKey: heard) == started }

    /// A new pairing, or none any more: this computer has not said yet, and what the last one said is gone.
    nonisolated static func forgetVPN() {
        UserDefaults.standard.removeObject(forKey: heard)
        var kept = UserDefaults.standard.dictionary(forKey: key) ?? [:]
        kept.removeValue(forKey: "vpn")
        UserDefaults.standard.set(kept, forKey: key)
    }

    /// What any reply says of the VPN is kept at once: a config, the switch's own answer, or a "vpn" beside them.
    nonisolated static func hear(_ frame: [String: Any]) {
        let on: Bool
        if let config = frame["config"] as? [String: Any] {
            on = (config["vpn"] as? String) == "on"         // a computer without a VPN says nothing of it
        } else if let v = frame["vpn"] as? [String: Any], let said = v["on"] as? Bool {
            on = said
        } else if let said = frame["vpn"] as? String {
            on = said == "on"
        } else {
            return
        }
        var kept = UserDefaults.standard.dictionary(forKey: key) ?? [:]
        kept["vpn"] = on ? "on" : "off"
        UserDefaults.standard.set(kept, forKey: key)
        UserDefaults.standard.set(started, forKey: heard)
    }

    /// Keeps only strings and string lists (all UserDefaults can store safely).
    nonisolated static func save(_ config: [String: Any]) {
        var clean: [String: Any] = [:]
        for (k, v) in config {
            if let s = v as? String { clean[k] = s } else if let l = v as? [String] { clean[k] = l }
        }
        SecretPrefs.set(clean.removeValue(forKey: secret), forKey: "remote." + secret)
        UserDefaults.standard.set(clean, forKey: key)
    }

    /// Moves an older build's plain copy of the default personality out of the settings file.
    nonisolated static func tidy() {
        if let old = UserDefaults.standard.dictionary(forKey: key), old[secret] != nil { save(old) }
    }
}
