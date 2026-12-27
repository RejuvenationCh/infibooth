import AppKit
import CoreGraphics
import Foundation
import ImageIO
import XCTest
@testable import InfiBoothCore

final class StoreAndDriveTests: XCTestCase {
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


    func testSessionJSONPersistsHasMotionPhotoFlagAndFallsBackForLegacySessions() throws {
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-motionflag-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)
        let event = EventRecord(name: "Motion Flag Event")
        try store.saveEvent(event)

        let plainJPEG = try makeTestJPEG(width: 120, height: 120, r: 0.39, g: 0.47, b: 0.55)
        let fakeMP4 = Data([0x00, 0x00, 0x00, 0x18]) + Data("ftypisom".utf8) + Data(repeating: 0x22, count: 64)
        let motionJPEG = try XCTUnwrap(MotionPhotoPacker.pack(jpegData: plainJPEG, mp4Data: fakeMP4))

        let motionSummary = try store.saveCompletedSession(event: event, captureImages: [plainJPEG], collageJPEG: motionJPEG)
        let plainSummary = try store.saveCompletedSession(event: event, captureImages: [plainJPEG], collageJPEG: plainJPEG)

        // Verify session.json persisted the boolean explicitly.
        let motionJSON = try JSONSerialization.jsonObject(
            with: Data(contentsOf: motionSummary.directory.appendingPathComponent("session.json"))
        ) as? [String: Any]
        let plainJSON = try JSONSerialization.jsonObject(
            with: Data(contentsOf: plainSummary.directory.appendingPathComponent("session.json"))
        ) as? [String: Any]
        XCTAssertEqual(motionJSON?["has_motion_photo"] as? Bool, true)
        XCTAssertEqual(plainJSON?["has_motion_photo"] as? Bool, false)

        // Overwrite motionSummary's collage.jpg with plain bytes; listSessions should trust session.json without probing disk JPEG.
        try plainJPEG.write(to: try XCTUnwrap(motionSummary.fullImageURL), options: .atomic)
        let listed = store.listSessions(eventID: event.id)
        XCTAssertEqual(listed.first(where: { $0.id == motionSummary.id })?.hasMotionPhoto, true)
        XCTAssertEqual(listed.first(where: { $0.id == plainSummary.id })?.hasMotionPhoto, false)

        // Legacy fallback: strip has_motion_photo from session.json and restore real Motion Photo bytes.
        try motionJPEG.write(to: try XCTUnwrap(motionSummary.fullImageURL), options: .atomic)
        var legacyObj = try XCTUnwrap(motionJSON)
        legacyObj.removeValue(forKey: "has_motion_photo")
        let legacyData = try JSONSerialization.data(withJSONObject: legacyObj)
        try legacyData.write(to: motionSummary.directory.appendingPathComponent("session.json"), options: .atomic)

