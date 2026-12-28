import AVFoundation
import CoreGraphics
import CoreVideo
import Foundation

public enum LiveMotionFrame: Sendable {
    case jpeg(Data)
    case cgImage(CGImage)

    func decodeCGImage(maxPixelSize: Int) -> CGImage? {
        switch self {
        case .jpeg(let data):
            return PhotoProcessor.decodeOrientedCGImage(from: data, maxPixelSize: maxPixelSize)
        case .cgImage(let cg):
            let longest = max(cg.width, cg.height)
            if longest > maxPixelSize, maxPixelSize > 0,
               let scaled = CollageRenderer.downscaleCGImage(cg, scale: CGFloat(maxPixelSize) / CGFloat(longest)) {
                return scaled
            }
            return cg
        }
    }
}

/// Marker-aware MJPEG byte stream splitter for `gphoto2 --capture-movie --stdout`.
/// Walks JPEG segment lengths so embedded EXIF APP1 thumbnails (`FF D8 ... FF D9`) never truncate outer frames.
public struct MJPEGStreamSplitter: Sendable {
    private var buffer = Data()
    private let maxBufferBytes: Int

    public init(maxBufferBytes: Int = 8 * 1024 * 1024) {
        self.maxBufferBytes = max(256 * 1024, maxBufferBytes)
    }

    public mutating func reset() {
        buffer.removeAll(keepingCapacity: false)
    }

    public mutating func append<C: DataProtocol>(_ chunk: C) -> [Data] {
        guard !chunk.isEmpty else { return [] }
        buffer.append(contentsOf: chunk)
        var frames: [Data] = []

        while true {
            guard let soi = findSOI(in: buffer, from: 0) else {
                // Keep a single trailing 0xFF byte in case SOI splits across two reads.
                if buffer.last == 0xFF {
                    buffer = Data([0xFF])
                } else {
                    buffer.removeAll(keepingCapacity: true)
                }
                break
            }
            if soi > 0 {
                buffer.removeSubrange(0..<soi)
            }

            switch locateFrameEnd(in: buffer) {
            case .complete(let endExclusive):
                frames.append(Data(buffer[0..<endExclusive]))
                buffer.removeSubrange(0..<endExclusive)
            case .incomplete:
                if buffer.count > maxBufferBytes {
                    buffer.removeAll(keepingCapacity: false)
                }
                return frames
            case .corrupt(let skipTo):
                let clamped = min(buffer.count, max(2, skipTo))
                buffer.removeSubrange(0..<clamped)
            }
        }
        return frames
    }

    private enum FrameScanResult {
        case complete(Int)
        case incomplete
        case corrupt(Int)
    }

    private func findSOI(in data: Data, from start: Int) -> Int? {
        let count = data.count
        guard count >= start + 2 else { return nil }
        return data.withUnsafeBytes { raw -> Int? in
            let ptr = raw.bindMemory(to: UInt8.self)
            var i = start
            while i + 1 < count {
                if ptr[i] == 0xFF && ptr[i + 1] == 0xD8 {
                    return i
                }
                i += 1
            }
            return nil
        }
    }

    private func locateFrameEnd(in data: Data) -> FrameScanResult {
        let count = data.count
        guard count >= 4 else { return .incomplete }
        return data.withUnsafeBytes { raw -> FrameScanResult in
            let ptr = raw.bindMemory(to: UInt8.self)
            var i = 2 // Right after outer SOI (FF D8)
            while i < count {
                // Advance to next 0xFF marker prefix
                if ptr[i] != 0xFF {
                    return .corrupt(i)
                }
                while i < count && ptr[i] == 0xFF {
                    i += 1
                }
                if i >= count { return .incomplete }
                let marker = ptr[i]
                i += 1

                if marker == 0xD9 {
                    return .complete(i)
                }
                if marker == 0x00 || (marker >= 0xD0 && marker <= 0xD7) || marker == 0x01 {
                    continue
                }
                if marker == 0xD8 {
                    // Unexpected nested SOI outside a length-prefixed segment: resync here.
                    return .corrupt(i - 2)
                }

                // All remaining markers carry a 2-byte big-endian length (including the 2 length bytes).
                if i + 2 > count { return .incomplete }
                let segLen = (Int(ptr[i]) << 8) | Int(ptr[i + 1])
                if segLen < 2 { return .corrupt(i) }
                if i + segLen > count { return .incomplete }
                i += segLen

                if marker == 0xDA {
                    // Start of Scan (SOS): scan entropy-coded data until EOI (FF D9).
                    while i < count {
                        if ptr[i] == 0xFF {
                            if i + 1 >= count { return .incomplete }
                            var j = i + 1
                            while j < count && ptr[j] == 0xFF {
                                j += 1
                            }
                            if j >= count { return .incomplete }
                            let nextByte = ptr[j]
                            if nextByte == 0x00 || (nextByte >= 0xD0 && nextByte <= 0xD7) {
                                i = j + 1
                                continue
                            }
                            if nextByte == 0xD9 {
                                return .complete(j + 1)
                            }
                            if nextByte == 0xD8 {
                                return .corrupt(j - 1)
                            }
                            // Another marker (e.g. progressive JPEG secondary SOS / DHT / DQT): resume marker loop.
                            i = j - 1
                            break
                        }
                        i += 1
                    }
                    if i >= count { return .incomplete }
                }
            }
            return .incomplete
        }
    }
}

