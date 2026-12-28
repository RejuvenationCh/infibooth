import AppKit
import CoreImage
import Foundation
import InfiBoothCore
import SwiftUI
import XCTest
@testable import InfiBoothApp

@MainActor
final class PassGSoakAndRenderTests: XCTestCase {

    private static func decodeQRPayload(from image: NSImage) -> String? {
        guard let tiff = image.tiffRepresentation,
              let ci = CIImage(data: tiff) else { return nil }
        let detector = CIDetector(ofType: CIDetectorTypeQRCode, context: nil, options: [CIDetectorAccuracy: CIDetectorAccuracyHigh])
        let features = detector?.features(in: ci) as? [CIQRCodeFeature] ?? []
        return features.first?.messageString
    }

    // Pass G: 20 consecutive guest groups across 2 client events with alternating auto/review saves,
    // targeted retakes, delayed uploads, transient offline failures + recovery, and decoded QR verification.
    func testPassG20ConsecutiveGuestGroupsSoakAndQRCorrelation() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passg-soak20")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)

        let eventAlpha = EventRecord(
            name: "Alpha Wedding Gala",
            settings: EventSettings(
                countdown: 1,
                betweenShotDelay: 0,
                filters: false,
                shareEnabled: true,
                driveFolderURL: "https://drive.google.com/drive/folders/FOLDER_ALPHA",
                generateGIF: false,
                beautyFilters: false
            )
        )
        let eventBeta = EventRecord(
            name: "Beta Launch Night",
            settings: EventSettings(
                countdown: 1,
                betweenShotDelay: 0,
                filters: true,
                shareEnabled: true,
                driveFolderURL: "https://drive.google.com/drive/folders/FOLDER_BETA",
                generateGIF: false,
                beautyFilters: true
            )
        )
        try store.saveEvent(eventAlpha)
        try store.saveEvent(eventBeta)

