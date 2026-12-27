import AppKit
import AVFoundation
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
        engine.isUntouchedStarter = true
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

    func testPhotoPresetsAspectLockAndEditorCommands() throws {
        // Legacy layer JSON without lock_aspect_ratio decodes cleanly
        let legacyLayerJSON = #"{"id":"l1","type":"photo","name":"Photo 1","x":10,"y":20,"width":300,"height":200,"rotation":0,"opacity":1,"visible":true,"locked":false,"source":0}"#.data(using: .utf8)!
        let decoded = try JSONDecoder().decode(LayoutLayer.self, from: legacyLayerJSON)
        XCTAssertNil(decoded.lockAspectRatio)

        var engine = LayoutEditorEngine(document: LayoutDocument(page: LayoutPage(width: 1200, height: 1800)))
        let p1 = engine.addPhotoLayer()
        engine.updateLayer(id: p1.id) {
            $0.x = 150; $0.y = 200; $0.width = 600; $0.height = 600
        }

        // Apply 3:2 DSLR preset with aspect lock -> preserves center, sets W/H == 1.5
        engine.applyAspectPreset(.dslr3x2, to: p1.id, lockAspect: true)
        let afterPreset = try XCTUnwrap(engine.document.layers.first(where: { $0.id == p1.id }))
        XCTAssertEqual(afterPreset.width, 600, accuracy: 0.5)
        XCTAssertEqual(afterPreset.height, 400, accuracy: 0.5)
        XCTAssertEqual(afterPreset.x + afterPreset.width / 2, 450, accuracy: 0.5)
        XCTAssertEqual(afterPreset.y + afterPreset.height / 2, 500, accuracy: 0.5)
        XCTAssertEqual(afterPreset.lockAspectRatio, true)

        // Aspect-locked resize by width computes height = width / 1.5
        engine.resizeLayer(id: p1.id, newWidth: 450, newHeight: nil)
        XCTAssertEqual(engine.document.layers[0].width, 450, accuracy: 0.5)
        XCTAssertEqual(engine.document.layers[0].height, 300, accuracy: 0.5)

        // Aspect-locked resize by height computes width = height * 1.5
        engine.resizeLayer(id: p1.id, newWidth: nil, newHeight: 600)
        XCTAssertEqual(engine.document.layers[0].width, 900, accuracy: 0.5)
        XCTAssertEqual(engine.document.layers[0].height, 600, accuracy: 0.5)

        // Match live camera sensor aspect (16:9)
        engine.applySensorAspect(width: 1920, height: 1080, to: p1.id, lockAspect: true)
        XCTAssertEqual(engine.document.layers[0].width / engine.document.layers[0].height, 16.0 / 9.0, accuracy: 0.02)

        // Crop pan/zoom clamping + reset
        engine.setPhotoCrop(id: p1.id, x: 1.5, y: -0.2, zoom: 6.0)
        XCTAssertEqual(engine.document.layers[0].crop?.x, 1.0)
        XCTAssertEqual(engine.document.layers[0].crop?.y, 0.0)
        XCTAssertEqual(engine.document.layers[0].crop?.zoom, 4.0)
        engine.resetPhotoCrop(id: p1.id)
        XCTAssertEqual(engine.document.layers[0].crop, LayoutCrop(x: 0.5, y: 0.5, zoom: 1.0))

        // Multi-select toggle + nudge (skips locked layers)
        let p2 = engine.addPhotoLayer()
        engine.updateLayer(id: p2.id) { $0.x = 100; $0.y = 900; $0.width = 400; $0.height = 300; $0.locked = true }
        engine.toggleSelection(id: p1.id, additive: false)
        engine.toggleSelection(id: p2.id, additive: true)
        XCTAssertEqual(Set(engine.selectedIDs), Set([p1.id, p2.id]))
        let p1StartX = engine.document.layers[0].x
        let p2StartX = engine.document.layers[1].x
        engine.nudgeSelected(dx: 10, dy: -10)
        XCTAssertEqual(engine.document.layers[0].x, p1StartX + 10, accuracy: 0.01)
        XCTAssertEqual(engine.document.layers[1].x, p2StartX, accuracy: 0.01)

        // Unlock p2 -> matchAllPhotoSlotsToSelected + autoNumberPhotoSources
        engine.document.layers[1].locked = false
        engine.selectedIDs = [p1.id]
        engine.matchAllPhotoSlotsToSelected()
        XCTAssertEqual(engine.document.layers[1].width, engine.document.layers[0].width, accuracy: 0.5)
        XCTAssertEqual(engine.document.layers[1].height, engine.document.layers[0].height, accuracy: 0.5)

        engine.document.layers[0].source = 4
        engine.document.layers[1].source = 4
        engine.autoNumberPhotoSources()
        XCTAssertEqual(engine.document.layers.compactMap(\.source), [0, 1])

        // Rename, copy/paste, reorder, lock/visibility toggles + undo
        engine.renameLayer(id: p1.id, name: "Hero Slot")
        XCTAssertEqual(engine.document.layers.first(where: { $0.id == p1.id })?.name, "Hero Slot")
        engine.selectedIDs = [p1.id]
        engine.toggleLockSelected()
        XCTAssertTrue(engine.document.layers.first(where: { $0.id == p1.id })?.locked == true)
        engine.toggleVisibilitySelected()
        XCTAssertTrue(engine.document.layers.first(where: { $0.id == p1.id })?.visible == false)
        XCTAssertTrue(engine.undo())
        XCTAssertTrue(engine.document.layers.first(where: { $0.id == p1.id })?.visible == true)
        XCTAssertTrue(engine.undo())
        XCTAssertTrue(engine.document.layers.first(where: { $0.id == p1.id })?.locked == false)
        let copied = engine.copySelectedLayers()
        engine.pasteLayers(copied)
        XCTAssertEqual(engine.document.layers.count, 3)
        let topID = engine.document.layers[2].id
        engine.reorderLayer(id: topID, toIndex: 0)
        XCTAssertEqual(engine.document.layers[0].id, topID)
    }

    @MainActor
    func testCameraProcessTimeoutAndResolutionPreset() throws {
        // Hung subprocess must time out and terminate quickly
        let start = Date()
        let timedOut = CameraEngine.runProcessWithTimeout(
            executablePath: "/bin/sleep",
            arguments: ["5"],
            timeoutSeconds: 0.25
        )
        let elapsed = Date().timeIntervalSince(start)
        XCTAssertNil(timedOut)
        XCTAssertLessThan(elapsed, 1.5)

        // Normal subprocess succeeds and captures stdout
        let ok = try XCTUnwrap(CameraEngine.runProcessWithTimeout(
            executablePath: "/bin/echo",
            arguments: ["hello"],
            timeoutSeconds: 2.0
        ))
        XCTAssertEqual(ok.status, 0)
        XCTAssertEqual(String(data: ok.stdout, encoding: .utf8), "hello\n")

        // Resolution preset & off-tab preview pause
        let engine = CameraEngine()
        XCTAssertEqual(engine.resolutionPreset, .maxPhoto)
        engine.setResolutionPreset(.hd1080p)
        XCTAssertEqual(engine.resolutionPreset, .hd1080p)
        engine.setPreviewActive(false)
        XCTAssertTrue(engine.isPreviewPaused)
        engine.setPreviewActive(true)
        XCTAssertFalse(engine.isPreviewPaused)
    }

    func testReviewFixesDataSafetyCropAspectLockAndContainAlignment() throws {
        // Fix #4: Dropping transparent watermark onto a SAVED 1-slot frame must NOT delete the slot or shrink canvas
        let watermarkPNG = try makeTestPNG(width: 300, height: 200, hasAlpha: true) { ctx in
            ctx.clear(CGRect(x: 0, y: 0, width: 300, height: 200))
            ctx.setFillColor(CGColor(red: 0.1, green: 0.1, blue: 0.1, alpha: 1))
            ctx.fill(CGRect(x: 10, y: 10, width: 280, height: 180))
            ctx.clear(CGRect(x: 50, y: 40, width: 200, height: 120))
        }
        var savedEngine = LayoutEditorEngine(document: LayoutDocument(
            name: "Saved 4x6",
            page: LayoutPage(width: 1200, height: 1800),
            layers: [LayoutLayer(type: .photo, name: "Hero", x: 100, y: 100, width: 1000, height: 1200, source: 0)]
        ))
        savedEngine.isDirty = false
        // isUntouchedStarter defaults to false for loaded/saved documents
        let wmOutcome = savedEngine.importArtworkSmart(filename: "logo.png", imageData: watermarkPNG)
        XCTAssertEqual(wmOutcome.autoAddedSlotCount, 0)
        XCTAssertFalse(wmOutcome.resizedCanvas)
        XCTAssertEqual(savedEngine.document.page.width, 1200)
        XCTAssertEqual(savedEngine.document.page.height, 1800)
        XCTAssertEqual(savedEngine.document.layers.count, 2)
        XCTAssertEqual(savedEngine.document.layers[0].name, "Hero")

        // Fix #6: drawImageCover must NEVER leave blank margins at crop.x = 0.0 or crop.x = 1.0
        let redPhotoPNG = try makeTestPNG(width: 400, height: 200, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.9, green: 0.1, blue: 0.1, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 400, height: 200))
        }
        for (cx, cy) in [(0.0, 0.0), (1.0, 1.0)] {
            let cropDoc = LayoutDocument(
                page: LayoutPage(width: 200, height: 200),
                layers: [LayoutLayer(type: .photo, name: "P1", x: 0, y: 0, width: 200, height: 200, source: 0, crop: LayoutCrop(x: cx, y: cy, zoom: 1.0))]
            )
            let cropCG = try XCTUnwrap(CollageRenderer.renderCGImage(document: cropDoc, photoJPEGs: [redPhotoPNG], scale: 1.0))
            // Sample opposite corners: both must be red, NOT white paper margin!
            let rep = NSBitmapImageRep(cgImage: cropCG)
            let topLeft = try XCTUnwrap(rep.colorAt(x: 10, y: 10)?.usingColorSpace(.sRGB))
            let bottomRight = try XCTUnwrap(rep.colorAt(x: 190, y: 190)?.usingColorSpace(.sRGB))
            XCTAssertGreaterThan(topLeft.redComponent, 0.75)
            XCTAssertLessThan(topLeft.greenComponent, 0.25)
            XCTAssertGreaterThan(bottomRight.redComponent, 0.75)
            XCTAssertLessThan(bottomRight.greenComponent, 0.25)
        }

        // Fix #9: Aspect-locked wide slot (400x100 = 4:1) must NOT break ratio when shrunk below 24*ratio
        var aspectEngine = LayoutEditorEngine(document: LayoutDocument(
            page: LayoutPage(width: 1000, height: 1000),
            layers: [LayoutLayer(type: .photo, name: "Wide", x: 100, y: 100, width: 400, height: 100, lockAspectRatio: true, source: 0)]
        ))
        aspectEngine.resizeLayer(id: aspectEngine.document.layers[0].id, newWidth: 40, newHeight: nil)
        let shrunk = aspectEngine.document.layers[0]
        XCTAssertGreaterThanOrEqual(shrunk.height, 24.0)
        XCTAssertEqual(shrunk.width / shrunk.height, 4.0, accuracy: 0.1)

        // Fix #10: aspectFitRect aligns contain-mode overlay with autoPlacePhotoSlots
        let fit = CollageRenderer.aspectFitRect(imageSize: CGSize(width: 1000, height: 500), in: CGRect(x: 0, y: 0, width: 1000, height: 1000))
        XCTAssertEqual(fit.origin.x, 0, accuracy: 0.5)
        XCTAssertEqual(fit.origin.y, 250, accuracy: 0.5)
        XCTAssertEqual(fit.width, 1000, accuracy: 0.5)
        XCTAssertEqual(fit.height, 500, accuracy: 0.5)

        // Fix #7: SessionSummary carries fullImageURL without body FileManager check
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-rev-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Review Event")
        try store.saveEvent(ev)
        let saved = try store.saveCompletedSession(event: ev, captureImages: [redPhotoPNG], collageJPEG: redPhotoPNG)
        XCTAssertEqual(saved.fullImageURL?.lastPathComponent, "collage.jpg")
        XCTAssertEqual(store.listSessions(eventID: ev.id).first?.fullImageURL?.lastPathComponent, "collage.jpg")

        // Fix #8: Same-length data URIs with identical head/tail but different middle bytes must not collide
        let midA = "data:image/png;base64," + String(repeating: "A", count: 80) + "BBBB" + String(repeating: "A", count: 80)
        let midB = "data:image/png;base64," + String(repeating: "A", count: 80) + "CCCC" + String(repeating: "A", count: 80)
        XCTAssertNotEqual(CollageRenderer.cacheKeyForTesting(midA), CollageRenderer.cacheKeyForTesting(midB))
    }

    func testPhotoFiltersMirrorOrientationAndAnimatedGIF() throws {
        // Build asymmetric image: red left half, blue right half (200x100)
        let splitPNG = try makeTestPNG(width: 200, height: 100, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.9, green: 0.1, blue: 0.1, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 100, height: 100))
            ctx.setFillColor(CGColor(srgbRed: 0.1, green: 0.1, blue: 0.9, alpha: 1.0))
            ctx.fill(CGRect(x: 100, y: 0, width: 100, height: 100))
        }
        let splitSrc = try XCTUnwrap(CGImageSourceCreateWithData(splitPNG as CFData, nil))
        let splitCG = try XCTUnwrap(CGImageSourceCreateImageAtIndex(splitSrc, 0, nil))
        let splitJPEG = try XCTUnwrap(CollageRenderer.jpegData(from: splitCG, quality: 0.95))

        // Fast path: mirror=false, filter=.none returns exact bytes untouched
        let untouched = PhotoProcessor.processJPEGData(splitJPEG, mirror: false, filter: .none)
        XCTAssertEqual(untouched, splitJPEG)

        // Horizontal mirror swaps left (red) and right (blue)
        let mirroredCG = PhotoProcessor.process(cgImage: splitCG, mirror: true, filter: .none)
        let mirroredRep = NSBitmapImageRep(cgImage: mirroredCG)
        let leftPx = try XCTUnwrap(mirroredRep.colorAt(x: 20, y: 50)?.usingColorSpace(.sRGB))
        let rightPx = try XCTUnwrap(mirroredRep.colorAt(x: 180, y: 50)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(leftPx.blueComponent, 0.7)
        XCTAssertLessThan(leftPx.redComponent, 0.3)
        XCTAssertGreaterThan(rightPx.redComponent, 0.7)
        XCTAssertLessThan(rightPx.blueComponent, 0.3)

        // EXIF orientation=6 (90 deg CW): makeTestPNG uses top-left origin so y=0..100 is TOP (red), y=100..200 is BOTTOM (blue)
        // After 90 deg CW: top(red)->right, bottom(blue)->left. After horizontal mirror: left=red, right=blue.
        let rawTopBottomPNG = try makeTestPNG(width: 120, height: 200, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.9, green: 0.1, blue: 0.1, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 120, height: 100))
            ctx.setFillColor(CGColor(srgbRed: 0.1, green: 0.1, blue: 0.9, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 100, width: 120, height: 100))
        }
        let tbSrc = try XCTUnwrap(CGImageSourceCreateWithData(rawTopBottomPNG as CFData, nil))
        let tbCG = try XCTUnwrap(CGImageSourceCreateImageAtIndex(tbSrc, 0, nil))
        let orientedData = NSMutableData()
        let dest = try XCTUnwrap(CGImageDestinationCreateWithData(orientedData, UTType.jpeg.identifier as CFString, 1, nil))
        let props: [CFString: Any] = [kCGImagePropertyOrientation: 6, kCGImageDestinationLossyCompressionQuality: 0.95]
        CGImageDestinationAddImage(dest, tbCG, props as CFDictionary)
        XCTAssertTrue(CGImageDestinationFinalize(dest))

        let mirroredPortraitJPEG = PhotoProcessor.processJPEGData(orientedData as Data, mirror: true, filter: .none)
        let mpSrc = try XCTUnwrap(CGImageSourceCreateWithData(mirroredPortraitJPEG as CFData, nil))
        let mpCG = try XCTUnwrap(CGImageSourceCreateImageAtIndex(mpSrc, 0, nil))
        // After orientation 6, 120x200 becomes 200x120 (wide); upright right was red, so mirrored left must be red!
        XCTAssertEqual(mpCG.width, 200)
        XCTAssertEqual(mpCG.height, 120)
        let mpRep = NSBitmapImageRep(cgImage: mpCG)
        let mpLeft = try XCTUnwrap(mpRep.colorAt(x: 20, y: 60)?.usingColorSpace(.sRGB))
        let mpRight = try XCTUnwrap(mpRep.colorAt(x: 180, y: 60)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(mpLeft.redComponent, 0.7)
        XCTAssertGreaterThan(mpRight.blueComponent, 0.7)

        // B&W filter removes chroma
        let bwCG = PhotoProcessor.process(cgImage: splitCG, mirror: false, filter: .bw)
        let bwRep = NSBitmapImageRep(cgImage: bwCG)
        let bwLeft = try XCTUnwrap(bwRep.colorAt(x: 20, y: 50)?.usingColorSpace(.sRGB))
        XCTAssertLessThan(abs(bwLeft.redComponent - bwLeft.greenComponent), 0.05)
        XCTAssertLessThan(abs(bwLeft.greenComponent - bwLeft.blueComponent), 0.05)

        // Animated GIF: < 2 frames returns nil; 3 frames (including mixed size) builds looping GIF
        XCTAssertNil(PhotoProcessor.exportAnimatedGIF(from: [splitJPEG]))
        let tallPNG = try makeTestPNG(width: 100, height: 180, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.1, green: 0.8, blue: 0.2, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 100, height: 180))
        }
        let tallSrc = try XCTUnwrap(CGImageSourceCreateWithData(tallPNG as CFData, nil))
        let tallCG = try XCTUnwrap(CGImageSourceCreateImageAtIndex(tallSrc, 0, nil))
        let tallJPEG = try XCTUnwrap(CollageRenderer.jpegData(from: tallCG, quality: 0.9))

        let gifData = try XCTUnwrap(PhotoProcessor.exportAnimatedGIF(
            from: [splitJPEG, mirroredPortraitJPEG, tallJPEG],
            frameDelay: 0.5,
            maxPixelSize: 160
        ))
        let gifSrc = try XCTUnwrap(CGImageSourceCreateWithData(gifData as CFData, nil))
        XCTAssertEqual(CGImageSourceGetCount(gifSrc), 3)
        let gifProps = try XCTUnwrap(CGImageSourceCopyProperties(gifSrc, nil) as? [CFString: Any])
        let gifDict = try XCTUnwrap(gifProps[kCGImagePropertyGIFDictionary] as? [CFString: Any])
        XCTAssertEqual(gifDict[kCGImagePropertyGIFLoopCount] as? Int, 0)
        let frame0 = try XCTUnwrap(CGImageSourceCreateImageAtIndex(gifSrc, 0, nil))
        let frame2 = try XCTUnwrap(CGImageSourceCreateImageAtIndex(gifSrc, 2, nil))
        XCTAssertLessThanOrEqual(max(frame0.width, frame0.height), 160)
        XCTAssertEqual(frame0.width, frame2.width)
        XCTAssertEqual(frame0.height, frame2.height)
    }

    @MainActor
    func testCameraDeviceResolutionMirrorFilterAndDryRun() async throws {
        let builtIn = VideoDeviceInfo(id: "built-in-cam", name: "FaceTime HD Camera", isExternal: false)
        let captureCard = VideoDeviceInfo(id: "camlink-4k", name: "Cam Link 4K", isExternal: true)

        // Exact match when preferred device is connected
        XCTAssertEqual(
            CameraEngine.resolveVideoDeviceID(preferredID: "camlink-4k", available: [builtIn, captureCard]),
            "camlink-4k"
        )
        // Graceful fallback when preferred external device was unplugged
        XCTAssertEqual(
            CameraEngine.resolveVideoDeviceID(preferredID: "unplugged-usb", available: [builtIn, captureCard]),
            "built-in-cam"
        )
        // Empty preferred defaults to first available
        XCTAssertEqual(
            CameraEngine.resolveVideoDeviceID(preferredID: "", available: [builtIn, captureCard]),
            "built-in-cam"
        )
        // Empty device list returns nil
        XCTAssertNil(CameraEngine.resolveVideoDeviceID(preferredID: "any", available: []))

        let engine = CameraEngine()
        XCTAssertFalse(engine.mirrorPhotos)
        XCTAssertEqual(engine.activeFilter, .none)
        engine.setMirrorPhotos(true)
        engine.setActiveFilter(.warmFilm)
        engine.setSelectedVideoDeviceID("camlink-4k")
        XCTAssertTrue(engine.mirrorPhotos)
        XCTAssertEqual(engine.activeFilter, .warmFilm)
        XCTAssertEqual(engine.selectedVideoDeviceID, "camlink-4k")

        // Dry run without a live camera returns nil cleanly and never crashes
        let dryRun = await engine.captureDryRunTestShot()
        XCTAssertNil(dryRun)
    }

    func testSessionAnimatedGIFPersistenceAndWatchlistSync() throws {
        // Legacy event JSON without generate_gif defaults to true
        let legacyJSON = #"{"countdown": 4, "between_shot_delay": 1}"#.data(using: .utf8)!
        let decodedSettings = try JSONDecoder().decode(EventSettings.self, from: legacyJSON)
        XCTAssertTrue(decodedSettings.generateGIF)

        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-gif-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "GIF Event")
        try store.saveEvent(ev)

        let p1 = try makeTestPNG(width: 120, height: 80, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.9, green: 0.2, blue: 0.2, alpha: 1))
            ctx.fill(CGRect(x: 0, y: 0, width: 120, height: 80))
        }
        let p2 = try makeTestPNG(width: 120, height: 80, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.2, green: 0.2, blue: 0.9, alpha: 1))
            ctx.fill(CGRect(x: 0, y: 0, width: 120, height: 80))
        }
        let gifBytes = try XCTUnwrap(PhotoProcessor.exportAnimatedGIF(from: [p1, p2], frameDelay: 0.5, maxPixelSize: 120))
        let saved = try store.saveCompletedSession(event: ev, captureImages: [p1, p2], collageJPEG: p1, animatedGIF: gifBytes)
        XCTAssertEqual(saved.gifURL?.lastPathComponent, "animated.gif")

        let listed = store.listSessions(eventID: ev.id)
        XCTAssertEqual(listed.first?.gifURL?.lastPathComponent, "animated.gif")

        let scanner = SessionWatchlistScanner(paths: paths)
        let pending = scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: false)
        XCTAssertEqual(pending.count, 2)
        XCTAssertTrue(pending.contains(where: { $0.fileURL.lastPathComponent == "collage.jpg" }))
        XCTAssertTrue(pending.contains(where: { $0.fileURL.lastPathComponent == "animated.gif" }))

        // Deduplicate once recorded in ledger
        var ledger: [String: WatchlistLedgerEntry] = [:]
        for item in pending {
            let sz = Int64((try? Data(contentsOf: item.fileURL).count) ?? 0)
            ledger[item.ledgerKey] = WatchlistLedgerEntry(key: item.ledgerKey, fileSize: sz, driveFileID: "id-\(item.uploadFilename)", shareURL: "https://example.com")
        }
        try scanner.saveLedger(ledger, forEventID: ev.id)
        XCTAssertTrue(scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: false).isEmpty)
    }

    @MainActor
    func testReviewFixPassEXIFMirrorCollageSessionUpdateAndCameraGuards() async throws {
        // C1: EXIF orientation 6 (90 deg CW) JPEG with mirror=false, filter=.none must render UPRIGHT in both
        // PhotoProcessor.decodeOrientedCGImage and CollageRenderer.renderCGImage (no sideways collage!).
        // makeTestPNG uses top-left origin: y=0..100 is TOP (red), y=100..200 is BOTTOM (blue) on 120x200 raw.
        // Rotated 90 deg CW (EXIF 6): 200x120 upright with LEFT=blue, RIGHT=red.
        let rawPNG = try makeTestPNG(width: 120, height: 200, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.9, green: 0.1, blue: 0.1, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 120, height: 100))
            ctx.setFillColor(CGColor(srgbRed: 0.1, green: 0.1, blue: 0.9, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 100, width: 120, height: 100))
        }
        let rawSrc = try XCTUnwrap(CGImageSourceCreateWithData(rawPNG as CFData, nil))
        let rawCG = try XCTUnwrap(CGImageSourceCreateImageAtIndex(rawSrc, 0, nil))
        let exif6Buf = NSMutableData()
        let exifDest = try XCTUnwrap(CGImageDestinationCreateWithData(exif6Buf, UTType.jpeg.identifier as CFString, 1, nil))
        let exifProps: [CFString: Any] = [kCGImagePropertyOrientation: 6, kCGImageDestinationLossyCompressionQuality: 0.95]
        CGImageDestinationAddImage(exifDest, rawCG, exifProps as CFDictionary)
        XCTAssertTrue(CGImageDestinationFinalize(exifDest))
        let exif6JPEG = exif6Buf as Data

        let orientedCG = try XCTUnwrap(PhotoProcessor.decodeOrientedCGImage(from: exif6JPEG))
        XCTAssertEqual(orientedCG.width, 200)
        XCTAssertEqual(orientedCG.height, 120)

        // Render EXIF-6 JPEG untouched through CollageRenderer into a 200x120 slot: left=blue, right=red
        let doc = LayoutDocument(
            page: LayoutPage(width: 200, height: 120),
            layers: [LayoutLayer(type: .photo, name: "P1", x: 0, y: 0, width: 200, height: 120, source: 0)]
        )
        let collageCG = try XCTUnwrap(CollageRenderer.renderCGImage(document: doc, photoJPEGs: [exif6JPEG], scale: 1.0))
        let rep = NSBitmapImageRep(cgImage: collageCG)
        let leftPx = try XCTUnwrap(rep.colorAt(x: 20, y: 60)?.usingColorSpace(.sRGB))
        let rightPx = try XCTUnwrap(rep.colorAt(x: 180, y: 60)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(leftPx.blueComponent, 0.7)
        XCTAssertGreaterThan(rightPx.redComponent, 0.7)

        // Upright pixel dimension helper honors EXIF 5..8 orientation swap
        let dims = PhotoProcessor.orientedPixelDimensions(of: exif6JPEG)
        XCTAssertEqual(dims.width, 200)
        XCTAssertEqual(dims.height, 120)

        // All filter presets produce valid output
        for preset in PhotoFilterPreset.allCases {
            let out = PhotoProcessor.process(cgImage: orientedCG, mirror: false, filter: preset)
            XCTAssertEqual(out.width, 200)
            XCTAssertEqual(out.height, 120)
        }

        // C3: Retaking a slot updates existingSessionID in place without duplicating sessions
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-update-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Retake Event")
        try store.saveEvent(ev)
        let first = try store.saveCompletedSession(event: ev, captureImages: [exif6JPEG, exif6JPEG], collageJPEG: exif6JPEG)
        let updated = try store.saveCompletedSession(
            event: ev,
            captureImages: [exif6JPEG, rawPNG],
            collageJPEG: rawPNG,
            existingSessionID: first.id
        )
        XCTAssertEqual(updated.id, first.id)
        XCTAssertEqual(store.listSessions(eventID: ev.id).count, 1)

        // C4 + I11: Non-webcam backend with no gphoto2 binary must return nil (never substitute preview/webcam)
        let cam = CameraEngine()
        cam.status = CameraStatusSnapshot(available: false, connecting: false, model: "", backend: .gphoto2, message: "Disconnected")
        cam.previewImage = NSImage(cgImage: orientedCG, size: NSSize(width: 200, height: 120))
        let shot = await cam.captureStillJPEGAsync()
        XCTAssertNil(shot)
    }

    func testPerPhotoFiltersVisualSwatchesAndNonDestructiveRendering() throws {
        // 6 curated presets including .crispFlash
        XCTAssertEqual(PhotoFilterPreset.allCases.count, 6)
        XCTAssertTrue(PhotoFilterPreset.allCases.contains(.crispFlash))

        let colorPNG = try makeTestPNG(width: 240, height: 160, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.92, green: 0.12, blue: 0.12, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 120, height: 160))
            ctx.setFillColor(CGColor(srgbRed: 0.12, green: 0.20, blue: 0.90, alpha: 1.0))
            ctx.fill(CGRect(x: 120, y: 0, width: 120, height: 160))
        }
        let src = try XCTUnwrap(CGImageSourceCreateWithData(colorPNG as CFData, nil))
        let cg = try XCTUnwrap(CGImageSourceCreateImageAtIndex(src, 0, nil))
        let colorJPEG = try XCTUnwrap(CollageRenderer.jpegData(from: cg, quality: 0.95))

        // Visual swatch generator produces all 6 presets <= 160px, with .bw grayscale and .none colored
        let swatches = PhotoProcessor.generateFilterSwatches(from: colorJPEG, maxPixelSize: 160)
        XCTAssertEqual(swatches.count, 6)
        let origSwatch = try XCTUnwrap(swatches[.none])
        let bwSwatch = try XCTUnwrap(swatches[.bw])
        XCTAssertLessThanOrEqual(max(origSwatch.width, origSwatch.height), 160)
        let origPx = try XCTUnwrap(NSBitmapImageRep(cgImage: origSwatch).colorAt(x: 15, y: 40)?.usingColorSpace(.sRGB))
        let bwPx = try XCTUnwrap(NSBitmapImageRep(cgImage: bwSwatch).colorAt(x: 15, y: 40)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(origPx.redComponent - origPx.blueComponent, 0.5)
        XCTAssertLessThan(abs(bwPx.redComponent - bwPx.blueComponent), 0.05)

        // Per-photo CollageRenderer: Slot 0 Original (red), Slot 1 Glam B&W (grayscale), tolerates shorter array
        let twoSlotDoc = LayoutDocument(
            page: LayoutPage(width: 200, height: 200),
            layers: [
                LayoutLayer(type: .photo, name: "P1", x: 0, y: 0, width: 200, height: 100, source: 0),
                LayoutLayer(type: .photo, name: "P2", x: 0, y: 100, width: 200, height: 100, source: 1),
            ]
        )
        let rendered = try XCTUnwrap(CollageRenderer.renderCGImage(
            document: twoSlotDoc,
            photoJPEGs: [colorJPEG, colorJPEG],
            photoFilters: [.none, .bw],
            scale: 1.0
        ))
        let rep = NSBitmapImageRep(cgImage: rendered)
        let slot0Px = try XCTUnwrap(rep.colorAt(x: 20, y: 40)?.usingColorSpace(.sRGB))
        let slot1Px = try XCTUnwrap(rep.colorAt(x: 20, y: 140)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(slot0Px.redComponent, 0.7)
        XCTAssertLessThan(slot0Px.blueComponent, 0.3)
        XCTAssertLessThan(abs(slot1Px.redComponent - slot1Px.greenComponent), 0.05)
        XCTAssertLessThan(abs(slot1Px.greenComponent - slot1Px.blueComponent), 0.05)

        // Shorter filter array safely defaults remaining slots to .none
        let fallbackRender = try XCTUnwrap(CollageRenderer.renderCGImage(
            document: twoSlotDoc,
            photoJPEGs: [colorJPEG, colorJPEG],
            photoFilters: [.bw],
            scale: 1.0
        ))
        let fbSlot1 = try XCTUnwrap(NSBitmapImageRep(cgImage: fallbackRender).colorAt(x: 20, y: 140)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(fbSlot1.redComponent, 0.7)

        // Per-photo animated GIF: Frame 0 color, Frame 1 grayscale
        let gifData = try XCTUnwrap(PhotoProcessor.exportAnimatedGIF(
            from: [colorJPEG, colorJPEG],
            filters: [.none, .bw],
            frameDelay: 0.5,
            maxPixelSize: 160
        ))
        let gifSrc = try XCTUnwrap(CGImageSourceCreateWithData(gifData as CFData, nil))
        XCTAssertEqual(CGImageSourceGetCount(gifSrc), 2)
        let f0 = try XCTUnwrap(CGImageSourceCreateImageAtIndex(gifSrc, 0, nil))
        let f1 = try XCTUnwrap(CGImageSourceCreateImageAtIndex(gifSrc, 1, nil))
        let f0Px = try XCTUnwrap(NSBitmapImageRep(cgImage: f0).colorAt(x: 15, y: 40)?.usingColorSpace(.sRGB))
        let f1Px = try XCTUnwrap(NSBitmapImageRep(cgImage: f1).colorAt(x: 15, y: 40)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(f0Px.redComponent - f0Px.blueComponent, 0.5)
        XCTAssertLessThan(abs(f1Px.redComponent - f1Px.blueComponent), 0.05)
    }

    @MainActor
    func testReviewFixPassPerPhotoFilterScaleDownAndDuplicateSlots() async throws {
        // Build distinct colored test JPEGs
        let redPNG = try makeTestPNG(width: 240, height: 160, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.92, green: 0.10, blue: 0.10, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 240, height: 160))
        }
        let redSrc = try XCTUnwrap(CGImageSourceCreateWithData(redPNG as CFData, nil))
        let redCG = try XCTUnwrap(CGImageSourceCreateImageAtIndex(redSrc, 0, nil))
        let redJPEG = try XCTUnwrap(CollageRenderer.jpegData(from: redCG, quality: 0.95))

        // Duplicate 2x6 strip: 6 layers referencing sources 0, 1, 2 on left & right columns
        let dupDoc = LayoutDocument(
            page: LayoutPage(width: 400, height: 300),
            layers: [
                LayoutLayer(type: .photo, name: "P1 L", x: 0, y: 0, width: 200, height: 100, source: 0),
                LayoutLayer(type: .photo, name: "P1 R", x: 200, y: 0, width: 200, height: 100, source: 0),
                LayoutLayer(type: .photo, name: "P2 L", x: 0, y: 100, width: 200, height: 100, source: 1),
                LayoutLayer(type: .photo, name: "P2 R", x: 200, y: 100, width: 200, height: 100, source: 1),
                LayoutLayer(type: .photo, name: "P3 L", x: 0, y: 200, width: 200, height: 100, source: 2),
                LayoutLayer(type: .photo, name: "P3 R", x: 200, y: 200, width: 200, height: 100, source: 2),
            ]
        )

        // I9: maxPhotoPixelSize downscales input photos cleanly + ignores extra trailing filter entries
        let rendered = try XCTUnwrap(CollageRenderer.renderCGImage(
            document: dupDoc,
            photoJPEGs: [redJPEG, redJPEG, redJPEG],
            photoFilters: [.none, .bw, .warmFilm, .crispFlash, .softGlam],
            scale: 1.0,
            maxPhotoPixelSize: 160
        ))
        let rep = NSBitmapImageRep(cgImage: rendered)
        let row0R = try XCTUnwrap(rep.colorAt(x: 300, y: 50)?.usingColorSpace(.sRGB))
        let row1L = try XCTUnwrap(rep.colorAt(x: 100, y: 150)?.usingColorSpace(.sRGB))
        let row1R = try XCTUnwrap(rep.colorAt(x: 300, y: 150)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(row0R.redComponent - row0R.blueComponent, 0.5)
        XCTAssertLessThan(abs(row1L.redComponent - row1L.greenComponent), 0.05)
        XCTAssertLessThan(abs(row1R.redComponent - row1R.greenComponent), 0.05)

        // I9: downscaleCGImage avoids redundant full-res decode+filter pass during savePendingSession
        let proofCG = try XCTUnwrap(CollageRenderer.downscaleCGImage(rendered, scale: 0.4))
        XCTAssertEqual(proofCG.width, 160)
        XCTAssertEqual(proofCG.height, 120)

        // I6: AVFoundation capture with bakeFilter=false must NOT leak pre-filtered previewImage when raw CG is absent
        let cam = CameraEngine()
        cam.status = CameraStatusSnapshot(available: true, connecting: false, model: "Test Webcam", backend: .webcam, message: "OK")
        cam.setActiveFilter(.bw)
        cam.previewImage = NSImage(cgImage: redCG, size: NSSize(width: 240, height: 160))
        let rawOnly = await cam.captureStillJPEGAsync(bakeFilter: false)
        XCTAssertNil(rawOnly)
    }

    func testBundledGPhotoRuntimeResolutionAndProcessEnvironment() throws {
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("infibooth-gphoto-bundle-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }

        let binDir = tmp.appendingPathComponent("gphoto2/bin", isDirectory: true)
        let camlibsDir = tmp.appendingPathComponent("gphoto2/camlibs", isDirectory: true)
        let iolibsDir = tmp.appendingPathComponent("gphoto2/iolibs", isDirectory: true)
        try fm.createDirectory(at: binDir, withIntermediateDirectories: true)
        try fm.createDirectory(at: camlibsDir, withIntermediateDirectories: true)
        try fm.createDirectory(at: iolibsDir, withIntermediateDirectories: true)

        let bundledBin = binDir.appendingPathComponent("gphoto2")
        try "#!/bin/sh\necho ok\n".write(to: bundledBin, atomically: true, encoding: .utf8)
        try fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: bundledBin.path)

        let fakeSystemBin = tmp.appendingPathComponent("sys-gphoto2")
        try "#!/bin/sh\necho sys\n".write(to: fakeSystemBin, atomically: true, encoding: .utf8)
        try fm.setAttributes([.posixPermissions: 0o755], ofItemAtPath: fakeSystemBin.path)

        // Bundled runtime takes priority over system candidates and exports CAMLIBS/IOLIBS
        let bundled = try XCTUnwrap(CameraEngine.resolveGPhotoRuntime(
            bundleResourceURL: tmp,
            systemCandidates: [fakeSystemBin.path]
        ))
        XCTAssertEqual(bundled.executablePath, bundledBin.path)
        XCTAssertEqual(bundled.environment["CAMLIBS"], camlibsDir.path)
        XCTAssertEqual(bundled.environment["IOLIBS"], iolibsDir.path)

        // Falls back cleanly to system binary when bundle has no embedded runtime
        let emptyBundle = tmp.appendingPathComponent("empty-bundle", isDirectory: true)
        try fm.createDirectory(at: emptyBundle, withIntermediateDirectories: true)
        let fallback = try XCTUnwrap(CameraEngine.resolveGPhotoRuntime(
            bundleResourceURL: emptyBundle,
            systemCandidates: ["/nonexistent/gphoto2", fakeSystemBin.path]
        ))
        XCTAssertEqual(fallback.executablePath, fakeSystemBin.path)
        XCTAssertTrue(fallback.environment.isEmpty)

        // Returns nil when neither bundled nor system binaries exist
        XCTAssertNil(CameraEngine.resolveGPhotoRuntime(
            bundleResourceURL: emptyBundle,
            systemCandidates: ["/nonexistent/gphoto2"]
        ))

        // Child process inherits custom environment overrides
        let envRes = try XCTUnwrap(CameraEngine.runProcessWithTimeout(
            executablePath: "/usr/bin/env",
            arguments: [],
            timeoutSeconds: 2.0,
            environment: ["INFIBOOTH_TEST_ENV": "bundled_ok"]
        ))
        XCTAssertEqual(envRes.status, 0)
        let envOut = try XCTUnwrap(String(data: envRes.stdout, encoding: .utf8))
        XCTAssertTrue(envOut.contains("INFIBOOTH_TEST_ENV=bundled_ok"))

        // Auto-detect parser handles carriage-return progress lines cleanly
        let progressDetect = "Loading drivers...\rModel                          Port\n----\nSony Alpha-A7 III              usb:001,007\n"
        XCTAssertEqual(CameraEngine.parseAutoDetectOutput(progressDetect), "Sony Alpha-A7 III")
    }

    func testCameraDisconnectReconnectThreshold() {
        XCTAssertFalse(CameraEngine.shouldTransitionToReconnect(consecutiveFailures: 0))
        XCTAssertFalse(CameraEngine.shouldTransitionToReconnect(consecutiveFailures: 4))
        XCTAssertTrue(CameraEngine.shouldTransitionToReconnect(consecutiveFailures: 5))
        XCTAssertTrue(CameraEngine.shouldTransitionToReconnect(consecutiveFailures: 8))
        XCTAssertTrue(CameraEngine.shouldTransitionToReconnect(consecutiveFailures: 1, threshold: 0))
    }

    func testDeleteSessionSafetyAndClientExport() throws {
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("infibooth-session-mgmt-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)

        let ev = EventRecord(name: "Client / Gala: 2026")
        try store.saveEvent(ev)

        let p1 = try makeTestPNG(width: 120, height: 80, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.9, green: 0.2, blue: 0.2, alpha: 1))
            ctx.fill(CGRect(x: 0, y: 0, width: 120, height: 80))
        }
        let p2 = try makeTestPNG(width: 120, height: 80, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.2, green: 0.3, blue: 0.9, alpha: 1))
            ctx.fill(CGRect(x: 0, y: 0, width: 120, height: 80))
        }
        let gif = try XCTUnwrap(PhotoProcessor.exportAnimatedGIF(from: [p1, p2], frameDelay: 0.5, maxPixelSize: 120))

        let s1 = try store.saveCompletedSession(event: ev, captureImages: [p1, p2], collageJPEG: p1, animatedGIF: gif)
        let s2 = try store.saveCompletedSession(event: ev, captureImages: [p2], collageJPEG: p2, animatedGIF: nil)
        XCTAssertEqual(store.listSessions(eventID: ev.id).count, 2)

        // Export client folder includes both collages and the 1 GIF under GIFs/
        let exportParent = tmp.appendingPathComponent("client-exports", isDirectory: true)
        try fm.createDirectory(at: exportParent, withIntermediateDirectories: true)
        let exported = try store.exportEventSessions(eventID: ev.id, eventName: ev.name, to: exportParent)
        XCTAssertEqual(exported.collageCount, 2)
        XCTAssertEqual(exported.gifCount, 1)
        let topFiles = try fm.contentsOfDirectory(atPath: exported.destinationURL.path)
        XCTAssertEqual(topFiles.filter { $0.hasSuffix(".jpg") }.count, 2)
        let gifFiles = try fm.contentsOfDirectory(atPath: exported.destinationURL.appendingPathComponent("GIFs").path)
        XCTAssertEqual(gifFiles.filter { $0.hasSuffix(".gif") }.count, 1)

        // Deleting s2 removes only s2 and leaves s1 intact
        try store.deleteSession(s2)
        let remaining = store.listSessions(eventID: ev.id)
        XCTAssertEqual(remaining.count, 1)
        XCTAssertEqual(remaining.first?.id, s1.id)

        // Safety guard refuses to delete paths outside eventsDir/sessions
        let outside = tmp.appendingPathComponent("do-not-delete", isDirectory: true)
        try fm.createDirectory(at: outside, withIntermediateDirectories: true)
        let badSession = SessionSummary(
            id: "bad", eventID: ev.id, eventName: ev.name, createdAt: "",
            status: "completed", captureCount: 0, directory: outside, previewImageURL: nil
        )
        XCTAssertThrowsError(try store.deleteSession(badSession))
        XCTAssertTrue(fm.fileExists(atPath: outside.path))
    }

    func testWatchlistDriveFolderLayoutOptions() throws {
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("infibooth-drive-layout-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)

        let ev = EventRecord(name: "Layout Test")
        try store.saveEvent(ev)
        let dummy = Data(repeating: 0xAA, count: 64)
        let saved = try store.saveCompletedSession(
            event: ev,
            captureImages: [dummy, dummy],
            collageJPEG: dummy,
            animatedGIF: dummy
        )
        let sidTag = "session_\(saved.id.prefix(8))"
        let scanner = SessionWatchlistScanner(paths: paths)

        // 1. Combined: finals at root, originals in shared raw/
        let flat = scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: true, folderLayout: .flatWithRaw)
        let flatCollage = try XCTUnwrap(flat.first(where: { $0.fileURL.lastPathComponent == "collage.jpg" }))
        let flatRaw = try XCTUnwrap(flat.first(where: { $0.isRawOriginal }))
        XCTAssertEqual(flatCollage.subfolderPath, [])
        XCTAssertEqual(flatCollage.uploadFilename, "\(sidTag)_collage.jpg")
        XCTAssertEqual(flatRaw.subfolderPath, ["raw"])
        XCTAssertTrue(flatRaw.uploadFilename.hasPrefix("\(sidTag)_photo_"))

        // 2. Per-session raw: finals at root, originals inside raw/<session>/
        let perRaw = scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: true, folderLayout: .perSessionRaw)
        let perRawCollage = try XCTUnwrap(perRaw.first(where: { $0.fileURL.lastPathComponent == "collage.jpg" }))
        let perRawShot = try XCTUnwrap(perRaw.first(where: { $0.isRawOriginal }))
        XCTAssertEqual(perRawCollage.subfolderPath, [])
        XCTAssertEqual(perRawCollage.uploadFilename, "\(sidTag)_collage.jpg")
        XCTAssertEqual(perRawShot.subfolderPath, ["raw", sidTag])
        XCTAssertEqual(perRawShot.uploadFilename, "photo_01.jpg")

        // 3. Separate folder per session: finals in <session>/, originals in <session>/raw/
        let perAll = scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: true, folderLayout: .perSessionAll)
        let perAllCollage = try XCTUnwrap(perAll.first(where: { $0.fileURL.lastPathComponent == "collage.jpg" }))
        let perAllGIF = try XCTUnwrap(perAll.first(where: { $0.fileURL.lastPathComponent == "animated.gif" }))
        let perAllShot = try XCTUnwrap(perAll.first(where: { $0.isRawOriginal }))
        XCTAssertEqual(perAllCollage.subfolderPath, [sidTag])
        XCTAssertEqual(perAllCollage.uploadFilename, "collage.jpg")
        XCTAssertEqual(perAllGIF.subfolderPath, [sidTag])
        XCTAssertEqual(perAllGIF.uploadFilename, "animated.gif")
        XCTAssertEqual(perAllShot.subfolderPath, [sidTag, "raw"])
        XCTAssertEqual(perAllShot.uploadFilename, "photo_01.jpg")
    }

    func testDriveLayoutPreviewTreeAndTemplateThumbnails() throws {
        // Live Drive folder tree preview reflects layout, raw toggle, and GIF toggle
        let flatNoRaw = DriveFolderLayout.flatWithRaw.previewTree(eventName: "Gala Night", includeRaw: false, includeGIF: true)
        XCTAssertTrue(flatNoRaw.contains("Gala Night/"))
        XCTAssertTrue(flatNoRaw.contains("session_1_collage.jpg"))
        XCTAssertTrue(flatNoRaw.contains("session_1_animated.gif"))
        XCTAssertFalse(flatNoRaw.contains("raw/"))

        let flatWithRaw = DriveFolderLayout.flatWithRaw.previewTree(eventName: "Gala Night", includeRaw: true, includeGIF: false)
        XCTAssertFalse(flatWithRaw.contains("animated.gif"))
        XCTAssertTrue(flatWithRaw.contains("raw/"))
        XCTAssertTrue(flatWithRaw.contains("session_1_photo_01.jpg"))

        let perRaw = DriveFolderLayout.perSessionRaw.previewTree(eventName: "Gala Night", includeRaw: true, includeGIF: true)
        XCTAssertTrue(perRaw.contains("raw/"))
        XCTAssertTrue(perRaw.contains("session_1/"))
        XCTAssertTrue(perRaw.contains("photo_01.jpg"))

        let perAll = DriveFolderLayout.perSessionAll.previewTree(eventName: "Gala Night", includeRaw: true, includeGIF: true)
        XCTAssertTrue(perAll.contains("session_1/"))
        XCTAssertTrue(perAll.contains("collage.jpg"))
        XCTAssertTrue(perAll.contains("raw/"))

        // Off-main template canvas thumbnail renders scaled preview + metadata and caches cleanly
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("infibooth-tpl-thumb-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }
        try fm.createDirectory(at: tmp, withIntermediateDirectories: true)

        var doc = LayoutDocument(name: "IG Strip", page: LayoutPage(width: 1080, height: 1920))
        doc.layers = [
            LayoutLayer(type: .photo, name: "Slot 1", x: 90, y: 120, width: 900, height: 500, source: 0),
            LayoutLayer(type: .photo, name: "Slot 2", x: 90, y: 680, width: 900, height: 500, source: 1),
            LayoutLayer(type: .text, name: "Title", x: 90, y: 1240, width: 900, height: 100, text: "Test"),
        ]
        let url = tmp.appendingPathComponent("ig-strip.json")
        try doc.save(to: url)

        let thumb = try XCTUnwrap(CollageRenderer.templateThumbnail(at: url, maxPixelSize: 240))
        XCTAssertEqual(thumb.pageWidth, 1080)
        XCTAssertEqual(thumb.pageHeight, 1920)
        XCTAssertEqual(thumb.photoSlotCount, 2)
        XCTAssertLessThanOrEqual(max(thumb.cgImage.width, thumb.cgImage.height), 240)
        XCTAssertEqual(Double(thumb.cgImage.width) / Double(thumb.cgImage.height), 1080.0 / 1920.0, accuracy: 0.03)

        // In-memory lookup returns the cached thumbnail without disk I/O
        let cached = try XCTUnwrap(CollageRenderer.cachedTemplateThumbnail(at: url, maxPixelSize: 240))
        XCTAssertEqual(cached.photoSlotCount, 2)
        XCTAssertEqual(cached.pageWidth, 1080)
    }

    func testVisualUXHelpersGIFSpeedPacingCropGuideAndCGImageSwatches() throws {
        // Legacy EventSettings JSON defaults gifFrameDelay to 0.65
        let legacyJSON = #"{"countdown":4,"between_shot_delay":2}"#.data(using: .utf8)!
        let decoded = try JSONDecoder().decode(EventSettings.self, from: legacyJSON)
        XCTAssertEqual(decoded.gifFrameDelay, 0.65, accuracy: 0.001)
        XCTAssertEqual(GIFSpeedPreset.nearest(to: 0.42), .fast)
        XCTAssertEqual(GIFSpeedPreset.nearest(to: 0.65), .normal)
        XCTAssertEqual(GIFSpeedPreset.nearest(to: 1.10), .slow)

        // Session pacing duration: 3 shots * 4s + 2 gaps * 2s = 16s
        XCTAssertEqual(decoded.estimatedSessionDurationSeconds(shotCount: 3), 16)
        XCTAssertEqual(decoded.estimatedSessionDurationSeconds(shotCount: 1), 4)

        // Primary photo aspect ratio + slot crop guide geometry
        let doc = LayoutDocument(
            page: LayoutPage(width: 1080, height: 1920),
            layers: [
                LayoutLayer(type: .image, name: "Overlay", x: 0, y: 0, width: 1080, height: 1920),
                LayoutLayer(type: .photo, name: "Slot 1", x: 60, y: 200, width: 960, height: 540, source: 0),
            ]
        )
        let ratio = try XCTUnwrap(doc.primaryPhotoAspectRatio)
        XCTAssertEqual(ratio, 16.0 / 9.0, accuracy: 0.01)

        // 16:9 slot inside 3:2 (600x400) live preview -> full width 600, height 337.5 centered vertically
        let wideGuide = LayoutDocument.cropGuideRect(aspectRatio: 16.0 / 9.0, in: CGSize(width: 600, height: 400))
        XCTAssertEqual(wideGuide.width, 600, accuracy: 0.5)
        XCTAssertEqual(wideGuide.height, 337.5, accuracy: 0.5)
        XCTAssertEqual(wideGuide.minY, 31.25, accuracy: 0.5)

        // 3:4 portrait slot inside 3:2 (600x400) live preview -> full height 400, width 300 centered horizontally
        let tallGuide = LayoutDocument.cropGuideRect(aspectRatio: 0.75, in: CGSize(width: 600, height: 400))
        XCTAssertEqual(tallGuide.height, 400, accuracy: 0.5)
        XCTAssertEqual(tallGuide.width, 300, accuracy: 0.5)
        XCTAssertEqual(tallGuide.minX, 150, accuracy: 0.5)

        // Live CGImage filter swatches produce all 6 presets scaled cleanly
        let png = try makeTestPNG(width: 300, height: 200, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.85, green: 0.35, blue: 0.25, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 300, height: 200))
        }
        let src = try XCTUnwrap(CGImageSourceCreateWithData(png as CFData, nil))
        let cg = try XCTUnwrap(CGImageSourceCreateImageAtIndex(src, 0, nil))
        let swatches = PhotoProcessor.generateFilterSwatches(from: cg, maxPixelSize: 120)
        XCTAssertEqual(swatches.count, PhotoFilterPreset.allCases.count)
        let orig = try XCTUnwrap(swatches[.none])
        XCTAssertLessThanOrEqual(max(orig.width, orig.height), 120)
    }

    func testMJPEGStreamSplitterRingBufferAndLiveVideoMP4Exports() async throws {
        // 1. MJPEGStreamSplitter handles chunked frames AND embedded EXIF APP1 thumbnails containing FF D8 ... FF D9
        let frame1PNG = try makeTestPNG(width: 160, height: 120, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.9, green: 0.2, blue: 0.2, alpha: 1))
            ctx.fill(CGRect(x: 0, y: 0, width: 160, height: 120))
        }
        let frame2PNG = try makeTestPNG(width: 160, height: 120, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.2, green: 0.3, blue: 0.9, alpha: 1))
            ctx.fill(CGRect(x: 0, y: 0, width: 160, height: 120))
        }
        let cg1 = try XCTUnwrap(CGImageSourceCreateImageAtIndex(try XCTUnwrap(CGImageSourceCreateWithData(frame1PNG as CFData, nil)), 0, nil))
        let cg2 = try XCTUnwrap(CGImageSourceCreateImageAtIndex(try XCTUnwrap(CGImageSourceCreateWithData(frame2PNG as CFData, nil)), 0, nil))
        let jpg1 = try XCTUnwrap(CollageRenderer.jpegData(from: cg1, quality: 0.85))
        let jpg2 = try XCTUnwrap(CollageRenderer.jpegData(from: cg2, quality: 0.85))

        // Inject a synthetic EXIF APP1 segment containing an embedded FF D8 .. FF D9 thumbnail right after SOI of jpg1
        var jpgWithEXIF = Data([0xFF, 0xD8])
        let fakeThumb = Data([0x45, 0x78, 0x69, 0x66, 0x00, 0x00, 0xFF, 0xD8, 0x11, 0x22, 0xFF, 0xD9])
        let segLen = UInt16(fakeThumb.count + 2)
        jpgWithEXIF.append(contentsOf: [0xFF, 0xE1, UInt8(segLen >> 8), UInt8(segLen & 0xFF)])
        jpgWithEXIF.append(fakeThumb)
        jpgWithEXIF.append(jpg1.dropFirst(2))

        var combined = Data([0x00, 0x12, 0x34]) // leading garbage bytes
        combined.append(jpgWithEXIF)
        combined.append(jpg2)

        var splitter = MJPEGStreamSplitter()
        var extracted: [Data] = []
        var offset = 0
        while offset < combined.count {
            let end = min(combined.count, offset + 37)
            extracted.append(contentsOf: splitter.append(combined[offset..<end]))
            offset = end
        }
        XCTAssertEqual(extracted.count, 2)
        XCTAssertEqual(extracted[0], jpgWithEXIF)
        XCTAssertEqual(extracted[1], jpg2)

        // 2. LiveMotionRingBuffer keeps only frames inside windowSeconds and resets cleanly
        let ring = LiveMotionRingBuffer(maxFrames: 10)
        ring.append(frame: .jpeg(jpg1), timestamp: 10.0)
        ring.append(frame: .jpeg(jpg2), timestamp: 11.2)
        ring.append(frame: .jpeg(jpg1), timestamp: 12.5)
        let recent = ring.snapshot(windowSeconds: 1.5, now: 12.6)
        XCTAssertEqual(recent.count, 2)
        ring.reset()
        XCTAssertTrue(ring.snapshot(windowSeconds: 5.0, now: 12.6).isEmpty)

        // 3. EventSettings.liveVideoMode defaults to .off on legacy JSON and maps legacy MP4 modes cleanly
        let legacy = try JSONDecoder().decode(EventSettings.self, from: #"{"countdown":3}"#.data(using: .utf8)!)
        XCTAssertEqual(legacy.liveVideoMode, .off)
        XCTAssertFalse(legacy.beautyFilters)
        XCTAssertEqual(legacy.beautyStrength, 0.55, accuracy: 0.001)
        XCTAssertEqual(legacy.filterStrength, 1.0, accuracy: 0.001)

        let legacyStrip = try JSONDecoder().decode(EventSettings.self, from: #"{"live_video_mode":"moving_strip"}"#.data(using: .utf8)!)
        XCTAssertEqual(legacyStrip.liveVideoMode, .motionStrip)
        let legacyBoth = try JSONDecoder().decode(EventSettings.self, from: #"{"live_video_mode":"both"}"#.data(using: .utf8)!)
        XCTAssertEqual(legacyBoth.liveVideoMode, .motionStripAndRaws)

        let encoded = try JSONEncoder().encode(EventSettings(
            liveVideoMode: .motionStrip,
            beautyFilters: true,
            beautyStrength: 0.72,
            filterStrength: 0.65
        ))
        let roundTripped = try JSONDecoder().decode(EventSettings.self, from: encoded)
        XCTAssertEqual(roundTripped.liveVideoMode, .motionStrip)
        XCTAssertTrue(roundTripped.beautyFilters)
        XCTAssertEqual(roundTripped.beautyStrength, 0.72, accuracy: 0.001)
        XCTAssertEqual(roundTripped.filterStrength, 0.65, accuracy: 0.001)

        // 4. LiveVideoExporter encodes H.264 MP4s and MotionPhotoPacker embeds them cleanly inside standard .jpg files
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("infibooth-live-mp4-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }
        try fm.createDirectory(at: tmp, withIntermediateDirectories: true)

        let doc = LayoutDocument(
            name: "Strip",
            page: LayoutPage(width: 360, height: 640),
            layers: [
                LayoutLayer(type: .photo, name: "P1", x: 20, y: 40, width: 320, height: 240, source: 0),
                LayoutLayer(type: .photo, name: "P2", x: 20, y: 320, width: 320, height: 240, source: 1),
            ]
        )
        let clip0: [LiveMotionFrame] = [.jpeg(jpg1), .jpeg(jpg2), .jpeg(jpg1)]
        let clip1: [LiveMotionFrame] = [.jpeg(jpg2), .jpeg(jpg1), .jpeg(jpg2)]

        let stripURL = tmp.appendingPathComponent("live_strip.mp4")
        let stripOK = await LiveVideoExporter.exportMovingStripMP4(
            document: doc,
            slotClips: [clip0, clip1],
            finalStills: [jpg1, jpg2],
            photoFilters: [.none, .bw],
            outputURL: stripURL,
            maxDimension: 480,
            fps: 12
        )
        XCTAssertTrue(stripOK)
        let stripMP4 = try Data(contentsOf: stripURL)
        let stripAsset = AVURLAsset(url: stripURL)
        let stripTracks = try await stripAsset.loadTracks(withMediaType: .video)
        XCTAssertEqual(stripTracks.count, 1)
        let stripDuration = try await stripAsset.load(.duration).seconds
        XCTAssertGreaterThan(stripDuration, 1.0)

        let rawShotMP4URL = tmp.appendingPathComponent("shot_0.mp4")
        let rawShotOK = await LiveVideoExporter.exportSingleShotMotionMP4(
            clip: clip0,
            finalStill: jpg1,
            filter: .warmFilm,
            outputURL: rawShotMP4URL,
            maxDimension: 480,
            fps: 12
        )
        XCTAssertTrue(rawShotOK)
        let rawShotMP4 = try Data(contentsOf: rawShotMP4URL)

        // Pack into standard collage JPEG + verify dual XMP (MotionPhoto v2 + GCamera MicroVideo v1), EXIF preservation, and exact MP4 extraction
        let exifBuf = NSMutableData()
        let exifDest = try XCTUnwrap(CGImageDestinationCreateWithData(exifBuf, UTType.jpeg.identifier as CFString, 1, nil))
        let exifOpts: [CFString: Any] = [
            kCGImagePropertyOrientation: 6,
            kCGImageDestinationLossyCompressionQuality: 0.92,
        ]
        CGImageDestinationAddImage(exifDest, cg1, exifOpts as CFDictionary)
        XCTAssertTrue(CGImageDestinationFinalize(exifDest))
        let exifJPEG = exifBuf as Data
        XCTAssertEqual(PhotoProcessor.orientedPixelDimensions(of: exifJPEG).width, 120)

        let packedCollage = try XCTUnwrap(MotionPhotoPacker.pack(jpegData: exifJPEG, mp4Data: stripMP4, presentationTimestampUs: 2_000_000))
        XCTAssertGreaterThan(packedCollage.count, exifJPEG.count + stripMP4.count)
        let packedDims = PhotoProcessor.orientedPixelDimensions(of: packedCollage)
        XCTAssertEqual(packedDims.width, 120) // EXIF orientation 6 preserved (160x120 -> 120x160 upright)
        XCTAssertEqual(packedDims.height, 160)

        let xmpProbe = String(decoding: packedCollage.prefix(8192), as: UTF8.self)
        XCTAssertTrue(xmpProbe.contains("MotionPhoto=\"1\""))
        XCTAssertTrue(xmpProbe.contains("Container:Directory"))
        XCTAssertTrue(xmpProbe.contains("MicroVideo=\"1\""))
        XCTAssertTrue(xmpProbe.contains("MicroVideoOffset=\"\(stripMP4.count)\""))

        let extractedMP4 = try XCTUnwrap(MotionPhotoPacker.extractEmbeddedMP4(from: packedCollage))
        XCTAssertEqual(extractedMP4, stripMP4)

        let packedRaw0 = try XCTUnwrap(MotionPhotoPacker.pack(jpegData: jpg1, mp4Data: rawShotMP4))
        XCTAssertEqual(MotionPhotoPacker.extractEmbeddedMP4(from: packedRaw0), rawShotMP4)

        // Plain JPEG has no motion photo header
        let plainURL = tmp.appendingPathComponent("plain.jpg")
        try jpg1.write(to: plainURL)
        XCTAssertFalse(MotionPhotoPacker.hasMotionPhotoHeader(at: plainURL))
        XCTAssertNil(MotionPhotoPacker.extractEmbeddedMP4(from: jpg1))

        // 5. Store persistence, MVIMG_ client export, and Watchlist Drive sync use single .jpg files (zero standalone .mp4)
        let paths = AppPaths(dataRoot: tmp.appendingPathComponent("data", isDirectory: true))
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "ZV-E10 Live Gig", settings: EventSettings(liveVideoMode: .motionStripAndRaws))
        try store.saveEvent(ev)
        let saved = try store.saveCompletedSession(
            event: ev,
            captureImages: [packedRaw0, jpg2],
            collageJPEG: packedCollage
        )
        XCTAssertTrue(saved.hasMotionPhoto)
        XCTAssertNil(saved.liveStripURL)
        XCTAssertNil(saved.liveReelURL)

        let listed = store.listSessions(eventID: ev.id)
        XCTAssertEqual(listed.first?.hasMotionPhoto, true)

        let exportOut = try store.exportEventSessions(
            eventID: ev.id,
            eventName: ev.name,
            to: tmp.appendingPathComponent("exports", isDirectory: true)
        )
        XCTAssertEqual(exportOut.collageCount, 1)
        XCTAssertEqual(exportOut.videoCount, 0)
        let exportedFiles = try fm.contentsOfDirectory(atPath: exportOut.destinationURL.path)
        XCTAssertTrue(exportedFiles.contains(where: { $0.hasPrefix("MVIMG_") && $0.hasSuffix(".jpg") }))

        let scanner = SessionWatchlistScanner(paths: paths)
        let pending = scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: true)
        XCTAssertTrue(pending.contains(where: { $0.uploadFilename.hasPrefix("MVIMG_") && $0.uploadFilename.hasSuffix("_collage.jpg") }))
        XCTAssertTrue(pending.contains(where: { $0.uploadFilename.hasPrefix("MVIMG_") && $0.uploadFilename.hasSuffix("photo_01.jpg") }))
        XCTAssertFalse(pending.contains(where: { $0.uploadFilename.hasSuffix(".mp4") }))

        let treeWithMotion = DriveFolderLayout.flatWithRaw.previewTree(
            eventName: "Wedding", includeRaw: true, includeGIF: false, liveVideoMode: .motionStripAndRaws
        )
        XCTAssertTrue(treeWithMotion.contains("MVIMG_session_1_collage.jpg"))
        XCTAssertFalse(treeWithMotion.contains(".mp4"))
    }

    func testBeautyFilterStrengthAndPipelineOrder() throws {
        // Build a synthetic warm skin-tone portrait tile with alternating noise pixels
        let noisyPNG = try makeTestPNG(width: 240, height: 240, hasAlpha: false) { ctx in
            for y in stride(from: 0, to: 240, by: 2) {
                for x in stride(from: 0, to: 240, by: 2) {
                    let bump: CGFloat = ((x + y) / 2) % 2 == 0 ? 0.08 : -0.08
                    ctx.setFillColor(CGColor(
                        srgbRed: min(1, max(0, 0.84 + bump)),
                        green: min(1, max(0, 0.65 + bump)),
                        blue: min(1, max(0, 0.54 + bump)),
                        alpha: 1.0
                    ))
                    ctx.fill(CGRect(x: x, y: y, width: 2, height: 2))
                }
            }
        }
        let src = try XCTUnwrap(CGImageSourceCreateWithData(noisyPNG as CFData, nil))
        let baseCG = try XCTUnwrap(CGImageSourceCreateImageAtIndex(src, 0, nil))

        // Beauty enabled smooths texture while preserving exact image dimensions
        let beautified = PhotoProcessor.process(
            cgImage: baseCG,
            mirror: false,
            beautyEnabled: true,
            beautyStrength: 0.85,
            filter: .none,
            filterStrength: 1.0
        )
        XCTAssertEqual(beautified.width, 240)
        XCTAssertEqual(beautified.height, 240)

        func localContrast(_ cg: CGImage) throws -> CGFloat {
            let rep = NSBitmapImageRep(cgImage: cg)
            var sum: CGFloat = 0
            for x in stride(from: 40, to: 200, by: 4) {
                let c1 = try XCTUnwrap(rep.colorAt(x: x, y: 120)?.usingColorSpace(.sRGB))
                let c2 = try XCTUnwrap(rep.colorAt(x: x + 2, y: 120)?.usingColorSpace(.sRGB))
                sum += abs(c1.redComponent - c2.redComponent)
            }
            return sum
        }
        XCTAssertLessThan(try localContrast(beautified), try localContrast(baseCG))

        // Pipeline order: Photo -> Beauty -> Color Filter (.bw must stay strictly monochrome!)
        let beautyThenBW = PhotoProcessor.process(
            cgImage: baseCG,
            mirror: false,
            beautyEnabled: true,
            beautyStrength: 0.7,
            filter: .bw,
            filterStrength: 1.0
        )
        let bwPx = try XCTUnwrap(NSBitmapImageRep(cgImage: beautyThenBW).colorAt(x: 120, y: 120)?.usingColorSpace(.sRGB))
        XCTAssertLessThan(abs(bwPx.redComponent - bwPx.blueComponent), 0.04)

        // Operator color filter strength 0.45 on .bw partially desaturates (strictly between full color and full B&W)
        let halfBW = PhotoProcessor.process(
            cgImage: baseCG,
            mirror: false,
            beautyEnabled: false,
            beautyStrength: 0.55,
            filter: .bw,
            filterStrength: 0.45
        )
        let origPx = try XCTUnwrap(NSBitmapImageRep(cgImage: baseCG).colorAt(x: 120, y: 120)?.usingColorSpace(.sRGB))
        let halfPx = try XCTUnwrap(NSBitmapImageRep(cgImage: halfBW).colorAt(x: 120, y: 120)?.usingColorSpace(.sRGB))
        let origSpread = origPx.redComponent - origPx.blueComponent
        let halfSpread = halfPx.redComponent - halfPx.blueComponent
        XCTAssertGreaterThan(halfSpread, 0.05)
        XCTAssertLessThan(halfSpread, origSpread - 0.05)
    }

    func testRunProcessWithTimeoutCapturesFastProcessStdoutReliably() throws {
        // Fast processes exiting immediately after writing to stdout must never lose bytes to a pipe-read race.
        for iteration in 0..<50 {
            let expected = "Sony ILCE-7C (Control)         usb:000,001 #\(iteration)\n"
            let res = try XCTUnwrap(
                CameraEngine.runProcessWithTimeout(
                    executablePath: "/bin/echo",
                    arguments: ["-n", expected],
                    timeoutSeconds: 3.0
                ),
                "Iteration \(iteration) returned nil"
            )
            XCTAssertEqual(res.status, 0)
            let out = String(data: res.stdout, encoding: .utf8)
            XCTAssertEqual(out, expected, "Lost stdout bytes on iteration \(iteration)")
        }
    }

    func testCountdownAudioModesAndCustomCueImport() throws {
        // Every 1s plays on every tick of every shot
        XCTAssertTrue(CountdownAudioMode.perSecond.shouldPlay(atSecond: 3, countdownTotal: 3, shotOffset: 0))
        XCTAssertTrue(CountdownAudioMode.perSecond.shouldPlay(atSecond: 2, countdownTotal: 3, shotOffset: 0))
        XCTAssertTrue(CountdownAudioMode.perSecond.shouldPlay(atSecond: 1, countdownTotal: 3, shotOffset: 1))

        // Once per shot plays only at the start of each photo's countdown
        XCTAssertTrue(CountdownAudioMode.oncePerShot.shouldPlay(atSecond: 3, countdownTotal: 3, shotOffset: 0))
        XCTAssertFalse(CountdownAudioMode.oncePerShot.shouldPlay(atSecond: 2, countdownTotal: 3, shotOffset: 0))
        XCTAssertTrue(CountdownAudioMode.oncePerShot.shouldPlay(atSecond: 3, countdownTotal: 3, shotOffset: 1))
        XCTAssertFalse(CountdownAudioMode.oncePerShot.shouldPlay(atSecond: 1, countdownTotal: 3, shotOffset: 1))

        // Once per sequence plays only at the start of the first shot's countdown
        XCTAssertTrue(CountdownAudioMode.oncePerSequence.shouldPlay(atSecond: 3, countdownTotal: 3, shotOffset: 0))
        XCTAssertFalse(CountdownAudioMode.oncePerSequence.shouldPlay(atSecond: 2, countdownTotal: 3, shotOffset: 0))
        XCTAssertFalse(CountdownAudioMode.oncePerSequence.shouldPlay(atSecond: 3, countdownTotal: 3, shotOffset: 1))

        // Importing a custom audio file copies it into paths.audioDir so moving the original file never breaks gigs
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("infibooth-audio-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp.appendingPathComponent("data", isDirectory: true))
        try paths.ensureDirectories()

        let srcFile = tmp.appendingPathComponent("my_beep.wav")
        try Data("RIFF0000WAVE".utf8).write(to: srcFile)

        let imported = try XCTUnwrap(AudioCueStorage.importCustomAudio(from: srcFile, for: .countdown, paths: paths))
        XCTAssertTrue(imported.path.hasPrefix(paths.audioDir.path))
        XCTAssertTrue(fm.fileExists(atPath: imported.path))
        XCTAssertEqual(try Data(contentsOf: imported), Data("RIFF0000WAVE".utf8))

        // Replacing the same cue removes the prior imported file cleanly
        let srcFile2 = tmp.appendingPathComponent("voiceover.mp3")
        try Data("ID3TEST".utf8).write(to: srcFile2)
        let imported2 = try XCTUnwrap(AudioCueStorage.importCustomAudio(from: srcFile2, for: .countdown, paths: paths))
        XCTAssertFalse(fm.fileExists(atPath: imported.path))
        XCTAssertTrue(fm.fileExists(atPath: imported2.path))
    }

    func testLibGPhotoLibraryResolutionAndSummaryParsing() throws {
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("infibooth-libgp-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }

        let bundledLib = tmp.appendingPathComponent("gphoto2/lib/libgphoto2.6.dylib")
        let camlibs = tmp.appendingPathComponent("gphoto2/camlibs", isDirectory: true)
        let iolibs = tmp.appendingPathComponent("gphoto2/iolibs", isDirectory: true)
        try fm.createDirectory(at: bundledLib.deletingLastPathComponent(), withIntermediateDirectories: true)
        try fm.createDirectory(at: camlibs, withIntermediateDirectories: true)
        try fm.createDirectory(at: iolibs, withIntermediateDirectories: true)
        try Data([0]).write(to: bundledLib)

        let resolved = try XCTUnwrap(LibGPhotoSession.resolveLibrary(bundleResourceURL: tmp, systemCandidates: []))
        XCTAssertEqual(resolved.libraryPath, bundledLib.path)
        XCTAssertEqual(resolved.camlibsPath, camlibs.path)
        XCTAssertEqual(resolved.iolibsPath, iolibs.path)

        XCTAssertNil(LibGPhotoSession.resolveLibrary(bundleResourceURL: tmp.appendingPathComponent("missing"), systemCandidates: []))

        let sonySummary = """
        Camera summary:
        Manufacturer: Sony Corporation
          Model: ILCE-7C
          Version: 2.00
        """
        XCTAssertEqual(LibGPhotoSession.parseSummaryModel(sonySummary), "Sony ILCE-7C")

        let canonSummary = """
        Camera summary:
        Manufacturer: Canon Inc.
          Model: Canon EOS R6
        """
        XCTAssertEqual(LibGPhotoSession.parseSummaryModel(canonSummary), "Canon EOS R6")

        XCTAssertTrue(LibGPhotoSession.isDisconnectError(-10))
        XCTAssertTrue(LibGPhotoSession.isDisconnectError(-52))
        XCTAssertTrue(LibGPhotoSession.isDisconnectError(-53))
        XCTAssertFalse(LibGPhotoSession.isDisconnectError(-1))
        XCTAssertFalse(LibGPhotoSession.isDisconnectError(0))
    }

    func testShutterFailureHintAndRecoveryGuidance() {
        let gphotoHint = CameraEngine.shutterFailureHint(for: .gphoto2)
        XCTAssertTrue(gphotoHint.contains("PC Remote"))
        XCTAssertTrue(gphotoHint.contains("Save Dest"))
        XCTAssertTrue(gphotoHint.lowercased().contains("focus"))

        let autoHint = CameraEngine.shutterFailureHint(for: .auto)
        XCTAssertEqual(autoHint, gphotoHint)

        let webcamHint = CameraEngine.shutterFailureHint(for: .webcam)
        XCTAssertTrue(webcamHint.lowercased().contains("permission"))
        XCTAssertFalse(webcamHint.contains("PC Remote"))
    }

    @MainActor
    func testLiveUSBCameraEndToEndStreamShutterAndLiveMP4() async throws {
        guard ProcessInfo.processInfo.environment["INFIBOOTH_HARDWARE_TEST"] == "1" else {
            throw XCTSkip("Set INFIBOOTH_HARDWARE_TEST=1 with a tethered USB camera connected to run live hardware verification.")
        }

        // Verify bundled runtime resolves cleanly if InfiBooth.app is installed
        let appResources = URL(fileURLWithPath: "/Applications/InfiBooth.app/Contents/Resources", isDirectory: true)
        if FileManager.default.fileExists(atPath: appResources.appendingPathComponent("gphoto2/bin/gphoto2").path) {
            let bundled = try XCTUnwrap(CameraEngine.resolveGPhotoRuntime(bundleResourceURL: appResources))
            XCTAssertTrue(bundled.executablePath.contains("InfiBooth.app/Contents/Resources/gphoto2/bin/gphoto2"))
            XCTAssertNotNil(bundled.environment["CAMLIBS"])
            XCTAssertNotNil(bundled.environment["IOLIBS"])
        }

        let engine = CameraEngine()
        defer { engine.stop() }
        engine.connect(backend: .gphoto2)

        let connectDeadline = CFAbsoluteTimeGetCurrent() + 10.0
        while !engine.status.available && CFAbsoluteTimeGetCurrent() < connectDeadline {
            try await Task.sleep(nanoseconds: 150_000_000)
        }
        XCTAssertTrue(engine.status.available, "Expected tethered USB camera to connect: \(engine.status.message)")
        XCTAssertFalse(engine.status.model.isEmpty)
        XCTAssertFalse(
            engine.status.message.contains("Camera Only"),
            "Must not emit a false-positive Camera Only warning on Sony bodies: \(engine.status.message)"
        )

        // Wait for cold-start live view first frame, then record a clean 2.0s steady-state burst
        engine.setLiveMotionCaptureEnabled(true)
        let firstFrameDeadline = CFAbsoluteTimeGetCurrent() + 5.0
        while engine.previewImage == nil && CFAbsoluteTimeGetCurrent() < firstFrameDeadline {
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        XCTAssertNotNil(engine.previewImage, "Expected live preview image from USB movie stream")
        engine.clearLiveBurst()
        try await Task.sleep(nanoseconds: 2_000_000_000)
        let burst1 = engine.snapshotLiveBurst(windowSeconds: 2.2)
        XCTAssertGreaterThanOrEqual(burst1.count, 10, "Expected high-FPS USB live burst frames, got \(burst1.count)")

        // Shot 1: persistent libgphoto2 shutter (sub-5s including full 24MP JPEG download)
        let t1 = CFAbsoluteTimeGetCurrent()
        let rawShot1 = await engine.captureStillJPEGAsync(bakeFilter: false)
        let shot1 = try XCTUnwrap(rawShot1, "Shot 1 failed")
        let d1 = CFAbsoluteTimeGetCurrent() - t1
        let dims1 = PhotoProcessor.orientedPixelDimensions(of: shot1)
        XCTAssertGreaterThanOrEqual(dims1.width, 1600)
        XCTAssertGreaterThanOrEqual(dims1.height, 1000)
        XCTAssertLessThan(d1, 5.0, "Persistent libgphoto2 Shot 1 should complete under 5s, took \(d1)s")

        // Wait past Sony's ~1.3s post-shot SD flush, then record a 2.0s steady live burst (matching real countdown)
        engine.clearLiveBurst()
        let resumeDeadline = CFAbsoluteTimeGetCurrent() + 5.0
        while engine.snapshotLiveBurst(windowSeconds: 2.2).count < 3 && CFAbsoluteTimeGetCurrent() < resumeDeadline {
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        try await Task.sleep(nanoseconds: 1_500_000_000)
        let burst2 = engine.snapshotLiveBurst(windowSeconds: 2.2)
        XCTAssertGreaterThanOrEqual(burst2.count, 10, "Expected live stream to resume after Shot 1, got \(burst2.count) frames")

        // Shot 2: persistent libgphoto2 shutter (sub-3.5s)
        let t2 = CFAbsoluteTimeGetCurrent()
        let rawShot2 = await engine.captureStillJPEGAsync(bakeFilter: false)
        let shot2 = try XCTUnwrap(rawShot2, "Shot 2 failed")
        let d2 = CFAbsoluteTimeGetCurrent() - t2
        let dims2 = PhotoProcessor.orientedPixelDimensions(of: shot2)
        XCTAssertGreaterThanOrEqual(dims2.width, 1600)
        XCTAssertGreaterThanOrEqual(dims2.height, 1000)
        XCTAssertLessThan(d2, 3.5, "Persistent libgphoto2 Shot 2 should complete under 3.5s, took \(d2)s")

        engine.stop()

        // Render full collage + animated GIF + Moving Strip MP4 + Live Reel MP4 from real hardware frames
        let fm = FileManager.default
        let tmp = fm.temporaryDirectory.appendingPathComponent("infibooth-hw-e2e-\(UUID().uuidString)")
        defer { try? fm.removeItem(at: tmp) }
        try fm.createDirectory(at: tmp, withIntermediateDirectories: true)

        let doc = LayoutDocument(
            name: "Hardware 2-Shot Strip",
            page: LayoutPage(width: 600, height: 1200),
            layers: [
                LayoutLayer(type: .photo, name: "Slot 1", x: 30, y: 40, width: 540, height: 520, source: 0),
                LayoutLayer(type: .photo, name: "Slot 2", x: 30, y: 600, width: 540, height: 520, source: 1),
            ]
        )

        let tBeauty = CFAbsoluteTimeGetCurrent()
        let collageCG = try XCTUnwrap(CollageRenderer.renderCGImage(
            document: doc,
            photoJPEGs: [shot1, shot2],
            photoFilters: [.none, .warmFilm],
            photoBeauties: [true, true],
            beautyStrength: 0.55,
            filterStrength: 0.85,
            scale: 1.0
        ))
        let beautyCollageSec = CFAbsoluteTimeGetCurrent() - tBeauty
        let collageJPEG = try XCTUnwrap(CollageRenderer.jpegData(from: collageCG, quality: 0.92))
        let gifData = try XCTUnwrap(PhotoProcessor.exportAnimatedGIF(
            from: [shot1, shot2],
            filters: [.none, .warmFilm],
            beautyFlags: [true, true],
            beautyStrength: 0.55,
            filterStrength: 0.85,
            frameDelay: 0.45
        ))

        let stripURL = tmp.appendingPathComponent("live_strip.mp4")
        let stripOK = await LiveVideoExporter.exportMovingStripMP4(
            document: doc,
            slotClips: [burst1, burst2],
            finalStills: [shot1, shot2],
            photoFilters: [.none, .warmFilm],
            photoBeauties: [true, true],
            beautyStrength: 0.55,
            filterStrength: 0.85,
            outputURL: stripURL
        )
        XCTAssertTrue(stripOK)
        let stripMP4 = try Data(contentsOf: stripURL)
        let stripAsset = AVURLAsset(url: stripURL)
        let stripTracks = try await stripAsset.loadTracks(withMediaType: .video)
        XCTAssertEqual(stripTracks.count, 1)
        let stripDur = try await stripAsset.load(.duration).seconds
        XCTAssertGreaterThan(stripDur, 2.0)

        let motionJPEG = try XCTUnwrap(MotionPhotoPacker.pack(jpegData: collageJPEG, mp4Data: stripMP4, presentationTimestampUs: 2_000_000))
        let motionDims = PhotoProcessor.orientedPixelDimensions(of: motionJPEG)
        XCTAssertEqual(motionDims.width, 600)
        XCTAssertEqual(motionDims.height, 1200)
        XCTAssertEqual(MotionPhotoPacker.extractEmbeddedMP4(from: motionJPEG), stripMP4)

        print("""
        [HW_E2E_METRICS] model=\(engine.status.model)
        [HW_E2E_METRICS] burst1=\(burst1.count)f burst2=\(burst2.count)f
        [HW_E2E_METRICS] shot1=\(dims1.width)x\(dims1.height) \(shot1.count)B in \(String(format: "%.2f", d1))s
        [HW_E2E_METRICS] shot2=\(dims2.width)x\(dims2.height) \(shot2.count)B in \(String(format: "%.2f", d2))s
        [HW_E2E_METRICS] beauty+collage=\(String(format: "%.2f", beautyCollageSec))s plain=\(collageJPEG.count)B gif=\(gifData.count)B
        [HW_E2E_METRICS] MVIMG_strip.jpg=\(motionJPEG.count)B (embedded_mp4=\(stripMP4.count)B dur=\(String(format: "%.2f", stripDur))s)
        """)
    }
}
