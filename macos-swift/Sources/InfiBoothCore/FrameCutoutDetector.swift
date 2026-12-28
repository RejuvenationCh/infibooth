import CoreGraphics
import Foundation
import ImageIO

public struct DetectedCutout: Equatable, Sendable {
    public let x: Double
    public let y: Double
    public let width: Double
    public let height: Double
    public let fillRatio: Double

    public init(x: Double, y: Double, width: Double, height: Double, fillRatio: Double) {
        self.x = x
        self.y = y
        self.width = width
        self.height = height
        self.fillRatio = fillRatio
    }
}

public struct ImageAnalysisResult: Equatable, Sendable {
    public let pixelWidth: Int
    public let pixelHeight: Int
    public let hasTransparency: Bool
    public let cutouts: [DetectedCutout]

    public init(pixelWidth: Int, pixelHeight: Int, hasTransparency: Bool, cutouts: [DetectedCutout]) {
        self.pixelWidth = pixelWidth
        self.pixelHeight = pixelHeight
        self.hasTransparency = hasTransparency
        self.cutouts = cutouts
    }
}

/// Pure CoreGraphics alpha connected-component detector for transparent photo openings in PNG overlays.
public enum FrameCutoutDetector {
    public static func analyze(
        imageData: Data,
        alphaThreshold: UInt8 = 200,
        minAreaFraction: Double = 0.015,
        bleedPixels: Double = 4.0
    ) -> ImageAnalysisResult? {
        guard let src = CGImageSourceCreateWithData(imageData as CFData, nil),
              let cg = CGImageSourceCreateImageAtIndex(src, 0, nil) else {
            return nil
        }
        return analyze(
            cgImage: cg,
            alphaThreshold: alphaThreshold,
            minAreaFraction: minAreaFraction,
            bleedPixels: bleedPixels
        )
    }

