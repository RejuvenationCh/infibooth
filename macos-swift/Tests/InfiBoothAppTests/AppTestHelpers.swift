import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest
@testable import InfiBoothApp
@testable import InfiBoothCore

enum AppTestFixtures {
    static func makeIsolatedPaths(prefix: String = "infibooth-app-test") throws -> (URL, AppPaths) {
        let root = FileManager.default.temporaryDirectory
            .appendingPathComponent("\(prefix)-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let paths = AppPaths(dataRoot: root)
        try paths.ensureDirectories()
        return (root, paths)
    }

    static func makeSolidJPEG(width: Int = 240, height: Int = 180, r: CGFloat = 0.72, g: CGFloat = 0.34, b: CGFloat = 0.28) throws -> Data {
        guard let cs = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                data: nil, width: width, height: height,
                bitsPerComponent: 8, bytesPerRow: 0, space: cs,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              ) else {
            throw NSError(domain: "AppTestFixtures", code: 1)
        }
        ctx.setFillColor(red: r, green: g, blue: b, alpha: 1.0)
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        ctx.setFillColor(red: 0.95, green: 0.92, blue: 0.85, alpha: 1.0)
        ctx.fillEllipse(in: CGRect(x: width / 4, y: height / 4, width: width / 2, height: height / 2))
        guard let cg = ctx.makeImage(),
              let data = CollageRenderer.jpegData(from: cg, quality: 0.9) else {
            throw NSError(domain: "AppTestFixtures", code: 2)
        }
        return data
    }

    static func makeFrame(name: String, slots: Int = 3, width: Int = 600, height: Int = 1800) -> LayoutDocument {
        var layers: [LayoutLayer] = []
        let margin = 40.0
        let slotW = Double(width) - margin * 2
        let slotH = (Double(height) - 240.0 - Double(slots + 1) * 24.0) / Double(max(1, slots))
        for i in 0..<max(1, slots) {
            layers.append(LayoutLayer(
                type: .photo,
                name: "Photo \(i + 1)",
                x: margin,
                y: 40.0 + Double(i) * (slotH + 24.0),
                width: slotW,
                height: max(60, slotH),
                source: i,
                crop: LayoutCrop()
            ))
        }
        layers.append(LayoutLayer(
            type: .text,
            name: "Title",
            x: margin,
            y: Double(height) - 140,
            width: slotW,
            height: 80,
            text: name.uppercased(),
            fontSize: 36,
            color: "#181B21",
            align: "center",
            bold: true
        ))
        return LayoutDocument(name: name, page: LayoutPage(width: width, height: height, dpi: 300), layers: layers)
    }

    @MainActor
    static func waitUntil(
        timeout: TimeInterval = 3.0,
        pollIntervalNs: UInt64 = 15_000_000,
        _ condition: @MainActor () -> Bool
    ) async -> Bool {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            if condition() { return true }
            try? await Task.sleep(nanoseconds: pollIntervalNs)
        }
        return condition()
    }
}