/// Thread-safe rolling ring buffer capturing live-view frames leading up to each still shot.
public final class LiveMotionRingBuffer: @unchecked Sendable {
    private let lock = NSLock()
    private let maxFrames: Int
    private var entries: [(timestamp: Double, frame: LiveMotionFrame)] = []

    public init(maxFrames: Int = 48) {
        self.maxFrames = max(4, maxFrames)
    }

    public func append(frame: LiveMotionFrame, timestamp: Double = CFAbsoluteTimeGetCurrent()) {
        lock.lock()
        entries.append((timestamp, frame))
        if entries.count > maxFrames {
            entries.removeFirst(entries.count - maxFrames)
        }
        lock.unlock()
    }

    public func snapshot(windowSeconds: Double, now: Double = CFAbsoluteTimeGetCurrent()) -> [LiveMotionFrame] {
        let cutoff = now - max(0.2, windowSeconds)
        lock.lock()
        let recent = entries.filter { $0.timestamp >= cutoff }.map(\.frame)
        lock.unlock()
        return recent
    }

    public func reset() {
        lock.lock()
        entries.removeAll(keepingCapacity: true)
        lock.unlock()
    }
}

/// Hardware-accelerated native macOS H.264 `.mp4` exporter for Moving Frame Strips and Full-Frame Live Reels.
public enum LiveVideoExporter {
    private static let exportQueue = DispatchQueue(label: "infibooth.livevideo.export", qos: .userInitiated)

    /// Pre-decodes and filters each slot's live burst once (with throttled Vision face caching) so strip and raw Motion Photos share the same frames.
    public static func prepareProcessedClips(
        slotClips: [[LiveMotionFrame]],
        photoFilters: [PhotoFilterPreset] = [],
        photoBeauties: [Bool] = [],
        beautyStrength: Double = 0.55,
        filterStrength: Double = 1.0,
        mirrorClips: Bool = false,
        slotMirrors: [Bool]? = nil,
        maxFramesPerSlot: Int = 30,
        maxPixelSize: Int = 960
    ) -> [[CGImage]] {
        let frameCap = max(1, maxFramesPerSlot)
        let pxCap = max(240, maxPixelSize)
        return slotClips.enumerated().map { slot, rawClip in
            guard !rawClip.isEmpty else { return [] }
            let preset = slot < photoFilters.count ? photoFilters[slot] : .none
            let beauty = slot < photoBeauties.count ? photoBeauties[slot] : false
            let slotMirror = (slotMirrors != nil && slot < slotMirrors!.count) ? slotMirrors![slot] : mirrorClips
            let faceCache = beauty ? BeautyFaceCache(detectEveryFrames: 6, maxAgeSeconds: 0) : nil
            let targetCount = min(rawClip.count, frameCap)
            var out: [CGImage] = []
            out.reserveCapacity(targetCount)
            for k in 0..<targetCount {
                let srcIdx = targetCount == 1 ? (rawClip.count - 1) : Int(round(Double(k) * Double(rawClip.count - 1) / Double(targetCount - 1)))
                if let base = rawClip[srcIdx].decodeCGImage(maxPixelSize: pxCap) {
                    let processed = PhotoProcessor.process(
                        cgImage: base,
                        mirror: slotMirror,
                        beautyEnabled: beauty,
                        beautyStrength: beautyStrength,
                        filter: preset,
                        filterStrength: filterStrength,
                        faceCache: faceCache
                    )
                    out.append(processed)
                }
            }
            return out
        }
    }

