import Foundation
import SwiftUI

public enum StudioThemeID: String, CaseIterable, Codable, Identifiable, Sendable {
    case studioStone = "studio_stone"
    case archivalPrint = "archival_print"
    case darkroomOlive = "darkroom_olive"
    case smokedGraphite = "smoked_graphite"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .studioStone: return "Studio Stone"
        case .archivalPrint: return "Archival Print"
        case .darkroomOlive: return "Darkroom Olive"
        case .smokedGraphite: return "Smoked Graphite"
        }
    }

    public var isDark: Bool {
        switch self {
        case .studioStone, .archivalPrint: return false
        case .darkroomOlive, .smokedGraphite: return true
        }
    }

    public static func resolve(_ raw: String?) -> StudioThemeID {
        let key = (raw ?? "").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        switch key {
        case "studio_stone", "light", "daylight": return .studioStone
        case "archival_print": return .archivalPrint
        case "darkroom_olive", "midnight": return .darkroomOlive
        case "smoked_graphite", "dark", "obsidian", "espresso": return .smokedGraphite
        default: return .studioStone
        }
    }
}

public struct StudioPalette: Sendable {
    public let id: StudioThemeID
    public let isDark: Bool
    public let bgCanvas: String
    public let bgApp: String
    public let bgChrome: String
    public let bgPanel: String
    public let bgRaised: String
    public let border: String
    public let borderStrong: String
    public let text: String
    public let text2: String
    public let text3: String
    public let accent: String
    public let accentHover: String
    public let selected: String
    public let success: String
    public let warning: String
    public let error: String

    public static let accentSwatches: [(name: String, hex: String)] = [
        ("Vermilion", "#C93B25"),
        ("Forest", "#1F7A4C"),
        ("Ultramarine", "#1C2C5C"),
        ("Chartreuse", "#B8D84E"),
        ("Terracotta", "#E06D4C"),
        ("Ink", "#181B21"),
    ]

    public static func palette(for id: StudioThemeID, customAccent: String? = nil) -> StudioPalette {
        let validCustom: String? = {
            guard let raw = customAccent?.trimmingCharacters(in: .whitespacesAndNewlines),
                  raw.count == 7, raw.hasPrefix("#"),
                  UInt64(raw.dropFirst(), radix: 16) != nil else { return nil }
            return raw.uppercased()
        }()

        switch id {
        case .studioStone:
            let acc = validCustom ?? "#C93B25"
            return StudioPalette(
                id: id, isDark: false,
                bgCanvas: "#D6D9DF", bgApp: "#DCE0E6", bgChrome: "#E4E6EB",
                bgPanel: "#EEF0F3", bgRaised: "#DFE2E8",
                border: "#CFD4DD", borderStrong: "#697282",
                text: "#181B21", text2: "#4B5260", text3: "#656E7F",
                accent: acc, accentHover: validCustom ?? "#B0301C",
                selected: "#D3D7E0", success: "#1F7A4C", warning: "#9A5A12", error: "#A8291F"
            )
        case .archivalPrint:
            let acc = validCustom ?? "#C8352E"
            return StudioPalette(
                id: id, isDark: false,
                bgCanvas: "#DFD9C8", bgApp: "#E5DFD0", bgChrome: "#E9E4D6",
                bgPanel: "#F1EDE2", bgRaised: "#E3DECB",
                border: "#D2CAB6", borderStrong: "#6D6553",
                text: "#1C2C5C", text2: "#485478", text3: "#6C748F",
                accent: acc, accentHover: validCustom ?? "#B02923",
                selected: "#D7D0BA", success: "#1F7A4C", warning: "#9A5A12", error: "#A32620"
            )
        case .darkroomOlive:
            let acc = validCustom ?? "#B8D84E"
            return StudioPalette(
                id: id, isDark: true,
                bgCanvas: "#141614", bgApp: "#171A17", bgChrome: "#1B1E1B",
                bgPanel: "#222622", bgRaised: "#2B302B",
                border: "#333A33", borderStrong: "#748274",
                text: "#EBE7DD", text2: "#B2B3A8", text3: "#8A8D82",
                accent: acc, accentHover: validCustom ?? "#C6E363",
                selected: "#353B35", success: "#58C484", warning: "#D8B24E", error: "#F28B86"
            )
        case .smokedGraphite:
            let acc = validCustom ?? "#E06D4C"
            return StudioPalette(
                id: id, isDark: true,
                bgCanvas: "#161517", bgApp: "#1A191C", bgChrome: "#1E1D20",
                bgPanel: "#262529", bgRaised: "#302F34",
                border: "#38373E", borderStrong: "#7E7C8B",
                text: "#F0EDE8", text2: "#B5B0AA", text3: "#8F8A85",
                accent: acc, accentHover: validCustom ?? "#EA7E5F",
                selected: "#3B3A40", success: "#58C484", warning: "#E0B05C", error: "#F28B86"
            )
        }
    }

    /// Selects whichever of dark ink or warm white yields the highest WCAG contrast ratio against `backgroundHex`,
    /// falling back to pure black/white on mid-luminance accents (e.g. #747474..#7E7E7E) so every color reaches >= 4.5:1 (M6, UX-22).
    public static func bestForegroundHex(on backgroundHex: String) -> String {
        let darkInk = "#141614"
        let warmWhite = "#FAF9F7"
        let darkRatio = contrastRatio(darkInk, backgroundHex)
        let lightRatio = contrastRatio(warmWhite, backgroundHex)
        if max(darkRatio, lightRatio) >= 4.5 {
            return darkRatio >= lightRatio ? darkInk : warmWhite
        }
        let pureBlack = "#000000"
        let pureWhite = "#FFFFFF"
        return contrastRatio(pureBlack, backgroundHex) >= contrastRatio(pureWhite, backgroundHex) ? pureBlack : pureWhite
    }

    public var accentForegroundHex: String {
        Self.bestForegroundHex(on: accent)
    }

    public static func rgbComponents(_ hex: String) -> (r: Double, g: Double, b: Double) {
        let cleaned = hex.trimmingCharacters(in: CharacterSet(charactersIn: "#"))
        guard cleaned.count == 6, let val = UInt64(cleaned, radix: 16) else {
            return (0.5, 0.5, 0.5)
        }
        return (
            Double((val >> 16) & 0xFF) / 255.0,
            Double((val >> 8) & 0xFF) / 255.0,
            Double(val & 0xFF) / 255.0
        )
    }

    public static func contrastRatio(_ hex1: String, _ hex2: String) -> Double {
        func relLum(_ hex: String) -> Double {
            let c = rgbComponents(hex)
            func lin(_ v: Double) -> Double {
                v <= 0.03928 ? v / 12.92 : pow((v + 0.055) / 1.055, 2.4)
            }
            return 0.2126 * lin(c.r) + 0.7152 * lin(c.g) + 0.0722 * lin(c.b)
        }
        let l1 = relLum(hex1)
        let l2 = relLum(hex2)
        return (max(l1, l2) + 0.05) / (min(l1, l2) + 0.05)
    }
}

public extension Color {
    init(studioHex hex: String, opacity: Double = 1.0) {
        let c = StudioPalette.rgbComponents(hex)
        self.init(.sRGB, red: c.r, green: c.g, blue: c.b, opacity: opacity)
    }
}
