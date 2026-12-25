import Foundation
import XCTest
@testable import InfiBoothCore

final class InfiBoothCoreTests: XCTestCase {
    func testAllStudioThemesPassWCAGContrast() {
        for id in StudioThemeID.allCases {
            let p = StudioPalette.palette(for: id)
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.text, p.bgPanel), 10.0, "\(id)")
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.error, p.bgRaised), 4.5, "\(id)")
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.borderStrong, p.bgApp), 3.0, "\(id)")
        }
        let custom = StudioPalette.palette(for: .studioStone, customAccent: "#1F7A4C")
        XCTAssertEqual(custom.accent, "#1F7A4C")
    }

    func testLayoutEditorSingleAndMultiAlignDistributeAndUndo() {
        var engine = LayoutEditorEngine(document: LayoutDocument(page: LayoutPage(width: 600, height: 1000)))
        let p1 = engine.addPhotoLayer()
        engine.updateLayer(id: p1.id) {
            $0.x = 50; $0.y = 80; $0.width = 200; $0.height = 300
        }
        engine.alignSelected(.center)
        XCTAssertEqual(engine.document.layers[0].x, 200, accuracy: 0.01)
        engine.alignSelected(.middle)
        XCTAssertEqual(engine.document.layers[0].y, 350, accuracy: 0.01)
        engine.alignSelected(.right)
        XCTAssertEqual(engine.document.layers[0].x, 400, accuracy: 0.01)

        XCTAssertTrue(engine.undo())
        XCTAssertEqual(engine.document.layers[0].x, 200, accuracy: 0.01)
        XCTAssertTrue(engine.redo())
        XCTAssertEqual(engine.document.layers[0].x, 400, accuracy: 0.01)

        // Continuous drag/resize gesture uses a single undo transaction
        engine.beginUndoTransaction()
        engine.updateLayer(id: p1.id, recordUndo: false) { $0.x = 410 }
        engine.updateLayer(id: p1.id, recordUndo: false) { $0.x = 435; $0.width = 240 }
        XCTAssertEqual(engine.document.layers[0].x, 435, accuracy: 0.01)
        XCTAssertTrue(engine.undo())
        XCTAssertEqual(engine.document.layers[0].x, 400, accuracy: 0.01)
        XCTAssertEqual(engine.document.layers[0].width, 200, accuracy: 0.01)
        XCTAssertTrue(engine.redo())
        XCTAssertEqual(engine.document.layers[0].x, 435, accuracy: 0.01)
        XCTAssertEqual(engine.document.layers[0].width, 240, accuracy: 0.01)
    }

    func testEventSessionStoreAndCoreGraphicsRenderer() throws {
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-swift-test-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()

        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Test Wedding")
        try store.saveEvent(ev)
        XCTAssertEqual(store.listEvents().first?.name, "Test Wedding")

        var engine = LayoutEditorEngine(document: LayoutDocument(name: "2x6 Strip", page: LayoutPage(width: 300, height: 900)))
        _ = engine.addPhotoLayer()
        _ = engine.addTextLayer(text: "A & B")
        let rendered = CollageRenderer.render(document: engine.document, photos: [])
        XCTAssertNotNil(rendered)
        let jpeg = try XCTUnwrap(rendered.flatMap { CollageRenderer.jpegData(from: $0) })
        XCTAssertGreaterThan(jpeg.count, 1000)

        let saved = try store.saveCompletedSession(event: ev, captureImages: [jpeg], collageJPEG: jpeg)
        XCTAssertEqual(store.listSessions(eventID: ev.id).first?.id, saved.id)
        XCTAssertNotNil(CollageRenderer.qrCodeImage(for: "https://example.com/photo"))

        let duplicated = try store.duplicateEvent(ev)
        XCTAssertNotEqual(duplicated.id, ev.id)
        XCTAssertEqual(duplicated.name, "Test Wedding Copy")
        XCTAssertEqual(store.listEvents().count, 2)
        try store.deleteEvent(id: duplicated.id)
        XCTAssertEqual(store.listEvents().count, 1)

        // Event-specific template isolation, import, duplicate & delete
        let sharedURL = paths.templatesDir.appendingPathComponent("strip.json")
        try engine.document.save(to: sharedURL)
        XCTAssertEqual(store.listTemplates().count, 1)
        XCTAssertEqual(store.listTemplates(forEventID: ev.id).count, 0)

        let importedURL = try store.importSharedTemplate(url: sharedURL, toEventID: ev.id)
        XCTAssertEqual(store.listTemplates(forEventID: ev.id).count, 1)

        let dupEvent = try store.duplicateEvent(ev)
        XCTAssertEqual(store.listTemplates(forEventID: dupEvent.id).count, 1)
        try store.deleteEvent(id: dupEvent.id)

        let dupURL = try store.duplicateTemplate(url: importedURL, forEventID: ev.id)
        XCTAssertEqual(store.listTemplates(forEventID: ev.id).count, 2)
        try store.deleteTemplate(url: dupURL)
        XCTAssertEqual(store.listTemplates(forEventID: ev.id).count, 1)
    }

    func testPreferencesStorePreservesComments() throws {
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-pref-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        try "# keep this comment\n[Operator]\nTHEME = dark\n".write(to: paths.configFile, atomically: true, encoding: .utf8)

        let prefs = StudioPreferencesStore(paths: paths)
        prefs.writeValue(section: "Operator", key: "THEME", value: "studio_stone")
        prefs.writeValue(section: "Operator", key: "ACCENT", value: "#1F7A4C")
        XCTAssertEqual(prefs.readValue(section: "Operator", key: "THEME"), "studio_stone")
        XCTAssertEqual(prefs.readValue(section: "Operator", key: "ACCENT"), "#1F7A4C")
        let raw = try String(contentsOf: paths.configFile, encoding: .utf8)
        XCTAssertTrue(raw.contains("# keep this comment"))
    }

    func testDriveAccountsAndWatchlistDeduplication() throws {
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-drive-test-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()

        // OAuth installed client JSON parsing
        let googleJSON = """
        {"installed":{"client_id":"12345.apps.googleusercontent.com","client_secret":"secret-xyz"}}
        """.data(using: .utf8)!
        let parsed = try DriveOAuthClientConfig.parse(data: googleJSON)
        XCTAssertEqual(parsed.clientID, "12345.apps.googleusercontent.com")
        XCTAssertEqual(parsed.clientSecret, "secret-xyz")

        let drive = GoogleDriveClient(paths: paths)
        try drive.saveOAuthClient(parsed)
        XCTAssertEqual(drive.loadOAuthClient(), parsed)

        // Multi-account persistence
        let a1 = DriveAccount(email: "studio@example.com", displayName: "Studio", accessToken: "t1", refreshToken: "r1", expiresAt: Date().addingTimeInterval(3600))
        let a2 = DriveAccount(email: "client@example.com", displayName: "Client", accessToken: "t2", refreshToken: "r2", expiresAt: Date().addingTimeInterval(3600))
        _ = try drive.upsertAccount(a1)
        _ = try drive.upsertAccount(a2)
        XCTAssertEqual(drive.loadAccounts().count, 2)
        _ = try drive.removeAccount(id: a1.id)
        XCTAssertEqual(drive.loadAccounts().count, 1)

        // Watchlist scanner + raw/ routing + ledger deduplication
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Gala")
        try store.saveEvent(ev)
        let dummyJPG = Data(repeating: 0xAB, count: 128)
        _ = try store.saveCompletedSession(event: ev, captureImages: [dummyJPG, dummyJPG], collageJPEG: dummyJPG)

        let scanner = SessionWatchlistScanner(paths: paths)
        let finalsOnly = scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: false)
        XCTAssertEqual(finalsOnly.count, 1)
        XCTAssertFalse(finalsOnly[0].isRawOriginal)

        let withRaw = scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: true)
        XCTAssertEqual(withRaw.count, 3)
        XCTAssertEqual(withRaw.filter(\.isRawOriginal).count, 2)

        // Mark first item uploaded in ledger -> should be skipped on next scan
        let entry = WatchlistLedgerEntry(key: finalsOnly[0].ledgerKey, fileSize: 128, driveFileID: "fid1", shareURL: "https://drive.google.com/file/d/fid1/view")
        try scanner.saveLedger([entry.key: entry], forEventID: ev.id)
        XCTAssertEqual(scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: false).count, 0)
        XCTAssertEqual(scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: true).count, 2)

        // gPhoto2 --auto-detect parser
        let sampleDetect = """
        Model                          Port
        ----------------------------------------------------------
        Sony ZV-E10                    usb:001,004
        """
        XCTAssertEqual(CameraEngine.parseAutoDetectOutput(sampleDetect), "Sony ZV-E10")
        XCTAssertNil(CameraEngine.parseAutoDetectOutput("Model  Port\n----\n"))
    }
}