    /// Life4Cut-style moving strip: PNG frame overlay stays crisp on top while every photo slot plays its live clip,
    /// landing cleanly on the high-resolution still photos for the final hold.
    public static func exportMovingStripMP4(
        document: LayoutDocument,
        slotClips: [[LiveMotionFrame]],
        finalStills: [Data],
        photoFilters: [PhotoFilterPreset] = [],
        photoBeauties: [Bool] = [],
        beautyStrength: Double = 0.55,
        filterStrength: Double = 1.0,
        mirrorClips: Bool = false,
        preProcessedStills: [CGImage?]? = nil,
        preProcessedClips: [[CGImage]]? = nil,
        outputURL: URL,
        maxDimension: Int = 1080,
        fps: Int = 15,
        motionDurationSeconds: Double = 2.0,
        stillHoldSeconds: Double = 1.2
    ) async -> Bool {
        let clampedFPS = max(6, min(30, fps))
        let longest = max(1.0, Double(max(document.page.width, document.page.height)))
        let scale = min(1.0, Double(max(240, maxDimension)) / longest)
        let outW = evenDimension(Int(round(Double(document.page.width) * scale)))
        let outH = evenDimension(Int(round(Double(document.page.height) * scale)))
        let renderScale = CGFloat(outW) / max(1.0, CGFloat(document.page.width))

        let slotCount = max(document.captureCount, max(finalStills.count, preProcessedStills?.count ?? 0))
        guard slotCount > 0 else { return false }

        // Reuse pre-processed stills when supplied; otherwise decode and filter once.
        let decodedStills: [CGImage?] = (0..<slotCount).map { idx in
            if let pre = preProcessedStills, idx < pre.count, let cg = pre[idx] {
                let l = CGFloat(max(cg.width, cg.height))
                let limit = CGFloat(max(240, maxDimension))
                return (l > limit ? CollageRenderer.downscaleCGImage(cg, scale: limit / l) : nil) ?? cg
            }
            guard idx < finalStills.count,
                  let base = PhotoProcessor.decodeOrientedCGImage(from: finalStills[idx], maxPixelSize: maxDimension) else {
                return nil
            }
            let preset = idx < photoFilters.count ? photoFilters[idx] : .none
            let beauty = idx < photoBeauties.count ? photoBeauties[idx] : false
            return PhotoProcessor.process(
                cgImage: base,
                mirror: false,
                beautyEnabled: beauty,
                beautyStrength: beautyStrength,
                filter: preset,
                filterStrength: filterStrength
            )
        }

        // Reuse pre-processed slot clips when supplied; otherwise decode once with throttled Vision face caching.
        let motionFrameCount = max(1, Int(round(motionDurationSeconds * Double(clampedFPS))))
        let holdFrameCount = max(1, Int(round(stillHoldSeconds * Double(clampedFPS))))
        let slotDecodeCap = max(480, Int(ceil(Double(maxDimension) * 0.75)))

        let prepared: [[CGImage]] = preProcessedClips ?? prepareProcessedClips(
            slotClips: slotClips,
            photoFilters: photoFilters,
            photoBeauties: photoBeauties,
            beautyStrength: beautyStrength,
            filterStrength: filterStrength,
            mirrorClips: mirrorClips,
            maxFramesPerSlot: motionFrameCount,
            maxPixelSize: slotDecodeCap
        )
        let decodedClips: [[CGImage]] = (0..<slotCount).map { slot in
            let clip = slot < prepared.count ? prepared[slot] : []
            if !clip.isEmpty { return clip }
            if let still = decodedStills[slot] { return [still] }
            return []
        }

        // H14: Require real motion (>= 2 frames in at least one slot); never fabricate a still-only LIVE clip.
        let hasAnyMotion = decodedClips.contains { $0.count >= 2 }
        guard hasAnyMotion else { return false }
        let actualMotionFrames = motionFrameCount
        let totalFrames = actualMotionFrames + holdFrameCount
        guard totalFrames > 0 else { return false }

        // Render the final held collage frame once and reuse it across all hold frames.
        let finalFrameCG = CollageRenderer.renderCGImage(document: document, photoCGImages: decodedStills, scale: renderScale)

        return await writeMP4(outputURL: outputURL, width: outW, height: outH, fps: clampedFPS, frameCount: totalFrames) { frameIdx in
            if frameIdx >= actualMotionFrames {
                return finalFrameCG
            }
            let u = actualMotionFrames > 1 ? Double(frameIdx) / Double(actualMotionFrames - 1) : 1.0
            let slotImages: [CGImage?] = (0..<slotCount).map { slot in
                let clip = decodedClips[slot]
                guard !clip.isEmpty else { return decodedStills[slot] }
                let idx = min(clip.count - 1, Int(round(u * Double(clip.count - 1))))
                return clip[idx]
            }
            return CollageRenderer.renderCGImage(document: document, photoCGImages: slotImages, scale: renderScale)
        }
    }

