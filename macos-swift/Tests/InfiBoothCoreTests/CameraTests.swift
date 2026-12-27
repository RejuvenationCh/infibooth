import AppKit
import AVFoundation
import CoreGraphics
import Foundation
import ImageIO
import XCTest
@testable import InfiBoothCore

final class CameraTests: XCTestCase {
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
        let mp4Info = try await Self.inspectMP4VideoTrack(at: stripURL)
        XCTAssertEqual(mp4Info.trackCount, 1)
        let stripDur = mp4Info.durationSeconds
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

    // Keeps non-Sendable AVAssetTrack off @MainActor on macOS 15 SDKs.
    private nonisolated static func inspectMP4VideoTrack(at url: URL) async throws -> (trackCount: Int, durationSeconds: Double) {
        let asset = AVURLAsset(url: url)
        let tracks = try await asset.loadTracks(withMediaType: .video)
        let duration = try await asset.load(.duration).seconds
        return (tracks.count, duration)
    }

    func testCameraCardPreservationPolicyAndCLIKeepFlag() {
        // C3: Only delete virtual RAM transfer files (/capt*.jpg); never delete SD card paths.
        XCTAssertTrue(LibGPhotoSession.shouldDeleteCameraFile(folder: "/", name: "capt0000.jpg"))
        XCTAssertTrue(LibGPhotoSession.shouldDeleteCameraFile(folder: "/", name: "CAPT0001.JPG"))
        XCTAssertFalse(LibGPhotoSession.shouldDeleteCameraFile(folder: "/store_00010001/DCIM/100MSDCF", name: "DSC00001.JPG"))
        XCTAssertFalse(LibGPhotoSession.shouldDeleteCameraFile(folder: "/DCIM/100CANON", name: "IMG_0001.JPG"))
        XCTAssertFalse(LibGPhotoSession.shouldDeleteCameraFile(folder: "/", name: "DSC00001.JPG"))

        let cliArgs = CameraEngine.cliStillCaptureArguments(filename: "/tmp/shot.jpg")
        XCTAssertTrue(cliArgs.contains("--keep"))
        XCTAssertTrue(cliArgs.contains("--capture-image-and-download"))
    }

    func testPreviewFreshnessAndTransientRetryClassification() {
        // H1: Frames older than maxAge (e.g. disconnected HDMI capture card) must be rejected as stale.
        XCTAssertTrue(CameraEngine.isPreviewFrameFresh(timestamp: 100.0, now: 101.2, maxAge: 3.0))
        XCTAssertFalse(CameraEngine.isPreviewFrameFresh(timestamp: 100.0, now: 104.0, maxAge: 3.0))
        XCTAssertFalse(CameraEngine.isPreviewFrameFresh(timestamp: 0, now: 100.0, maxAge: 3.0))

        // M11 / H15: Only transient busy (-1, -110) retries capture; -53 identifies USB claim lock.
        XCTAssertTrue(LibGPhotoSession.isTransientBusyError(-1))
        XCTAssertTrue(LibGPhotoSession.isTransientBusyError(-110))
        XCTAssertFalse(LibGPhotoSession.isTransientBusyError(-6)) // unsupported
        XCTAssertFalse(LibGPhotoSession.isTransientBusyError(-53))
        XCTAssertTrue(LibGPhotoSession.isUSBClaimError(-53))
    }

}
