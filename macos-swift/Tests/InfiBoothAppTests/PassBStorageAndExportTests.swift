import Foundation
import XCTest
@testable import InfiBoothApp
@testable import InfiBoothCore

final class PassBStorageAndExportTests: XCTestCase {
    func testC2FailedTrashNeverPermanentlyDeletesEvent() throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passb-c2")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths, trashItemHandler: { _ in
            throw NSError(domain: "TestTrash", code: 500, userInfo: [NSLocalizedDescriptionKey: "Trash unavailable on volume"])
        })
        let ev = EventRecord(name: "Client Precious")
        try store.saveEvent(ev)
        let jpg = try AppTestFixtures.makeSolidJPEG()
        let saved = try store.saveCompletedSession(event: ev, captureImages: [jpg], collageJPEG: jpg)
        let evDir = paths.eventsDir.appendingPathComponent(ev.id, isDirectory: true)

        XCTAssertThrowsError(try store.deleteEvent(id: ev.id))
        XCTAssertTrue(FileManager.default.fileExists(atPath: evDir.path), "Failed Trash must keep event directory intact")
        XCTAssertTrue(FileManager.default.fileExists(atPath: saved.directory.appendingPathComponent("session.json").path))
    }

    func testC4AndM1SharedCommittedEligibilityExcludesPendingEmptyAndHiddenStaging() throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passb-c4")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Eligibility Event")
        try store.saveEvent(ev)
        let jpg = try AppTestFixtures.makeSolidJPEG()
        let good = try store.saveCompletedSession(event: ev, captureImages: [jpg], collageJPEG: jpg)

        let sessionsDir = paths.eventsDir.appendingPathComponent(ev.id, isDirectory: true).appendingPathComponent("sessions", isDirectory: true)
        let fm = FileManager.default

        // 1. Empty manifest `{}` with a collage.
        let emptyDir = sessionsDir.appendingPathComponent("empty001", isDirectory: true)
        try fm.createDirectory(at: emptyDir.appendingPathComponent("outputs", isDirectory: true), withIntermediateDirectories: true)
        try jpg.write(to: emptyDir.appendingPathComponent("outputs/collage.jpg"))
        try Data("{}".utf8).write(to: emptyDir.appendingPathComponent("session.json"))

        // 2. Pending manifest `{"id":"pend002","event_id":ev.id,"status":"pending"}` with a collage.
        let pendDir = sessionsDir.appendingPathComponent("pend002", isDirectory: true)
        try fm.createDirectory(at: pendDir.appendingPathComponent("outputs", isDirectory: true), withIntermediateDirectories: true)
        try jpg.write(to: pendDir.appendingPathComponent("outputs/collage.jpg"))
        let pendJSON = try JSONSerialization.data(withJSONObject: ["id": "pend002", "event_id": ev.id, "status": "pending"])
        try pendJSON.write(to: pendDir.appendingPathComponent("session.json"))

        // 3. Hidden `.staging-hidden03` with a completed manifest.
        let hiddenDir = sessionsDir.appendingPathComponent(".staging-hidden03", isDirectory: true)
        try fm.createDirectory(at: hiddenDir.appendingPathComponent("outputs", isDirectory: true), withIntermediateDirectories: true)
        try jpg.write(to: hiddenDir.appendingPathComponent("outputs/collage.jpg"))
        let hiddenJSON = try JSONSerialization.data(withJSONObject: ["id": "hidden03", "event_id": ev.id, "status": "completed"])
        try hiddenJSON.write(to: hiddenDir.appendingPathComponent("session.json"))

        // 4. Missing manifest directory.
        let noManifestDir = sessionsDir.appendingPathComponent("nomanifest04", isDirectory: true)
        try fm.createDirectory(at: noManifestDir.appendingPathComponent("outputs", isDirectory: true), withIntermediateDirectories: true)
        try jpg.write(to: noManifestDir.appendingPathComponent("outputs/collage.jpg"))

        // 5. Completed manifest with missing collage output.
        let noOutputDir = sessionsDir.appendingPathComponent("nooutput05", isDirectory: true)
        try fm.createDirectory(at: noOutputDir, withIntermediateDirectories: true)
        let noOutJSON = try JSONSerialization.data(withJSONObject: ["id": "nooutput05", "event_id": ev.id, "status": "completed"])
        try noOutJSON.write(to: noOutputDir.appendingPathComponent("session.json"))

        // Archive listing, count, export, and Watchlist must all agree: ONLY `good` is eligible!
        let report = store.scanSessions(eventID: ev.id, limit: 200)
        XCTAssertEqual(report.sessions.map(\.id), [good.id])
        XCTAssertEqual(report.unreadableCount, 4, "Four visible non-hidden damaged directories should be reported separately")
        XCTAssertEqual(store.countSessions(eventID: ev.id), 1, "countSessions must match committed archive eligibility")
        XCTAssertEqual(store.totalSessionCount(eventID: ev.id), 1)

        let scanner = SessionWatchlistScanner(paths: paths)
        let candidates = scanner.pendingCandidates(eventID: ev.id, includeRawOriginals: true)
        XCTAssertTrue(candidates.allSatisfy { $0.ledgerKey.hasPrefix("\(good.id)/") }, "Watchlist must exclude empty/pending/hidden/no-output sessions")
        XCTAssertEqual(candidates.filter { !$0.isRawOriginal }.count, 1)

        let exportDir = root.appendingPathComponent("export-out", isDirectory: true)
        let exp = try store.exportEventSessions(eventID: ev.id, eventName: ev.name, to: exportDir)
        XCTAssertEqual(exp.collageCount, 1)

        // Cleanup must quarantine completed orphan staging instead of deleting finished work, while removing incomplete staging.
        let incompleteStage = sessionsDir.appendingPathComponent(".staging-incomplete99", isDirectory: true)
        try fm.createDirectory(at: incompleteStage, withIntermediateDirectories: true)
        store.cleanupInterruptedStaging(eventID: ev.id)
        XCTAssertFalse(fm.fileExists(atPath: incompleteStage.path))
        let postDirs = try fm.contentsOfDirectory(atPath: sessionsDir.path)
        XCTAssertTrue(postDirs.contains(where: { $0.hasPrefix(".quarantine-") }), "Completed orphan staging should be quarantined, not deleted")
    }

    func testH11RejectsMismatchedEventIDAndMismatchedSessionDeleteTarget() throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passb-h11")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths)
        let evA = EventRecord(name: "Event A")
        let evB = EventRecord(name: "Event B")
        try store.saveEvent(evA)
        try store.saveEvent(evB)

        // Put a spoofed event.json inside folder `spoof_dir` claiming evA's ID.
        let spoofDir = paths.eventsDir.appendingPathComponent("spoof_dir", isDirectory: true)
        try FileManager.default.createDirectory(at: spoofDir, withIntermediateDirectories: true)
        let spoofedData = try JSONEncoder().encode(evA)
        try spoofedData.write(to: spoofDir.appendingPathComponent("event.json"))

        let scan = store.scanEvents()
        XCTAssertEqual(scan.events.filter { $0.id == evA.id }.count, 1, "Spoofed event directory with mismatched ID must be rejected")
        XCTAssertEqual(scan.unreadableCount, 1)

        // Session delete must refuse a SessionSummary whose directory doesn't match its eventID + id.
        let jpg = try AppTestFixtures.makeSolidJPEG()
        let sessA = try store.saveCompletedSession(event: evA, captureImages: [jpg], collageJPEG: jpg)
        let mismatchedSummary = SessionSummary(
            id: "wrong-id",
            eventID: evB.id,
            eventName: evB.name,
            createdAt: sessA.createdAt,
            status: "completed",
            captureCount: 1,
            directory: sessA.directory,
            previewImageURL: sessA.previewImageURL
        )
        XCTAssertThrowsError(try store.deleteSession(mismatchedSummary))
        XCTAssertTrue(FileManager.default.fileExists(atPath: sessA.directory.path))
    }

    func testUX11StrictShareAssetResolutionNeverSubstitutesDirectoryOrOtherAsset() throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passb-ux11")
        defer { try? FileManager.default.removeItem(at: root) }

        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Share Test")
        try store.saveEvent(ev)
        let jpg = try AppTestFixtures.makeSolidJPEG()
        let sess = try store.saveCompletedSession(event: ev, captureImages: [jpg], collageJPEG: jpg)

        // Collage exists -> returns collage URL; missing GIF -> returns nil (never directory or collage).
        XCTAssertEqual(SessionsWorkspaceView.strictShareAssetURL(for: sess, tab: .collage), sess.fullImageURL)
        XCTAssertNil(SessionsWorkspaceView.strictShareAssetURL(for: sess, tab: .gif))
        XCTAssertNil(SessionsWorkspaceView.strictShareAssetURL(for: sess, tab: .liveStrip))
        XCTAssertNil(SessionsWorkspaceView.strictShareAssetURL(for: sess, tab: .liveReel))

        // Delete collage file on disk -> even collage share URL must return nil (never directory).
        if let full = sess.fullImageURL { try? FileManager.default.removeItem(at: full) }
        if let prev = sess.previewImageURL { try? FileManager.default.removeItem(at: prev) }
        XCTAssertNil(SessionsWorkspaceView.strictShareAssetURL(for: sess, tab: .collage))
    }
}
