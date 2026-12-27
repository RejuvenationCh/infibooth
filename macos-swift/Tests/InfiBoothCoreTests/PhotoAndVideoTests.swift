import AppKit
import AVFoundation
import CoreGraphics
import Foundation
import ImageIO
import XCTest
@testable import InfiBoothCore

final class PhotoAndVideoTests: XCTestCase {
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
        let wav1 = makeMinimalValidWAV(sampleCount: 800, fillByte: 0x10)
        try wav1.write(to: srcFile)

        let imported = try XCTUnwrap(AudioCueStorage.importCustomAudio(from: srcFile, for: .countdown, paths: paths))
        XCTAssertTrue(imported.path.hasPrefix(paths.audioDir.path))
        XCTAssertTrue(fm.fileExists(atPath: imported.path))
        XCTAssertEqual(try Data(contentsOf: imported), wav1)

        // Replacing the same cue with another valid audio file removes the prior imported file cleanly
        let srcFile2 = tmp.appendingPathComponent("voiceover.wav")
        let wav2 = makeMinimalValidWAV(sampleCount: 1200, fillByte: 0x20)
        try wav2.write(to: srcFile2)
        let imported2 = try XCTUnwrap(AudioCueStorage.importCustomAudio(from: srcFile2, for: .countdown, paths: paths))
        XCTAssertFalse(fm.fileExists(atPath: imported.path))
        XCTAssertTrue(fm.fileExists(atPath: imported2.path))
    }

    private func makeMinimalValidWAV(sampleCount: Int, fillByte: UInt8) -> Data {
        let channels: UInt16 = 1
        let sampleRate: UInt32 = 8000
        let bitsPerSample: UInt16 = 16
        let byteRate: UInt32 = sampleRate * UInt32(channels) * UInt32(bitsPerSample / 8)
        let blockAlign: UInt16 = channels * (bitsPerSample / 8)
        let dataSize: UInt32 = UInt32(sampleCount * Int(blockAlign))
        let riffSize: UInt32 = 36 + dataSize

        var d = Data()
        func appendLE16(_ v: UInt16) { var le = v.littleEndian; d.append(Data(bytes: &le, count: 2)) }
        func appendLE32(_ v: UInt32) { var le = v.littleEndian; d.append(Data(bytes: &le, count: 4)) }
        d.append(Data("RIFF".utf8))
        appendLE32(riffSize)
        d.append(Data("WAVEfmt ".utf8))
        appendLE32(16)
        appendLE16(1) // PCM
        appendLE16(channels)
        appendLE32(sampleRate)
        appendLE32(byteRate)
        appendLE16(blockAlign)
        appendLE16(bitsPerSample)
        d.append(Data("data".utf8))
        appendLE32(dataSize)
        d.append(Data(repeating: fillByte, count: Int(dataSize)))
        return d
    }


    func testBeautyFaceCacheThrottlesVisionAndResetsCleanly() throws {
        let cache = BeautyFaceCache(detectEveryFrames: 5, maxAgeSeconds: 0.35)
        let boxA = [CGRect(x: 0.25, y: 0.25, width: 0.3, height: 0.3)]
        let boxB = [CGRect(x: 0.40, y: 0.20, width: 0.25, height: 0.25)]

        let t0 = 1000.0
        XCTAssertEqual(cache.resolveFaces(now: t0) { boxA }, boxA)
        XCTAssertEqual(cache.visionRunCount, 1)

        // Frames 2..5 within maxAgeSeconds reuse cached face boxes without invoking Vision.
        for i in 1..<5 {
            let res = cache.resolveFaces(now: t0 + Double(i) * 0.04) { boxB }
            XCTAssertEqual(res, boxA)
        }
        XCTAssertEqual(cache.visionRunCount, 1)

        // Frame 6 triggers fresh detection.
        XCTAssertEqual(cache.resolveFaces(now: t0 + 0.20) { boxB }, boxB)
        XCTAssertEqual(cache.visionRunCount, 2)

        // Time-based expiry triggers fresh detection even before detectEveryFrames.
        XCTAssertEqual(cache.resolveFaces(now: t0 + 0.70) { boxA }, boxA)
        XCTAssertEqual(cache.visionRunCount, 3)

        // Reset invalidates cache immediately.
        cache.reset()
        XCTAssertEqual(cache.resolveFaces(now: t0 + 0.71) { boxB }, boxB)
        XCTAssertEqual(cache.visionRunCount, 4)

        // End-to-end PhotoProcessor.process honors the face cache across consecutive frames.
        let sampleJPEG = try makeTestJPEG(width: 160, height: 120, r: 0.82, g: 0.67, b: 0.57)
        let cg = try XCTUnwrap(PhotoProcessor.decodeOrientedCGImage(from: sampleJPEG))
        let procCache = BeautyFaceCache(detectEveryFrames: 5, maxAgeSeconds: 0)
        for _ in 0..<6 {
            let out = PhotoProcessor.process(
                cgImage: cg,
                mirror: false,
                beautyEnabled: true,
                beautyStrength: 0.6,
                filter: .warmFilm,
                filterStrength: 0.8,
                faceCache: procCache
            )
            XCTAssertEqual(out.width, 160)
            XCTAssertEqual(out.height, 120)
        }
        XCTAssertEqual(procCache.visionRunCount, 2)
    }

    func testPreProcessedCGImagesFeedCollageGIFAndMotionExport() async throws {
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-preproc-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmp) }

        let jpeg1 = try makeTestJPEG(width: 320, height: 240, r: 0.75, g: 0.47, b: 0.39)
        let jpeg2 = try makeTestJPEG(width: 320, height: 240, r: 0.39, g: 0.55, b: 0.75)
        let cg1 = try XCTUnwrap(PhotoProcessor.decodeOrientedCGImage(from: jpeg1))
        let cg2 = try XCTUnwrap(PhotoProcessor.decodeOrientedCGImage(from: jpeg2))
        let processed1 = PhotoProcessor.process(cgImage: cg1, mirror: false, beautyEnabled: false, filter: .warmFilm)
        let processed2 = PhotoProcessor.process(cgImage: cg2, mirror: false, beautyEnabled: false, filter: .studioCrisp)

        let doc = LayoutDocument(
            name: "PreProcessed Test",
            page: LayoutPage(width: 400, height: 600, dpi: 300),
            layers: [
                LayoutLayer(type: .photo, name: "Slot 1", x: 20, y: 20, width: 360, height: 270, source: 0),
                LayoutLayer(type: .photo, name: "Slot 2", x: 20, y: 310, width: 360, height: 270, source: 1),
            ]
        )

        let collageCG = try XCTUnwrap(CollageRenderer.renderCGImage(document: doc, photoCGImages: [processed1, processed2], scale: 1.0))
        XCTAssertEqual(collageCG.width, 400)
        XCTAssertEqual(collageCG.height, 600)

        let gifData = try XCTUnwrap(PhotoProcessor.exportAnimatedGIF(from: [processed1, processed2], frameDelay: 0.5, maxPixelSize: 300))
        let gifSrc = try XCTUnwrap(CGImageSourceCreateWithData(gifData as CFData, nil))
        XCTAssertEqual(CGImageSourceGetCount(gifSrc), 2)
        let gifFrame0 = try XCTUnwrap(CGImageSourceCreateImageAtIndex(gifSrc, 0, nil))
        XCTAssertLessThanOrEqual(max(gifFrame0.width, gifFrame0.height), 300)

        let clips: [[LiveMotionFrame]] = [
            [.jpeg(jpeg1), .jpeg(jpeg2), .jpeg(jpeg1)],
            [.jpeg(jpeg2), .jpeg(jpeg1), .jpeg(jpeg2)],
        ]
        let preparedClips = LiveVideoExporter.prepareProcessedClips(
            slotClips: clips,
            photoFilters: [.warmFilm, .studioCrisp],
            photoBeauties: [true, false],
            beautyStrength: 0.5,
            filterStrength: 0.9,
            mirrorClips: false,
            maxFramesPerSlot: 6,
            maxPixelSize: 320
        )
        XCTAssertEqual(preparedClips.count, 2)
        XCTAssertEqual(preparedClips[0].count, 3)

        let stripURL = tmp.appendingPathComponent("strip.mp4")
        let stripOK = await LiveVideoExporter.exportMovingStripMP4(
            document: doc,
            slotClips: clips,
            finalStills: [jpeg1, jpeg2],
            preProcessedStills: [processed1, processed2],
            preProcessedClips: preparedClips,
            outputURL: stripURL,
            maxDimension: 400,
            fps: 10,
            motionDurationSeconds: 0.4,
            stillHoldSeconds: 0.2
        )
        XCTAssertTrue(stripOK)
        XCTAssertTrue(FileManager.default.fileExists(atPath: stripURL.path))

        let shotURL = tmp.appendingPathComponent("shot0.mp4")
        let shotOK = await LiveVideoExporter.exportSingleShotMotionMP4(
            clip: clips[0],
            finalStill: jpeg1,
            preProcessedStill: processed1,
            preProcessedClip: preparedClips[0],
            outputURL: shotURL,
            maxDimension: 320,
            fps: 10,
            motionSeconds: 0.4,
            holdSeconds: 0.2
        )
        XCTAssertTrue(shotOK)
        XCTAssertTrue(FileManager.default.fileExists(atPath: shotURL.path))
    }


    func testMotionPhotoPreviewTempCleanup() throws {
        let isolated = FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-isolated-preview-\(UUID().uuidString)", isDirectory: true)
        defer { try? FileManager.default.removeItem(at: isolated) }
        let sidA = "test-cleanup-\(UUID().uuidString.prefix(8))"
        let sidB = "test-cleanup-\(UUID().uuidString.prefix(8))"
        let urlA = MotionPhotoPacker.previewTempURL(forSessionID: sidA, directory: isolated)
        let urlB = MotionPhotoPacker.previewTempURL(forSessionID: sidB, directory: isolated)
        let fm = FileManager.default
        try fm.createDirectory(at: isolated, withIntermediateDirectories: true)
        try Data("a".utf8).write(to: urlA)
        try Data("b".utf8).write(to: urlB)

        MotionPhotoPacker.cleanupPreviewTempFiles(sessionID: sidA, directory: isolated)
        XCTAssertFalse(fm.fileExists(atPath: urlA.path))
        XCTAssertTrue(fm.fileExists(atPath: urlB.path))

        MotionPhotoPacker.cleanupPreviewTempFiles(directory: isolated)
        XCTAssertFalse(fm.fileExists(atPath: urlB.path))
    }

    @MainActor
    func testAudioPlayerPreloadAndSharedCIContextRender() throws {
        let solid = CIImage(color: CIColor(red: 0.2, green: 0.6, blue: 0.8)).cropped(to: CGRect(x: 0, y: 0, width: 48, height: 32))
        let cg = try XCTUnwrap(PhotoProcessor.makeCGImage(from: solid))
        XCTAssertEqual(cg.width, 48)
        XCTAssertEqual(cg.height, 32)

        let player = StudioAudioPlayer()
        // Empty and missing paths must safely no-op without retaining stale state.
        XCTAssertFalse(player.preload(cue: .countdown, customPath: ""))
        XCTAssertFalse(player.preload(cue: .shutter, customPath: "/nonexistent/cue.wav"))

        // Real built-in macOS system audio file should preload cleanly.
        let systemShutter = "/System/Library/Components/CoreAudio.component/Contents/SharedSupport/SystemSounds/system/Shutter.aif"
        if FileManager.default.fileExists(atPath: systemShutter) {
            XCTAssertTrue(player.preload(cue: .shutter, customPath: systemShutter))
        }
    }

    func testMovingStripRequiresRealMotionAndDoesNotFakeStillOnlyClip() async throws {
        let tmp = FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-nomotion-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmp) }

        let jpeg = try makeTestJPEG(width: 240, height: 180, r: 0.5, g: 0.4, b: 0.3)
        let doc = LayoutDocument(
            name: "No Motion",
            page: LayoutPage(width: 300, height: 400, dpi: 300),
            layers: [LayoutLayer(type: .photo, name: "Slot 1", x: 10, y: 10, width: 280, height: 380, source: 0)]
        )
        let outURL = tmp.appendingPathComponent("empty.mp4")
        let ok = await LiveVideoExporter.exportMovingStripMP4(
            document: doc,
            slotClips: [[]],
            finalStills: [jpeg],
            outputURL: outURL,
            maxDimension: 300,
            fps: 10
        )
        XCTAssertFalse(ok)
    }

    func testWave3AudioSafeImportFaceCacheGenerationAndMotionPhotoValidation() throws {
        let tmp = FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-wave3-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: tmp) }

        // M10: Corrupt audio replacement must fail validation AND preserve the existing valid custom cue.
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let goodFile = tmp.appendingPathComponent("good.wav")
        try makeMinimalValidWAV(sampleCount: 1600, fillByte: 0x08).write(to: goodFile)
        let validImported = try XCTUnwrap(AudioCueStorage.importCustomAudio(from: goodFile, for: .shutter, paths: paths))
        XCTAssertTrue(FileManager.default.fileExists(atPath: validImported.path))
        let corruptFile = tmp.appendingPathComponent("bad.wav")
        try Data("not-valid-audio-bytes".utf8).write(to: corruptFile)
        XCTAssertNil(AudioCueStorage.importCustomAudio(from: corruptFile, for: .shutter, paths: paths))
        XCTAssertTrue(FileManager.default.fileExists(atPath: validImported.path))

        // M12: BeautyFaceCache reset during detect() must not store stale boxes.
        let cache = BeautyFaceCache(detectEveryFrames: 10, maxAgeSeconds: 10)
        _ = cache.resolveFaces(now: 100) {
            cache.reset()
            return [CGRect(x: 0.1, y: 0.1, width: 0.2, height: 0.2)]
        }
        var ranSecondDetect = false
        let fresh = cache.resolveFaces(now: 100.1) {
            ranSecondDetect = true
            return [CGRect(x: 0.5, y: 0.5, width: 0.3, height: 0.3)]
        }
        XCTAssertTrue(ranSecondDetect)
        XCTAssertEqual(fresh.first?.origin.x ?? -1, 0.5, accuracy: 0.001)

        // M13: Reject truncated JPEG (no EOI) and non-MP4 payload; detect XMP even after >64 KiB leading APP2/EXIF segments.
        let truncatedJPEG = Data([0xFF, 0xD8, 0xFF, 0xE0, 0x00, 0x04, 0x00, 0x00])
        let validMP4 = Data([0x00, 0x00, 0x00, 0x18]) + Data("ftypisom".utf8) + Data(repeating: 0x11, count: 64)
        let bogusMP4 = Data(repeating: 0x99, count: 64)
        let validJPEG = try makeTestJPEG(width: 80, height: 80, r: 0.4, g: 0.5, b: 0.6)

        XCTAssertNil(MotionPhotoPacker.pack(jpegData: truncatedJPEG, mp4Data: validMP4))
        XCTAssertNil(MotionPhotoPacker.pack(jpegData: validJPEG, mp4Data: bogusMP4))

        // Build a JPEG with two 40 KiB leading APP1 segments (~80 KiB total) so XMP lands past the old 64 KiB window.
        var bigExifJPEG = Data([0xFF, 0xD8])
        let dummySegPayload = Data(repeating: 0x42, count: 40_000)
        let segLen = dummySegPayload.count + 2
        for _ in 0..<2 {
            bigExifJPEG.append(contentsOf: [0xFF, 0xE1, UInt8((segLen >> 8) & 0xFF), UInt8(segLen & 0xFF)])
            bigExifJPEG.append(dummySegPayload)
        }
        bigExifJPEG.append(validJPEG.dropFirst(2))

        let packedBig = try XCTUnwrap(MotionPhotoPacker.pack(jpegData: bigExifJPEG, mp4Data: validMP4))
        XCTAssertTrue(MotionPhotoPacker.hasMotionPhotoHeader(in: packedBig))
        let extracted = try XCTUnwrap(MotionPhotoPacker.extractEmbeddedMP4(from: packedBig))
        XCTAssertEqual(extracted, validMP4)
    }
}
