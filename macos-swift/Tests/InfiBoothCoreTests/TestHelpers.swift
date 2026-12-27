import AppKit
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers
import XCTest
@testable import InfiBoothCore

extension XCTestCase {
    func makeTestPNG(width: Int, height: Int, hasAlpha: Bool, draw: (CGContext) -> Void) throws -> Data {
        let cs = CGColorSpace(name: CGColorSpace.sRGB)!
        let info = hasAlpha ? CGImageAlphaInfo.premultipliedLast.rawValue : CGImageAlphaInfo.noneSkipLast.rawValue
        let ctx = try XCTUnwrap(CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0, space: cs, bitmapInfo: info))
        ctx.translateBy(x: 0, y: CGFloat(height))
        ctx.scaleBy(x: 1, y: -1)
        draw(ctx)
        let cg = try XCTUnwrap(ctx.makeImage())
        let out = NSMutableData()
        let dest = try XCTUnwrap(CGImageDestinationCreateWithData(out, UTType.png.identifier as CFString, 1, nil))
        CGImageDestinationAddImage(dest, cg, nil)
        XCTAssertTrue(CGImageDestinationFinalize(dest))
        return out as Data
    }


    func makeTestJPEG(width: Int, height: Int, r: CGFloat, g: CGFloat, b: CGFloat) throws -> Data {
        let png = try makeTestPNG(width: width, height: height, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: r, green: g, blue: b, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        }
        let cg = try XCTUnwrap(PhotoProcessor.decodeOrientedCGImage(from: png))
        return try XCTUnwrap(CollageRenderer.jpegData(from: cg, quality: 0.9))
    }

}
