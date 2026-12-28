import AppKit
import Foundation
import InfiBoothCore
import XCTest
@testable import InfiBoothApp

final class PassFContrastAndUXTests: XCTestCase {

    // M6 + UX-22: Every grayscale accent from #000000 through #FFFFFF (including #747474..#7E7E7E and #777777) must reach >= 4.5:1 WCAG AA.
    func testM6AndUX22AllGrayscaleAccentsIncludingMidGraysPassWCAG4Point5() {
        for v in 0...255 {
            let hex = String(format: "#%02X%02X%02X", v, v, v)
            let fg = StudioPalette.bestForegroundHex(on: hex)
            let ratio = StudioPalette.contrastRatio(fg, hex)
            XCTAssertGreaterThanOrEqual(
                ratio,
                4.5,
                "Accent \(hex) with foreground \(fg) failed WCAG AA 4.5:1 (got \(String(format: "%.2f", ratio)):1)"
            )
        }
        // Explicitly verify Astra's cited #777777
        let fg77 = StudioPalette.bestForegroundHex(on: "#777777")
        XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(fg77, "#777777"), 4.5)
        for theme in StudioThemeID.allCases {
            let p = StudioPalette.palette(for: theme, customAccent: "#777777")
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.accentForegroundHex, p.accent), 4.5)
        }
    }

    // UX-17: Partial Beauty selections expose honest Mixed (X of N) state instead of misleading Off.
    @MainActor
    func testUX17PartialBeautyStateReportsMixedAndExplicitBulkActionsWork() throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passf-ux17")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Beauty Event", settings: EventSettings(filters: false, beautyFilters: true))
        try store.saveEvent(ev)

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.enterEvent(ev, openTab: .capture)
        let jpg = try AppTestFixtures.makeSolidJPEG()
        let img = try XCTUnwrap(NSImage(data: jpg))
        state.capturedPhotos = [img, img, img]
        state.capturedRawJPEGs = [jpg, jpg, jpg]
        state.capturedPhotoBeauties = [false, false, false]

        XCTAssertEqual(state.beautySelectionState(forSlot: nil), .allOff)
        state.setBeauty(true, forCapturedSlot: 0)
        XCTAssertEqual(state.beautySelectionState(forSlot: nil), .mixed(onCount: 1, total: 3))
        XCTAssertEqual(state.beautySelectionState(forSlot: 0), .allOn)
        XCTAssertEqual(state.beautySelectionState(forSlot: 1), .allOff)

        // Apply to All -> .allOn; Remove from All -> .allOff
        state.setBeauty(true, forCapturedSlot: nil)
        XCTAssertEqual(state.beautySelectionState(forSlot: nil), .allOn)
        state.setBeauty(false, forCapturedSlot: nil)
        XCTAssertEqual(state.beautySelectionState(forSlot: nil), .allOff)
    }

    // UX-20: Sessions receipt code matches SavedSessionReceipt.shortCode and local time formats cleanly.
    func testUX20SessionReceiptCodeMatchesAndFormatsLocalTime() {
        let sid = "7k2m9a0b1c2d3e4f"
        let receipt = SavedSessionReceipt(sessionID: sid, eventID: "ev1", eventName: "Gala")
        XCTAssertEqual(receipt.shortCode, "7K2M")
        XCTAssertEqual(SessionsWorkspaceView.receiptCode(for: sid), receipt.shortCode)
        let formatted = SessionsWorkspaceView.localTimeSummary(for: "2026-12-28T14:35:00Z")
        XCTAssertTrue(formatted.contains(":"), "Local time formatting should include HH:mm time component (got \(formatted))")
    }

    // UX-24: Opening Settings from any operational tab and closing returns to that exact previous tab.
    @MainActor
    func testUX24SettingsReturnsToPreviousOperationalWorkspace() throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passf-ux24")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Nav Event")
        try store.saveEvent(ev)

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.enterEvent(ev, openTab: .sharing)
        XCTAssertEqual(state.activeTab, .sharing)

        state.openWorkspaceTab(.settings)
        XCTAssertEqual(state.activeTab, .settings)
        XCTAssertEqual(state.previousTabBeforeSettings, .sharing)

        state.closeSettings()
        XCTAssertEqual(state.activeTab, .sharing)
    }
}
