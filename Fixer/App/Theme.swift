import SwiftUI
import UIKit

/// The app's colours, copied from the approved drawings (version 4). Each has a light counterpart. A screen takes its
/// colours, type and sizes from this file and never sets its own.
enum Fx {
    private static func hex(_ v: UInt32, _ a: Double = 1) -> UIColor {
        UIColor(red: Double((v >> 16) & 255) / 255, green: Double((v >> 8) & 255) / 255, blue: Double(v & 255) / 255, alpha: a)
    }
    private static func adaptive(dark: UIColor, light: UIColor) -> Color {
        Color(UIColor { $0.userInterfaceStyle == .dark ? dark : light })
    }
    private static func ink(_ dark: Double, _ light: Double) -> Color {
        adaptive(dark: hex(0xF2F2F2, dark), light: hex(0x171719, light))
    }

    // Surfaces
    static let canvas = adaptive(dark: hex(0x000022), light: hex(0xFBFBFB))
    static let canvasDim = adaptive(dark: hex(0x000011), light: hex(0xEDEDED))
    static let card = adaptive(dark: hex(0x23224A), light: hex(0xEDEDED))
    static let field = adaptive(dark: hex(0x1E1F4B), light: hex(0xFFFFFF))
    static let raised = adaptive(dark: hex(0x23224C), light: hex(0x171719, 0.05))
    static let raisedBar = adaptive(dark: hex(0x353469), light: hex(0x171719, 0.10))
    static let menu = adaptive(dark: hex(0x202033), light: hex(0xFFFFFF))
    static let tile = ink(0.10, 0.05)
    static let bubbleMe = adaptive(dark: hex(0x262640), light: hex(0x171719, 0.05))
    static let tableHead = adaptive(dark: hex(0x111231), light: hex(0x171719, 0.04))
    static let tableBody = adaptive(dark: hex(0x060628), light: .clear)

    // Picked, buttons, links
    static let chipOn = adaptive(dark: hex(0x262D63), light: hex(0x0000F2, 0.12))
    static let onChip = adaptive(dark: hex(0xF2F2F2), light: hex(0x0000B8))
    static let primaryFill = adaptive(dark: hex(0x2D3F81), light: hex(0x0000F2))
    static let sendFill = adaptive(dark: hex(0x3B4686), light: hex(0x0000F2))
    static let onBrand = Color(hex(0xF2F2F2))
    /// Switches, ticks, progress and dots. Never words on it.
    static let accent = adaptive(dark: hex(0x437CFF), light: hex(0x0000F2))
    static let accentText = adaptive(dark: hex(0x8585FF), light: hex(0x0000F2))
    static let selected = adaptive(dark: hex(0x0000F2, 0.25), light: hex(0x0000F2, 0.12))

    // States
    static let workRow = adaptive(dark: hex(0x17313E), light: hex(0x0F6D4A, 0.12))
    static let online = adaptive(dark: hex(0x2ED15A), light: hex(0x0F6D4A))
    static let onlineEdge = adaptive(dark: hex(0x2ED15A, 0.20), light: hex(0x0F6D4A, 0.20))
    static let offDot = adaptive(dark: hex(0x5F5F7E), light: hex(0x171719, 0.32))
    static let switchOff = adaptive(dark: hex(0x56557D), light: hex(0x171719, 0.26))
    static let danger = adaptive(dark: hex(0xFF7373), light: hex(0xA22A20))
    static let errorText = adaptive(dark: hex(0xCC8A84), light: hex(0xA22A20))
    /// Needs a reply, the computer is starting, warnings. Never for 18+.
    static let pending = adaptive(dark: hex(0xF27900), light: hex(0xA95500))
    /// Everything 18+: the mode's name, chips, switches.
    static let adult = adaptive(dark: hex(0xB79CFF), light: hex(0x6B3FD6))

    // Edges and words
    static let hairline = ink(0.10, 0.10)
    static let controlStroke = ink(0.18, 0.26)
    static let text = ink(1, 1)
    static let text2 = ink(0.70, 0.80)
    static let text3 = ink(0.64, 0.72)
    static let text4 = ink(0.60, 0.64)

    // Over a picture (the same in light and dark)
    static let scrim = Color(hex(0x000000, 0.5))
    static let over = Color(hex(0x141418, 0.92))
    static let black = Color(hex(0x000000))
    static let overText = Color(hex(0xF2F2F2))

    // Fixer's own mark (FxMark)
    static let markFill = Color(hex(0x111216))
    static let markLine = Color(hex(0xEDF0F5))
    static let markEye = Color(hex(0x76E0B8))

