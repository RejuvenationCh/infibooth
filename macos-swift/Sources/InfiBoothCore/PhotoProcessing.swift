import CoreGraphics
import CoreImage
import Foundation
import ImageIO
import UniformTypeIdentifiers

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

/// Pure, thread-safe CoreImage + ImageIO pipeline for WYSIWYG mirror, photo filters, and looping GIF exports.
public enum PhotoProcessor {
    // CIContext is documented thread-safe by Apple for concurrent rendering.
    private static let sharedContext = CIContext(options: [
        .useSoftwareRenderer: false,
        .cacheIntermediates: false,
    ])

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

    /// Processes a CGImage with optional horizontal mirror and CoreImage filter.
    public static func process(cgImage: CGImage, mirror: Bool, filter: PhotoFilterPreset) -> CGImage {
        guard mirror || filter != .none else { return cgImage }
        let input = CIImage(cgImage: cgImage)
        let output = applyPipeline(to: input, mirror: mirror, filter: filter)
        let rect = output.extent.integral
        guard rect.width > 0, rect.height > 0,
              let rendered = sharedContext.createCGImage(output, from: rect) else {
            return cgImage
        }
        return rendered
    }

    /// Processes JPEG/PNG bytes honoring EXIF orientation BEFORE horizontal mirror and filter.
    public static func processJPEGData(
        _ data: Data,
        mirror: Bool,
        filter: PhotoFilterPreset,
        quality: CGFloat = 0.94
    ) -> Data {
        guard mirror || filter != .none else { return data }
        guard let input = CIImage(data: data, options: [.applyOrientationProperty: true]) else {
            return data
        }
        let output = applyPipeline(to: input, mirror: mirror, filter: filter)
        let rect = output.extent.integral
        guard rect.width > 0, rect.height > 0,
              let cg = sharedContext.createCGImage(output, from: rect),
              let encoded = CollageRenderer.jpegData(from: cg, quality: quality) else {
            return data
        }
        return encoded
    }

    /// Generates small visual preview swatches for all filter presets from a single captured photo.
    public static func generateFilterSwatches(
        from data: Data,
        maxPixelSize: Int = 180
    ) -> [PhotoFilterPreset: CGImage] {
        guard let base = decodeOrientedCGImage(from: data, maxPixelSize: max(64, maxPixelSize)) else {
            return [:]
        }
        return generateFilterSwatches(from: base, maxPixelSize: maxPixelSize)
    }

    /// Generates small visual preview swatches for all filter presets from an in-memory CGImage (e.g. live preview frame).
    public static func generateFilterSwatches(
        from cgImage: CGImage,
        maxPixelSize: Int = 140
    ) -> [PhotoFilterPreset: CGImage] {
        let limit = CGFloat(max(64, maxPixelSize))
        let longest = CGFloat(max(cgImage.width, cgImage.height))
        let base: CGImage = {
            if longest > limit, let scaled = CollageRenderer.downscaleCGImage(cgImage, scale: limit / longest) {
                return scaled
            }
            return cgImage
        }()
        var results: [PhotoFilterPreset: CGImage] = [:]
        results.reserveCapacity(PhotoFilterPreset.allCases.count)
        for preset in PhotoFilterPreset.allCases {
            results[preset] = process(cgImage: base, mirror: false, filter: preset)
        }
        return results
    }

    /// Generates an infinite-loop animated GIF from 2+ captured JPEG frames using native ImageIO.
    public static func exportAnimatedGIF(
        from jpegs: [Data],
        filters: [PhotoFilterPreset] = [],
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
            let filtered = process(cgImage: base, mirror: false, filter: preset)
            decoded.append(filtered)
        }
        guard decoded.count >= 2 else { return nil }

        let targetW = max(1, decoded[0].width)
        let targetH = max(1, decoded[0].height)
        let colorSpace = CGColorSpace(name: CGColorSpace.sRGB) ?? CGColorSpaceCreateDeviceRGB()

        let outData = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(
            outData,
            UTType.gif.identifier as CFString,
            decoded.count,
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

        for cg in decoded {
            let normalized = normalizeFrame(cg, width: targetW, height: targetH, colorSpace: colorSpace) ?? cg
            CGImageDestinationAddImage(dest, normalized, frameProps as CFDictionary)
        }

        guard CGImageDestinationFinalize(dest) else { return nil }
        return outData as Data
    }

    // MARK: - Internal CoreImage & Framing Helpers
    private static func applyPipeline(to input: CIImage, mirror: Bool, filter: PhotoFilterPreset) -> CIImage {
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
