import Foundation
import Security

/// Settings that are private words: Custom Instructions, which modes are 18+, and each mode's key. One item in this
/// iPhone's keychain, "this device only", like the computer's key: not in the plain settings file, and of no use in a
/// backup. No Face ID, because the mode is needed before the first screen is drawn.
enum SecretPrefs {
    private static let lock = NSLock()
    private static var kept: [String: Any]?               // nil: the keychain couldn't be read yet
    private static let writer = DispatchQueue(label: "fixer.secret-prefs", qos: .userInitiated)
    private static let item: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                              kSecAttrService as String: "org.immortaldual.fixer",
                                              kSecAttrAccount as String: "private-prefs"]

    /// Call with the lock held. A keychain that can't be read is never taken for an empty one.
    private static func all() -> [String: Any]? {
        if let kept { return kept }
        var q = item
        q[kSecReturnData as String] = true
        var out: CFTypeRef?
        let status = SecItemCopyMatching(q as CFDictionary, &out)
        if status == errSecItemNotFound {
            kept = [:]
        } else if status == errSecSuccess, let data = out as? Data {
            kept = ((try? JSONSerialization.jsonObject(with: data)) as? [String: Any]) ?? [:]
        }
        return kept
    }

    static func value(_ key: String) -> Any? { lock.withLock { () -> Any? in all()?[key] } }
    static func string(_ key: String) -> String? { value(key) as? String }
    static func strings(_ key: String) -> [String]? { value(key) as? [String] }

    /// Shows at once; the keychain is written off the main thread, in order (Custom Instructions change with every key
    /// typed).
    static func set(_ value: Any?, forKey key: String) {
        lock.withLock { () -> Void in
            guard var now = all() else { return }
            now[key] = value
            kept = now
            guard let data = try? JSONSerialization.data(withJSONObject: now) else { return }
            writer.async { _ = write(data) }
        }
    }

    private static func write(_ data: Data) -> Bool {
        let status = SecItemUpdate(item as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if status == errSecSuccess { return true }
        guard status == errSecItemNotFound else { return false }
        var q = item
        q[kSecValueData as String] = data
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(q as CFDictionary, nil) == errSecSuccess
    }

    /// Moves what an older build kept in the plain settings file, once. The plain copy goes only after the keychain
    /// has it.
    static func adopt(_ keys: [String]) {
        let d = UserDefaults.standard
        let old = keys.filter { d.object(forKey: $0) != nil }
        guard !old.isEmpty else { return }
        let moved = lock.withLock { () -> Bool in
            guard var now = all() else { return false }
            for key in old where now[key] == nil { now[key] = d.object(forKey: key) }
            guard JSONSerialization.isValidJSONObject(now), let data = try? JSONSerialization.data(withJSONObject: now),
                  write(data) else { return false }
            kept = now
            return true
        }
        if moved { for key in old { d.removeObject(forKey: key) } }
    }

    static func forget() {
        lock.withLock { () -> Void in kept = [:] }
        writer.sync {}                                    // a write still under way must not bring it back
        SecItemDelete(item as CFDictionary)
    }
}
