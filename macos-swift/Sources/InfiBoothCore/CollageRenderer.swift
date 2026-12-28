import AppKit
import CoreGraphics
import CoreImage
import CryptoKit
import Foundation
import ImageIO
import UniformTypeIdentifiers

private final class CachedThumbnailEntry: @unchecked Sendable {
    let cgImage: CGImage
    let mtime: Int64

    init(cgImage: CGImage, mtime: Int64) {
        self.cgImage = cgImage
        self.mtime = mtime
    }
}

public struct TemplateThumbnailInfo: Sendable {
    public let cgImage: CGImage
    public let pageWidth: Int
    public let pageHeight: Int
    public let photoSlotCount: Int

    public init(cgImage: CGImage, pageWidth: Int, pageHeight: Int, photoSlotCount: Int) {
        self.cgImage = cgImage
        self.pageWidth = pageWidth
        self.pageHeight = pageHeight
        self.photoSlotCount = photoSlotCount
    }
}

private final class CachedTemplateThumbnailEntry: @unchecked Sendable {
    let info: TemplateThumbnailInfo
    let mtime: Double
    let fileSize: Int

    init(info: TemplateThumbnailInfo, mtime: Double, fileSize: Int) {
        self.info = info
        self.mtime = mtime
        self.fileSize = fileSize
    }
}

/// High-DPI native CoreGraphics renderer for v3 LayoutDocuments + QR code generator.
public enum CollageRenderer {
    public static func render(
        document: LayoutDocument,
        photos: [NSImage],
        scale: CGFloat = 1.0
    ) -> NSImage? {
        let cgs: [CGImage?] = photos.map { cgImage(from: $0) }
        guard let outCG = renderCGImage(document: document, photoCGImages: cgs, scale: scale) else { return nil }
        return NSImage(cgImage: outCG, size: NSSize(width: outCG.width, height: outCG.height))
    }

    /// Swift-6 Sendable off-main-thread render entry point using raw JPEG/PNG Data buffers with per-photo beauty + color filters.
    /// When `scale < 1.0` and `maxPhotoPixelSize == nil`, automatically caps photo decode size to keep preview renders fast.
    public static func renderCGImage(
        document: LayoutDocument,
        photoJPEGs: [Data],
        photoFilters: [PhotoFilterPreset] = [],
        photoBeauties: [Bool] = [],
        beautyStrength: Double = 0.55,
        filterStrength: Double = 1.0,
        scale: CGFloat = 1.0,
        maxPhotoPixelSize: Int? = nil
    ) -> CGImage? {
        let decodeCap: Int? = {
            if let explicit = maxPhotoPixelSize { return max(64, explicit) }
            if scale < 0.99 {
                let targetMax = max(CGFloat(document.page.width), CGFloat(document.page.height)) * scale * 1.5
                return max(640, Int(ceil(targetMax)))
            }
            return nil
        }()
        let cgs: [CGImage?] = photoJPEGs.enumerated().map { idx, data in
            guard let oriented = PhotoProcessor.decodeOrientedCGImage(from: data, maxPixelSize: decodeCap) else { return nil }
            let filter = idx < photoFilters.count ? photoFilters[idx] : .none
            let beauty = idx < photoBeauties.count ? photoBeauties[idx] : false
            return PhotoProcessor.process(
                cgImage: oriented,
                mirror: false,
                beautyEnabled: beauty,
                beautyStrength: beautyStrength,
                filter: filter,
                filterStrength: filterStrength
            )
        }
        return renderCGImage(document: document, photoCGImages: cgs, scale: scale)
    }