    /// Encodes a single shot's pre-shutter live clip ending on the crisp full-res still (for embedding into a raw Motion Photo .jpg).
    public static func exportSingleShotMotionMP4(
        clip: [LiveMotionFrame],
        finalStill: Data,
        beautyEnabled: Bool = false,
        beautyStrength: Double = 0.55,
        filter: PhotoFilterPreset = .none,
        filterStrength: Double = 1.0,
        mirrorClip: Bool = false,
        preProcessedStill: CGImage? = nil,
        preProcessedClip: [CGImage]? = nil,
        outputURL: URL,
        maxDimension: Int = 960,
        fps: Int = 15,
        motionSeconds: Double = 1.8,
        holdSeconds: Double = 0.8
    ) async -> Bool {
        await exportLiveReelMP4(
            slotClips: [clip],
            finalStills: [finalStill],
            photoFilters: [filter],
            photoBeauties: [beautyEnabled],
            beautyStrength: beautyStrength,
            filterStrength: filterStrength,
            mirrorClips: mirrorClip,
            preProcessedStills: preProcessedStill.map { [$0] },
            preProcessedClips: preProcessedClip.map { [$0] },
            outputURL: outputURL,
            maxDimension: maxDimension,
            fps: fps,
            perShotMotionSeconds: motionSeconds,
            perShotHoldSeconds: holdSeconds
        )
    }

    /// Full-frame Live Photo reel: plays each shot's pre-shutter live clip followed by a crisp freeze on the full-res still.
    public static func exportLiveReelMP4(
        slotClips: [[LiveMotionFrame]],
        finalStills: [Data],
        photoFilters: [PhotoFilterPreset] = [],
        photoBeauties: [Bool] = [],
        beautyStrength: Double = 0.55,
        filterStrength: Double = 1.0,
        mirrorClips: Bool = false,
        preProcessedStills: [CGImage?]? = nil,
        preProcessedClips: [[CGImage]]? = nil,
        outputURL: URL,
        maxDimension: Int = 1080,
        fps: Int = 15,
        perShotMotionSeconds: Double = 1.6,
        perShotHoldSeconds: Double = 0.8
    ) async -> Bool {
        let clampedFPS = max(6, min(30, fps))
        let shotCount = max(finalStills.count, preProcessedStills?.count ?? 0)
        guard shotCount > 0 else { return false }

        let decodedStills: [CGImage] = (0..<shotCount).compactMap { idx in
            if let pre = preProcessedStills, idx < pre.count, let cg = pre[idx] {
                let l = CGFloat(max(cg.width, cg.height))
                let limit = CGFloat(max(240, maxDimension))
                return (l > limit ? CollageRenderer.downscaleCGImage(cg, scale: limit / l) : nil) ?? cg
            }
            guard idx < finalStills.count,
                  let base = PhotoProcessor.decodeOrientedCGImage(from: finalStills[idx], maxPixelSize: maxDimension) else { return nil }
            let preset = idx < photoFilters.count ? photoFilters[idx] : .none
            let beauty = idx < photoBeauties.count ? photoBeauties[idx] : false
            return PhotoProcessor.process(
                cgImage: base,
                mirror: false,
                beautyEnabled: beauty,
                beautyStrength: beautyStrength,
                filter: preset,
                filterStrength: filterStrength
            )
        }
        guard let firstStill = decodedStills.first else { return false }

        let longest = max(1.0, Double(max(firstStill.width, firstStill.height)))
        let scale = min(1.0, Double(max(240, maxDimension)) / longest)
        let outW = evenDimension(Int(round(Double(firstStill.width) * scale)))
        let outH = evenDimension(Int(round(Double(firstStill.height) * scale)))

        let motionFramesPerShot = max(1, Int(round(perShotMotionSeconds * Double(clampedFPS))))
        let holdFramesPerShot = max(1, Int(round(perShotHoldSeconds * Double(clampedFPS))))

        let prepared: [[CGImage]] = preProcessedClips ?? prepareProcessedClips(
            slotClips: slotClips,
            photoFilters: photoFilters,
            photoBeauties: photoBeauties,
            beautyStrength: beautyStrength,
            filterStrength: filterStrength,
            mirrorClips: mirrorClips,
            maxFramesPerSlot: motionFramesPerShot,
            maxPixelSize: maxDimension
        )

        var timeline: [CGImage] = []
        var hasAnyMotion = false
        let cs = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()

        for (slot, stillCG) in decodedStills.enumerated() {
            let slotFrames = slot < prepared.count ? prepared[slot] : []
            if slotFrames.count >= 2 {
                hasAnyMotion = true
            }
            if !slotFrames.isEmpty {
                var fittedFrames: [CGImage] = []
                fittedFrames.reserveCapacity(slotFrames.count)
                for frame in slotFrames {
                    if let fitted = renderAspectFill(frame, width: outW, height: outH, colorSpace: cs) {
                        fittedFrames.append(fitted)
                    }
                }
                if !fittedFrames.isEmpty {
                    for f in 0..<motionFramesPerShot {
                        let u = motionFramesPerShot > 1 ? Double(f) / Double(motionFramesPerShot - 1) : 1.0
                        let idx = min(fittedFrames.count - 1, Int(round(u * Double(fittedFrames.count - 1))))
                        timeline.append(fittedFrames[idx])
                    }
                }
            }

            if let fittedStill = renderAspectFill(stillCG, width: outW, height: outH, colorSpace: cs) {
                for _ in 0..<holdFramesPerShot {
                    timeline.append(fittedStill)
                }
            }
        }

        guard hasAnyMotion, !timeline.isEmpty else { return false }
        let frames = timeline
        return await writeMP4(outputURL: outputURL, width: outW, height: outH, fps: clampedFPS, frameCount: frames.count) { idx in
            frames[idx]
        }
    }