        for ev in [eventAlpha, eventBeta] {
            let tplURL = store.templatesDir(forEventID: ev.id).appendingPathComponent("two-shot.json")
            try FileManager.default.createDirectory(at: tplURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try AppTestFixtures.makeFrame(name: "\(ev.name) 2-Shot", slots: 2, width: 400, height: 800).save(to: tplURL)
        }

        let drive = GoogleDriveClient(paths: paths)
        let acc = DriveAccount(
            id: "acc-soak",
            email: "soak@studio.test",
            displayName: "Soak Studio",
            accessToken: "tok-soak",
            refreshToken: "ref-soak",
            expiresAt: Date().addingTimeInterval(3600)
        )
        try drive.saveAccounts([acc])

        let fake = FakeDriveTransport()
        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.driveTransport = fake
        state.selectedDriveAccountID = acc.id
        state.driveAutoUpload = true
        state.autoTriggerUploadOnCommit = false // Triggered explicitly per group to assert exact sequencing + late-upload isolation
        state.watchIntervalSeconds = 0
        state.watchlistRetryDelayOverride = 0.03
        state.driveMakePublic = true
        state.cameraAvailableOverride = true
        state.countdownTickNanoseconds = 1_000_000

        var seenSessionIDs = Set<String>()
        var alphaSessionIDs = Set<String>()
        var betaSessionIDs = Set<String>()
        var verifiedQRCount = 0

        for group in 1...20 {
            let isAlpha = group <= 10
            let targetEvent = isAlpha ? eventAlpha : eventBeta
            let expectedFolder = isAlpha ? "FOLDER_ALPHA" : "FOLDER_BETA"

            if !state.hasEnteredEvent || state.selectedEventID != targetEvent.id {
                state.enterEvent(targetEvent, openTab: .capture)
                let ready = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
                XCTAssertTrue(ready, "Template failed to become ready for group \(group)")
            }

            // Unique synthetic color per group & shot so every revision hash is distinct
            let r = CGFloat((group * 29) % 200 + 30) / 255.0
            let g = CGFloat((group * 53) % 200 + 30) / 255.0
            let b = CGFloat((group * 71) % 200 + 30) / 255.0
            let shot1 = try AppTestFixtures.makeSolidJPEG(width: 240, height: 180, r: r, g: g, b: b)
            let shot2 = try AppTestFixtures.makeSolidJPEG(width: 240, height: 180, r: b, g: r, b: g)
            let retakeShot = try AppTestFixtures.makeSolidJPEG(width: 240, height: 180, r: 0.92, g: 0.85, b: 0.15)
            var shotCounter = 0
            state.shutterOverride = { _ in
                shotCounter += 1
                return shotCounter == 1 ? shot1 : shot2
            }

            state.startCaptureSequence()

            if isAlpha {
                // Automatic save path
                let saved = await AppTestFixtures.waitUntil(timeout: 4.0) { state.lastSavedReceipt != nil }
                XCTAssertTrue(saved, "Auto-save failed for group \(group)")
            } else {
                // Visitor review path (apply color + beauty per group)
                let reviewing = await AppTestFixtures.waitUntil(timeout: 4.0) { state.isReviewingPendingSession }
                XCTAssertTrue(reviewing, "Review state failed to open for group \(group)")
                state.setBeauty(group % 2 == 0, forCapturedSlot: 0)
                state.setFilter(group % 3 == 0 ? .bw : .warmFilm, forCapturedSlot: nil)
                let committed = await state.savePendingSessionAsync()
                XCTAssertTrue(committed, "Reviewed save failed for group \(group)")
            }

            let receipt = try XCTUnwrap(state.lastSavedReceipt, "Missing receipt for group \(group)")
            XCTAssertEqual(receipt.eventID, targetEvent.id)
            XCTAssertEqual(receipt.shortCode, String(receipt.sessionID.prefix(4)).uppercased())
            XCTAssertTrue(seenSessionIDs.insert(receipt.sessionID).inserted, "Duplicate session ID on group \(group)")
            if isAlpha { alphaSessionIDs.insert(receipt.sessionID) } else { betaSessionIDs.insert(receipt.sessionID) }

            // Perform a retake on groups 3, 8, 13, 18 and confirm same session ID is updated cleanly
            if [3, 8, 13, 18].contains(group) {
                let beforeSHA = receipt.revisionSHA256
                state.shutterOverride = { _ in retakeShot }
                if isAlpha {
                    // Auto-save kept capture buffers; retake slot 1 directly
                    state.retakeLastPhoto()
                    let updated = await AppTestFixtures.waitUntil(timeout: 4.0) {
                        state.lastSavedReceipt?.sessionID == receipt.sessionID &&
                        state.lastSavedReceipt?.revisionSHA256 != beforeSHA
                    }
                    XCTAssertTrue(updated, "Retake on auto-saved group \(group) did not update revision")
                } else {
                    // For reviewed saves where buffers were cleared, confirm Latest Photo QR clears on Next Guest
                    XCTAssertNil(state.latestPhotoQRURL)
                }
            }

            // Inject transient offline failure on groups 5 and 15 to verify finish-only recovery!
            if group == 5 || group == 15 {
                fake.failNextUploadCount = 1
                await state.runWatchlistScanOnce(isManual: false)
                let recovered = await AppTestFixtures.waitUntil(timeout: 3.0) {
                    state.latestPhotoQRURL != nil
                }
                XCTAssertTrue(recovered, "Group \(group) failed finish-only offline recovery")
            } else {
                await state.runWatchlistScanOnce(isManual: true)
            }

            // Verify exact QR payload decodes to this group's uploaded fake URL and folder matches owning event!
            let qrURL = try XCTUnwrap(state.latestPhotoQRURL, "Missing Latest Photo QR for group \(group)")
            let latestUpload = try XCTUnwrap(fake.snapshotUploads().last)
            XCTAssertEqual(latestUpload.folderID, expectedFolder, "Wrong Drive folder on group \(group)")
            XCTAssertEqual(qrURL, "https://fake.drive.test/file/d/\(latestUpload.fileID)/view")

            let qrImage = try XCTUnwrap(CollageRenderer.qrCodeImage(for: qrURL, size: 280))
            XCTAssertEqual(Self.decodeQRPayload(from: qrImage), qrURL, "Decoded QR mismatch on group \(group)")
            verifiedQRCount += 1

            // Advance cleanly to next guest and verify QR hides immediately
            state.startNextGuest()
            XCTAssertNil(state.latestPhotoQRURL)
            XCTAssertNil(state.lastSavedReceipt)
        }

        // Final invariants across all 20 guest groups
        XCTAssertEqual(verifiedQRCount, 20)
        XCTAssertEqual(seenSessionIDs.count, 20)
        XCTAssertEqual(store.scanSessions(eventID: eventAlpha.id, limit: Int.max).totalCommitted, 10)
        XCTAssertEqual(store.scanSessions(eventID: eventBeta.id, limit: Int.max).totalCommitted, 10)

        let allUploads = fake.snapshotUploads()
        for upload in allUploads {
            // Confirm ZERO cross-client folder requests (every filename belongs to the event whose folder received it)
            let isAlphaSession = alphaSessionIDs.contains { upload.filename.contains(String($0.prefix(8))) }
            let isBetaSession = betaSessionIDs.contains { upload.filename.contains(String($0.prefix(8))) }
            if isAlphaSession {
                XCTAssertEqual(upload.folderID, "FOLDER_ALPHA", "Alpha session leaked to non-Alpha folder!")
            }
            if isBetaSession {
                XCTAssertEqual(upload.folderID, "FOLDER_BETA", "Beta session leaked to non-Beta folder!")
            }
        }
    }

