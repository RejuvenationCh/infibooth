import AppKit
import CoreGraphics
import Foundation
import ImageIO
import XCTest
@testable import InfiBoothCore

final class LayoutAndThemeTests: XCTestCase {
    func testAllStudioThemesPassWCAGContrast() {
        for id in StudioThemeID.allCases {
            let p = StudioPalette.palette(for: id)
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.text, p.bgPanel), 10.0, "\(id) text/panel")
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.error, p.bgRaised), 4.5, "\(id) error/raised")
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.borderStrong, p.bgApp), 3.0, "\(id) borderStrong/bgApp")
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.borderStrong, p.bgRaised), 3.0, "\(id) borderStrong/bgRaised")
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(p.accentForegroundHex, p.accent), 4.5, "\(id) accent fg")
            let hoverFG = StudioPalette.bestForegroundHex(on: p.accentHover)
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(hoverFG, p.accentHover), 4.5, "\(id) accentHover fg")
        }
        for swatch in StudioPalette.accentSwatches {
            let fg = StudioPalette.bestForegroundHex(on: swatch.hex)
            XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(fg, swatch.hex), 4.5, "swatch \(swatch.name)")
        }
        // M6: Midtone #808080 must select dark foreground (#141614 -> 4.58:1) instead of white (3.75:1).
        let midFG = StudioPalette.bestForegroundHex(on: "#808080")
        XCTAssertGreaterThanOrEqual(StudioPalette.contrastRatio(midFG, "#808080"), 4.5)

        let custom = StudioPalette.palette(for: .studioStone, customAccent: "#1F7A4C")
        XCTAssertEqual(custom.accent, "#1F7A4C")
    }

    func testLayoutEditorSingleAndMultiAlignDistributeAndUndo() {
        var engine = LayoutEditorEngine(document: LayoutDocument(page: LayoutPage(width: 600, height: 1000)))
        let p1 = engine.addPhotoLayer()
        engine.updateLayer(id: p1.id) {
            $0.x = 50; $0.y = 80; $0.width = 200; $0.height = 300
        }
        engine.alignSelected(.center)
        XCTAssertEqual(engine.document.layers[0].x, 200, accuracy: 0.01)
        engine.alignSelected(.middle)
        XCTAssertEqual(engine.document.layers[0].y, 350, accuracy: 0.01)
        engine.alignSelected(.right)
        XCTAssertEqual(engine.document.layers[0].x, 400, accuracy: 0.01)

        XCTAssertTrue(engine.undo())
        XCTAssertEqual(engine.document.layers[0].x, 200, accuracy: 0.01)
        XCTAssertTrue(engine.redo())
        XCTAssertEqual(engine.document.layers[0].x, 400, accuracy: 0.01)

        // Continuous drag/resize gesture uses a single undo transaction
        engine.beginUndoTransaction()
        engine.updateLayer(id: p1.id, recordUndo: false) { $0.x = 410 }
        engine.updateLayer(id: p1.id, recordUndo: false) { $0.x = 435; $0.width = 240 }
        XCTAssertEqual(engine.document.layers[0].x, 435, accuracy: 0.01)
        XCTAssertTrue(engine.undo())
        XCTAssertEqual(engine.document.layers[0].x, 400, accuracy: 0.01)
        XCTAssertEqual(engine.document.layers[0].width, 200, accuracy: 0.01)
        XCTAssertTrue(engine.redo())
        XCTAssertEqual(engine.document.layers[0].x, 435, accuracy: 0.01)
        XCTAssertEqual(engine.document.layers[0].width, 240, accuracy: 0.01)
    }


    func testFrameCutoutDetectorAndSmartOverlayImport() throws {
        // 1080x1920 overlay with outer 12px transparent border (ignored), tiny 14x14 speck (ignored),
        // and 3 staggered enclosed photo openings matching a real photobooth strip.
        let overlayPNG = try makeTestPNG(width: 1080, height: 1920, hasAlpha: true) { ctx in
            ctx.clear(CGRect(x: 0, y: 0, width: 1080, height: 1920))
            ctx.setFillColor(CGColor(red: 0.12, green: 0.12, blue: 0.14, alpha: 1.0))
            ctx.fill(CGRect(x: 12, y: 12, width: 1056, height: 1896))
            ctx.clear(CGRect(x: 52, y: 271, width: 860, height: 486))
            ctx.clear(CGRect(x: 166, y: 797, width: 860, height: 486))
            ctx.clear(CGRect(x: 52, y: 1323, width: 860, height: 486))
            ctx.clear(CGRect(x: 960, y: 80, width: 14, height: 14))
        }

        let analysis = try XCTUnwrap(FrameCutoutDetector.analyze(imageData: overlayPNG, bleedPixels: 4.0))
        XCTAssertTrue(analysis.hasTransparency)
        XCTAssertEqual(analysis.pixelWidth, 1080)
        XCTAssertEqual(analysis.pixelHeight, 1920)
        XCTAssertEqual(analysis.cutouts.count, 3)

        // Expected rects expanded by 4px bleed on each side
        XCTAssertEqual(analysis.cutouts[0].x, 48, accuracy: 6)
        XCTAssertEqual(analysis.cutouts[0].y, 267, accuracy: 6)
        XCTAssertEqual(analysis.cutouts[0].width, 868, accuracy: 8)
        XCTAssertEqual(analysis.cutouts[0].height, 494, accuracy: 8)

        XCTAssertEqual(analysis.cutouts[1].x, 162, accuracy: 6)
        XCTAssertEqual(analysis.cutouts[1].y, 793, accuracy: 6)

        XCTAssertEqual(analysis.cutouts[2].x, 48, accuracy: 6)
        XCTAssertEqual(analysis.cutouts[2].y, 1319, accuracy: 6)

        // Smart import on starter document resizes canvas, places Photo 1..3 BEHIND overlay, 1-step undo
        var engine = LayoutEditorEngine(document: LayoutDocument(name: "Starter", page: LayoutPage(width: 600, height: 1800)))
        _ = engine.addPhotoLayer()
        engine.isDirty = false
        engine.isUntouchedStarter = true
        let outcome = engine.importArtworkSmart(filename: "halloween.png", imageData: overlayPNG, bleedPixels: 4.0)
        XCTAssertEqual(outcome.placement, "overlay")
        XCTAssertEqual(outcome.detectedCutoutCount, 3)
        XCTAssertEqual(outcome.autoAddedSlotCount, 3)
        XCTAssertTrue(outcome.resizedCanvas)
        XCTAssertEqual(engine.document.page.width, 1080)
        XCTAssertEqual(engine.document.page.height, 1920)
        XCTAssertEqual(engine.document.layers.count, 4)
        XCTAssertEqual(engine.document.layers[0].type, .photo)
        XCTAssertEqual(engine.document.layers[1].type, .photo)
        XCTAssertEqual(engine.document.layers[2].type, .photo)
        XCTAssertEqual(engine.document.layers[3].type, .image)
        XCTAssertEqual(engine.document.layers[0].source, 0)
        XCTAssertEqual(engine.document.layers[1].source, 1)
        XCTAssertEqual(engine.document.layers[2].source, 2)
        XCTAssertTrue(engine.undo())
        XCTAssertEqual(engine.document.page.width, 600)
        XCTAssertEqual(engine.document.layers.count, 1)

        // Opaque image goes to bottom (index 0) as background without adding photo slots
        let opaquePNG = try makeTestPNG(width: 600, height: 1800, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(red: 0.9, green: 0.85, blue: 0.75, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 600, height: 1800))
        }
        let bgOutcome = engine.importArtworkSmart(filename: "bg.png", imageData: opaquePNG)
        XCTAssertEqual(bgOutcome.placement, "background")
        XCTAssertEqual(bgOutcome.autoAddedSlotCount, 0)
        XCTAssertEqual(engine.document.layers[0].type, .image)
        XCTAssertEqual(engine.document.layers[1].type, .photo)

        // Duplicate-strip 2x3 column pairing (left + right columns share sources 0, 1, 2)
        var dupEngine = LayoutEditorEngine(document: LayoutDocument(page: LayoutPage(width: 1200, height: 1800)))
        for row in 0..<3 {
            let y = Double(120 + row * 540)
            dupEngine.document.layers.append(LayoutLayer(type: .photo, name: "L\(row)", x: 40, y: y, width: 500, height: 420, source: row * 2))
            dupEngine.document.layers.append(LayoutLayer(type: .photo, name: "R\(row)", x: 660, y: y, width: 500, height: 420, source: row * 2 + 1))
        }
        dupEngine.pairDuplicateStripSources()
        let sources = dupEngine.document.layers.compactMap(\.source)
        XCTAssertEqual(sources, [0, 0, 1, 1, 2, 2])
    }

    func testPhotoPresetsAspectLockAndEditorCommands() throws {
        // Legacy layer JSON without lock_aspect_ratio decodes cleanly
        let legacyLayerJSON = #"{"id":"l1","type":"photo","name":"Photo 1","x":10,"y":20,"width":300,"height":200,"rotation":0,"opacity":1,"visible":true,"locked":false,"source":0}"#.data(using: .utf8)!
        let decoded = try JSONDecoder().decode(LayoutLayer.self, from: legacyLayerJSON)
        XCTAssertNil(decoded.lockAspectRatio)

        var engine = LayoutEditorEngine(document: LayoutDocument(page: LayoutPage(width: 1200, height: 1800)))
        let p1 = engine.addPhotoLayer()
        engine.updateLayer(id: p1.id) {
            $0.x = 150; $0.y = 200; $0.width = 600; $0.height = 600
        }

        // Apply 3:2 DSLR preset with aspect lock -> preserves center, sets W/H == 1.5
        engine.applyAspectPreset(.dslr3x2, to: p1.id, lockAspect: true)
        let afterPreset = try XCTUnwrap(engine.document.layers.first(where: { $0.id == p1.id }))
        XCTAssertEqual(afterPreset.width, 600, accuracy: 0.5)
        XCTAssertEqual(afterPreset.height, 400, accuracy: 0.5)
        XCTAssertEqual(afterPreset.x + afterPreset.width / 2, 450, accuracy: 0.5)
        XCTAssertEqual(afterPreset.y + afterPreset.height / 2, 500, accuracy: 0.5)
        XCTAssertEqual(afterPreset.lockAspectRatio, true)

        // Aspect-locked resize by width computes height = width / 1.5
        engine.resizeLayer(id: p1.id, newWidth: 450, newHeight: nil)
        XCTAssertEqual(engine.document.layers[0].width, 450, accuracy: 0.5)
        XCTAssertEqual(engine.document.layers[0].height, 300, accuracy: 0.5)

        // Aspect-locked resize by height computes width = height * 1.5
        engine.resizeLayer(id: p1.id, newWidth: nil, newHeight: 600)
        XCTAssertEqual(engine.document.layers[0].width, 900, accuracy: 0.5)
        XCTAssertEqual(engine.document.layers[0].height, 600, accuracy: 0.5)

        // Match live camera sensor aspect (16:9)
        engine.applySensorAspect(width: 1920, height: 1080, to: p1.id, lockAspect: true)
        XCTAssertEqual(engine.document.layers[0].width / engine.document.layers[0].height, 16.0 / 9.0, accuracy: 0.02)

        // Crop pan/zoom clamping + reset
        engine.setPhotoCrop(id: p1.id, x: 1.5, y: -0.2, zoom: 6.0)
        XCTAssertEqual(engine.document.layers[0].crop?.x, 1.0)
        XCTAssertEqual(engine.document.layers[0].crop?.y, 0.0)
        XCTAssertEqual(engine.document.layers[0].crop?.zoom, 4.0)
        engine.resetPhotoCrop(id: p1.id)
        XCTAssertEqual(engine.document.layers[0].crop, LayoutCrop(x: 0.5, y: 0.5, zoom: 1.0))

        // Multi-select toggle + nudge (skips locked layers)
        let p2 = engine.addPhotoLayer()
        engine.updateLayer(id: p2.id) { $0.x = 100; $0.y = 900; $0.width = 400; $0.height = 300; $0.locked = true }
        engine.toggleSelection(id: p1.id, additive: false)
        engine.toggleSelection(id: p2.id, additive: true)
        XCTAssertEqual(Set(engine.selectedIDs), Set([p1.id, p2.id]))
        let p1StartX = engine.document.layers[0].x
        let p2StartX = engine.document.layers[1].x
        engine.nudgeSelected(dx: 10, dy: -10)
        XCTAssertEqual(engine.document.layers[0].x, p1StartX + 10, accuracy: 0.01)
        XCTAssertEqual(engine.document.layers[1].x, p2StartX, accuracy: 0.01)

        // Unlock p2 -> matchAllPhotoSlotsToSelected + autoNumberPhotoSources
        engine.document.layers[1].locked = false
        engine.selectedIDs = [p1.id]
        engine.matchAllPhotoSlotsToSelected()
        XCTAssertEqual(engine.document.layers[1].width, engine.document.layers[0].width, accuracy: 0.5)
        XCTAssertEqual(engine.document.layers[1].height, engine.document.layers[0].height, accuracy: 0.5)

        engine.document.layers[0].source = 4
        engine.document.layers[1].source = 4
        engine.autoNumberPhotoSources()
        XCTAssertEqual(engine.document.layers.compactMap(\.source), [0, 1])

        // Rename, copy/paste, reorder, lock/visibility toggles + undo
        engine.renameLayer(id: p1.id, name: "Hero Slot")
        XCTAssertEqual(engine.document.layers.first(where: { $0.id == p1.id })?.name, "Hero Slot")
        engine.selectedIDs = [p1.id]
        engine.toggleLockSelected()
        XCTAssertTrue(engine.document.layers.first(where: { $0.id == p1.id })?.locked == true)
        engine.toggleVisibilitySelected()
        XCTAssertTrue(engine.document.layers.first(where: { $0.id == p1.id })?.visible == false)
        XCTAssertTrue(engine.undo())
        XCTAssertTrue(engine.document.layers.first(where: { $0.id == p1.id })?.visible == true)
        XCTAssertTrue(engine.undo())
        XCTAssertTrue(engine.document.layers.first(where: { $0.id == p1.id })?.locked == false)
        let copied = engine.copySelectedLayers()
        engine.pasteLayers(copied)
        XCTAssertEqual(engine.document.layers.count, 3)
        let topID = engine.document.layers[2].id
        engine.reorderLayer(id: topID, toIndex: 0)
        XCTAssertEqual(engine.document.layers[0].id, topID)
    }

    func testReviewFixesDataSafetyCropAspectLockAndContainAlignment() throws {
        // Fix #4: Dropping transparent watermark onto a SAVED 1-slot frame must NOT delete the slot or shrink canvas
        let watermarkPNG = try makeTestPNG(width: 300, height: 200, hasAlpha: true) { ctx in
            ctx.clear(CGRect(x: 0, y: 0, width: 300, height: 200))
            ctx.setFillColor(CGColor(red: 0.1, green: 0.1, blue: 0.1, alpha: 1))
            ctx.fill(CGRect(x: 10, y: 10, width: 280, height: 180))
            ctx.clear(CGRect(x: 50, y: 40, width: 200, height: 120))
        }
        var savedEngine = LayoutEditorEngine(document: LayoutDocument(
            name: "Saved 4x6",
            page: LayoutPage(width: 1200, height: 1800),
            layers: [LayoutLayer(type: .photo, name: "Hero", x: 100, y: 100, width: 1000, height: 1200, source: 0)]
        ))
        savedEngine.isDirty = false
        // isUntouchedStarter defaults to false for loaded/saved documents
        let wmOutcome = savedEngine.importArtworkSmart(filename: "logo.png", imageData: watermarkPNG)
        XCTAssertEqual(wmOutcome.autoAddedSlotCount, 0)
        XCTAssertFalse(wmOutcome.resizedCanvas)
        XCTAssertEqual(savedEngine.document.page.width, 1200)
        XCTAssertEqual(savedEngine.document.page.height, 1800)
        XCTAssertEqual(savedEngine.document.layers.count, 2)
        XCTAssertEqual(savedEngine.document.layers[0].name, "Hero")

        // Fix #6: drawImageCover must NEVER leave blank margins at crop.x = 0.0 or crop.x = 1.0
        let redPhotoPNG = try makeTestPNG(width: 400, height: 200, hasAlpha: false) { ctx in
            ctx.setFillColor(CGColor(srgbRed: 0.9, green: 0.1, blue: 0.1, alpha: 1.0))
            ctx.fill(CGRect(x: 0, y: 0, width: 400, height: 200))
        }
        for (cx, cy) in [(0.0, 0.0), (1.0, 1.0)] {
            let cropDoc = LayoutDocument(
                page: LayoutPage(width: 200, height: 200),
                layers: [LayoutLayer(type: .photo, name: "P1", x: 0, y: 0, width: 200, height: 200, source: 0, crop: LayoutCrop(x: cx, y: cy, zoom: 1.0))]
            )
            let cropCG = try XCTUnwrap(CollageRenderer.renderCGImage(document: cropDoc, photoJPEGs: [redPhotoPNG], scale: 1.0))
            // Sample opposite corners: both must be red, NOT white paper margin!
            let rep = NSBitmapImageRep(cgImage: cropCG)
            let topLeft = try XCTUnwrap(rep.colorAt(x: 10, y: 10)?.usingColorSpace(.sRGB))
            let bottomRight = try XCTUnwrap(rep.colorAt(x: 190, y: 190)?.usingColorSpace(.sRGB))
            XCTAssertGreaterThan(topLeft.redComponent, 0.75)
            XCTAssertLessThan(topLeft.greenComponent, 0.25)
            XCTAssertGreaterThan(bottomRight.redComponent, 0.75)
            XCTAssertLessThan(bottomRight.greenComponent, 0.25)
        }

        // Fix #9: Aspect-locked wide slot (400x100 = 4:1) must NOT break ratio when shrunk below 24*ratio
        var aspectEngine = LayoutEditorEngine(document: LayoutDocument(
            page: LayoutPage(width: 1000, height: 1000),
            layers: [LayoutLayer(type: .photo, name: "Wide", x: 100, y: 100, width: 400, height: 100, lockAspectRatio: true, source: 0)]
        ))
        aspectEngine.resizeLayer(id: aspectEngine.document.layers[0].id, newWidth: 40, newHeight: nil)
        let shrunk = aspectEngine.document.layers[0]
        XCTAssertGreaterThanOrEqual(shrunk.height, 24.0)
        XCTAssertEqual(shrunk.width / shrunk.height, 4.0, accuracy: 0.1)

        // Fix #10: aspectFitRect aligns contain-mode overlay with autoPlacePhotoSlots
        let fit = CollageRenderer.aspectFitRect(imageSize: CGSize(width: 1000, height: 500), in: CGRect(x: 0, y: 0, width: 1000, height: 1000))
        XCTAssertEqual(fit.origin.x, 0, accuracy: 0.5)
        XCTAssertEqual(fit.origin.y, 250, accuracy: 0.5)
        XCTAssertEqual(fit.width, 1000, accuracy: 0.5)
        XCTAssertEqual(fit.height, 500, accuracy: 0.5)

        // Fix #7: SessionSummary carries fullImageURL without body FileManager check
        let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("infibooth-rev-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: tmp) }
        let paths = AppPaths(dataRoot: tmp)
        try paths.ensureDirectories()
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Review Event")
        try store.saveEvent(ev)
        let saved = try store.saveCompletedSession(event: ev, captureImages: [redPhotoPNG], collageJPEG: redPhotoPNG)
        XCTAssertEqual(saved.fullImageURL?.lastPathComponent, "collage.jpg")
        XCTAssertEqual(store.listSessions(eventID: ev.id).first?.fullImageURL?.lastPathComponent, "collage.jpg")

        // Fix #8: Same-length data URIs with identical head/tail but different middle bytes must not collide
        let midA = "data:image/png;base64," + String(repeating: "A", count: 80) + "BBBB" + String(repeating: "A", count: 80)
        let midB = "data:image/png;base64," + String(repeating: "A", count: 80) + "CCCC" + String(repeating: "A", count: 80)
        XCTAssertNotEqual(CollageRenderer.cacheKeyForTesting(midA), CollageRenderer.cacheKeyForTesting(midB))
    }

    func testLayoutDocumentSanitizesOversizedDimensionsAndNegativeSources() throws {
        let hostileJSON = """
        {
          "schema_version": 3,
          "id": "hostile",
          "name": "Hostile Canvas",
          "page": { "width": 50000, "height": 50000, "dpi": 9999 },
          "layers": [
            { "id": "l1", "type": "photo", "name": "Bad Slot", "x": 10, "y": 10, "width": 99999, "height": -50, "source": -3, "opacity": 5.0 }
          ]
        }
        """.data(using: .utf8)!

        let doc = try JSONDecoder().decode(LayoutDocument.self, from: hostileJSON)
        XCTAssertLessThanOrEqual(doc.page.width, LayoutDocument.maxPageDimension)
        XCTAssertLessThanOrEqual(doc.page.height, LayoutDocument.maxPageDimension)
        XCTAssertLessThanOrEqual(doc.page.width * doc.page.height, LayoutDocument.maxPagePixelArea)
        XCTAssertGreaterThanOrEqual(doc.layers[0].source ?? -1, 0)
        XCTAssertGreaterThanOrEqual(doc.layers[0].height, 1)
        XCTAssertLessThanOrEqual(doc.layers[0].opacity, 1.0)
        XCTAssertGreaterThanOrEqual(doc.captureCount, 1)
    }

}
