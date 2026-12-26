import CryptoKit
import Foundation
import Security

/// The key to what the computer keeps of the chats on its disk. One random master key, made here once, sealed like the
/// memories (`SealedFiles`: it opens after Face ID or the passcode) and kept in this iPhone's keychain, "this device only",
/// so no backup carries it. It is never sent: a request carries keys made from it, one for each mode its chat has been in.
enum RoomKeys {
    private static let lock = NSLock()
    private static let item: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                              kSecAttrService as String: "org.immortaldual.fixer",
                                              kSecAttrAccount as String: "room-master"]
    private static let copiedKey = "recovery.copied"

    private enum Stored { case missing, unreadable, sealed(Data) }

    /// A keychain that can't be read is never taken for an empty one.
    private static func stored() -> Stored {
        var q = item
        q[kSecReturnData as String] = true
        var out: CFTypeRef?
        let status = SecItemCopyMatching(q as CFDictionary, &out)
        if status == errSecItemNotFound { return .missing }
        guard status == errSecSuccess, let blob = out as? Data else { return .unreadable }
        return .sealed(blob)
    }

    private static func add(_ blob: Data) -> Bool {
        var q = item
        q[kSecValueData as String] = blob
        q[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(q as CFDictionary, nil) == errSecSuccess
    }

    /// Only when there is none at all: one that is locked or damaged stays, or all that was sealed with it would be lost.
    private static func makeIfMissing() {
        lock.withLock { () -> Void in
            guard case .missing = stored() else { return }
            let fresh = SymmetricKey(size: .bits256).withUnsafeBytes { Data($0) }
            guard let blob = SealedFiles.sealData(fresh), add(blob) else { return }
            codeCopied = false
        }
    }

    /// Read back from the keychain each time, so a key that wasn't kept is never used. nil while Fixer is locked.
    private static func openMaster() -> Data? {
        guard case .sealed(let blob) = stored(), let key = SealedFiles.openData(blob), key.count == 32 else { return nil }
        return key
    }

    static var exists: Bool {
        if case .missing = stored() { return false }
        return true
    }

    /// The keys of these modes, for a request. nil: no key now. `making`: the first chat makes the master key.
    static func vault(for rooms: [String], making: Bool = false) -> [String: String]? {
        guard !rooms.isEmpty else { return nil }
        if making { makeIfMissing() }
        guard let master = openMaster() else { return nil }
        var out: [String: String] = [:]
        for room in Set(rooms) { out[room] = roomKey(room, master: master) }
        return out
    }

    private static func roomKey(_ room: String, master: Data) -> String {
        let key = HKDF<SHA256>.deriveKey(inputKeyMaterial: SymmetricKey(data: master),
                                         info: Data("fixer-room|\(room)".utf8), outputByteCount: 32)
        return key.withUnsafeBytes { Data($0) }.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// Erase Everything, and a fresh install.
    static func forget() {
        SecItemDelete(item as CFDictionary)
        UserDefaults.standard.removeObject(forKey: copiedKey)
    }

    // MARK: the recovery code: the master key and 3 bytes of its SHA-256, as 56 letters and digits

    private static let letters = Array("0123456789ABCDEFGHJKMNPQRSTVWXYZ")       // no I, L, O or U

    /// The present key's code has been copied (a yes or no, not the code).
    static var codeCopied: Bool {
        get { UserDefaults.standard.bool(forKey: copiedKey) }
        set { UserDefaults.standard.set(newValue, forKey: copiedKey) }
    }

    /// nil while Fixer is locked.
    static func code() -> String? {
        guard let key = openMaster() else { return nil }
        var out: [Character] = []
        var held = 0, bits = 0
        for byte in key + Data(SHA256.hash(data: key).prefix(3)) {
            held = (held << 8) | Int(byte)
            bits += 8
            while bits >= 5 {
                bits -= 5
                out.append(letters[(held >> bits) & 31])
                held &= (1 << bits) - 1
            }
        }
        return stride(from: 0, to: out.count, by: 4).map { String(out[$0..<min($0 + 4, out.count)]) }.joined(separator: "-")
    }

    /// The master key a typed code stands for. nil when a letter is wrong or missing.
    static func key(from typed: String) -> Data? {
        var bytes: [UInt8] = []
        var held = 0, bits = 0
        for c in typed.uppercased() where c.isLetter || c.isNumber {
            let plain: Character = c == "O" ? "0" : (c == "I" || c == "L") ? "1" : c
            guard bytes.count < 35, let v = letters.firstIndex(of: plain) else { return nil }
            held = (held << 5) | v
            bits += 5
            if bits >= 8 {
                bits -= 8
                bytes.append(UInt8(held >> bits))
                held &= (1 << bits) - 1
            }
        }
        guard bytes.count == 35, bits == 0 else { return nil }
        let key = Data(bytes.prefix(32))
        return Array(SHA256.hash(data: key).prefix(3)) == Array(bytes.suffix(3)) ? key : nil
    }

    /// A typed code's key takes the present one's place, in one step. False: nothing has changed.
    static func replace(with key: Data) -> Bool {
        lock.withLock { () -> Bool in
            guard let blob = SealedFiles.sealData(key) else { return false }
            let status = SecItemUpdate(item as CFDictionary, [kSecValueData as String: blob] as CFDictionary)
            guard status == errSecSuccess || (status == errSecItemNotFound && add(blob)) else { return false }
            codeCopied = true                             // he has it: he just typed it
            return true
        }
    }
}
