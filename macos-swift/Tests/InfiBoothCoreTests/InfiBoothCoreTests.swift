import AppKit
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers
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

    func testPerformancePrimitivesAndHeaderOnlyListing() throws {
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-perf-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)

        // 1. Backward-compatible EventSettings.driveFolderURL
        let legacyJSON = #"{"countdown":4,"between_shot_delay":1}"#.data(using: .utf8)!
        let decodedLegacy = try JSONDecoder().decode(EventSettings.self, from: legacyJSON)
        XCTAssertNil(decodedLegacy.driveFolderURL)
        let withFolder = EventSettings(driveFolderURL: "https://drive.google.com/drive/folders/abc123")
        let roundTripped = try JSONDecoder().decode(EventSettings.self, from: JSONEncoder().encode(withFolder))
        XCTAssertEqual(roundTripped.driveFolderURL, "https://drive.google.com/drive/folders/abc123")

        // 2. Header-only listTemplates reads name without decoding assets/layers
        let minimal = #"{"schema_version":3,"name":"Fast Header Strip","assets":{"a":{"filename":"x.png","data":"AAAA"}}}"#
        try minimal.write(to: paths.templatesDir.appendingPathComponent("fast.json"), atomically: true, encoding: .utf8)
        XCTAssertEqual(store.listTemplates().first?.name, "Fast Header Strip")

        // 3. QR cache returns identical cached instance & thumbnailImage downsamples
        let qr1 = try XCTUnwrap(CollageRenderer.qrCodeImage(for: "https://example.com/cached", size: 200))
        let qr2 = try XCTUnwrap(CollageRenderer.qrCodeImage(for: "https://example.com/cached", size: 200))
        XCTAssertTrue(qr1 === qr2)

        // 4. saveCompletedSession writes outputs/collage_small.jpg and listSessions selects it as previewImageURL
        let ev = EventRecord(name: "Perf Event")
        try store.saveEvent(ev)
        let doc = LayoutDocument(name: "Wide", page: LayoutPage(width: 1200, height: 800))
        let img = try XCTUnwrap(CollageRenderer.render(document: doc, photos: [], scale: 1.0))
        let jpg = try XCTUnwrap(CollageRenderer.jpegData(from: img))
        let saved = try store.saveCompletedSession(event: ev, captureImages: [jpg], collageJPEG: jpg)
        let smallURL = saved.directory.appendingPathComponent("outputs/collage_small.jpg")
        XCTAssertTrue(FileManager.default.fileExists(atPath: smallURL.path))
        XCTAssertEqual(saved.previewImageURL?.lastPathComponent, "collage_small.jpg")
        let thumb = try XCTUnwrap(CollageRenderer.thumbnailImage(at: smallURL, maxPixelSize: 360))
        XCTAssertLessThanOrEqual(max(thumb.size.width, thumb.size.height), 361)

        // 5. Batch preference writes preserve comments
        try "# header\n[Operator]\nTHEME = dark\n".write(to: paths.configFile, atomically: true, encoding: .utf8)
        let prefs = StudioPreferencesStore(paths: paths)
        prefs.writeBatch([
            (section: "Operator", key: "THEME", value: "studio_stone"),
            (section: "Operator", key: "UI_SCALE", value: "1.15"),
        ])
        XCTAssertEqual(prefs.readValue(section: "Operator", key: "THEME"), "studio_stone")
        XCTAssertEqual(prefs.readValue(section: "Operator", key: "UI_SCALE"), "1.15")
        XCTAssertTrue((try String(contentsOf: paths.configFile, encoding: .utf8)).contains("# header"))
    }

    private func makeTestPNG(width: Int, height: Int, hasAlpha: Bool, draw: (CGContext) -> Void) throws -> Data {
        let cs = CGColorSpace(name: CGColorSpace.sRGB)!
        let info = hasAlpha ? CGImageAlphaInfo.premultipliedLast.rawValue : CGImageAlphaInfo.noneSkipLast.rawValue
        let ctx = try XCTUnwrap(CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: cs, bitmapInfo: info))
        ctx.translateBy(x: 0, y: CGFloat(height))
        ctx.scaleBy(x: 1, y: -1)
        draw(ctx)
        let cg = try XCTUnwrap(ctx.makeImage())
        let out = NSMutableData()
        let dest = try XCTUnwrap(CGImageDestinationCreateWithData(out, UTType.png.identifier as CFString, 1, nil))
        CGImageDestinationAddImage(dest, cg, nil)
        XCTAssertTrue(CGImageDestinationFinalize(dest))
        return out as Data
    }

    func testFrameCutoutDetectorAndSmartOverlayImport() throws {
        // 1080x1920 overlay with outer 12px transparent border (ignored), tiny 14x14 speck (ignored),
        // and 3 staggered enclosed photo openings matching a real photobooth strip.
        let overlayPNG = try makeTestPNG(width: 1080, height: 1920, hasAlpha: true) { ctx in
            ctx.clear(CGRect(x: 0, y: 0, width: 1080, height: 1920))
            ctx.setFillColor(CGColor(red: 0.12, green: 0.12, blue: 0.14, alpha: 1.0))
            ctx.fill(CGRect(x: 12, y: 12, width: 1056, height: 1896))
            ctx.clear(CGRect(x: 52, y: 271, width: 860, height: 486))
            ctx.clear(CGRect(x: 166, y: 797, width: 860, height: 486))
            ctx.clear(CGRect(x: 52, y: 1323, width: 860, height: 486))
            ctx.clear(CGRect(x: 960, y: 80, width: 14, height: 14))
        }

        let analysis = try XCTUnwrap(FrameCutoutDetector.analyze(imageData: overlayPNG, bleedPixels: 4.0))
        XCTAssertTrue(analysis.hasTransparency)
        XCTAssertEqual(analysis.pixelWidth, 1080)
        XCTAssertEqual(analysis.pixelHeight, 1920)
        XCTAssertEqual(analysis.cutouts.count, 3)

        // Expected rects expanded by 4px bleed on each side
        XCTAssertEqual(analysis.cutouts[0].x, 48, accuracy: 6)
        XCTAssertEqual(analysis.cutouts[0].y, 267, accuracy: 6)
        XCTAssertEqual(analysis.cutouts[0].width, 868, accuracy: 8)
        XCTAssertEqual(analysis.cutouts[0].height, 494, accuracy: 8)

        XCTAssertEqual(analysis.cutouts[1].x, 162, accuracy: 6)
        XCTAssertEqual(analysis.cutouts[1].y, 793, accuracy: 6)

        XCTAssertEqual(analysis.cutouts[2].x, 48, accuracy: 6)
        XCTAssertEqual(analysis.cutouts[2].y, 1319, accuracy: 6)

        // Smart import on starter document resizes canvas, places Photo 1..3 BEHIND overlay, 1-step undo
        var engine = LayoutEditorEngine(document: LayoutDocument(name: "Starter", page: LayoutPage(width: 600, height: 1800)))
        _ = engine.addPhotoLayer()
        engine.isDirty = false
        let outcome = engine.importArtworkSmart(filename: "halloween.png", imageData: overlayPNG, bleedPixels: 4.0)
        XCTAssertEqual(outcome.placement, "overlay")
        XCTAssertEqual(outcome.detectedCutoutCount, 3)
        XCTAssertEqual(outcome.autoAddedSlotCount, 3)
        XCTAssertTrue(outcome.resizedCanvas)
        XCTAssertEqual(engine.document.page.width, 1080)
        XCTAssertEqual(engine.document.page.height, 1920)
        XCTAssertEqual(engine.document.layers.count, 4)
        XCTAssertEqual(engine.document.layers[0].type, .photo)
        XCTAssertEqual(engine.document.layers[1].type, .photo)
        XCTAssertEqual(engine.document.layers[2].type, .photo)
        XCTAssertEqual(engine.document.layers[3].type, .image)
        XCTAssertEqual(engine.document.layers[0].source, 0)
        XCTAssertEqual(engine.document.layers[1].source, 1)
        XCTAssertEqual(engine.document.layers[2].source, 2)
        XCTAssertTrue(engine.undo())
        XCTAssertEqual(engine.document.page.width, 600)
        XCTAssertEqual(engine.document.layers.count, 1)

        // Opaque image goes to bottom (index 0) as background without adding photo slots
        let opaquePNG = try makeTestPNG(width: 600, height: 1800, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(red: 0.9, green: 0.85, blue: 0.75, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 600, height: 1800))
        }
        let bgOutcome = engine.importArtworkSmart(filename: "bg.png", imageData: opaquePNG)
        XCTAssertEqual(bgOutcome.placement, "background")
        XCTAssertEqual(bgOutcome.autoAddedSlotCount, 0)
        XCTAssertEqual(engine.document.layers[0].type, .image)
        XCTAssertEqual(engine.document.layers[1].type, .photo)

        // Duplicate-strip 2x3 column pairing (left + right columns share sources 0, 1, 2)
        var dupEngine = LayoutEditorEngine(document: LayoutDocument(page: LayoutPage(width: 1200, height: 1800)))
        for row in 0..<3 {
            let y = Double(120 + row * 540)
            dupEngine.document.layers.append(LayoutLayer(type: .photo, name: "L\(row)", x: 40, y: y, width: 500, height: 420, source: row * 2))
            dupEngine.document.layers.append(LayoutLayer(type: .photo, name: "R\(row)", x: 660, y: y, width: 500, height: 420, source: row * 2 + 1))
        }
        dupEngine.pairDuplicateStripSources()
        let sources = dupEngine.document.layers.compactMap(\.source)
        XCTAssertEqual(sources, [0, 0, 1, 1, 2, 2])
    }
}
