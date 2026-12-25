import AppKit
import CoreGraphics
import CoreImage
import Foundation

/// High-DPI native CoreGraphics renderer for v3 LayoutDocuments + QR code generator.
public enum CollageRenderer {
    public static func render(
        document: LayoutDocument,
        photos: [NSImage],
        scale: CGFloat = 1.0
    ) -> NSImage? {
        let width = max(1, Int(round(CGFloat(document.page.width) * scale)))
        let height = max(1, Int(round(CGFloat(document.page.height) * scale)))
        guard let colorSpace = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                data: nil, width: width, height: height,
                bitsPerComponent: 8, bytesPerRow: 0, space: colorSpace,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              ) else { return nil }

        // Flip to top-left origin matching v3 LayoutDocument coordinates.
        ctx.translateBy(x: 0, y: CGFloat(height))
        ctx.scaleBy(x: scale, y: -scale)

        // Clean paper base.
        ctx.setFillColor(NSColor(calibratedRed: 0.98, green: 0.98, blue: 0.97, alpha: 1.0).cgColor)
        ctx.fill(CGRect(x: 0, y: 0, width: document.page.width, height: document.page.height))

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
                let idx = layer.source ?? 0
                if idx >= 0, idx < photos.count, let cg = cgImage(from: photos[idx]) {
                    drawImageCover(cg, in: rect, crop: layer.crop ?? LayoutCrop(), ctx: ctx)
                } else {
                    ctx.setFillColor(NSColor(calibratedWhite: 0.90, alpha: 1).cgColor)
                    ctx.fill(rect)
                }
            case .image:
                if let assetKey = layer.asset, let asset = document.assets[assetKey],
                   let img = decodeDataURI(asset.data), let cg = cgImage(from: img) {
                    if (layer.fit ?? "contain") == "cover" {
                        drawImageCover(cg, in: rect, crop: LayoutCrop(), ctx: ctx)
                    } else {
                        drawUnflipped(cg, in: rect, ctx: ctx)
                    }
                }
            case .text:
                drawText(layer: layer, in: rect, ctx: ctx)
            }
            ctx.restoreGState()
        }

        guard let outCG = ctx.makeImage() else { return nil }
        return NSImage(cgImage: outCG, size: NSSize(width: width, height: height))
    }

    public static func jpegData(from image: NSImage, quality: CGFloat = 0.92) -> Data? {
        guard let tiff = image.tiffRepresentation,
              let rep = NSBitmapImageRep(data: tiff) else { return nil }
        return rep.representation(using: .jpeg, properties: [.compressionFactor: quality])
    }

    private nonisolated(unsafe) static let decodedImageCache: NSCache<NSString, NSImage> = {
        let cache = NSCache<NSString, NSImage>()
        cache.countLimit = 48
        return cache
    }()

    public static func decodeDataURI(_ uri: String) -> NSImage? {
        let cacheKey = "\(uri.count):\(uri.prefix(64)):\(uri.suffix(32))" as NSString
        if let cached = decodedImageCache.object(forKey: cacheKey) {
            return cached
        }
        let base64: String
        if let comma = uri.firstIndex(of: ",") {
            base64 = String(uri[uri.index(after: comma)...])
        } else {
            base64 = uri
        }
        guard let data = Data(base64Encoded: base64, options: .ignoreUnknownCharacters),
              let img = NSImage(data: data) else {
            return nil
        }
        decodedImageCache.setObject(img, forKey: cacheKey)
        return img
    }

    public static func qrCodeImage(for urlString: String, size: CGFloat = 240) -> NSImage? {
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
        return img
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
        let baseScale = max(rect.width / imgW, rect.height / imgH) * CGFloat(crop.zoom)
        let drawW = imgW * baseScale
        let drawH = imgH * baseScale
        let dx = rect.midX - drawW * CGFloat(crop.x)
        let dy = rect.midY - drawH * CGFloat(crop.y)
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
