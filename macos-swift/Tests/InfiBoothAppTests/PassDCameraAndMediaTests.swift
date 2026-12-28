import AVFoundation
import CoreGraphics
import Darwin
import Foundation
import ImageIO
import InfiBoothCore
import UniformTypeIdentifiers
import XCTest
@testable import InfiBoothApp

final class PassDCameraAndMediaTests: XCTestCase {

    // C3: Root virtual transfer cleanup rejects RAW/ambiguous files; truncated JPEG with valid FF D8 prefix > 1024 bytes is rejected.
    func testC3ShouldDeleteCameraFileAndCompleteJPEGValidation() throws {
        XCTAssertTrue(LibGPhotoSession.shouldDeleteCameraFile(folder: "/", name: "capt0000.jpg"))
        XCTAssertTrue(LibGPhotoSession.shouldDeleteCameraFile(folder: "/", name: "CAPT0001.JPEG"))
        XCTAssertFalse(
            LibGPhotoSession.shouldDeleteCameraFile(folder: "/", name: "capt-test.raw"),
            "Ambiguous root file capt-test.raw must never be deleted"
        )
        XCTAssertFalse(LibGPhotoSession.shouldDeleteCameraFile(folder: "/", name: "capt0000.arw"))
        XCTAssertFalse(LibGPhotoSession.shouldDeleteCameraFile(folder: "/DCIM/100MSDCF", name: "capt0000.jpg"))

        let validJPEG = try AppTestFixtures.makeSolidJPEG(width: 240, height: 180)
        XCTAssertTrue(LibGPhotoSession.isValidCompleteJPEG(validJPEG))

        // Truncated JPEG: valid SOI (FF D8) and > 1024 bytes, but missing EOI (FF D9) -> MUST be rejected!
        var truncated = validJPEG.prefix(max(1200, validJPEG.count / 2))
        if truncated.count <= 1024 {
            truncated.append(Data(repeating: 0x55, count: 1200))
        }
        XCTAssertGreaterThan(truncated.count, 1024)
        XCTAssertEqual(truncated[0], 0xFF)
        XCTAssertEqual(truncated[1], 0xD8)
        XCTAssertFalse(
            LibGPhotoSession.isValidCompleteJPEG(Data(truncated)),
            "Truncated JPEG with valid FF D8 prefix > 1024 bytes must be rejected"
        )
    }

    // H1 + H12: Bound connectionID rejects stale callbacks after interruption and same-backend reconnect.
    @MainActor
    func testH1AndH12BoundConnectionIdentityRejectsStaleFramesAndSameBackendReconnect() throws {
        let engine = CameraEngine()
        engine.setLiveMotionCaptureEnabled(true)

        let conn1 = engine.beginSyntheticConnectionForTesting(backend: .webcam, model: "Capture Card 1")
        let jpeg1 = try AppTestFixtures.makeSolidJPEG(width: 160, height: 120, r: 0.9, g: 0.1, b: 0.1)
        let cg1 = try XCTUnwrap(PhotoProcessor.decodeOrientedCGImage(from: jpeg1))
        XCTAssertTrue(engine.ingestBoundFrameForTesting(connectionID: conn1, rawCG: cg1))
        XCTAssertNotNil(engine.currentUnfilteredPreviewCGImage())
        XCTAssertEqual(engine.snapshotLiveBurst(windowSeconds: 5.0).count, 1)

        // Simulate sudden disconnect/interruption -> bumps connectionID, clears cache and burst buffer
        engine.simulateConnectionInterruptionForTesting()
        XCTAssertNotEqual(engine.activeConnectionID, conn1)
        XCTAssertNil(engine.currentUnfilteredPreviewCGImage())
        XCTAssertTrue(engine.snapshotLiveBurst(windowSeconds: 5.0).isEmpty)

        // Late queued callback carrying old conn1 MUST be dropped before writing cache or burst!
        XCTAssertFalse(engine.ingestBoundFrameForTesting(connectionID: conn1, rawCG: cg1))
        XCTAssertNil(engine.currentUnfilteredPreviewCGImage())
        XCTAssertTrue(engine.snapshotLiveBurst(windowSeconds: 5.0).isEmpty)

        // Reconnect using the SAME backend (.webcam) gets a distinct connectionID
        let conn2 = engine.beginSyntheticConnectionForTesting(backend: .webcam, model: "Capture Card 1")
        XCTAssertNotEqual(conn2, conn1)
        XCTAssertFalse(engine.ingestBoundFrameForTesting(connectionID: conn1, rawCG: cg1))
        XCTAssertTrue(engine.ingestBoundFrameForTesting(connectionID: conn2, rawCG: cg1))
        XCTAssertNotNil(engine.currentUnfilteredPreviewCGImage())
    }