    // MARK: - Native AVAssetWriter H.264 Pipeline
    private static func evenDimension(_ value: Int) -> Int {
        let clamped = max(64, value)
        return clamped % 2 == 0 ? clamped : clamped + 1
    }

    private static func renderAspectFill(_ cg: CGImage, width: Int, height: Int, colorSpace: CGColorSpace) -> CGImage? {
        if cg.width == width && cg.height == height { return cg }
        guard let ctx = CGContext(
            data: nil, width: width, height: height,
            bitsPerComponent: 8, bytesPerRow: 0,
            space: colorSpace,
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else { return nil }
        ctx.interpolationQuality = .high
        let targetW = CGFloat(width)
        let targetH = CGFloat(height)
        let srcW = max(1, CGFloat(cg.width))
        let srcH = max(1, CGFloat(cg.height))
        let fillScale = max(targetW / srcW, targetH / srcH)
        let drawW = srcW * fillScale
        let drawH = srcH * fillScale
        ctx.draw(cg, in: CGRect(x: (targetW - drawW) * 0.5, y: (targetH - drawH) * 0.5, width: drawW, height: drawH))
        return ctx.makeImage()
    }

    private static func writeMP4(
        outputURL: URL,
        width: Int,
        height: Int,
        fps: Int,
        frameCount: Int,
        frameProvider: @escaping @Sendable (Int) -> CGImage?
    ) async -> Bool {
        await withCheckedContinuation { continuation in
            exportQueue.async {
                let fm = FileManager.default
                try? fm.createDirectory(at: outputURL.deletingLastPathComponent(), withIntermediateDirectories: true)
                if fm.fileExists(atPath: outputURL.path) {
                    try? fm.removeItem(at: outputURL)
                }

                guard let writer = try? AVAssetWriter(outputURL: outputURL, fileType: .mp4) else {
                    continuation.resume(returning: false)
                    return
                }

                let bitrate = max(2_500_000, width * height * 6)
                let videoSettings: [String: Any] = [
                    AVVideoCodecKey: AVVideoCodecType.h264,
                    AVVideoWidthKey: width,
                    AVVideoHeightKey: height,
                    AVVideoCompressionPropertiesKey: [
                        AVVideoAverageBitRateKey: bitrate,
                        AVVideoProfileLevelKey: AVVideoProfileLevelH264HighAutoLevel,
                    ],
                ]
                let input = AVAssetWriterInput(mediaType: .video, outputSettings: videoSettings)
                input.expectsMediaDataInRealTime = false

                let poolAttrs: [String: Any] = [
                    kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA,
                    kCVPixelBufferWidthKey as String: width,
                    kCVPixelBufferHeightKey as String: height,
                    kCVPixelBufferCGImageCompatibilityKey as String: true,
                    kCVPixelBufferCGBitmapContextCompatibilityKey as String: true,
                ]
                let adaptor = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: poolAttrs)

                guard writer.canAdd(input) else {
                    continuation.resume(returning: false)
                    return
                }
                writer.add(input)
                guard writer.startWriting() else {
                    continuation.resume(returning: false)
                    return
                }
                writer.startSession(atSourceTime: .zero)

                let cs = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()
                let bitmapInfo = CGBitmapInfo.byteOrder32Little.rawValue | CGImageAlphaInfo.premultipliedFirst.rawValue
                var wroteCount = 0
                // H14: Enforce an overall wall-clock deadline across both frame encoding and writer finalization.
                let overallDeadline = Date().addingTimeInterval(25.0)

                for idx in 0..<frameCount {
                    if Date() >= overallDeadline {
                        writer.cancelWriting()
                        continuation.resume(returning: false)
                        return
                    }
                    autoreleasepool {
                        guard let cg = frameProvider(idx) else { return }
                        var waitAttempts = 0
                        while !input.isReadyForMoreMediaData && writer.status == .writing && waitAttempts < 400 && Date() < overallDeadline {
                            Thread.sleep(forTimeInterval: 0.005)
                            waitAttempts += 1
                        }
                        guard input.isReadyForMoreMediaData, writer.status == .writing,
                              let pool = adaptor.pixelBufferPool else { return }

                        var pbOut: CVPixelBuffer?
                        guard CVPixelBufferPoolCreatePixelBuffer(nil, pool, &pbOut) == kCVReturnSuccess,
                              let pb = pbOut else { return }

                        CVPixelBufferLockBaseAddress(pb, [])
                        defer { CVPixelBufferUnlockBaseAddress(pb, []) }

                        if let base = CVPixelBufferGetBaseAddress(pb),
                           let ctx = CGContext(
                            data: base,
                            width: width,
                            height: height,
                            bitsPerComponent: 8,
                            bytesPerRow: CVPixelBufferGetBytesPerRow(pb),
                            space: cs,
                            bitmapInfo: bitmapInfo
                           ) {
                            ctx.interpolationQuality = .high
                            ctx.draw(cg, in: CGRect(x: 0, y: 0, width: width, height: height))
                            let pts = CMTime(value: Int64(idx), timescale: Int32(fps))
                            if adaptor.append(pb, withPresentationTime: pts) {
                                wroteCount += 1
                            }
                        }
                    }
                }

                input.markAsFinished()
                let sem = DispatchSemaphore(value: 0)
                writer.finishWriting { sem.signal() }
                let remaining = max(1.0, overallDeadline.timeIntervalSinceNow)
                let finishedInTime = sem.wait(timeout: .now() + remaining) == .success
                if !finishedInTime {
                    writer.cancelWriting()
                    continuation.resume(returning: false)
                    return
                }
                let ok = wroteCount >= max(2, frameCount / 2) && writer.status == .completed
                continuation.resume(returning: ok)
            }
        }
    }
}

