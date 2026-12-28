import AppKit
import CoreGraphics
import Foundation
import ImageIO
import InfiBoothCore
import UniformTypeIdentifiers
import XCTest
@testable import InfiBoothApp

final class PassEEventAndFrameTests: XCTestCase {

    // UX-07 + H10: Changing countdown 5s -> 12s -> Capture -> Launcher preserves draft, flags Edited, guards navigation, and persists on Save.
    @MainActor
    func testUX07AndH10EventDraftCountdownPreservedAndGuardedAcrossNavigation() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passe-ux07")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Draft Event", settings: EventSettings(countdown: 5))
        try store.saveEvent(ev)

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.enterEvent(ev, openTab: .events)
        guard let idx = state.events.firstIndex(where: { $0.id == ev.id }) else {
            return XCTFail("Missing event")
        }

        XCTAssertFalse(state.hasUnsavedEventEdits())
        state.events[idx].settings.countdown = 12
        XCTAssertTrue(state.hasUnsavedEventEdits())

        // Guarded navigation from Events prompts Save / Discard / Stay
        var navigated = false
        state.requestGuardedNavigation { navigated = true }
        XCTAssertTrue(state.showUnsavedEventAlert)
        XCTAssertFalse(navigated)
        state.cancelPendingEventNavigation()
        XCTAssertFalse(state.showUnsavedEventAlert)
        XCTAssertEqual(state.events[idx].settings.countdown, 12)

        // Switching to Capture then Launcher (which reloads library from disk) preserves the 12s draft
        state.activeTab = .capture
        state.returnToEventLauncher()
        try? await Task.sleep(nanoseconds: 120_000_000)
        XCTAssertEqual(state.events.first(where: { $0.id == ev.id })?.settings.countdown, 12)
        XCTAssertTrue(state.hasUnsavedEventEdits(for: ev.id))

        // Saving persists 12s to disk and clears Edited state
        let savedOK = await state.saveActiveEventAsync()
        XCTAssertTrue(savedOK)
        XCTAssertFalse(state.hasUnsavedEventEdits(for: ev.id))
        XCTAssertEqual(store.listEvents().first(where: { $0.id == ev.id })?.settings.countdown, 12)
    }

    // UX-18: Unified event creation creates real 3-shot and 1-shot starter frames and never inserts phantom events on persistence failure.
    @MainActor
    func testUX18UnifiedCreateEventStarterPresetsAndNoPhantomOnFailure() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passe-ux18")
        defer { try? FileManager.default.removeItem(at: root) }

        let state = StudioAppState(paths: paths, autoStartServices: false)
        let ev3 = await state.createEventWithStarter(
            name: "Wedding Strip",
            countdown: 4,
            starterPreset: .strip2x6ThreeShot,
            openTab: .frames
        )
        let created3 = try XCTUnwrap(ev3)
        XCTAssertEqual(created3.settings.countdown, 4)
        XCTAssertEqual(state.editor.document.captureCount, 3)
        XCTAssertTrue(state.isTemplateReadyForActiveEvent)

        let ev1 = await state.createEventWithStarter(
            name: "Single Portrait",
            countdown: 3,
            starterPreset: .landscape4x6OneShot,
            openTab: .capture
        )
        XCTAssertNotNil(ev1)
        XCTAssertEqual(state.editor.document.captureCount, 1)

        // Simulate persistence failure (replace eventsDir with a regular file) -> must return nil and NOT insert phantom event
        let (badRoot, badPaths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passe-phantom")
        defer { try? FileManager.default.removeItem(at: badRoot) }
        try FileManager.default.removeItem(at: badPaths.eventsDir)
        try Data("blocker".utf8).write(to: badPaths.eventsDir)
        let failState = StudioAppState(paths: badPaths, autoStartServices: false)
        let failed = await failState.createEventWithStarter(name: "Phantom Event")
        XCTAssertNil(failed)
        XCTAssertTrue(failState.events.isEmpty, "Failed event save must never insert a phantom event")
        XCTAssertNotNil(failState.activeErrorBanner)
    }

    // H2 + H9: Corrupt decode blocks save; concurrent saves serialize cleanly; 3 rapid shared imports produce 3 distinct files.
    @MainActor
    func testH2AndH9CorruptBlocksSaveSerializedWritesAndRapidSharedImports() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passe-h2h9")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Frame Integrity")
        try store.saveEvent(ev)

        // 3 rapid shared imports within 1s produce 3 distinct files
        let sharedURL = paths.templatesDir.appendingPathComponent("shared-strip.json")
        try AppTestFixtures.makeFrame(name: "Shared Strip", slots: 3).save(to: sharedURL)
        let url1 = try store.importSharedTemplate(url: sharedURL, toEventID: ev.id)
        let url2 = try store.importSharedTemplate(url: sharedURL, toEventID: ev.id)
        let url3 = try store.importSharedTemplate(url: sharedURL, toEventID: ev.id)
        XCTAssertEqual(Set([url1, url2, url3]).count, 3)

        // Corrupt template decode blocks saveCurrentTemplateAsync
        let evCorrupt = EventRecord(name: "Corrupt Frame Event")
        try store.saveEvent(evCorrupt)
        let badURL = store.templatesDir(forEventID: evCorrupt.id).appendingPathComponent("corrupt.json")
        try FileManager.default.createDirectory(at: badURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("{corrupt-json".utf8).write(to: badURL, options: .atomic)

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.enterEvent(evCorrupt, openTab: .frames)
        let failed = await AppTestFixtures.waitUntil {
            if case .failed = state.templateLoadState { return true }
            return false
        }
        XCTAssertTrue(failed)
        let blocked = await state.saveCurrentTemplateAsync(asCopy: false)
        XCTAssertFalse(blocked, "Saving must be blocked when active template failed to decode")

        // Rapid sequential/overlapping saves serialize so latest edit wins on disk
        state.enterEvent(ev, openTab: .frames)
        let ready = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        XCTAssertTrue(ready)
        let targetURL = try XCTUnwrap(state.activeTemplateURL)
        state.editor.document.name = "First Revision"
        let t1 = Task { await state.saveCurrentTemplateAsync(asCopy: false) }
        state.editor.document.name = "Second Final Revision"
        let t2 = Task { await state.saveCurrentTemplateAsync(asCopy: false) }
        _ = await t1.value
        let ok2 = await t2.value
        XCTAssertTrue(ok2)
        let persisted = try LayoutDocument.load(from: targetURL)
        XCTAssertEqual(persisted.name, "Second Final Revision")
    }

    // M8 + M9 + UX-15: Warm asset lookup avoids re-decode; 1 px separators (even & odd rows) stay distinct;
    // hidden & sparse visible sources render contiguously while preserving repeated slots and locked Auto-Place slots.
    func testM8M9AndUX15WarmOverlayLookupOnePixelSeparatorsSparseMappingAndLockedSlots() throws {
        // 1. M8: Cold vs warm data-URI asset lookup
        let overlayJPEG = try AppTestFixtures.makeSolidJPEG(width: 600, height: 900, r: 0.4, g: 0.5, b: 0.6)
        let uri = "data:image/jpeg;base64," + overlayJPEG.base64EncodedString()
        let tCold0 = CFAbsoluteTimeGetCurrent()
        let coldCG = try XCTUnwrap(CollageRenderer.decodeDataURICGImage(uri))
        let coldMs = (CFAbsoluteTimeGetCurrent() - tCold0) * 1000.0
        let tWarm0 = CFAbsoluteTimeGetCurrent()
        for _ in 0..<100 {
            _ = CollageRenderer.cachedDataURICGImage(uri)
        }
        let warmPerCallMs = ((CFAbsoluteTimeGetCurrent() - tWarm0) * 1000.0) / 100.0
        XCTAssertEqual(coldCG.width, 600)
        XCTAssertLessThan(warmPerCallMs, 1.0, "Warm cached overlay lookup should be sub-millisecond (got \(warmPerCallMs)ms vs cold \(coldMs)ms)")

        // 2. M9: 1-pixel opaque separators on BOTH even (y=700) and odd (y=1101) rows in 1080x1920 PNG stay 3 cutouts
        guard let cs = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                data: nil, width: 1080, height: 1920,
                bitsPerComponent: 8, bytesPerRow: 0, space: cs,
                bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              ) else {
            return XCTFail("CGContext failed")
        }
        ctx.setFillColor(CGColor(red: 0.1, green: 0.1, blue: 0.1, alpha: 1.0))
        ctx.fill(CGRect(x: 0, y: 0, width: 1080, height: 1920))
        ctx.clear(CGRect(x: 140, y: 300, width: 800, height: 400))  // y = 300..<700 (opaque 1px at y=700)
        ctx.clear(CGRect(x: 140, y: 701, width: 800, height: 400))  // y = 701..<1101 (opaque 1px at y=1101)
        ctx.clear(CGRect(x: 140, y: 1102, width: 800, height: 400)) // y = 1102..<1502
        let sepCG = try XCTUnwrap(ctx.makeImage())
        let analysis = FrameCutoutDetector.analyze(cgImage: sepCG, bleedPixels: 0)
        XCTAssertEqual(analysis.cutouts.count, 3, "Both even and odd 1-pixel opaque separators must preserve distinct cutouts")

        // 3. M9: Hidden source 0 + sparse visible sources 2, 5, 5 -> 2 captures, and both source 5 slots render photo[1]
        let doc = LayoutDocument(
            name: "Sparse & Hidden",
            page: LayoutPage(width: 400, height: 400),
            layers: [
                LayoutLayer(type: .photo, name: "Hidden", x: 0, y: 0, width: 100, height: 100, visible: false, source: 0),
                LayoutLayer(type: .photo, name: "Slot A", x: 0, y: 0, width: 200, height: 200, visible: true, source: 2),
                LayoutLayer(type: .photo, name: "Slot B1", x: 200, y: 0, width: 200, height: 200, visible: true, source: 5),
                LayoutLayer(type: .photo, name: "Slot B2", x: 200, y: 200, width: 200, height: 200, visible: true, source: 5),
            ]
        )
        XCTAssertEqual(doc.captureCount, 2)
        XCTAssertEqual(doc.visiblePhotoSourceIndices, [2, 5])
        let redJPG = try AppTestFixtures.makeSolidJPEG(width: 100, height: 100, r: 0.9, g: 0.1, b: 0.1)
        let blueJPG = try AppTestFixtures.makeSolidJPEG(width: 100, height: 100, r: 0.1, g: 0.2, b: 0.9)
        let rendered = try XCTUnwrap(CollageRenderer.renderCGImage(document: doc, photoJPEGs: [redJPG, blueJPG], scale: 1.0))
        let rep = NSBitmapImageRep(cgImage: rendered)
        let slotAColor = try XCTUnwrap(rep.colorAt(x: 20, y: 20)?.usingColorSpace(.sRGB))
        let slotB1Color = try XCTUnwrap(rep.colorAt(x: 220, y: 20)?.usingColorSpace(.sRGB))
        let slotB2Color = try XCTUnwrap(rep.colorAt(x: 220, y: 220)?.usingColorSpace(.sRGB))
        XCTAssertGreaterThan(slotAColor.redComponent, 0.7)
        XCTAssertGreaterThan(slotB1Color.blueComponent, 0.7)
        XCTAssertGreaterThan(slotB2Color.blueComponent, 0.7)

        // 4. UX-15: Auto-Place preserves locked photo slots and supports 1-step Undo
        let lockedSlot = LayoutLayer(type: .photo, name: "Locked Hero", x: 20, y: 20, width: 100, height: 100, locked: true, source: 0)
        let unlockedSlot = LayoutLayer(type: .photo, name: "Custom Unlocked", x: 140, y: 20, width: 100, height: 100, locked: false, source: 1)
        let overlayLayer = LayoutLayer(type: .image, name: "Overlay", x: 0, y: 0, width: 1080, height: 1920, asset: "ov")
        var engine = LayoutEditorEngine(document: LayoutDocument(
            page: LayoutPage(width: 1080, height: 1920),
            layers: [lockedSlot, unlockedSlot, overlayLayer]
        ))
        let placed = engine.applyAutoPlacedCutouts(analysis, forOverlayLayerID: overlayLayer.id, replaceExisting: true)
        XCTAssertEqual(placed, 3)
        XCTAssertTrue(engine.document.layers.contains(where: { $0.id == lockedSlot.id }), "Locked slot must be preserved")
        XCTAssertFalse(engine.document.layers.contains(where: { $0.id == unlockedSlot.id }), "Unlocked slot should be replaced")
        XCTAssertTrue(engine.undo())
        XCTAssertTrue(engine.document.layers.contains(where: { $0.id == unlockedSlot.id }), "Undo must restore replaced unlocked slot")
    }
}
