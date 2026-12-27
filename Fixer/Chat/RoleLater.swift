import Foundation
import UserNotifications

/// When a character writes without being asked. The words stay on the computer until then.
struct RoleLater: Codable, Equatable, Sendable {
    var id: String
    var at: Date

    init?(_ d: [String: Any]) {
        guard let id = d["id"] as? String, let at = (d["at"] as? NSNumber)?.doubleValue, at > 0 else { return nil }
        self.id = id
        self.at = Date(timeIntervalSince1970: at)
    }
}

/// What a character wrote first, as the computer gives it.
struct RoleWritten {
    let id: UUID
    let chat: UUID
    let at: Date
    let say: String
    let photos: [RolePhoto]

    init?(_ d: [String: Any]) {
        guard let id = (d["id"] as? String).flatMap({ UUID(uuidString: $0) }),
              let chat = (d["chat"] as? String).flatMap({ UUID(uuidString: $0) }) else { return nil }
        self.id = id
        self.chat = chat
        at = Date(timeIntervalSince1970: (d["at"] as? NSNumber)?.doubleValue ?? Date().timeIntervalSince1970)
        say = d["say"] as? String ?? ""
        photos = (d["actions"] as? [[String: Any]] ?? []).compactMap { RolePhoto($0) }
    }
}

/// The notification for it: the character's name and nothing else. iOS shows none while Fixer is open.
enum RoleAlerts {
    private static func name(_ chat: UUID) -> String { "role-" + chat.uuidString }

    /// iOS asks the owner only the first time.
    static func ask() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    static func set(_ later: RoleLater, chat: UUID, name title: String) {
        let wait = later.at.timeIntervalSinceNow
        guard wait > 1 else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.sound = .default
        let trigger = UNTimeIntervalNotificationTrigger(timeInterval: wait, repeats: false)
        // the same name takes the place of an older one
        let request = UNNotificationRequest(identifier: name(chat), content: content, trigger: trigger)
        UNUserNotificationCenter.current().add(request) { _ in }
    }

    static func drop(_ chat: UUID) {
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: [name(chat)])
        center.removeDeliveredNotifications(withIdentifiers: [name(chat)])
    }

    static func dropAll() {
        let center = UNUserNotificationCenter.current()
        center.removeAllPendingNotificationRequests()
        center.removeAllDeliveredNotifications()
    }
}