/// Packs and extracts Google Motion Photos (single standard `.jpg` with dual Motion Photo 1.0 + MicroVideo XMP and appended MP4).
public enum MotionPhotoPacker {
    private static let xmpPrefix = Data("http://ns.adobe.com/xap/1.0/\0".utf8)
    private static let ftypMagic = Data("ftyp".utf8)

    public static var previewTempDirectory: URL {
        FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-motion-preview", isDirectory: true)
    }

    public static func previewTempURL(forSessionID sessionID: String, directory: URL? = nil) -> URL {
        let safe = sessionID
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "..", with: "_")
        return (directory ?? previewTempDirectory).appendingPathComponent("\(safe).mp4")
    }

    /// Removes one extracted preview clip or clears the entire temporary preview cache folder.
    public static func cleanupPreviewTempFiles(sessionID: String? = nil, directory: URL? = nil) {
        let fm = FileManager.default
        let dir = directory ?? previewTempDirectory
        if let sessionID {
            try? fm.removeItem(at: previewTempURL(forSessionID: sessionID, directory: dir))
        } else {
            try? fm.removeItem(at: dir)
        }
    }

    /// Injects dual Motion Photo v2 (`Container:Directory`) + legacy MicroVideo (`GCamera:MicroVideo`) XMP into a JPEG
    /// while preserving EXIF/ICC segments verbatim, and appends `mp4Data` cleanly after JPEG EOI (`FF D9`).
    public static func pack(
        jpegData: Data,
        mp4Data: Data,
        presentationTimestampUs: Int64 = 0
    ) -> Data? {
        guard jpegData.count >= 4,
              jpegData[jpegData.startIndex] == 0xFF,
              jpegData[jpegData.startIndex + 1] == 0xD8,
              mp4Data.count >= 16,
              mp4Data[(mp4Data.startIndex + 4)..<(mp4Data.startIndex + 8)] == ftypMagic else {
            return nil
        }

        // Preserve everything from SOI through valid outer EOI, stripping only a prior XMP APP1 if present.
        guard let cleanJPEG = stripExistingXMPAndTruncateAtEOI(jpegData), cleanJPEG.count >= 4 else { return nil }

        let mp4Len = mp4Data.count
        let ts = max(0, presentationTimestampUs)
        let xmpXML = """
        <x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="InfiBooth">
          <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
            <rdf:Description rdf:about=""
              xmlns:GCamera="http://ns.google.com/photos/1.0/camera/"
              xmlns:Container="http://ns.google.com/photos/1.0/container/"
              xmlns:Item="http://ns.google.com/photos/1.0/container/item/"
              GCamera:MotionPhoto="1"
              GCamera:MotionPhotoVersion="1"
              GCamera:MotionPhotoPresentationTimestampUs="\(ts)"
              GCamera:MicroVideo="1"
              GCamera:MicroVideoVersion="1"
              GCamera:MicroVideoOffset="\(mp4Len)"
              GCamera:MicroVideoPresentationTimestampUs="\(ts)">
              <Container:Directory>
                <rdf:Seq>
                  <rdf:li rdf:parseType="Resource">
                    <Container:Item Item:Semantic="Primary" Item:Mime="image/jpeg"/>
                  </rdf:li>
                  <rdf:li rdf:parseType="Resource">
                    <Container:Item Item:Semantic="MotionPhoto" Item:Mime="video/mp4" Item:Length="\(mp4Len)" Item:Padding="0"/>
                  </rdf:li>
                </rdf:Seq>
              </Container:Directory>
            </rdf:Description>
          </rdf:RDF>
        </x:xmpmeta>
        """
        let payload = xmpPrefix + Data(xmpXML.utf8)
        let segLen = payload.count + 2
        guard segLen <= 0xFFFF else { return nil }

        // Insert right after initial JFIF/EXIF APP0/APP1 header so EXIF readers remain happy.
        let insertOffset = preferredXMPInsertionOffset(in: cleanJPEG)
        var out = Data(capacity: cleanJPEG.count + segLen + 2 + mp4Len)
        out.append(cleanJPEG[0..<insertOffset])
        out.append(contentsOf: [0xFF, 0xE1, UInt8((segLen >> 8) & 0xFF), UInt8(segLen & 0xFF)])
        out.append(payload)
        out.append(cleanJPEG[insertOffset..<cleanJPEG.count])
        out.append(mp4Data)
        return out
    }

    /// Bounded header-only probe walking JPEG metadata segments up to SOS (capped at 4 MiB) so oversized APP1/EXIF chains never hide XMP (M13).
    public static func hasMotionPhotoHeader(at url: URL) -> Bool {
        guard let handle = try? FileHandle(forReadingFrom: url) else { return false }
        defer { try? handle.close() }
        guard let header = try? handle.read(upToCount: 4 * 1024 * 1024), !header.isEmpty else { return false }
        return embeddedMP4Length(inJPEG: header) != nil
    }

    public static func hasMotionPhotoHeader(in data: Data) -> Bool {
        embeddedMP4Length(inJPEG: data.prefix(4 * 1024 * 1024)) != nil
    }

    /// Extracts the appended MP4 video bytes from a Motion Photo `.jpg` in memory.
    public static func extractEmbeddedMP4(from data: Data) -> Data? {
        guard let mp4Len = embeddedMP4Length(inJPEG: data.prefix(4 * 1024 * 1024)),
              mp4Len >= 16,
              mp4Len < data.count else {
            return nil
        }
        let start = data.count - mp4Len
        guard start + 8 <= data.count,
              data[(start + 4)..<(start + 8)] == ftypMagic else {
            return nil
        }
        return Data(data[start..<data.count])
    }

    /// Extracts the appended MP4 from a Motion Photo file on disk directly to `destinationURL` for playback.
    @discardableResult
    public static func extractEmbeddedMP4(at sourceURL: URL, to destinationURL: URL) -> Bool {
        guard let data = try? Data(contentsOf: sourceURL),
              let mp4 = extractEmbeddedMP4(from: data) else {
            return false
        }
        do {
            try FileManager.default.createDirectory(at: destinationURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try mp4.write(to: destinationURL, options: .atomic)
            return true
        } catch {
            return false
        }
    }

    /// Walks JPEG APP1 XMP segments up to SOS (FF DA) so XMP is located reliably even after >512 KiB of leading APP1 segments (M13).
    private static func embeddedMP4Length(inJPEG data: Data) -> Int? {
        let base = data.startIndex
        let end = data.endIndex
        guard end - base >= 4, data[base] == 0xFF, data[base + 1] == 0xD8 else {
            return nil
        }
        var i = base + 2
        var segmentsVisited = 0
        while i < end && segmentsVisited < 512 {
            guard data[i] == 0xFF else { break }
            var j = i + 1
            while j < end && data[j] == 0xFF { j += 1 }
            guard j < end else { break }
            let marker = data[j]
            if marker == 0xDA || marker == 0xD9 { break }
            if marker == 0x00 || marker == 0x01 || (marker >= 0xD0 && marker <= 0xD7) {
                i = j + 1
                continue
            }
            guard j + 2 < end else { break }
            let segLen = (Int(data[j + 1]) << 8) | Int(data[j + 2])
            let segEnd = j + 1 + segLen
            guard segLen >= 2, segEnd <= end else { break }
            segmentsVisited += 1

            if marker == 0xE1 {
                let payloadStart = j + 3
                if segEnd - payloadStart >= xmpPrefix.count,
                   data[payloadStart..<(payloadStart + xmpPrefix.count)] == xmpPrefix {
                    let xmlSlice = data[(payloadStart + xmpPrefix.count)..<segEnd]
                    if let len = parseMotionLengthFromXMP(xmlSlice) {
                        return len
                    }
                }
            }
            i = segEnd
        }
        return nil
    }

    private static func parseMotionLengthFromXMP(_ xmlData: Data.SubSequence) -> Int? {
        let text = String(decoding: xmlData, as: UTF8.self)
        guard text.contains("MotionPhoto=\"1\"") || text.contains("MicroVideo=\"1\"") else {
            return nil
        }
        if let semanticRange = text.range(of: "Item:Semantic=\"MotionPhoto\"") {
            let tail = text[semanticRange.upperBound...]
            if let len = parseXMLIntAttribute("Item:Length", in: tail) {
                return len
            }
        }
        if let len = parseXMLIntAttribute("MicroVideoOffset", in: text[...]) {
            return len
        }
        return parseXMLIntAttribute("Item:Length", in: text[...])
    }

    private static func parseXMLIntAttribute(_ name: String, in text: Substring) -> Int? {
        guard let r = text.range(of: "\(name)=\"") else { return nil }
        let rest = text[r.upperBound...]
        guard let end = rest.firstIndex(of: "\"") else { return nil }
        return Int(rest[..<end])
    }

    private static let exifPrefix = Data("Exif\0\0".utf8)

    /// Keeps only leading JFIF APP0 and primary Exif APP1 (within 64 KiB) ahead of XMP so Google Photos and fast header probes always find XMP near the start (M13).
    private static func preferredXMPInsertionOffset(in jpeg: Data) -> Int {
        var i = 2
        var keptExif = false
        while i + 4 <= jpeg.count, jpeg[i] == 0xFF {
            let marker = jpeg[i + 1]
            let segLen = (Int(jpeg[i + 2]) << 8) | Int(jpeg[i + 3])
            guard segLen >= 2, i + 2 + segLen <= jpeg.count else { break }
            let nextOffset = i + 2 + segLen
            guard nextOffset <= 65_536 else { break }
            if marker == 0xE0 {
                i = nextOffset
                continue
            }
            if marker == 0xE1 && !keptExif {
                let payloadStart = i + 4
                if nextOffset - payloadStart >= exifPrefix.count,
                   jpeg[payloadStart..<(payloadStart + exifPrefix.count)] == exifPrefix {
                    keptExif = true
                    i = nextOffset
                    continue
                }
            }
            break
        }
        return i
    }

    private static func stripExistingXMPAndTruncateAtEOI(_ data: Data) -> Data? {
        var splitter = MJPEGStreamSplitter(maxBufferBytes: max(16 * 1024 * 1024, data.count + 1024))
        guard let primaryJPEG = splitter.append(data).first else { return nil }

        var out = Data(capacity: primaryJPEG.count)
        out.append(contentsOf: [0xFF, 0xD8])
        var i = 2
        let n = primaryJPEG.count
        while i < n {
            guard primaryJPEG[i] == 0xFF else {
                out.append(primaryJPEG[i..<n])
                break
            }
            var j = i + 1
            while j < n && primaryJPEG[j] == 0xFF { j += 1 }
            guard j < n else { break }
            let marker = primaryJPEG[j]
            if marker == 0xDA || marker == 0xD9 {
                out.append(primaryJPEG[i..<n])
                break
            }
            if marker == 0x00 || marker == 0x01 || (marker >= 0xD0 && marker <= 0xD7) {
                out.append(primaryJPEG[i...(j)])
                i = j + 1
                continue
            }
            guard j + 2 < n else {
                out.append(primaryJPEG[i..<n])
                break
            }
            let segLen = (Int(primaryJPEG[j + 1]) << 8) | Int(primaryJPEG[j + 2])
            let segEnd = j + 1 + segLen
            guard segLen >= 2, segEnd <= n else {
                out.append(primaryJPEG[i..<n])
                break
            }
            let payloadStart = j + 3
            let isPriorXMP = marker == 0xE1
                && (segEnd - payloadStart) >= xmpPrefix.count
                && primaryJPEG[payloadStart..<(payloadStart + xmpPrefix.count)] == xmpPrefix
            if !isPriorXMP {
                out.append(primaryJPEG[i..<segEnd])
            }
            i = segEnd
        }
        return out
    }
}
