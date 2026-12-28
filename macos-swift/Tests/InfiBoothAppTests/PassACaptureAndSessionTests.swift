import Foundation
import XCTest
@testable import InfiBoothApp
@testable import InfiBoothCore

@MainActor
final class PassACaptureAndSessionTests: XCTestCase {
    func testUX02EmptyLibraryRefusesGuestCapture() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passa-ux02")
        defer { try? FileManager.default.removeItem(at: root) }

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.cameraAvailableOverride = true
        state.countdownTickNanoseconds = 5_000_000
        let jpeg = try AppTestFixtures.makeSolidJPEG()
        var shutterCalls = 0
        state.shutterOverride = { _ in
            shutterCalls += 1
            return jpeg
        }

        // Simulate Cmd+1 into Capture with an empty library.
        state.openWorkspaceTab(.capture)
        XCTAssertFalse(state.isTemplateReadyForActiveEvent, "Empty library must not report ready to capture")
        state.startCaptureSequence()
        try? await Task.sleep(nanoseconds: 80_000_000)

        XCTAssertEqual(shutterCalls, 0, "Guest shutter must not fire without an event destination")
        XCTAssertTrue(state.capturedRawJPEGs.isEmpty)
        XCTAssertTrue(state.store.listSessions(eventID: nil).isEmpty)
    }

    func testUX05LauncherCameraChipThenCaptureLoadsSavedThreeShotFrame() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passa-ux05")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Winter Garden", settings: EventSettings(countdown: 1))
        try store.saveEvent(ev)
        let tplDir = store.templatesDir(forEventID: ev.id)
        try FileManager.default.createDirectory(at: tplDir, withIntermediateDirectories: true)
        try AppTestFixtures.makeFrame(name: "Garden Strip", slots: 3)
            .save(to: tplDir.appendingPathComponent("garden.json"))

        let state = StudioAppState(paths: paths, autoStartServices: false)
        XCTAssertFalse(state.hasEnteredEvent)

        // Route 1: Launcher Camera chip -> Capture tab.
        state.openWorkspaceTab(.camera)
        state.openWorkspaceTab(.capture)
        let ready = await AppTestFixtures.waitUntil {
            !state.isLoadingActiveTemplate && state.isTemplateReadyForActiveEvent && state.editor.document.captureCount == 3
        }
        XCTAssertTrue(ready, "Camera-chip entry must load the active event's 3-shot frame cleanly")
        XCTAssertEqual(state.editor.document.name, "Garden Strip")
        XCTAssertEqual(state.editor.document.captureCount, 3)
    }

    func testUX01AndH3PendingCapturesProtectedAcrossAllEventSwitchRoutes() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passa-ux01")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths)
        let evA = EventRecord(name: "Client A", settings: EventSettings(countdown: 1, betweenShotDelay: 0, filters: true))
        let evB = EventRecord(name: "Client B", settings: EventSettings(countdown: 1, betweenShotDelay: 0, filters: true))
        try store.saveEvent(evA)
        try store.saveEvent(evB)
        let tplDir = store.templatesDir(forEventID: evA.id)
        try FileManager.default.createDirectory(at: tplDir, withIntermediateDirectories: true)
        try AppTestFixtures.makeFrame(name: "Single A", slots: 1)
            .save(to: tplDir.appendingPathComponent("single.json"))

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.cameraAvailableOverride = true
        state.countdownTickNanoseconds = 5_000_000
        let jpegA = try AppTestFixtures.makeSolidJPEG(r: 0.8, g: 0.2, b: 0.2)
        state.shutterOverride = { _ in jpegA }

        state.enterEvent(evA, openTab: .capture)
        let loaded = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        XCTAssertTrue(loaded)

        state.startCaptureSequence()
        let reviewed = await AppTestFixtures.waitUntil { state.isReviewingPendingSession && state.capturedRawJPEGs.count == 1 }
        XCTAssertTrue(reviewed)
        state.setFilter(.warmFilm, forCapturedSlot: 0)

        // Attempt to select Client B via the unified event selection route (used by Events sidebar, Capture picker, etc.).
        state.requestSelectEvent(id: evB.id)
        XCTAssertTrue(state.showUnsavedSessionAlert, "Switching events with pending photos must prompt before mutating")
        XCTAssertEqual(state.selectedEventID, evA.id)
        XCTAssertEqual(state.capturedRawJPEGs.count, 1)
        XCTAssertEqual(state.filterForCapturedSlot(0), .warmFilm)

        // Cancel switch -> everything in Client A stays intact.
        state.cancelPendingSessionAction()
        XCTAssertEqual(state.selectedEventID, evA.id)
        XCTAssertEqual(state.capturedRawJPEGs, [jpegA])
        XCTAssertEqual(state.filterForCapturedSlot(0), .warmFilm)
    }

    func testUX03AndM4RetakeLastPhotoIsReversibleAndPreservesSessionID() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passa-ux03")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Retake Event", settings: EventSettings(countdown: 1, betweenShotDelay: 0, filters: false, beautyFilters: false))
        try store.saveEvent(ev)
        let tplDir = store.templatesDir(forEventID: ev.id)
        try FileManager.default.createDirectory(at: tplDir, withIntermediateDirectories: true)
        try AppTestFixtures.makeFrame(name: "One Shot", slots: 1)
            .save(to: tplDir.appendingPathComponent("one.json"))

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.cameraAvailableOverride = true
        state.countdownTickNanoseconds = 5_000_000
        let jpeg1 = try AppTestFixtures.makeSolidJPEG(r: 0.2, g: 0.7, b: 0.3)
        let jpeg2 = try AppTestFixtures.makeSolidJPEG(r: 0.2, g: 0.3, b: 0.85)
        var nextBytes: Data? = jpeg1
        state.shutterOverride = { _ in nextBytes }

        state.enterEvent(ev, openTab: .capture)
        let ready = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        XCTAssertTrue(ready)

        // Initial auto-save session.
        state.startCaptureSequence()
        let savedFirst = await AppTestFixtures.waitUntil { state.currentSessionID != nil && !state.isCapturingSequence && !state.isSavingPendingSession }
        XCTAssertTrue(savedFirst)
        let firstSessionID = try XCTUnwrap(state.currentSessionID)
        XCTAssertEqual(state.capturedRawJPEGs, [jpeg1])

        // Failed retake (camera returns nil) must keep jpeg1 intact, never zero out capturedRawJPEGs.
        nextBytes = nil
        state.retakeLastPhoto()
        let failedDone = await AppTestFixtures.waitUntil { !state.isCapturingSequence && state.pendingReviewError != nil }
        XCTAssertTrue(failedDone)
        XCTAssertEqual(state.capturedRawJPEGs, [jpeg1], "Failed retake must preserve the original photo")
        XCTAssertEqual(state.currentSessionID, firstSessionID)

        // Successful retake on 1-slot saved session must replace in place with the SAME session ID.
        nextBytes = jpeg2
        state.retakeLastPhoto()
        let retakeDone = await AppTestFixtures.waitUntil { !state.isCapturingSequence && !state.isSavingPendingSession && state.capturedRawJPEGs == [jpeg2] }
        XCTAssertTrue(retakeDone)
        XCTAssertEqual(state.currentSessionID, firstSessionID, "1-slot R replacement must preserve the same archive session ID")
        XCTAssertEqual(store.listSessions(eventID: ev.id).count, 1)

        // Next guest clears receipt/proof and creates a brand new session ID.
        state.startNextGuest()
        XCTAssertNil(state.currentSessionID)
        XCTAssertTrue(state.capturedRawJPEGs.isEmpty)
        XCTAssertNil(state.lastProofImage)
        XCTAssertNil(state.lastSavedReceipt)

        state.startCaptureSequence()
        let savedSecond = await AppTestFixtures.waitUntil { state.currentSessionID != nil && !state.isCapturingSequence && !state.isSavingPendingSession }
        XCTAssertTrue(savedSecond)
        XCTAssertNotEqual(state.currentSessionID, firstSessionID)
        XCTAssertEqual(store.listSessions(eventID: ev.id).count, 2)
    }

    func testH4AndL1DelayedAutoSaveSurvivesTabSwitchAndExposesBusyState() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passa-h4")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Delayed Save", settings: EventSettings(countdown: 1, betweenShotDelay: 0, filters: false, beautyFilters: false))
        try store.saveEvent(ev)
        let tplDir = store.templatesDir(forEventID: ev.id)
        try FileManager.default.createDirectory(at: tplDir, withIntermediateDirectories: true)
        try AppTestFixtures.makeFrame(name: "One Shot", slots: 1)
            .save(to: tplDir.appendingPathComponent("one.json"))

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.cameraAvailableOverride = true
        state.countdownTickNanoseconds = 5_000_000
        let jpeg = try AppTestFixtures.makeSolidJPEG()
        state.shutterOverride = { _ in jpeg }

        var releaseCommit: CheckedContinuation<Void, Never>?
        state.saveDelayHook = {
            await withCheckedContinuation { cont in
                releaseCommit = cont
            }
        }

        state.enterEvent(ev, openTab: .capture)
        let ready = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        XCTAssertTrue(ready)

        state.startCaptureSequence()
        let saving = await AppTestFixtures.waitUntil { state.isSavingPendingSession && releaseCommit != nil }
        XCTAssertTrue(saving, "Auto-save must set isSavingPendingSession while committing so Cmd+Q and nav guards protect it")

        // Switching tab mid-auto-save must NOT cancel or drop the disk commit or its receipt.
        state.activeTab = .sessions
        releaseCommit?.resume()

        let finished = await AppTestFixtures.waitUntil { !state.isSavingPendingSession && state.lastSavedReceipt != nil }
        XCTAssertTrue(finished, "In-flight auto-save must still commit and record receipt even if operator changed tabs")
        XCTAssertEqual(store.listSessions(eventID: ev.id).count, 1)
        let receipt = try XCTUnwrap(state.lastSavedReceipt)
        let savedSession = try XCTUnwrap(store.listSessions(eventID: ev.id).first)
        XCTAssertEqual(receipt.sessionID, savedSession.id)
    }

    func testUX06FailedAutoSaveProducesRetryAndClearsErrorOnSuccess() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passa-ux06")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Disk Full Sim", settings: EventSettings(countdown: 1, betweenShotDelay: 0, filters: false, beautyFilters: false))
        try store.saveEvent(ev)
        let tplDir = store.templatesDir(forEventID: ev.id)
        try FileManager.default.createDirectory(at: tplDir, withIntermediateDirectories: true)
        try AppTestFixtures.makeFrame(name: "One Shot", slots: 1)
            .save(to: tplDir.appendingPathComponent("one.json"))

        // Lock sessions parent read-only to force save failure.
        let sessionsDir = paths.eventsDir.appendingPathComponent(ev.id, isDirectory: true).appendingPathComponent("sessions", isDirectory: true)
        try FileManager.default.createDirectory(at: sessionsDir, withIntermediateDirectories: true)
        try FileManager.default.setAttributes([.posixPermissions: 0o555], ofItemAtPath: sessionsDir.path)
        defer { try? FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: sessionsDir.path) }

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.cameraAvailableOverride = true
        state.countdownTickNanoseconds = 5_000_000
        let jpeg = try AppTestFixtures.makeSolidJPEG()
        state.shutterOverride = { _ in jpeg }

        state.enterEvent(ev, openTab: .capture)
        let ready = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        XCTAssertTrue(ready)

        state.startCaptureSequence()
        let failed = await AppTestFixtures.waitUntil { !state.isCapturingSequence && !state.isSavingPendingSession && state.pendingReviewError != nil }
        XCTAssertTrue(failed)
        XCTAssertTrue(state.isReviewingPendingSession)
        XCTAssertEqual(state.capturedRawJPEGs, [jpeg])

        // Restore write permissions and retry save.
        try FileManager.default.setAttributes([.posixPermissions: 0o755], ofItemAtPath: sessionsDir.path)
        state.savePendingSession()
        let recovered = await AppTestFixtures.waitUntil { !state.isSavingPendingSession && state.lastSavedReceipt != nil }
        XCTAssertTrue(recovered)
        XCTAssertNil(state.pendingReviewError)
        XCTAssertNil(state.activeErrorBanner)
        XCTAssertEqual(store.listSessions(eventID: ev.id).count, 1)
    }
}
