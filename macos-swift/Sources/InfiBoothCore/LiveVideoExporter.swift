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

    /// Life4Cut-style moving strip: PNG frame overlay stays crisp on top while every photo slot plays its live clip,
    /// landing cleanly on the high-resolution still photos for the final hold.
    public static func exportMovingStripMP4(
        document: LayoutDocument,
        slotClips: [[LiveMotionFrame]],
        finalStills: [Data],
        photoFilters: [PhotoFilterPreset] = [],
        mirrorClips: Bool = false,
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

        let slotCount = max(document.captureCount, finalStills.count)
        guard slotCount > 0 else { return false }

        // Pre-decode final high-res stills once (already mirrored when captured).
        let decodedStills: [CGImage?] = (0..<slotCount).map { idx in
            guard idx < finalStills.count,
                  let base = PhotoProcessor.decodeOrientedCGImage(from: finalStills[idx], maxPixelSize: maxDimension) else {
                return nil
            }
            let preset = idx < photoFilters.count ? photoFilters[idx] : .none
            return PhotoProcessor.process(cgImage: base, mirror: false, filter: preset)
        }

        // Pre-decode and filter each slot's live clip frames once (subsampled to target motion frame count).
        let motionFrameCount = max(1, Int(round(motionDurationSeconds * Double(clampedFPS))))
        let holdFrameCount = max(1, Int(round(stillHoldSeconds * Double(clampedFPS))))
        let slotDecodeCap = max(480, Int(ceil(Double(maxDimension) * 0.75)))

        let decodedClips: [[CGImage]] = (0..<slotCount).map { slot in
            let preset = slot < photoFilters.count ? photoFilters[slot] : .none
            let rawClip = slot < slotClips.count ? slotClips[slot] : []
            guard !rawClip.isEmpty else {
                if let still = decodedStills[slot] { return [still] }
                return []
            }
            // Pick at most `motionFrameCount` evenly spaced source frames so decoding stays fast.
            let targetCount = min(rawClip.count, motionFrameCount)
            var out: [CGImage] = []
            out.reserveCapacity(targetCount)
            for k in 0..<targetCount {
                let srcIdx = targetCount == 1 ? (rawClip.count - 1) : Int(round(Double(k) * Double(rawClip.count - 1) / Double(targetCount - 1)))
                if let base = rawClip[srcIdx].decodeCGImage(maxPixelSize: slotDecodeCap) {
                    let processed = PhotoProcessor.process(cgImage: base, mirror: mirrorClips, filter: preset)
                    out.append(processed)
                }
            }
            if out.isEmpty, let still = decodedStills[slot] {
                out.append(still)
            }
            return out
        }

        let hasAnyMotion = decodedClips.contains { $0.count >= 2 }
        let actualMotionFrames = hasAnyMotion ? motionFrameCount : 0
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

    /// Full-frame Live Photo reel: plays each shot's pre-shutter live clip followed by a crisp freeze on the full-res still.
    public static func exportLiveReelMP4(
        slotClips: [[LiveMotionFrame]],
        finalStills: [Data],
        photoFilters: [PhotoFilterPreset] = [],
        mirrorClips: Bool = false,
        outputURL: URL,
        maxDimension: Int = 1080,
        fps: Int = 15,
        perShotMotionSeconds: Double = 1.6,
        perShotHoldSeconds: Double = 0.8
    ) async -> Bool {
        let clampedFPS = max(6, min(30, fps))
        guard !finalStills.isEmpty else { return false }

        let decodedStills: [CGImage] = finalStills.enumerated().compactMap { idx, data in
            guard let base = PhotoProcessor.decodeOrientedCGImage(from: data, maxPixelSize: maxDimension) else { return nil }
            let preset = idx < photoFilters.count ? photoFilters[idx] : .none
            return PhotoProcessor.process(cgImage: base, mirror: false, filter: preset)
        }
        guard let firstStill = decodedStills.first else { return false }

        let longest = max(1.0, Double(max(firstStill.width, firstStill.height)))
        let scale = min(1.0, Double(max(240, maxDimension)) / longest)
        let outW = evenDimension(Int(round(Double(firstStill.width) * scale)))
        let outH = evenDimension(Int(round(Double(firstStill.height) * scale)))

        let motionFramesPerShot = max(1, Int(round(perShotMotionSeconds * Double(clampedFPS))))
        let holdFramesPerShot = max(1, Int(round(perShotHoldSeconds * Double(clampedFPS))))

        var timeline: [CGImage] = []
        let cs = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()

        for (slot, stillCG) in decodedStills.enumerated() {
            let preset = slot < photoFilters.count ? photoFilters[slot] : .none
            let rawClip = slot < slotClips.count ? slotClips[slot] : []

            if !rawClip.isEmpty {
                let targetCount = min(rawClip.count, motionFramesPerShot)
                var decoded: [CGImage] = []
                decoded.reserveCapacity(targetCount)
                for k in 0..<targetCount {
                    let srcIdx = targetCount == 1 ? (rawClip.count - 1) : Int(round(Double(k) * Double(rawClip.count - 1) / Double(targetCount - 1)))
                    if let base = rawClip[srcIdx].decodeCGImage(maxPixelSize: maxDimension) {
                        let filtered = PhotoProcessor.process(cgImage: base, mirror: mirrorClips, filter: preset)
                        if let fitted = renderAspectFill(filtered, width: outW, height: outH, colorSpace: cs) {
                            decoded.append(fitted)
                        }
                    }
                }
                if !decoded.isEmpty {
                    for f in 0..<motionFramesPerShot {
                        let u = motionFramesPerShot > 1 ? Double(f) / Double(motionFramesPerShot - 1) : 1.0
                        let idx = min(decoded.count - 1, Int(round(u * Double(decoded.count - 1))))
                        timeline.append(decoded[idx])
                    }
                }
            }

            if let fittedStill = renderAspectFill(stillCG, width: outW, height: outH, colorSpace: cs) {
                for _ in 0..<holdFramesPerShot {
                    timeline.append(fittedStill)
                }
            }
        }

        guard !timeline.isEmpty else { return false }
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

                for idx in 0..<frameCount {
                    autoreleasepool {
                        guard let cg = frameProvider(idx) else { return }
                        var waitAttempts = 0
                        while !input.isReadyForMoreMediaData && writer.status == .writing && waitAttempts < 400 {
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
                sem.wait()
                let ok = wroteCount > 0 && writer.status == .completed
                continuation.resume(returning: ok)
            }
        }
    }
}