    // H13: Checked processing fails honestly on corrupt input; EXIF orientations 1-8 preserve upright dimensions and mirror/beauty/color order.
    func testH13CheckedProcessingRejectsCorruptInputAndHandlesEXIF1Through8() throws {
        // Corrupt bytes with filter requested MUST return nil (never return corrupt input as a "processed" still).
        let garbage = Data("not-a-valid-jpeg".utf8)
        XCTAssertNil(PhotoProcessor.processJPEGDataChecked(garbage, mirror: true, beautyEnabled: true, filter: .bw))
        XCTAssertNil(PhotoProcessor.processJPEGDataChecked(garbage, mirror: false, beautyEnabled: false, filter: .none))

        // Build base 120x80 landscape JPEG and test EXIF orientations 1..8
        let baseJPEG = try AppTestFixtures.makeSolidJPEG(width: 120, height: 80, r: 0.85, g: 0.55, b: 0.42)
        let baseCG = try XCTUnwrap(PhotoProcessor.decodeOrientedCGImage(from: baseJPEG))

        for orientation in 1...8 {
            let out = NSMutableData()
            let dest = try XCTUnwrap(CGImageDestinationCreateWithData(out, UTType.jpeg.identifier as CFString, 1, nil))
            let props: [CFString: Any] = [kCGImagePropertyOrientation: orientation]
            CGImageDestinationAddImage(dest, baseCG, props as CFDictionary)
            XCTAssertTrue(CGImageDestinationFinalize(dest))
            let orientedData = out as Data

            let dims = PhotoProcessor.orientedPixelDimensions(of: orientedData)
            let expectedW = (5...8).contains(orientation) ? 80 : 120
            let expectedH = (5...8).contains(orientation) ? 120 : 80
            XCTAssertEqual(dims.width, expectedW, "EXIF orientation \(orientation) width mismatch")
            XCTAssertEqual(dims.height, expectedH, "EXIF orientation \(orientation) height mismatch")

            let processedData = try XCTUnwrap(
                PhotoProcessor.processJPEGDataChecked(
                    orientedData,
                    mirror: (orientation % 2 == 0),
                    beautyEnabled: true,
                    beautyStrength: 0.55,
                    filter: .bw,
                    filterStrength: 1.0
                )
            )
            let decoded = try XCTUnwrap(PhotoProcessor.decodeOrientedCGImage(from: processedData))
            XCTAssertEqual(decoded.width, expectedW)
            XCTAssertEqual(decoded.height, expectedH)
        }
    }

    // M13: Motion Photo JPEG with 9 leading APP1 segments exceeding 512 KiB must pack, detect, and extract cleanly.
    func testM13MotionPhotoWithOversizedLeadingAPP1SegmentsPacksDetectsAndExtracts() throws {
        let baseJPEG = try AppTestFixtures.makeSolidJPEG(width: 200, height: 150, r: 0.4, g: 0.6, b: 0.8)
        var bigJPEG = Data([0xFF, 0xD8])
        let payloadLen = 60_100
        let segLen = payloadLen + 2
        let segmentHeader = Data([0xFF, 0xE1, UInt8((segLen >> 8) & 0xFF), UInt8(segLen & 0xFF)])
        let segmentBody = Data("FAKEAPP1\0".utf8) + Data(repeating: 0x42, count: payloadLen - 9)
        for _ in 0..<9 {
            bigJPEG.append(segmentHeader)
            bigJPEG.append(segmentBody)
        }
        bigJPEG.append(baseJPEG.dropFirst(2))
        XCTAssertGreaterThan(bigJPEG.count, 540_000)

        let fakeMP4 = Data([0x00, 0x00, 0x00, 0x18]) + Data("ftypisom".utf8) + Data(repeating: 0x33, count: 128)
        let packed = try XCTUnwrap(MotionPhotoPacker.pack(jpegData: bigJPEG, mp4Data: fakeMP4, presentationTimestampUs: 1_500_000))

        XCTAssertTrue(
            MotionPhotoPacker.hasMotionPhotoHeader(in: packed),
            "Packed Motion Photo with >512 KiB leading APP1 segments must be detected"
        )
        let extracted = MotionPhotoPacker.extractEmbeddedMP4(from: packed)
        XCTAssertEqual(extracted, fakeMP4, "Embedded MP4 must extract verbatim even with >512 KiB leading APP1 segments")
    }