    public static func analyze(
        cgImage: CGImage,
        alphaThreshold: UInt8 = 200,
        minAreaFraction: Double = 0.015,
        bleedPixels: Double = 4.0
    ) -> ImageAnalysisResult {
        let fullW = cgImage.width
        let fullH = cgImage.height
        guard fullW > 0, fullH > 0 else {
            return ImageAnalysisResult(pixelWidth: 0, pixelHeight: 0, hasTransparency: false, cutouts: [])
        }

        let alphaInfo = cgImage.alphaInfo
        let canHaveAlpha = alphaInfo != .none && alphaInfo != .noneSkipFirst && alphaInfo != .noneSkipLast
        guard canHaveAlpha else {
            return ImageAnalysisResult(pixelWidth: fullW, pixelHeight: fullH, hasTransparency: false, cutouts: [])
        }

        // M9: Scan full 1:1 alpha resolution up to 9 MP (covers 2x6, 4x6, IG Story, and 6x8 300 DPI frames)
        // so 1-pixel opaque separators on any row or column are never skipped; use max-alpha block pooling above 9 MP.
        let totalSourcePixels = Int64(fullW) * Int64(fullH)
        let sw: Int
        let sh: Int
        var alphaBytes: [UInt8]
        if totalSourcePixels <= 9_000_000 {
            sw = fullW
            sh = fullH
            alphaBytes = [UInt8](repeating: 255, count: sw * sh)
            let drawn: Bool = alphaBytes.withUnsafeMutableBytes { rawBuf in
                guard let ptr = rawBuf.baseAddress,
                      let ctx = CGContext(
                        data: ptr,
                        width: sw,
                        height: sh,
                        bitsPerComponent: 8,
                        bytesPerRow: sw,
                        space: CGColorSpaceCreateDeviceGray(),
                        bitmapInfo: CGImageAlphaInfo.alphaOnly.rawValue
                      ) else {
                    return false
                }
                ctx.interpolationQuality = .none
                ctx.clear(CGRect(x: 0, y: 0, width: sw, height: sh))
                ctx.draw(cgImage, in: CGRect(x: 0, y: 0, width: sw, height: sh))
                return true
            }
            guard drawn else {
                return ImageAnalysisResult(pixelWidth: fullW, pixelHeight: fullH, hasTransparency: false, cutouts: [])
            }
        } else {
            let maxDim = max(fullW, fullH)
            let step = max(2, Int(ceil(Double(maxDim) / 2400.0)))
            let fullAlpha = [UInt8](unsafeUninitializedCapacity: fullW * fullH) { buf, initCount in
                buf.initialize(repeating: 255)
                if let ptr = buf.baseAddress,
                   let ctx = CGContext(
                    data: ptr,
                    width: fullW,
                    height: fullH,
                    bitsPerComponent: 8,
                    bytesPerRow: fullW,
                    space: CGColorSpaceCreateDeviceGray(),
                    bitmapInfo: CGImageAlphaInfo.alphaOnly.rawValue
                   ) {
                    ctx.interpolationQuality = .none
                    ctx.clear(CGRect(x: 0, y: 0, width: fullW, height: fullH))
                    ctx.draw(cgImage, in: CGRect(x: 0, y: 0, width: fullW, height: fullH))
                }
                initCount = fullW * fullH
            }
            sw = max(1, (fullW + step - 1) / step)
            sh = max(1, (fullH + step - 1) / step)
            alphaBytes = [UInt8](repeating: 0, count: sw * sh)
            for by in 0..<sh {
                let y0 = by * step
                let y1 = min(fullH, y0 + step)
                for bx in 0..<sw {
                    let x0 = bx * step
                    let x1 = min(fullW, x0 + step)
                    var maxA: UInt8 = 0
                    for sy in y0..<y1 {
                        let row = sy * fullW
                        for sx in x0..<x1 {
                            let a = fullAlpha[row + sx]
                            if a > maxA { maxA = a }
                        }
                    }
                    alphaBytes[by * sw + bx] = maxA
                }
            }
        }

        var hasAnyTransparent = false
        for b in alphaBytes where b < 250 {
            hasAnyTransparent = true
            break
        }
        guard hasAnyTransparent else {
            return ImageAnalysisResult(pixelWidth: fullW, pixelHeight: fullH, hasTransparency: false, cutouts: [])
        }

        let totalPixels = Double(sw * sh)
        let minPixels = max(16, Int(round(totalPixels * minAreaFraction)))
        var visited = [UInt8](repeating: 0, count: sw * sh)
        var queue = ContiguousArray<Int>()
        queue.reserveCapacity(4096)

        let scaleX = Double(fullW) / Double(sw)
        let scaleY = Double(fullH) / Double(sh)
        let bleed = max(0.0, bleedPixels)
        var rawCutouts: [DetectedCutout] = []

        for y in 0..<sh {
            let rowOffset = y * sw
            for x in 0..<sw {
                let startIdx = rowOffset + x
                if alphaBytes[startIdx] >= alphaThreshold || visited[startIdx] != 0 {
                    continue
                }

                visited[startIdx] = 1
                queue.removeAll(keepingCapacity: true)
                queue.append(startIdx)
                var head = 0

                var minX = x, maxX = x, minY = y, maxY = y
                var count = 0
                var touchesEdge = false

                while head < queue.count {
                    let cur = queue[head]
                    head += 1
                    count += 1

                    let cx = cur % sw
                    let cy = cur / sw
                    if cx < minX { minX = cx }
                    if cx > maxX { maxX = cx }
                    if cy < minY { minY = cy }
                    if cy > maxY { maxY = cy }
                    if cx == 0 || cy == 0 || cx == sw - 1 || cy == sh - 1 {
                        touchesEdge = true
                    }

                    if cx > 0 {
                        let n = cur - 1
                        if visited[n] == 0 && alphaBytes[n] < alphaThreshold {
                            visited[n] = 1
                            queue.append(n)
                        }
                    }
                    if cx + 1 < sw {
                        let n = cur + 1
                        if visited[n] == 0 && alphaBytes[n] < alphaThreshold {
                            visited[n] = 1
                            queue.append(n)
                        }
                    }
                    if cy > 0 {
                        let n = cur - sw
                        if visited[n] == 0 && alphaBytes[n] < alphaThreshold {
                            visited[n] = 1
                            queue.append(n)
                        }
                    }
                    if cy + 1 < sh {
                        let n = cur + sw
                        if visited[n] == 0 && alphaBytes[n] < alphaThreshold {
                            visited[n] = 1
                            queue.append(n)
                        }
                    }
                }

                guard !touchesEdge, count >= minPixels else { continue }
                let bw = Double(maxX - minX + 1) * scaleX
                let bh = Double(maxY - minY + 1) * scaleY
                let aspect = bw / max(1.0, bh)
                guard aspect >= 0.15 && aspect <= 6.5 else { continue }

                let boxArea = Double((maxX - minX + 1) * (maxY - minY + 1))
                let fill = Double(count) / max(1.0, boxArea)
                guard fill >= 0.35 else { continue }

                let rx = max(0.0, Double(minX) * scaleX - bleed)
                let ry = max(0.0, Double(minY) * scaleY - bleed)
                let rRight = min(Double(fullW), Double(maxX + 1) * scaleX + bleed)
                let rBottom = min(Double(fullH), Double(maxY + 1) * scaleY + bleed)
                rawCutouts.append(DetectedCutout(
                    x: rx.rounded(),
                    y: ry.rounded(),
                    width: max(24.0, (rRight - rx).rounded()),
                    height: max(24.0, (rBottom - ry).rounded()),
                    fillRatio: fill
                ))
            }
        }

        let ordered = sortCutoutsVisualOrder(rawCutouts)
        return ImageAnalysisResult(
            pixelWidth: fullW,
            pixelHeight: fullH,
            hasTransparency: true,
            cutouts: ordered
        )
    }

    /// Row-major reading order using explicit row-band grouping so ordering is strictly transitive.
    private static func sortCutoutsVisualOrder(_ items: [DetectedCutout]) -> [DetectedCutout] {
        let byY = items.sorted { ($0.y + $0.height * 0.5) < ($1.y + $1.height * 0.5) }
        var rows: [[DetectedCutout]] = []
        for item in byY {
            let itemMidY = item.y + item.height * 0.5
            if var lastRow = rows.last, let anchor = lastRow.first {
                let anchorMidY = anchor.y + anchor.height * 0.5
                let bandTol = min(anchor.height, item.height) * 0.45
                if abs(itemMidY - anchorMidY) <= bandTol {
                    lastRow.append(item)
                    rows[rows.count - 1] = lastRow
                    continue
                }
            }
            rows.append([item])
        }
        return rows.flatMap { row in
            row.sorted { $0.x < $1.x }
        }
    }
}