    /// Fast CoreGraphics downscale helper so post-save proofs reuse `finalCG` without re-decoding full-res photos.
    public static func downscaleCGImage(_ cg: CGImage, scale: CGFloat) -> CGImage? {
        let clamped = max(0.05, min(1.0, scale))
        let w = max(1, Int(round(CGFloat(cg.width) * clamped)))
        let h = max(1, Int(round(CGFloat(cg.height) * clamped)))
        guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                data: nil,
                width: w,
                height: h,
                bitsPerComponent: 8,
                bytesPerRow: 0,
                space: colorSpace,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              ) else { return nil }
        ctx.interpolationQuality = .high
        ctx.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
        return ctx.makeImage()
    }

    /// Shared aspect-fit geometry used by CoreGraphics rendering, SwiftUI preview, and auto-cutout placement.
    public static func aspectFitRect(imageSize: CGSize, in rect: CGRect) -> CGRect {
        guard imageSize.width > 0, imageSize.height > 0, rect.width > 0, rect.height > 0 else {
            return rect
        }
        let scale = min(rect.width / imageSize.width, rect.height / imageSize.height)
        let w = imageSize.width * scale
        let h = imageSize.height * scale
        return CGRect(
            x: rect.minX + (rect.width - w) * 0.5,
            y: rect.minY + (rect.height - h) * 0.5,
            width: w,
            height: h
        )
    }

    public static func renderCGImage(
        document: LayoutDocument,
        photoCGImages: [CGImage?],
        scale: CGFloat = 1.0
    ) -> CGImage? {
        let safePage = LayoutPage(width: document.page.width, height: document.page.height, dpi: document.page.dpi)
        let safeScale = max(0.05, min(2.0, scale.isFinite ? scale : 1.0))
        let width = max(1, min(LayoutDocument.maxPageDimension, Int(round(CGFloat(safePage.width) * safeScale))))
        let height = max(1, min(LayoutDocument.maxPageDimension, Int(round(CGFloat(safePage.height) * safeScale))))
        guard Int64(width) * Int64(height) <= Int64(LayoutDocument.maxPagePixelArea) else { return nil }
        guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                data: nil, width: width, height: height,
                bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              ) else { return nil }

        // Flip to top-left origin matching v3 LayoutDocument coordinates.
        let scaleX = CGFloat(width) / CGFloat(safePage.width)
        let scaleY = CGFloat(height) / CGFloat(safePage.height)
        ctx.translateBy(x: 0, y: CGFloat(height))
        ctx.scaleBy(x: scaleX, y: -scaleY)

        // Clean paper base.
        ctx.setFillColor(NSColor(calibratedRed: 0.98, green: 0.98, blue: 0.97, alpha: 1.0).cgColor)
        ctx.fill(CGRect(x: 0, y: 0, width: safePage.width, height: safePage.height))

        for layer in document.layers where layer.visible {
            ctx.saveGState()
            ctx.setAlpha(CGFloat(layer.opacity))
            let rect = CGRect(x: layer.x, y: layer.y, width: layer.width, height: layer.height)
            if abs(layer.rotation) > 0.01 {
                ctx.translateBy(x: rect.midX, y: rect.midY)
                ctx.rotate(by: CGFloat(layer.rotation) * .pi / 180.0)
                ctx.translateBy(x: -rect.midX, y: -rect.midY)
            }

            switch layer.type {
            case .photo:
                let rawSource = max(0, layer.source ?? 0)
                let idx = document.captureIndex(forPhotoSource: rawSource) ?? rawSource
                if idx >= 0, idx < photoCGImages.count, let cg = photoCGImages[idx] {
                    drawImageCover(cg, in: rect, crop: layer.crop ?? LayoutCrop(), ctx: ctx)
                } else {
                    ctx.setFillColor(NSColor(calibratedWhite: 0.90, alpha: 1).cgColor)
                    ctx.fill(rect)
                }
            case .image:
                if let assetKey = layer.asset, let asset = document.assets[assetKey],
                   let cg = decodeDataURICGImage(asset.data) {
                    if (layer.fit ?? "contain") == "cover" {
                        drawImageCover(cg, in: rect, crop: LayoutCrop(), ctx: ctx)
                    } else {
                        let fitRect = aspectFitRect(imageSize: CGSize(width: cg.width, height: cg.height), in: rect)
                        drawUnflipped(cg, in: fitRect, ctx: ctx)
                    }
                }
            case .text:
                drawText(layer: layer, in: rect, ctx: ctx)
            }
            ctx.restoreGState()
        }

        return ctx.makeImage()
    }

    public static func jpegData(from image: NSImage, quality: CGFloat = 0.92) -> Data? {
        if let cg = cgImage(from: image), let data = jpegData(from: cg, quality: quality) {
            return data
        }
        guard let tiff = image.tiffRepresentation,
              let rep = NSBitmapImageRep(data: tiff) else { return nil }
        return rep.representation(using: .jpeg, properties: [.compressionFactor: quality])
    }

    public static func jpegData(from cgImage: CGImage, quality: CGFloat = 0.92) -> Data? {
        let out = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(out, UTType.jpeg.identifier as CFString, 1, nil) else {
            return nil
        }
        let options: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: quality]
        CGImageDestinationAddImage(dest, cgImage, options as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { return nil }
        return out as Data
    }

    // NSCache is internally thread-safe; storing immutable Sendable CGImage avoids cross-actor NSImage races.
    private nonisolated(unsafe) static let decodedCGImageCache: NSCache<NSString, CGImage> = {
        let cache = NSCache<NSString, CGImage>()
        cache.countLimit = 48
        cache.totalCostLimit = 64 * 1024 * 1024
        return cache
    }()

    private nonisolated(unsafe) static let qrCache: NSCache<NSString, NSImage> = {
        let cache = NSCache<NSString, NSImage>()
        cache.countLimit = 32
        return cache
    }()

    private nonisolated(unsafe) static let thumbnailCache: NSCache<NSString, CachedThumbnailEntry> = {
        let cache = NSCache<NSString, CachedThumbnailEntry>()
        cache.countLimit = 240
        return cache
    }()

    private nonisolated(unsafe) static let templateThumbnailCache: NSCache<NSString, CachedTemplateThumbnailEntry> = {
        let cache = NSCache<NSString, CachedTemplateThumbnailEntry>()
        cache.countLimit = 64
        return cache
    }()

    private static let uriDigestLock = NSLock()
    private nonisolated(unsafe) static var uriDigestMemo: [String: String] = [:]

    /// Caches the SHA-256 digest per exact data URI string so warm canvas draws do not re-hash megabytes of base64 (M8).
    private static func fastCacheKey(for uri: String) -> String {
        uriDigestLock.lock()
        if let existing = uriDigestMemo[uri] {
            uriDigestLock.unlock()
            return existing
        }
        uriDigestLock.unlock()

        let digest = SHA256.hash(data: Data(uri.utf8))
        let hex = digest.map { String(format: "%02x", $0) }.joined()

        uriDigestLock.lock()
        if uriDigestMemo.count >= 64 {
            uriDigestMemo.removeAll(keepingCapacity: true)
        }
        uriDigestMemo[uri] = hex
        uriDigestLock.unlock()
        return hex
    }

    /// Pure in-memory lookup for warm overlay renders without blocking the main thread on base64 decode (M8).
    public static func cachedDataURICGImage(_ uri: String) -> CGImage? {
        let cacheKey = fastCacheKey(for: uri) as NSString
        return decodedCGImageCache.object(forKey: cacheKey)
    }

    internal static func cacheKeyForTesting(_ uri: String) -> String {
        fastCacheKey(for: uri)
    }

    public static func decodeDataURICGImage(_ uri: String) -> CGImage? {
        let cacheKey = fastCacheKey(for: uri) as NSString
        if let cached = decodedCGImageCache.object(forKey: cacheKey) {
            return cached
        }
        let base64: String
        if let comma = uri.firstIndex(of: ",") {
            base64 = String(uri[uri.index(after: comma)...])
        } else {
            base64 = uri
        }
        guard let data = Data(base64Encoded: base64, options: .ignoreUnknownCharacters),
              let src = CGImageSourceCreateWithData(data as CFData, nil) else {
            return nil
        }
        let opts: [CFString: Any] = [kCGImageSourceShouldCacheImmediately: true]
        guard let cg = CGImageSourceCreateImageAtIndex(src, 0, opts as CFDictionary) else {
            return nil
        }
        let byteCost = max(1, cg.bytesPerRow * cg.height)
        decodedCGImageCache.setObject(cg, forKey: cacheKey, cost: byteCost)
        return cg
    }

    public static func decodeDataURI(_ uri: String) -> NSImage? {
        guard let cg = decodeDataURICGImage(uri) else { return nil }
        return NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
    }

    public static func prewarmDocumentAssets(_ doc: LayoutDocument) {
        for asset in doc.assets.values {
            _ = decodeDataURICGImage(asset.data)
        }
    }

    public static func qrCodeImage(for urlString: String, size: CGFloat = 240) -> NSImage? {
        let key = "\(Int(round(size))):\(urlString)" as NSString
        if let cached = qrCache.object(forKey: key) {
            return cached
        }
        guard let data = urlString.data(using: .utf8),
              let filter = CIFilter(name: "CIQRCodeGenerator") else { return nil }
        filter.setValue(data, forKey: "inputMessage")
        filter.setValue("M", forKey: "inputCorrectionLevel")
        guard let output = filter.outputImage else { return nil }
        let scale = max(1, size / max(1, output.extent.width))
        let scaled = output.transformed(by: CGAffineTransform(scaleX: scale, y: scale))
        let rep = NSCIImageRep(ciImage: scaled)
        let img = NSImage(size: rep.size)
        img.addRepresentation(rep)
        qrCache.setObject(img, forKey: key)
        return img
    }

    /// Pure in-memory lookup (zero disk stat syscalls, safe for SwiftUI body).
    public static func cachedTemplateThumbnail(at url: URL, maxPixelSize: CGFloat = 260) -> TemplateThumbnailInfo? {
        let key = "\(Int(round(maxPixelSize))):\(url.path)" as NSString
        return templateThumbnailCache.object(forKey: key)?.info
    }

    /// Off-main-thread miniature canvas renderer for frame picker cards with mtime + size cache revalidation.
    public static func templateThumbnail(at url: URL, maxPixelSize: CGFloat = 260) -> TemplateThumbnailInfo? {
        let key = "\(Int(round(maxPixelSize))):\(url.path)" as NSString
        let vals = try? url.resourceValues(forKeys: [.contentModificationDateKey, .fileSizeKey])
        let mtime = vals?.contentModificationDate?.timeIntervalSince1970 ?? 0
        let fileSize = vals?.fileSize ?? 0
        if let cached = templateThumbnailCache.object(forKey: key),
           cached.mtime == mtime, cached.fileSize == fileSize {
            return cached.info
        }
        guard let doc = try? LayoutDocument.load(from: url) else { return nil }
        let longest = max(1.0, CGFloat(max(doc.page.width, doc.page.height)))
        let scale = min(1.0, max(48.0, maxPixelSize) / longest)
        guard let cg = renderCGImage(document: doc, photoCGImages: [], scale: scale) else { return nil }
        let info = TemplateThumbnailInfo(
            cgImage: cg,
            pageWidth: doc.page.width,
            pageHeight: doc.page.height,
            photoSlotCount: doc.captureCount
        )
        templateThumbnailCache.setObject(
            CachedTemplateThumbnailEntry(info: info, mtime: mtime, fileSize: fileSize),
            forKey: key
        )
        return info
    }

    /// Pure in-memory lookup (zero disk stat syscalls, safe for SwiftUI body).
    public static func cachedThumbnailCGImage(at url: URL, maxPixelSize: CGFloat = 360) -> CGImage? {
        let key = "\(Int(round(maxPixelSize))):\(url.path)" as NSString
        return thumbnailCache.object(forKey: key)?.cgImage
    }

    public static func cachedThumbnailImage(at url: URL, maxPixelSize: CGFloat = 360) -> NSImage? {
        guard let cg = cachedThumbnailCGImage(at: url, maxPixelSize: maxPixelSize) else { return nil }
        return NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
    }

    /// Off-main-thread thumbnail decoder with mtime revalidation.
    public static func thumbnailCGImage(at url: URL, maxPixelSize: CGFloat = 360) -> CGImage? {
        let key = "\(Int(round(maxPixelSize))):\(url.path)" as NSString
        let mtime = Int64((try? url.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate?.timeIntervalSince1970) ?? 0)
        if let cached = thumbnailCache.object(forKey: key), cached.mtime == mtime {
            return cached.cgImage
        }
        guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceThumbnailMaxPixelSize: max(32, Int(round(maxPixelSize))),
        ]
        guard let cg = CGImageSourceCreateThumbnailAtIndex(src, 0, options as CFDictionary) else {
            return nil
        }
        thumbnailCache.setObject(CachedThumbnailEntry(cgImage: cg, mtime: mtime), forKey: key)
        return cg
    }

    public static func thumbnailImage(at url: URL, maxPixelSize: CGFloat = 360) -> NSImage? {
        guard let cg = thumbnailCGImage(at: url, maxPixelSize: maxPixelSize) else { return nil }
        return NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
    }

    public static func thumbnailJPEGData(from jpegData: Data, maxPixelSize: CGFloat = 360, quality: CGFloat = 0.82) -> Data? {
        guard let src = CGImageSourceCreateWithData(jpegData as CFData, nil) else { return nil }
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: max(32, Int(round(maxPixelSize))),
        ]
        guard let cg = CGImageSourceCreateThumbnailAtIndex(src, 0, options as CFDictionary) else {
            return nil
        }
        return Self.jpegData(from: cg, quality: quality)
    }

    private static func cgImage(from image: NSImage) -> CGImage? {
        var rect = CGRect(origin: .zero, size: image.size)
        return image.cgImage(forProposedRect: &rect, context: nil, hints: nil)
    }

    private static func drawUnflipped(_ cg: CGImage, in rect: CGRect, ctx: CGContext) {
        ctx.saveGState()
        ctx.translateBy(x: rect.minX, y: rect.maxY)
        ctx.scaleBy(x: 1, y: -1)
        ctx.draw(cg, in: CGRect(origin: .zero, size: rect.size))
        ctx.restoreGState()
    }

    private static func drawImageCover(_ cg: CGImage, in rect: CGRect, crop: LayoutCrop, ctx: CGContext) {
        ctx.saveGState()
        ctx.clip(to: rect)
        let imgW = CGFloat(cg.width)
        let imgH = CGFloat(cg.height)
        guard imgW > 0, imgH > 0 else { ctx.restoreGState(); return }
        let zoom = max(1.0, CGFloat(crop.zoom))
        let baseScale = max(rect.width / imgW, rect.height / imgH) * zoom
        let drawW = imgW * baseScale
        let drawH = imgH * baseScale
        let clampedX = min(1.0, max(0.0, CGFloat(crop.x)))
        let clampedY = min(1.0, max(0.0, CGFloat(crop.y)))
        let dx = rect.minX - (drawW - rect.width) * clampedX
        let dy = rect.minY - (drawH - rect.height) * clampedY
        drawUnflipped(cg, in: CGRect(x: dx, y: dy, width: drawW, height: drawH), ctx: ctx)
        ctx.restoreGState()
    }

    private static func drawText(layer: LayoutLayer, in rect: CGRect, ctx: CGContext) {
        let text = layer.text ?? ""
        guard !text.isEmpty else { return }
        let size = CGFloat(layer.fontSize ?? 36)
        var traits: NSFontDescriptor.SymbolicTraits = []
        if layer.bold == true { traits.insert(.bold) }
        if layer.italic == true { traits.insert(.italic) }
        let baseFont = NSFont(name: layer.font ?? "SF Pro Display", size: size) ?? NSFont.systemFont(ofSize: size, weight: layer.bold == true ? .bold : .regular)
        let desc = baseFont.fontDescriptor.withSymbolicTraits(traits)
        let font = NSFont(descriptor: desc, size: size) ?? baseFont

        let rgb = StudioPalette.rgbComponents(layer.color ?? "#181B21")
        let color = NSColor(calibratedRed: rgb.r, green: rgb.g, blue: rgb.b, alpha: 1.0)
        let para = NSMutableParagraphStyle()
        switch layer.align ?? "center" {
        case "left": para.alignment = .left
        case "right": para.alignment = .right
        default: para.alignment = .center
        }
        let attrs: [NSAttributedString.Key: Any] = [
            .font: font,
            .foregroundColor: color,
            .paragraphStyle: para,
        ]
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: ctx, flipped: true)
        (text as NSString).draw(in: rect, withAttributes: attrs)
        NSGraphicsContext.restoreGraphicsState()
    }
}