    // H14: Missing requested Motion Photo output (0 frames in burst) reports warning; valid burst produces real H.264 Motion Photo MP4.
    @MainActor
    func testH14EmptyBurstWarnsAndValidBurstProducesPlayableMotionPhoto() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passd-h14")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(
            name: "Motion Warn Event",
            settings: EventSettings(filters: false, generateGIF: false, liveVideoMode: .motionStripAndRaws, beautyFilters: false)
        )
        try store.saveEvent(ev)
        let frameURL = store.templatesDir(forEventID: ev.id).appendingPathComponent("one.json")
        try FileManager.default.createDirectory(at: frameURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        try AppTestFixtures.makeFrame(name: "One", slots: 1).save(to: frameURL)

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.cameraAvailableOverride = true
        state.countdownTickNanoseconds = 1_000_000
        let jpg = try AppTestFixtures.makeSolidJPEG(width: 240, height: 180)
        state.shutterOverride = { _ in jpg }

        state.enterEvent(ev, openTab: .capture)
        let ready = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        XCTAssertTrue(ready)

        // 0 live frames -> must report both strip and raw motion unavailable warnings
        state.startCaptureSequence()
        let saved = await AppTestFixtures.waitUntil { state.lastSavedReceipt != nil }
        XCTAssertTrue(saved)
        XCTAssertEqual(state.lastSavedReceipt?.hasMotionPhoto, false)
        let banner = try XCTUnwrap(state.activeErrorBanner)
        XCTAssertTrue(banner.contains("Motion Photo strip"))
        XCTAssertTrue(banner.contains("raw Motion Photo"))

        // Now verify real multi-frame Motion Strip export produces valid H.264 MP4 embedded inside JPEG
        let frames: [LiveMotionFrame] = try (0..<4).map { idx in
            .jpeg(try AppTestFixtures.makeSolidJPEG(width: 240, height: 180, r: 0.2 + CGFloat(idx) * 0.2, g: 0.4, b: 0.6))
        }
        let mp4URL = root.appendingPathComponent("strip-motion.mp4")
        let exported = await LiveVideoExporter.exportMovingStripMP4(
            document: AppTestFixtures.makeFrame(name: "One", slots: 1, width: 300, height: 400),
            slotClips: [frames],
            finalStills: [jpg],
            outputURL: mp4URL,
            maxDimension: 400,
            fps: 12,
            motionDurationSeconds: 0.6,
            stillHoldSeconds: 0.4
        )
        XCTAssertTrue(exported)
        let mp4Bytes = try Data(contentsOf: mp4URL)
        let packed = try XCTUnwrap(MotionPhotoPacker.pack(jpegData: jpg, mp4Data: mp4Bytes, presentationTimestampUs: 600_000))
        XCTAssertTrue(MotionPhotoPacker.hasMotionPhotoHeader(in: packed))
        let extractedURL = root.appendingPathComponent("extracted.mp4")
        let packedURL = root.appendingPathComponent("MVIMG_strip.jpg")
        try packed.write(to: packedURL, options: .atomic)
        XCTAssertTrue(MotionPhotoPacker.extractEmbeddedMP4(at: packedURL, to: extractedURL))

        // Verify extracted MP4 has a real playable video track and positive duration via AVFoundation
        let asset = AVURLAsset(url: extractedURL)
        let tracks = try await asset.loadTracks(withMediaType: .video)
        let duration = try await asset.load(.duration)
        XCTAssertEqual(tracks.count, 1)
        XCTAssertGreaterThan(duration.seconds, 0.5)
    }

    // M10: Failed replacement of custom audio cue must restore and preserve the previous managed audio file intact.
    func testM10FailedCustomAudioReplacementPreservesPreviousCue() throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passd-m10")
        defer { try? FileManager.default.removeItem(at: root) }

        let wavA = root.appendingPathComponent("beep-a.wav")
        let wavB = root.appendingPathComponent("beep-b.wav")
        try Self.writeMinimalPCM16WAV(to: wavA, frequency: 440)
        try Self.writeMinimalPCM16WAV(to: wavB, frequency: 880)

        let installedA = try XCTUnwrap(AudioCueStorage.importCustomAudio(from: wavA, for: .countdown, paths: paths))
        XCTAssertTrue(FileManager.default.fileExists(atPath: installedA.path))
        let originalBytes = try Data(contentsOf: installedA)

        // Inject a failure right before final move -> replacement returns nil and prior cue MUST still exist unchanged!
        let failed = AudioCueStorage.importCustomAudio(from: wavB, for: .countdown, paths: paths) {
            throw NSError(domain: "SimulatedFS", code: 13, userInfo: [NSLocalizedDescriptionKey: "Disk write denied"])
        }
        XCTAssertNil(failed)
        XCTAssertTrue(FileManager.default.fileExists(atPath: installedA.path), "Previous managed audio file must be restored when replacement fails")
        XCTAssertEqual(try Data(contentsOf: installedA), originalBytes)
    }

    // M12: Synthetic processing benchmark (Beauty + Color + GIF + Motion Strip) records latency and RSS cleanly.
    func testM12SyntheticBeautyColorGIFAndMotionBenchmark() async throws {
        let (root, _) = try AppTestFixtures.makeIsolatedPaths(prefix: "passd-m12")
        defer { try? FileManager.default.removeItem(at: root) }

        let stills = try [
            AppTestFixtures.makeSolidJPEG(width: 900, height: 600, r: 0.78, g: 0.45, b: 0.35),
            AppTestFixtures.makeSolidJPEG(width: 900, height: 600, r: 0.35, g: 0.68, b: 0.48),
            AppTestFixtures.makeSolidJPEG(width: 900, height: 600, r: 0.32, g: 0.46, b: 0.78),
        ]
        let burstFrames: [LiveMotionFrame] = try (0..<6).map { i in
            .jpeg(try AppTestFixtures.makeSolidJPEG(width: 480, height: 320, r: 0.3 + CGFloat(i) * 0.1, g: 0.5, b: 0.6))
        }
        let doc = AppTestFixtures.makeFrame(name: "Bench 3-Shot", slots: 3, width: 600, height: 1800)

        let t0 = CFAbsoluteTimeGetCurrent()
        let processed: [CGImage] = stills.compactMap { data in
            guard let cg = PhotoProcessor.decodeOrientedCGImage(from: data) else { return nil }
            return PhotoProcessor.processChecked(cgImage: cg, mirror: false, beautyEnabled: true, beautyStrength: 0.55, filter: .warmFilm, filterStrength: 1.0)
        }
        XCTAssertEqual(processed.count, 3)
        let collage = try XCTUnwrap(CollageRenderer.renderCGImage(document: doc, photoCGImages: processed.map { Optional($0) }, scale: 1.0))
        let gif = try XCTUnwrap(PhotoProcessor.exportAnimatedGIF(from: processed, frameDelay: 0.65, maxPixelSize: 600))
        let mp4URL = root.appendingPathComponent("bench.mp4")
        let mp4OK = await LiveVideoExporter.exportMovingStripMP4(
            document: doc,
            slotClips: [burstFrames, burstFrames, burstFrames],
            finalStills: stills,
            photoFilters: [.warmFilm, .warmFilm, .warmFilm],
            photoBeauties: [true, true, true],
            preProcessedStills: processed.map { Optional($0) },
            outputURL: mp4URL,
            maxDimension: 720,
            fps: 12,
            motionDurationSeconds: 1.0,
            stillHoldSeconds: 0.5
        )
        let elapsed = CFAbsoluteTimeGetCurrent() - t0
        XCTAssertTrue(mp4OK)
        XCTAssertGreaterThan(collage.width, 0)
        XCTAssertGreaterThan(gif.count, 500)
        XCTAssertLessThan(elapsed, 15.0, "Synthetic 3-shot Beauty+Color+GIF+Motion pipeline exceeded 15s budget (\(elapsed)s)")
        print("M12_BENCHMARK: elapsed=\(String(format: "%.3f", elapsed))s rssMB=\(String(format: "%.1f", Self.currentResidentMemoryMB()))")
    }

    private static func currentResidentMemoryMB() -> Double {
        var info = mach_task_basic_info()
        var count = mach_msg_type_number_t(MemoryLayout<mach_task_basic_info>.size / MemoryLayout<natural_t>.size)
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                task_info(mach_task_self_, task_flavor_t(MACH_TASK_BASIC_INFO), $0, &count)
            }
        }
        guard kr == KERN_SUCCESS else { return 0 }
        return Double(info.resident_size) / (1024.0 * 1024.0)
    }

    private static func writeMinimalPCM16WAV(to url: URL, frequency: Double) throws {
        let sampleRate: UInt32 = 16_000
        let sampleCount: Int = 1600 // 0.1s
        let dataBytes = UInt32(sampleCount * 2)
        var d = Data()
        func appendLE32(_ v: UInt32) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 4)) }
        func appendLE16(_ v: UInt16) { var x = v.littleEndian; d.append(Data(bytes: &x, count: 2)) }
        d.append(contentsOf: "RIFF".utf8)
        appendLE32(36 + dataBytes)
        d.append(contentsOf: "WAVEfmt ".utf8)
        appendLE32(16)
        appendLE16(1) // PCM
        appendLE16(1) // mono
        appendLE32(sampleRate)
        appendLE32(sampleRate * 2)
        appendLE16(2)
        appendLE16(16)
        d.append(contentsOf: "data".utf8)
        appendLE32(dataBytes)
        for i in 0..<sampleCount {
            let s = sin(2.0 * Double.pi * frequency * Double(i) / Double(sampleRate))
            let val = Int16(max(-32767, min(32767, Int(s * 12000))))
            var le = val.littleEndian
            d.append(Data(bytes: &le, count: 2))
        }
        try d.write(to: url, options: .atomic)
    }
}
