import CoreGraphics
import CoreImage
import Foundation
import ImageIO
import UniformTypeIdentifiers
import Vision

public enum PhotoFilterPreset: String, CaseIterable, Identifiable, Sendable {
    case none = "none"
    case bw = "bw"
    case softGlam = "soft_glam"
    case warmFilm = "warm_film"
    case crispFlash = "crisp_flash"
    case studioCrisp = "studio_crisp"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .none: return "Original"
        case .bw: return "Glam B&W"
        case .softGlam: return "Soft Glow"
        case .warmFilm: return "Warm 35mm"
        case .crispFlash: return "Crisp Flash"
        case .studioCrisp: return "Studio Pop"
        }
    }
}

/// Thread-safe face bounding box cache for throttled Vision detection across live preview and clip frames.
public final class BeautyFaceCache: @unchecked Sendable {
    private let lock = NSLock()
    private let detectEveryFrames: Int
    private let maxAgeSeconds: Double
    private var framesSinceDetect: Int = 0
    private var lastDetectTime: Double = 0
    private var cachedFaces: [CGRect]?
    private var _visionRunCount: Int = 0
    private var generation: UInt64 = 0

    public init(detectEveryFrames: Int = 6, maxAgeSeconds: Double = 0.35) {
        self.detectEveryFrames = max(1, detectEveryFrames)
        self.maxAgeSeconds = max(0, maxAgeSeconds)
    }

    public func resolveFaces(
        now: Double = CFAbsoluteTimeGetCurrent(),
        detect: () -> [CGRect]
    ) -> [CGRect] {
        lock.lock()
        let expired = maxAgeSeconds > 0 && (now - lastDetectTime) >= maxAgeSeconds
        if let cached = cachedFaces, framesSinceDetect < detectEveryFrames, !expired {
            framesSinceDetect += 1
            lock.unlock()
            return cached
        }
        let gen = generation
        lock.unlock()

        let fresh = detect()
        lock.lock()
        // M12: Do not repopulate cache if reset() ran while Vision was in flight.
        if generation == gen {
            cachedFaces = fresh
            framesSinceDetect = 1
            lastDetectTime = now
            _visionRunCount += 1
        }
        lock.unlock()
        return fresh
    }

    public func reset() {
        lock.lock()
        generation &+= 1
        cachedFaces = nil
        framesSinceDetect = 0
        lastDetectTime = 0
        lock.unlock()
    }

    public var visionRunCount: Int {
        lock.lock()
        defer { lock.unlock() }
        return _visionRunCount
    }
}

// Wraps thread-safe CIContext as Sendable across both macOS 15 and macOS 26+ SDKs with zero warnings.
private final class SendableCIContext: @unchecked Sendable {
    let context = CIContext(options: [
        .useSoftwareRenderer: false,
        .cacheIntermediates: false,
    ])
}

/// Pure, thread-safe CoreImage + ImageIO pipeline for WYSIWYG mirror, photo filters, and looping GIF exports.
public enum PhotoProcessor {
    private static let sharedContextBox = SendableCIContext()
    private static var sharedContext: CIContext { sharedContextBox.context }

    /// Renders a CoreImage graph into a CGImage using the shared GPU-backed CIContext.
    public static func makeCGImage(from ciImage: CIImage, rect: CGRect? = nil) -> CGImage? {
        let target = (rect ?? ciImage.extent).integral
        guard target.width > 0, target.height > 0 else { return nil }
        return sharedContext.createCGImage(ciImage, from: target)
    }

    private static func exifOrientation(from props: [CFString: Any]?) -> Int {
        guard let props else { return 1 }
        if let n = props[kCGImagePropertyOrientation] as? NSNumber {
            return n.intValue
        }
        if let tiff = props[kCGImagePropertyTIFFDictionary] as? [CFString: Any],
           let n = tiff[kCGImagePropertyTIFFOrientation] as? NSNumber {
            return n.intValue
        }
        return 1
    }