    // Old names: gone once no screen uses them
    static let glass = field
    static let fieldWell = field
    static let panel = card
    static let bar = raised
    static let barSoft = raised
    static let bubbleFixer = Color.clear
    static let accentSoftText = accentText
    static let onTint = chipOn
    static let onTintStrong = chipOn
    static let segment = chipOn
    static let solidSoft = chipOn
    static let explicitFill = chipOn
    static let explicitSwitch = chipOn
    static let explicitStroke = hairline
    static let wellStroke = hairline
    static let explicitText = adult
    static let secondaryText = text2
    static let placeholder = text4
    static let tabIdle = text3
    static let chipX = switchOff
    static let switchTrack = switchOff
    static let grabber = offDot
    static let solid = primaryFill
    static let onSolid = onBrand
    static let composerRadius: CGFloat = 24
    static let panelRadius: CGFloat = 24
    static let promptRadius: CGFloat = 24
    static let cardRadius: CGFloat = 24
    static let bubbleRadius: CGFloat = 20
    static let tileRadius: CGFloat = 12
    static let tabBarRadius: CGFloat = 31
}

/// The type sizes, all Dynamic Type styles.
enum FxFont {
    static let body = Font.body
    static let title = Font.headline
    static let state = Font.largeTitle.weight(.semibold)      // voice mode's one line
    static let large = Font.title3.weight(.semibold)
    static let sub = Font.subheadline
    static let subBold = Font.subheadline.weight(.semibold)
    static let small = Font.footnote
    static let smallBold = Font.footnote.weight(.semibold)
    static let tiny = Font.caption
    static let tinyBold = Font.caption.weight(.semibold)
    static let micro = Font.caption2
    static let microBold = Font.caption2.weight(.semibold)
    static let code = Font.system(.footnote, design: .monospaced)
}

enum Space {
    static let half: CGFloat = 4
    static let tight: CGFloat = 8
    static let compact: CGFloat = 12
    static let gap: CGFloat = 14
    static let page: CGFloat = 16
    static let group: CGFloat = 20        // above a group's label
    static let turn: CGFloat = 22         // my message -> what follows
}

enum Size {
    static let touch: CGFloat = 44
    static let bar: CGFloat = 56
    static let search: CGFloat = 44
    static let chip: CGFloat = 36
    static let wrapChip: CGFloat = 34
    static let small: CGFloat = 32
    static let primary: CGFloat = 46
    static let step: CGFloat = 36
    static let segment: CGFloat = 32
    static let headerSegment: CGFloat = 36
    static let headerSegments: CGFloat = 44
    static let tabBar: CGFloat = 62
    static let row: CGFloat = 52          // in a group
    static let plainRow: CGFloat = 60     // on the canvas
    static let menuRow: CGFloat = 52
    static let sheetRow: CGFloat = 44
    static let tile: CGFloat = 52
    static let canvas: CGFloat = 236
    static let thumb: CGFloat = 48
    static let art: CGFloat = 44
    static let albumArt: CGFloat = 72
    static let menuWidth: CGFloat = 306
}

enum Radius {
    static let bubble: CGFloat = 20
    static let card: CGFloat = 24
    static let bar: CGFloat = 28
    static let barTall: CGFloat = 24
    static let panel: CGFloat = 20
    static let inner: CGFloat = 12
    static let grid: CGFloat = 4
    static let badge: CGFloat = 6
}

/// The app's motion. Everything falls back to a plain short fade when Reduce Motion is on (see `fxAnimation`).
enum Motion {
    static func ease(_ s: Double) -> Animation { .timingCurve(0.2, 0.8, 0.2, 1, duration: s) }
    static let fast = ease(0.12)      // press, small flips
    static let base = ease(0.18)      // menus, chips, disclosures
    static let slow = ease(0.24)      // panels
    static let follow = Animation.interactiveSpring(response: 0.28, dampingFraction: 0.86)   // a finger is dragging
    static let reduced = ease(0.12)
    // Old names
    static let snap = base
    static let pop = base
    static let bar = base
    static let fade = base
}

private struct FxAnimation<V: Equatable>: ViewModifier {
    @Environment(\.accessibilityReduceMotion) private var reduce
    let animation: Animation
    let value: V

    func body(content: Content) -> some View {
        content.animation(reduce ? Motion.reduced : animation, value: value)
    }
}

extension View {
    /// `.animation(_:value:)` that becomes a short fade when Reduce Motion is on.
    func fxAnimation<V: Equatable>(_ animation: Animation, value: V) -> some View {
        modifier(FxAnimation(animation: animation, value: value))
    }
}

extension Collection where Element == String {
    /// The non-empty strings joined with `separator`.
    func joinedNonEmpty(_ separator: String) -> String {
        filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }.joined(separator: separator)
    }
}