        let listedLegacy = store.listSessions(eventID: event.id)
        XCTAssertEqual(listedLegacy.first(where: { $0.id == motionSummary.id })?.hasMotionPhoto, true)
    }

    func testGoogleDriveSecretsUseOwnerOnly0600Permissions() throws {
        let tmp = FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-perms-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmp) }

        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let drive = GoogleDriveClient(paths: paths)

        try drive.saveOAuthClient(DriveOAuthClientConfig(clientID: "cid-123.apps.googleusercontent.com", clientSecret: "sec-xyz"))
        let account = DriveAccount(
            email: "booth@example.com",
            displayName: "Booth",
            accessToken: "tok-access",
            refreshToken: "tok-refresh",
            expiresAt: Date().addingTimeInterval(3600)
        )
        try drive.saveAccounts([account])

        let clientAttrs = try FileManager.default.attributesOfItem(atPath: drive.oauthClientURL.path)
        let clientMode = (clientAttrs[.posixPermissions] as? NSNumber)?.intValue ?? 0
        XCTAssertEqual(clientMode & 0o777, 0o600)

        let accountsAttrs = try FileManager.default.attributesOfItem(atPath: drive.accountsURL.path)
        let accountsMode = (accountsAttrs[.posixPermissions] as? NSNumber)?.intValue ?? 0
        XCTAssertEqual(accountsMode & 0o777, 0o600)
    }

    func testDuplicateEventClearsDriveFolderAtomicCommitAndWatchlistManifestGate() throws {
        let tmp = FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-wave1-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmp) }

        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)
        let clientA = EventRecord(
            name: "Client A Wedding",
            settings: EventSettings(driveFolderURL: "https://drive.google.com/drive/folders/CLIENT_A_SECRET")
        )
        try store.saveEvent(clientA)

        // C1: duplicating an event must never carry over Client A's Drive folder URL.
        let clientB = try store.duplicateEvent(clientA)
        XCTAssertNil(clientB.settings.driveFolderURL)
        XCTAssertEqual(clientA.settings.driveFolderURL, "https://drive.google.com/drive/folders/CLIENT_A_SECRET")

        // C4: uncommitted session folder without session.json and hidden .staging-* folders must be ignored by Watchlist.
        let sessionsDir = paths.eventsDir
            .appendingPathComponent(clientA.id, isDirectory: true)
            .appendingPathComponent("sessions", isDirectory: true)
        let partialDir = sessionsDir.appendingPathComponent("partial123/outputs", isDirectory: true)
        let stagedDir = sessionsDir.appendingPathComponent(".staging-abc-123/outputs", isDirectory: true)
        try FileManager.default.createDirectory(at: partialDir, withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: stagedDir, withIntermediateDirectories: true)
        let jpg = try makeTestJPEG(width: 80, height: 80, r: 0.4, g: 0.5, b: 0.6)
        try jpg.write(to: partialDir.appendingPathComponent("collage.jpg"))
        try jpg.write(to: stagedDir.appendingPathComponent("collage.jpg"))

        let scanner = SessionWatchlistScanner(paths: paths)
        XCTAssertTrue(scanner.pendingCandidates(eventID: clientA.id, includeRawOriginals: true).isEmpty)

        // Interrupted staging directories are cleaned up cleanly without touching committed sessions.
        let committed = try store.saveCompletedSession(event: clientA, captureImages: [jpg], collageJPEG: jpg)
        XCTAssertEqual(scanner.pendingCandidates(eventID: clientA.id, includeRawOriginals: false).count, 1)
        store.cleanupInterruptedStaging(eventID: clientA.id)
        XCTAssertFalse(FileManager.default.fileExists(atPath: sessionsDir.appendingPathComponent(".staging-abc-123").path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: committed.directory.appendingPathComponent("session.json").path))

        // Atomic retake replacement updates existing session in place and leaves no leftover staging dirs.
        let jpg2 = try makeTestJPEG(width: 80, height: 80, r: 0.8, g: 0.2, b: 0.2)
        let updated = try store.saveCompletedSession(
            event: clientA,
            captureImages: [jpg2],
            collageJPEG: jpg2,
            existingSessionID: committed.id
        )
        XCTAssertEqual(updated.id, committed.id)
        let dirNames = try FileManager.default.contentsOfDirectory(atPath: sessionsDir.path)
        XCTAssertFalse(dirNames.contains(where: { $0.hasPrefix(".staging-") }))

        // H11: reject invalid traversal event IDs and symlinked session delete targets.
        XCTAssertThrowsError(try store.deleteEvent(id: "../outside"))
        let outsideDir = tmp.appendingPathComponent("victim-dir", isDirectory: true)
        try FileManager.default.createDirectory(at: outsideDir, withIntermediateDirectories: true)
        let symlinkSession = sessionsDir.appendingPathComponent("evil-link")
        try FileManager.default.createSymbolicLink(at: symlinkSession, withDestinationURL: outsideDir)
        let fakeSummary = SessionSummary(
            id: "evil-link",
            eventID: clientA.id,
            eventName: clientA.name,
            createdAt: "",
            status: "completed",
            captureCount: 1,
            directory: symlinkSession,
            previewImageURL: nil
        )
        XCTAssertThrowsError(try store.deleteSession(fakeSummary))
        XCTAssertTrue(FileManager.default.fileExists(atPath: outsideDir.path))
    }

    func testWave2BWatchlistLedgerOAuthValidationUniqueCopiesAndConfigBackup() async throws {
        let tmp = FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-wave2b-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmp) }

        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Wave 2B Event")
        try store.saveEvent(ev)

        // H5: Equal-size retake with newer mtime and changed destination folder must re-trigger Watchlist upload.
        let jpgA = Data(repeating: 0xAA, count: 2048)
        let saved = try store.saveCompletedSession(event: ev, captureImages: [jpgA], collageJPEG: jpgA)
        let collageURL = try XCTUnwrap(saved.fullImageURL)
        let scanner = SessionWatchlistScanner(paths: paths)
        let initial = scanner.pendingCandidates(eventID: ev.id, destinationFolderID: "folder-1")
        XCTAssertEqual(initial.count, 1)
        let mtime1 = (try? collageURL.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate?.timeIntervalSince1970) ?? 0
        try scanner.saveLedger([
            initial[0].ledgerKey: WatchlistLedgerEntry(
                key: initial[0].ledgerKey,
                fileSize: Int64(jpgA.count),
                driveFileID: "drv-1",
                shareURL: "https://example.com/1",
                fileModTime: mtime1,
                destinationFolderID: "folder-1"
            )
        ], forEventID: ev.id)
        XCTAssertTrue(scanner.pendingCandidates(eventID: ev.id, destinationFolderID: "folder-1").isEmpty)

        // Changing destination folder must re-enqueue the file.
        XCTAssertEqual(scanner.pendingCandidates(eventID: ev.id, destinationFolderID: "folder-2").count, 1)

        // Same-size overwrite with newer modification date must also re-enqueue for the same folder.
        let jpgB = Data(repeating: 0xBB, count: 2048)
        try jpgB.write(to: collageURL, options: .atomic)
        let futureDate = Date().addingTimeInterval(15)
        try FileManager.default.setAttributes([.modificationDate: futureDate], ofItemAtPath: collageURL.path)
        XCTAssertEqual(scanner.pendingCandidates(eventID: ev.id, destinationFolderID: "folder-1").count, 1)

        // H5: Corrupt upload_ledger.json must report a load failure instead of silently returning empty.
        try Data("{corrupt-json".utf8).write(to: scanner.ledgerURL(forEventID: ev.id), options: .atomic)
        switch scanner.loadLedgerResult(forEventID: ev.id) {
        case .success:
            XCTFail("Expected corrupt ledger to return failure")
        case .failure:
            break
        }

        // H6: Missing custom watch folder must return empty instead of silently falling back to event sessions.
        let missingCustomDir = tmp.appendingPathComponent("unmounted-usb-drive", isDirectory: true)
        XCTAssertTrue(scanner.pendingCandidates(eventID: ev.id, customFolderURL: missingCustomDir, destinationFolderID: "folder-1").isEmpty)

        // H8: Missing explicit accountID must fail (no fallback to another account), and expired token without refreshToken must fail.
        let drive = GoogleDriveClient(paths: paths)
        let validAccount = DriveAccount(
            id: "acc-valid",
            email: "valid@example.com",
            displayName: "Valid",
            accessToken: "tok-valid",
            refreshToken: "ref-valid",
            expiresAt: Date().addingTimeInterval(3600)
        )
        let expiredNoRefresh = DriveAccount(
            id: "acc-expired",
            email: "expired@example.com",
            displayName: "Expired",
            accessToken: "tok-old",
            refreshToken: "",
            expiresAt: Date().addingTimeInterval(-3600)
        )
        try drive.saveAccounts([validAccount, expiredNoRefresh])
        do {
            _ = try await drive.validAccessToken(for: "acc-removed")
            XCTFail("Expected missing explicit accountID to throw")
        } catch {
            // Expected
        }
        do {
            _ = try await drive.validAccessToken(for: "acc-expired")
            XCTFail("Expected expired token without refresh token to throw")
        } catch {
            // Expected
        }

        // H9: Rapid same-second template copies must never collide on filename.
        let doc = LayoutDocument(name: "Rapid Frame")
        let srcTpl = store.templatesDir(forEventID: ev.id).appendingPathComponent("rapid.json")
        try FileManager.default.createDirectory(at: srcTpl.deletingLastPathComponent(), withIntermediateDirectories: true)
        try doc.save(to: srcTpl)
        let copy1 = try store.duplicateTemplate(url: srcTpl, forEventID: ev.id)
        let copy2 = try store.duplicateTemplate(url: srcTpl, forEventID: ev.id)
        XCTAssertNotEqual(copy1, copy2)

        // H10: Corrupt (non-UTF8) config.ini is backed up before writing defaults/updates.
        try Data([0xFF, 0xFE, 0x00, 0x01]).write(to: paths.configFile)
        let prefs = StudioPreferencesStore(paths: paths)
        prefs.writeValue(section: "Operator", key: "THEME", value: "studio_stone")
        let filesInRoot = try FileManager.default.contentsOfDirectory(atPath: paths.dataRoot.path)
        XCTAssertTrue(filesInRoot.contains(where: { $0.hasPrefix("config.ini.corrupt-") }))
    }
}