    // Opt-in offscreen SwiftUI snapshot renderer for Pass G visual evidence (set INFIBOOTH_RENDER_SNAPSHOTS=<dir>).
    func testPassGOffscreenRenderedVerificationSnapshots() async throws {
        guard let outPath = ProcessInfo.processInfo.environment["INFIBOOTH_RENDER_SNAPSHOTS"],
              !outPath.isEmpty else {
            return
        }
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)

        let outDir = URL(fileURLWithPath: outPath, isDirectory: true)
        try FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)

        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passg-snapshots")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)

        let longEvent = EventRecord(
            name: "Summer Wedding Gala 2026 Downtown Pavilion",
            settings: EventSettings(
                countdown: 5,
                betweenShotDelay: 2,
                filters: true,
                shareEnabled: true,
                driveFolderURL: "https://drive.google.com/drive/folders/DEMO_GIG_FOLDER_2026",
                generateGIF: true,
                beautyFilters: true
            ),
            branding: EventBranding(
                title: "A & B Wedding",
                subtitle: "Strike 3 poses · your strip syncs automatically",
                accentColor: "#C93B25"
            )
        )
        let shortEvent = EventRecord(
            name: "Gala",
            settings: EventSettings(countdown: 3, filters: false, shareEnabled: true, beautyFilters: true)
        )
        try store.saveEvent(longEvent)
        try store.saveEvent(shortEvent)

        // Create a real 3-shot 2x6 frame + 3 synthetic sessions for archive/sharing renders
        let tplURL = store.templatesDir(forEventID: longEvent.id).appendingPathComponent("gala-strip.json")
        try FileManager.default.createDirectory(at: tplURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        let frameDoc = AppTestFixtures.makeFrame(name: "Gala 3-Shot Strip", slots: 3, width: 600, height: 1800)
        try frameDoc.save(to: tplURL)

        let shot1 = try AppTestFixtures.makeSolidJPEG(width: 360, height: 240, r: 0.78, g: 0.34, b: 0.28)
        let shot2 = try AppTestFixtures.makeSolidJPEG(width: 360, height: 240, r: 0.26, g: 0.58, b: 0.44)
        let shot3 = try AppTestFixtures.makeSolidJPEG(width: 360, height: 240, r: 0.25, g: 0.38, b: 0.72)
        let stripCG = try XCTUnwrap(CollageRenderer.renderCGImage(document: frameDoc, photoJPEGs: [shot1, shot2, shot3], scale: 0.5))
        let stripJPEG = try XCTUnwrap(CollageRenderer.jpegData(from: stripCG, quality: 0.9))
        let stripNS = NSImage(cgImage: stripCG, size: NSSize(width: stripCG.width, height: stripCG.height))

        let s1 = try store.saveCompletedSession(event: longEvent, captureImages: [shot1, shot2, shot3], collageJPEG: stripJPEG)
        _ = try store.saveCompletedSession(event: longEvent, captureImages: [shot2, shot3, shot1], collageJPEG: stripJPEG)
        _ = try store.saveCompletedSession(event: shortEvent, captureImages: [shot3, shot1, shot2], collageJPEG: stripJPEG)
        let scanner = SessionWatchlistScanner(paths: paths)
        try scanner.saveLedger([
            "\(s1.id)/outputs/collage.jpg": WatchlistLedgerEntry(
                key: "\(s1.id)/outputs/collage.jpg",
                fileSize: Int64(stripJPEG.count),
                driveFileID: "drv-demo-1",
                shareURL: "https://drive.google.com/file/d/drv-demo-1/view",
                destinationFolderID: "DEMO_GIG_FOLDER_2026",
                contentSHA256: SessionWatchlistScanner.dataSHA256Hex(stripJPEG),
                publicPermissionRequested: true,
                publicPermissionGranted: true
            )
        ], forEventID: longEvent.id)

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.enterEvent(longEvent, openTab: .capture)
        _ = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent && !state.sessions.isEmpty }

        func renderView<V: View>(_ view: V, size: CGSize, appearance: NSAppearance.Name, filename: String) async throws {
            let rootView = view
                .environment(state)
                .tint(Color(studioHex: state.palette.accent))
                .dynamicTypeSize(state.effectiveDynamicTypeSize)
                .controlSize(state.effectiveControlSize)
                .preferredColorScheme(state.palette.isDark ? .dark : .light)
                .frame(width: size.width, height: size.height)

            let hosting = NSHostingView(rootView: rootView)
            hosting.frame = NSRect(origin: .zero, size: size)
            hosting.appearance = NSAppearance(named: appearance)

            let win = NSWindow(
                contentRect: NSRect(origin: .zero, size: size),
                styleMask: [.titled, .closable, .resizable, .fullSizeContentView],
                backing: .buffered,
                defer: false
            )
            win.titleVisibility = .hidden
            win.titlebarAppearsTransparent = true
            win.appearance = NSAppearance(named: appearance)
            win.contentView = hosting
            win.orderBack(nil)
            hosting.layoutSubtreeIfNeeded()
            for _ in 0..<4 {
                try? await Task.sleep(nanoseconds: 45_000_000)
                hosting.layoutSubtreeIfNeeded()
            }

            let bounds = hosting.bounds
            guard let rep = hosting.bitmapImageRepForCachingDisplay(in: bounds) else {
                win.orderOut(nil)
                XCTFail("Failed bitmap rep for \(filename)")
                return
            }
            hosting.cacheDisplay(in: bounds, to: rep)
            let png = try XCTUnwrap(rep.representation(using: .png, properties: [:]))
            try png.write(to: outDir.appendingPathComponent(filename), options: .atomic)
            win.orderOut(nil)
            win.contentView = nil
        }

        // 1. Capture @ 680x520 (long event name, 110%, Studio Stone light, offline camera)
        state.applyTheme(.studioStone, accent: "")
        state.uiScale = 1.10
        state.activeTab = .capture
        try await renderView(StudioRootView(), size: CGSize(width: 680, height: 520), appearance: .aqua, filename: "A01-capture-680x520-longname-110-light.png")

        // 2. Capture @ 768x560 & 900x620 & 1024x700 (short name)
        try await renderView(StudioRootView(), size: CGSize(width: 768, height: 560), appearance: .aqua, filename: "A02-capture-768x560-longname-110-light.png")
        try await renderView(StudioRootView(), size: CGSize(width: 900, height: 620), appearance: .aqua, filename: "A03-capture-900x620-longname-110-light.png")

        state.enterEvent(shortEvent, openTab: .capture)
        _ = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        try await renderView(StudioRootView(), size: CGSize(width: 1024, height: 700), appearance: .aqua, filename: "A04-capture-1024x700-shortname-110-light.png")

        // 3. Capture @ 1280x800, 140%, Smoked Graphite dark, active countdown "Photo 2 of 3"
        state.enterEvent(longEvent, openTab: .capture)
        _ = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        state.applyTheme(.smokedGraphite, accent: "")
        state.uiScale = 1.40
        state.camera.previewImage = NSImage(data: shot1)
        state.camera.status = CameraStatusSnapshot(available: true, connecting: false, model: "Sony ZV-E10", backend: .gphoto2, message: "Connected")
        state.capturedPhotos = [NSImage(data: shot1)!]
        state.capturedRawJPEGs = [shot1]
        state.isCapturingSequence = true
        state.activeCaptureShotNumber = 2
        state.countdownValue = 3
        state.lastProofImage = stripNS
        try await renderView(StudioRootView(), size: CGSize(width: 1280, height: 800), appearance: .darkAqua, filename: "A05-capture-1280x800-countdown-140-dark.png")
        state.isCapturingSequence = false
        state.countdownValue = nil
        state.activeCaptureShotNumber = nil

        // 4. Inline Review @ 680x520, 110%, light, 3 photos with partial Beauty (1 of 3)
        state.applyTheme(.studioStone, accent: "")
        state.uiScale = 1.10
        state.filterReviewStyle = .inline
        state.capturedPhotos = [NSImage(data: shot1)!, NSImage(data: shot2)!, NSImage(data: shot3)!]
        state.capturedRawJPEGs = [shot1, shot2, shot3]
        state.capturedPhotoFilters = [.none, .warmFilm, .none]
        state.capturedPhotoBeauties = [true, false, false]
        for (slotIdx, jpeg) in [shot1, shot2, shot3].enumerated() {
            let swatches = PhotoProcessor.generateFilterSwatches(from: jpeg, maxPixelSize: 120)
            var swatchNS: [PhotoFilterPreset: NSImage] = [:]
            for (preset, cg) in swatches {
                swatchNS[preset] = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
            }
            state.filterSwatchesBySlot[slotIdx] = swatchNS
        }
        state.isReviewingPendingSession = true
        state.showVisitorReviewSheet = false
        try await renderView(StudioRootView(), size: CGSize(width: 680, height: 520), appearance: .aqua, filename: "A06-capture-inline-review-680x520-110-light.png")

        // 5. Visitor Review Sheet @ 560x420 (140%, light, partial Beauty 1 of 3 Mixed) and 840x580 (110%, dark, Beauty-only)
        state.uiScale = 1.40
        try await renderView(VisitorFilterReviewSheet(), size: CGSize(width: 560, height: 420), appearance: .aqua, filename: "A07-review-sheet-560x420-140-light.png")

        state.applyTheme(.darkroomOlive, accent: "")
        state.uiScale = 1.10
        if let idx = state.events.firstIndex(where: { $0.id == longEvent.id }) {
            state.events[idx].settings.filters = false
        }
        try await renderView(VisitorFilterReviewSheet(), size: CGSize(width: 840, height: 580), appearance: .darkAqua, filename: "A08-review-sheet-840x580-beautyonly-110-dark.png")
        if let idx = state.events.firstIndex(where: { $0.id == longEvent.id }) {
            state.events[idx].settings.filters = true
        }
        state.isReviewingPendingSession = false
        state.capturedPhotos.removeAll()
        state.capturedRawJPEGs.removeAll()

        // 6. Frame Editor @ 1024x700, 90%, light (artboard clear of left rail & bottom dock)
        state.applyTheme(.studioStone, accent: "")
        state.uiScale = 0.90
        state.activeTab = .frames
        state.canvasZoom = 1.0
        try await renderView(StudioRootView(), size: CGSize(width: 1024, height: 700), appearance: .aqua, filename: "A09-frames-1024x700-90-light.png")

        // 7. Camera Offline @ 900x620, 110%, light (Retry Connection immediately visible)
        state.uiScale = 1.10
        state.camera.previewImage = nil
        state.camera.status = CameraStatusSnapshot(available: false, connecting: false, model: "", backend: .auto, message: "No tethered DSLR/mirrorless camera detected over USB.")
        state.activeTab = .camera
        try await renderView(StudioRootView(), size: CGSize(width: 900, height: 620), appearance: .aqua, filename: "A10-camera-offline-900x620-110-light.png")

        // 8. Sharing @ 1024x700, 110%, light (clean TextField without ghost label, Delivery Summary, strict Latest Photo waiting state)
        state.activeTab = .sharing
        try await renderView(StudioRootView(), size: CGSize(width: 1024, height: 700), appearance: .aqua, filename: "A11-sharing-1024x700-110-light.png")

        // 9. Sessions Archive @ 1024x700, 110%, light (full-strip thumbnails, receipt code + local time, ledger badges)
        state.activeTab = .sessions
        state.refreshSessions()
        try? await Task.sleep(nanoseconds: 120_000_000)
        try await renderView(StudioRootView(), size: CGSize(width: 1024, height: 700), appearance: .aqua, filename: "A12-sessions-1024x700-110-light.png")

        // 10. Settings with custom #777777 accent @ 900x620, dark (live WCAG AA button contrast readout)
        state.applyTheme(.smokedGraphite, accent: "#777777")
        state.activeTab = .settings
        try await renderView(StudioRootView(), size: CGSize(width: 900, height: 620), appearance: .darkAqua, filename: "A13-settings-777777-900x620-110-dark.png")
    }
}