    /// Decodes JPEG/PNG bytes into an upright CGImage honoring EXIF orientation (optionally downscaled for preview).
    public static func decodeOrientedCGImage(from data: Data, maxPixelSize: Int? = nil) -> CGImage? {
        guard let src = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        if let limit = maxPixelSize {
            let opts: [CFString: Any] = [
                kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceShouldCacheImmediately: true,
                kCGImageSourceThumbnailMaxPixelSize: max(64, limit),
            ]
            return CGImageSourceCreateThumbnailAtIndex(src, 0, opts as CFDictionary)
        }
        let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any]
        let orientation = exifOrientation(from: props)
        if orientation == 1 {
            let opts: [CFString: Any] = [kCGImageSourceShouldCacheImmediately: true]
            return CGImageSourceCreateImageAtIndex(src, 0, opts as CFDictionary)
        }
        guard let ci = CIImage(data: data, options: [.applyOrientationProperty: true]) else {
            return CGImageSourceCreateImageAtIndex(src, 0, nil)
        }
        let rect = ci.extent.integral
        guard rect.width > 0, rect.height > 0 else { return nil }
        return sharedContext.createCGImage(ci, from: rect)
    }

    /// Returns upright pixel dimensions honoring EXIF orientation tags 5..8 (90/270 deg rotations).
    public static func orientedPixelDimensions(of data: Data) -> (width: Int, height: Int) {
        guard let src = CGImageSourceCreateWithData(data as CFData, nil),
              let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any] else {
            return (0, 0)
        }
        let w = (props[kCGImagePropertyPixelWidth] as? NSNumber)?.intValue ?? 0
        let h = (props[kCGImagePropertyPixelHeight] as? NSNumber)?.intValue ?? 0
        let orientation = exifOrientation(from: props)
        if (5...8).contains(orientation) {
            return (h, w)
        }
        return (w, h)
    }

    /// Strict processing variant for saved media: returns nil on render failure instead of silently returning an unprocessed original (H13).
    public static func processChecked(
        cgImage: CGImage,
        mirror: Bool,
        beautyEnabled: Bool = false,
        beautyStrength: Double = 0.55,
        filter: PhotoFilterPreset,
        filterStrength: Double = 1.0,
        faceCache: BeautyFaceCache? = nil
    ) -> CGImage? {
        let needsBeauty = beautyEnabled && beautyStrength > 0.01
        let needsColor = filter != .none && filterStrength > 0.01
        guard mirror || needsBeauty || needsColor else { return cgImage }
        let input = CIImage(cgImage: cgImage)
        let output = applyPipeline(
            to: input,
            mirror: mirror,
            beautyEnabled: needsBeauty,
            beautyStrength: beautyStrength,
            filter: filter,
            filterStrength: filterStrength,
            faceCache: faceCache
        )
        let rect = output.extent.integral
        guard rect.width > 0, rect.height > 0 else { return nil }
        return sharedContext.createCGImage(output, from: rect)
    }

    /// Processes a CGImage in order: mirror -> optional Beauty filter -> optional Color filter (live preview resilient fallback).
    public static func process(
        cgImage: CGImage,
        mirror: Bool,
        beautyEnabled: Bool = false,
        beautyStrength: Double = 0.55,
        filter: PhotoFilterPreset,
        filterStrength: Double = 1.0,
        faceCache: BeautyFaceCache? = nil
    ) -> CGImage {
        processChecked(
            cgImage: cgImage,
            mirror: mirror,
            beautyEnabled: beautyEnabled,
            beautyStrength: beautyStrength,
            filter: filter,
            filterStrength: filterStrength,
            faceCache: faceCache
        ) ?? cgImage
    }

    /// Strict JPEG processing variant for saved stills: returns nil if decode, transform, or encode fails (H13).
    public static func processJPEGDataChecked(
        _ data: Data,
        mirror: Bool,
        beautyEnabled: Bool = false,
        beautyStrength: Double = 0.55,
        filter: PhotoFilterPreset,
        filterStrength: Double = 1.0,
        quality: CGFloat = 0.94
    ) -> Data? {
        guard !data.isEmpty else { return nil }
        let needsBeauty = beautyEnabled && beautyStrength > 0.01
        let needsColor = filter != .none && filterStrength > 0.01
        if !(mirror || needsBeauty || needsColor) {
            return decodeOrientedCGImage(from: data, maxPixelSize: 64) != nil ? data : nil
        }
        guard let input = CIImage(data: data, options: [.applyOrientationProperty: true]) else {
            return nil
        }
        let output = applyPipeline(
            to: input,
            mirror: mirror,
            beautyEnabled: needsBeauty,
            beautyStrength: beautyStrength,
            filter: filter,
            filterStrength: filterStrength
        )
        let rect = output.extent.integral
        guard rect.width > 0, rect.height > 0,
              let cg = sharedContext.createCGImage(output, from: rect),
              let encoded = CollageRenderer.jpegData(from: cg, quality: quality) else {
            return nil
        }
        return encoded
    }

    /// Processes JPEG/PNG bytes honoring EXIF orientation BEFORE mirror -> Beauty -> Color filter.
    public static func processJPEGData(
        _ data: Data,
        mirror: Bool,
        beautyEnabled: Bool = false,
        beautyStrength: Double = 0.55,
        filter: PhotoFilterPreset,
        filterStrength: Double = 1.0,
        quality: CGFloat = 0.94
    ) -> Data {
        processJPEGDataChecked(
            data,
            mirror: mirror,
            beautyEnabled: beautyEnabled,
            beautyStrength: beautyStrength,
            filter: filter,
            filterStrength: filterStrength,
            quality: quality
        ) ?? data
    }

    /// Generates small visual preview swatches for all filter presets from a single captured photo.
    public static func generateFilterSwatches(
        from data: Data,
        maxPixelSize: Int = 180,
        beautyEnabled: Bool = false,
        beautyStrength: Double = 0.55,
        filterStrength: Double = 1.0
    ) -> [PhotoFilterPreset: CGImage] {
        guard let base = decodeOrientedCGImage(from: data, maxPixelSize: max(64, maxPixelSize)) else {
            return [:]
        }
        return generateFilterSwatches(
            from: base,
            maxPixelSize: maxPixelSize,
            beautyEnabled: beautyEnabled,
            beautyStrength: beautyStrength,
            filterStrength: filterStrength
        )
    }

    /// Generates small visual preview swatches for all filter presets from an in-memory CGImage.
    public static func generateFilterSwatches(
        from cgImage: CGImage,
        maxPixelSize: Int = 140,
        beautyEnabled: Bool = false,
        beautyStrength: Double = 0.55,
        filterStrength: Double = 1.0
    ) -> [PhotoFilterPreset: CGImage] {
        let limit = CGFloat(max(64, maxPixelSize))
        let longest = CGFloat(max(cgImage.width, cgImage.height))
        let scaledBase: CGImage = {
            if longest > limit, let scaled = CollageRenderer.downscaleCGImage(cgImage, scale: limit / longest) {
                return scaled
            }
            return cgImage
        }()
        // Apply beauty once up front so all 6 color swatches share the exact same beauty pass.
        let base = beautyEnabled
            ? process(cgImage: scaledBase, mirror: false, beautyEnabled: true, beautyStrength: beautyStrength, filter: .none)
            : scaledBase
        var results: [PhotoFilterPreset: CGImage] = [:]
        results.reserveCapacity(PhotoFilterPreset.allCases.count)
        for preset in PhotoFilterPreset.allCases {
            results[preset] = process(
                cgImage: base,
                mirror: false,
                beautyEnabled: false,
                filter: preset,
                filterStrength: filterStrength
            )
        }
        return results
    }

    /// Generates an infinite-loop animated GIF from 2+ captured JPEG frames using native ImageIO.
    public static func exportAnimatedGIF(
        from jpegs: [Data],
        filters: [PhotoFilterPreset] = [],
        beautyFlags: [Bool] = [],
        beautyStrength: Double = 0.55,
        filterStrength: Double = 1.0,
        frameDelay: Double = 0.65,
        maxPixelSize: Int = 900
    ) -> Data? {
        guard jpegs.count >= 2 else { return nil }
        let limit = max(64, maxPixelSize)
        var decoded: [CGImage] = []
        decoded.reserveCapacity(jpegs.count)

        for (idx, data) in jpegs.enumerated() {
            guard let base = decodeOrientedCGImage(from: data, maxPixelSize: limit) else { continue }
            let preset = idx < filters.count ? filters[idx] : .none
            let beauty = idx < beautyFlags.count ? beautyFlags[idx] : false
            let filtered = process(
                cgImage: base,
                mirror: false,
                beautyEnabled: beauty,
                beautyStrength: beautyStrength,
                filter: preset,
                filterStrength: filterStrength
            )
            decoded.append(filtered)
        }
        return exportAnimatedGIF(from: decoded, frameDelay: frameDelay, maxPixelSize: limit)
    }

    /// Encodes an infinite-loop animated GIF directly from already-processed CGImages without re-decoding or re-filtering.
    public static func exportAnimatedGIF(
        from images: [CGImage],
        frameDelay: Double = 0.65,
        maxPixelSize: Int = 900
    ) -> Data? {
        guard images.count >= 2 else { return nil }
        let limit = CGFloat(max(64, maxPixelSize))
        let first = images[0]
        let longest = CGFloat(max(1, max(first.width, first.height)))
        let scale = min(1.0, limit / longest)
        let targetW = max(1, Int(round(CGFloat(first.width) * scale)))
        let targetH = max(1, Int(round(CGFloat(first.height) * scale)))
        let colorSpace = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()

        let outData = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(
            outData,
            UTType.gif.identifier as CFString,
            images.count,
            nil
        ) else {
            return nil
        }

        let fileProps: [CFString: Any] = [
            kCGImagePropertyGIFDictionary: [
                kCGImagePropertyGIFLoopCount: 0,
            ],
        ]
        CGImageDestinationSetProperties(dest, fileProps as CFDictionary)

        let delay = max(0.1, frameDelay)
        let frameProps: [CFString: Any] = [
            kCGImagePropertyGIFDictionary: [
                kCGImagePropertyGIFDelayTime: delay,
                kCGImagePropertyGIFUnclampedDelayTime: delay,
            ],
        ]

        for cg in images {
            let normalized = normalizeFrame(cg, width: targetW, height: targetH, colorSpace: colorSpace) ?? cg
            CGImageDestinationAddImage(dest, normalized, frameProps as CFDictionary)
        }

        guard CGImageDestinationFinalize(dest) else { return nil }
        return outData as Data
    }

    // MARK: - Internal CoreImage, Vision Beauty & Framing Helpers
    private static func applyPipeline(
        to input: CIImage,
        mirror: Bool,
        beautyEnabled: Bool,
        beautyStrength: Double,
        filter: PhotoFilterPreset,
        filterStrength: Double,
        faceCache: BeautyFaceCache? = nil
    ) -> CIImage {
        var img = input
        // Translate origin to (0, 0) so transforms stay strictly positive and predictable.
        if img.extent.origin != .zero {
            img = img.transformed(by: CGAffineTransform(translationX: -img.extent.minX, y: -img.extent.minY))
        }

        if mirror {
            let w = img.extent.width
            img = img.transformed(by: CGAffineTransform(scaleX: -1, y: 1))
                .transformed(by: CGAffineTransform(translationX: w, y: 0))
        }

        // Stage 1: Photo -> Beauty Filter (runs before color grading so B&W / film looks stay true).
        if beautyEnabled {
            let clampedBeauty = max(0.0, min(1.0, beautyStrength))
            if clampedBeauty > 0.01 {
                img = applyBeauty(to: img, strength: clampedBeauty, faceCache: faceCache)
            }
        }

        // Stage 2: Beauty -> Color Filter (blended at operator's per-event filterStrength).
        let clampedFilter = CGFloat(max(0.0, min(1.0, filterStrength)))
        guard filter != .none, clampedFilter > 0.01 else {
            return img
        }
        let styled = applyColorPreset(filter, to: img)
        if clampedFilter >= 0.99 {
            return styled
        }
        return blend(overlay: styled, over: img, alpha: clampedFilter)
    }

    /// Face-aware native Vision + CoreImage beauty pass: smooths skin texture while keeping eyes, hair, and clothes sharp.
    private static func applyBeauty(to image: CIImage, strength: Double, faceCache: BeautyFaceCache? = nil) -> CIImage {
        let extent = image.extent
        let minDim = Double(min(extent.width, extent.height))
        guard minDim >= 16 else { return image }

        // Edge-preserving noise reduction keeps eyes/lashes crisp while softening pores.
        var smooth = image
        if let nr = CIFilter(name: "CINoiseReduction") {
            nr.setValue(image, forKey: kCIInputImageKey)
            nr.setValue(0.018 + 0.042 * strength, forKey: "inputNoiseLevel")
            nr.setValue(max(0.15, 0.50 - 0.25 * strength), forKey: "inputSharpness")
            if let out = nr.outputImage?.cropped(to: extent) {
                smooth = out
            }
        }

        // Resolution-normalized soft diffusion layer for natural even skin tone.
        let blurRadius = max(1.0, min(18.0, minDim * 0.0055 * strength))
        if let blur = CIFilter(name: "CIGaussianBlur") {
            blur.setValue(smooth.clampedToExtent(), forKey: kCIInputImageKey)
            blur.setValue(blurRadius, forKey: kCIInputRadiusKey)
            if let blurred = blur.outputImage?.cropped(to: extent) {
                smooth = blend(overlay: blurred, over: smooth, alpha: CGFloat(0.22 + 0.34 * strength))
            }
        }

        // Gentle shadow lift and subtle studio glow.
        if let hs = CIFilter(name: "CIHighlightShadowAdjust") {
            hs.setValue(smooth, forKey: kCIInputImageKey)
            hs.setValue(0.10 * strength, forKey: "inputShadowAmount")
            hs.setValue(1.0 - 0.04 * strength, forKey: "inputHighlightAmount")
            if let out = hs.outputImage?.cropped(to: extent) {
                smooth = out
            }
        }
        if strength > 0.35 {
            let bloomRadius = max(4.0, min(28.0, minDim * 0.014))
            let glow = applyBloom(to: smooth, radius: bloomRadius, intensity: 0.16 * (strength - 0.25))
            smooth = blend(overlay: glow, over: smooth, alpha: CGFloat(0.28 * strength))
        }

        // Restrict full smoothing primarily to Vision-detected faces; fall back to gentle global polish when 0 faces.
        if let faceMask = detectFaceFeatheredMask(for: image, faceCache: faceCache) {
            let baseGlow = blend(overlay: smooth, over: image, alpha: CGFloat(0.22 * strength))
            if let maskBlend = CIFilter(name: "CIBlendWithMask") {
                maskBlend.setValue(smooth, forKey: kCIInputImageKey)
                maskBlend.setValue(baseGlow, forKey: kCIInputBackgroundImageKey)
                maskBlend.setValue(faceMask, forKey: kCIInputMaskImageKey)
                if let masked = maskBlend.outputImage?.cropped(to: extent) {
                    return masked
                }
            }
        }
        return blend(overlay: smooth, over: image, alpha: CGFloat(0.35 + 0.50 * strength))
    }

    private static func detectFaceBoundingBoxes(for image: CIImage) -> [CGRect] {
        let extent = image.extent
        let longest = max(extent.width, extent.height)
        guard longest >= 48 else { return [] }

        // Downscale proxy to <= 480px so Vision face detection completes in a few milliseconds even on 24MP stills.
        let proxyImage: CIImage = {
            if longest > 480 {
                let s = 480.0 / longest
                return image.transformed(by: CGAffineTransform(scaleX: s, y: s))
            }
            return image
        }()

        let request = VNDetectFaceRectanglesRequest()
        let handler = VNImageRequestHandler(ciImage: proxyImage, options: [:])
        do {
            try handler.perform([request])
        } catch {
            return []
        }
        return (request.results ?? []).map(\.boundingBox)
    }

    private static func detectFaceFeatheredMask(for image: CIImage, faceCache: BeautyFaceCache? = nil) -> CIImage? {
        let extent = image.extent
        guard max(extent.width, extent.height) >= 48 else { return nil }
        let boxes = faceCache?.resolveFaces { detectFaceBoundingBoxes(for: image) }
            ?? detectFaceBoundingBoxes(for: image)
        guard !boxes.isEmpty else { return nil }

        var combinedMask = CIImage(color: .clear).cropped(to: extent)
        for bb in boxes {
            let cx = extent.minX + (bb.midX * extent.width)
            let cy = extent.minY + (bb.midY * extent.height)
            let rx = max(12.0, bb.width * extent.width * 0.64)
            let ry = max(12.0, bb.height * extent.height * 0.72)
            let r = max(rx, ry)

            guard let grad = CIFilter(name: "CIRadialGradient") else { continue }
            grad.setValue(CIVector(x: 0, y: 0), forKey: "inputCenter")
            grad.setValue(r * 0.55, forKey: "inputRadius0")
            grad.setValue(r * 1.15, forKey: "inputRadius1")
            grad.setValue(CIColor(red: 1, green: 1, blue: 1, alpha: 1), forKey: "inputColor0")
            grad.setValue(CIColor(red: 1, green: 1, blue: 1, alpha: 0), forKey: "inputColor1")
            guard var oval = grad.outputImage else { continue }
            let scaleX = rx / r
            let scaleY = ry / r
            oval = oval
                .transformed(by: CGAffineTransform(scaleX: scaleX, y: scaleY))
                .transformed(by: CGAffineTransform(translationX: cx, y: cy))
                .cropped(to: extent)

            if let maxComp = CIFilter(name: "CIMaximumCompositing") {
                maxComp.setValue(oval, forKey: kCIInputImageKey)
                maxComp.setValue(combinedMask, forKey: kCIInputBackgroundImageKey)
                if let merged = maxComp.outputImage?.cropped(to: extent) {
                    combinedMask = merged
                }
            }
        }
        return combinedMask
    }

    private static func applyColorPreset(_ filter: PhotoFilterPreset, to img: CIImage) -> CIImage {
        switch filter {
        case .none:
            return img
        case .bw:
            let mono = applyFilter("CIPhotoEffectMono", to: img) ?? img
            return applyColorControls(to: mono, contrast: 1.14, saturation: 0.0, brightness: 0.03)
        case .softGlam:
            let bloomed = applyBloom(to: img, radius: 8.0, intensity: 0.28)
            let warm = applyFilter("CIPhotoEffectInstant", to: bloomed) ?? bloomed
            let blended = blend(overlay: warm, over: bloomed, alpha: 0.32)
            return applyColorControls(to: blended, contrast: 1.03, saturation: 0.96, brightness: 0.02)
        case .warmFilm:
            let styled = applyFilter("CIPhotoEffectTransfer", to: img) ?? img
            return blend(overlay: styled, over: img, alpha: 0.78)
        case .crispFlash:
            let styled = applyFilter("CIPhotoEffectChrome", to: img) ?? img
            let blended = blend(overlay: styled, over: img, alpha: 0.55)
            return applyColorControls(to: blended, contrast: 1.10, saturation: 0.94, brightness: 0.01)
        case .studioCrisp:
            return applyColorControls(to: img, contrast: 1.08, saturation: 1.12, brightness: 0.015)
        }
    }

    private static func applyBloom(to image: CIImage, radius: Double, intensity: Double) -> CIImage {
        guard let filter = CIFilter(name: "CIBloom") else { return image }
        filter.setValue(image, forKey: kCIInputImageKey)
        filter.setValue(radius, forKey: kCIInputRadiusKey)
        filter.setValue(intensity, forKey: kCIInputIntensityKey)
        return filter.outputImage?.cropped(to: image.extent) ?? image
    }

    private static func applyFilter(_ name: String, to image: CIImage) -> CIImage? {
        guard let filter = CIFilter(name: name) else { return nil }
        filter.setValue(image, forKey: kCIInputImageKey)
        return filter.outputImage?.cropped(to: image.extent)
    }

    private static func applyColorControls(
        to image: CIImage,
        contrast: Double,
        saturation: Double,
        brightness: Double
    ) -> CIImage {
        guard let filter = CIFilter(name: "CIColorControls") else { return image }
        filter.setValue(image, forKey: kCIInputImageKey)
        filter.setValue(contrast, forKey: kCIInputContrastKey)
        filter.setValue(saturation, forKey: kCIInputSaturationKey)
        filter.setValue(brightness, forKey: kCIInputBrightnessKey)
        return filter.outputImage?.cropped(to: image.extent) ?? image
    }

    private static func blend(overlay: CIImage, over base: CIImage, alpha: CGFloat) -> CIImage {
        guard let matrix = CIFilter(name: "CIColorMatrix"),
              let composite = CIFilter(name: "CISourceOverCompositing") else {
            return overlay
        }
        matrix.setValue(overlay, forKey: kCIInputImageKey)
        matrix.setValue(CIVector(x: 0, y: 0, z: 0, w: alpha), forKey: "inputAVector")
        guard let faded = matrix.outputImage else { return overlay }
        composite.setValue(faded, forKey: kCIInputImageKey)
        composite.setValue(base, forKey: kCIInputBackgroundImageKey)
        return composite.outputImage?.cropped(to: base.extent) ?? base
    }

    private static func normalizeFrame(_ cg: CGImage, width: Int, height: Int, colorSpace: CGColorSpace) -> CGImage? {
        if cg.width == width && cg.height == height { return cg }
        guard let ctx = CGContext(
            data: nil,
            width: width,
            height: height,
            bitsPerComponent: 8,
            bytesPerRow: 0,
            space: colorSpace,
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
        ) else {
            return nil
        }
        ctx.interpolationQuality = .high
        let targetW = CGFloat(width)
        let targetH = CGFloat(height)
        let srcW = CGFloat(max(1, cg.width))
        let srcH = CGFloat(max(1, cg.height))
        let scale = max(targetW / srcW, targetH / srcH)
        let drawW = srcW * scale
        let drawH = srcH * scale
        let dx = (targetW - drawW) * 0.5
        let dy = (targetH - drawH) * 0.5
        ctx.draw(cg, in: CGRect(x: dx, y: dy, width: drawW, height: drawH))
        return ctx.makeImage()
    }
}
