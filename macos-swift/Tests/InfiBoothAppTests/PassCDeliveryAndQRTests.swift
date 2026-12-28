import AppKit
import CoreImage
import Foundation
import InfiBoothCore
import XCTest
@testable import InfiBoothApp

final class FakeDriveTransport: DriveTransport, @unchecked Sendable {
    struct RecordedUpload: Equatable, Sendable {
        let filename: String
        let folderID: String?
        let accountID: String?
        let byteCount: Int
        let fileID: String
    }

    private let lock = NSLock()
    var foldersByParent: [String: [DriveFolderItem]] = [:]
    var truncatedParents: Set<String> = []
    var uploads: [RecordedUpload] = []
    var permissionGrants: [(fileID: String, accountID: String?)] = []
    var failNextUploadCount: Int = 0
    var failNextPermissionCount: Int = 0
    var uploadDelayNs: UInt64 = 0
    var onBeforeUpload: (@Sendable () -> Void)? = nil
    private var nextID: Int = 1

    func listFoldersPage(parentID: String, accountID: String?) async throws -> DriveFolderListResult {
        lock.withLock {
            let items = foldersByParent[parentID] ?? []
            let trunc = truncatedParents.contains(parentID)
            return DriveFolderListResult(items: items, isTruncated: trunc)
        }
    }

    func ensureSubfolder(named name: String, inParentID parentID: String, accountID: String?) async throws -> DriveFolderItem {
        lock.withLock {
            let existing = foldersByParent[parentID] ?? []
            if let found = existing.first(where: { $0.name.caseInsensitiveCompare(name) == .orderedSame }) {
                return found
            }
            let item = DriveFolderItem(id: "fld-\(nextID)", name: name)
            nextID += 1
            foldersByParent[parentID, default: []].append(item)
            return item
        }
    }

    func createFolder(named name: String, inParentID parentID: String, accountID: String?) async throws -> DriveFolderItem {
        lock.withLock {
            let item = DriveFolderItem(id: "fld-\(nextID)", name: name)
            nextID += 1
            foldersByParent[parentID, default: []].append(item)
            return item
        }
    }

    func uploadFileData(data: Data, filename: String, folderID: String?, accountID: String?) async throws -> GoogleDriveUploadResult {
        let (delay, hook) = lock.withLock { (uploadDelayNs, onBeforeUpload) }
        hook?()
        if delay > 0 {
            try? await Task.sleep(nanoseconds: delay)
        }
        return try lock.withLock {
            if failNextUploadCount > 0 {
                failNextUploadCount -= 1
                throw NSError(domain: "FakeDrive", code: 503, userInfo: [NSLocalizedDescriptionKey: "Simulated offline error"])
            }
            let fileID = "drv-file-\(nextID)"
            nextID += 1
            uploads.append(RecordedUpload(filename: filename, folderID: folderID, accountID: accountID, byteCount: data.count, fileID: fileID))
            return GoogleDriveUploadResult(fileID: fileID, shareURL: "https://fake.drive.test/file/d/\(fileID)/view")
        }
    }

    func grantPublicReadPermission(fileID: String, accountID: String?) async throws {
        try lock.withLock {
            if failNextPermissionCount > 0 {
                failNextPermissionCount -= 1
                throw NSError(domain: "FakeDrive", code: 403, userInfo: [NSLocalizedDescriptionKey: "Public link permission denied (HTTP 403)"])
            }
            permissionGrants.append((fileID: fileID, accountID: accountID))
        }
    }

    func snapshotUploads() -> [RecordedUpload] {
        lock.withLock { uploads }
    }

    func snapshotPermissions() -> [(fileID: String, accountID: String?)] {
        lock.withLock { permissionGrants }
    }
}

@MainActor
final class PassCDeliveryAndQRTests: XCTestCase {
    private static func decodeQRPayload(from image: NSImage) -> String? {
        guard let tiff = image.tiffRepresentation,
              let ci = CIImage(data: tiff) else { return nil }
        let detector = CIDetector(ofType: CIDetectorTypeQRCode, context: nil, options: [CIDetectorAccuracy: CIDetectorAccuracyHigh])
        let features = detector?.features(in: ci) as? [CIQRCodeFeature] ?? []
        return features.first?.messageString
    }

    // C1 + UX-12: Per-event custom watch folder isolation, duplicate clearing, legacy global pause, and folder collision confirmation.
    func testC1PerEventWatchFolderIsolationLegacyPauseAndFolderCollision() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passc-c1")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let eventA = EventRecord(
            name: "Acme Gala",
            settings: EventSettings(driveFolderURL: "https://drive.google.com/drive/folders/FOLDER_A")
        )
        let eventB = EventRecord(
            name: "Acme Gala", // Same display name, different ID
            settings: EventSettings(driveFolderURL: "https://drive.google.com/drive/folders/FOLDER_B")
        )
        try store.saveEvent(eventA)
        try store.saveEvent(eventB)

        let watchA = root.appendingPathComponent("watch-alpha", isDirectory: true)
        try FileManager.default.createDirectory(at: watchA, withIntermediateDirectories: true)
        try AppTestFixtures.makeSolidJPEG(r: 0.9, g: 0.1, b: 0.1).write(to: watchA.appendingPathComponent("alpha-secret.jpg"))

        let drive = GoogleDriveClient(paths: paths)
        let acc = DriveAccount(id: "acc-1", email: "studio@test.local", displayName: "Studio", accessToken: "tok", refreshToken: "ref", expiresAt: Date().addingTimeInterval(3600))
        try drive.saveAccounts([acc])

        let fake = FakeDriveTransport()
        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.driveTransport = fake
        state.selectedDriveAccountID = acc.id

        state.enterEvent(eventA, openTab: .sharing)
        state.customWatchFolderPath = watchA.path
        state.flushPendingPreferences()

        // Duplicating Event A clears both driveFolderURL and customWatchFolderPath
        let duplicated = try store.duplicateEvent(try XCTUnwrap(state.activeEvent))
        XCTAssertNil(duplicated.settings.driveFolderURL)
        XCTAssertNil(duplicated.settings.customWatchFolderPath)

        // Switching to Event B (same display name!) must NOT inherit Event A's custom watch folder
        state.enterEvent(eventB, openTab: .sharing)
        XCTAssertTrue(state.customWatchFolderPath.isEmpty)
        await state.runWatchlistScanOnce(isManual: true)
        XCTAssertTrue(fake.snapshotUploads().isEmpty, "Event B must never upload files from Event A's watch folder")

        // Cold launch with a legacy global CUSTOM_WATCH_FOLDER pauses auto-upload until assigned or cleared
        let prefs = StudioPreferencesStore(paths: paths)
        prefs.writeValue(section: "Sharing", key: "CUSTOM_WATCH_FOLDER", value: watchA.path)
        let coldState = StudioAppState(paths: paths, autoStartServices: false)
        coldState.driveTransport = fake
        coldState.selectedDriveAccountID = acc.id
        coldState.enterEvent(eventB, openTab: .sharing)
        await coldState.runWatchlistScanOnce(isManual: true)
        XCTAssertNotNil(coldState.watchlistPausedReason)
        XCTAssertTrue(fake.snapshotUploads().isEmpty, "Legacy global watch folder must pause rather than upload to Event B")

        // Drive folder name collision requires explicit operator confirmation
        let infiRoot = try await fake.ensureSubfolder(named: "InfiBooth", inParentID: "root", accountID: acc.id)
        let existingGala = try await fake.createFolder(named: "Acme Gala", inParentID: infiRoot.id, accountID: acc.id)
        await coldState.requestCreateEventFolder(allowReuseExisting: false)
        XCTAssertEqual(coldState.pendingDriveFolderCollision?.existingFolder.id, existingGala.id)
        XCTAssertEqual(coldState.resolvedDriveFolderID, "FOLDER_B", "Must not overwrite Event B's destination without confirmation")

        await coldState.confirmCreateUniqueEventFolder()
        XCTAssertNil(coldState.pendingDriveFolderCollision)
        XCTAssertNotEqual(coldState.resolvedDriveFolderID, existingGala.id)
        XCTAssertNotEqual(coldState.resolvedDriveFolderID, "FOLDER_B")
    }

    // H5 + UX-10: Destination normalization (both ways), 200ms equal-size rewrite, two-phase permission retry (zero duplicates), and ledger write failure pause.
    func testH5TwoPhaseLedgerPermissionRetryNoDuplicateAndFailedLedgerPauses() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passc-h5")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(
            name: "Hash Event",
            settings: EventSettings(driveFolderURL: "https://drive.google.com/drive/folders/folder-A")
        )
        try store.saveEvent(ev)
        let bytesA = Data(repeating: 0xAA, count: 2048)
        let bytesB = Data(repeating: 0xBB, count: 2048)
        let saved = try store.saveCompletedSession(event: ev, captureImages: [bytesA], collageJPEG: bytesA)
        let collageURL = try XCTUnwrap(saved.fullImageURL)
        let scanner = SessionWatchlistScanner(paths: paths)

        // 1. Both root <-> explicit folder directions and 200ms equal-size rewrite re-enqueue
        let initial = scanner.pendingCandidates(eventID: ev.id, destinationFolderID: "folder-A")
        XCTAssertEqual(initial.count, 1)
        let mtime1 = SessionWatchlistScanner.fileModificationTime(at: collageURL)

        try scanner.saveLedger([
            initial[0].ledgerKey: WatchlistLedgerEntry(
                key: initial[0].ledgerKey,
                fileSize: Int64(bytesA.count),
                driveFileID: "drv-a",
                shareURL: "https://example.com/a",
                fileModTime: mtime1,
                destinationFolderID: "folder-A",
                contentSHA256: SessionWatchlistScanner.dataSHA256Hex(bytesA)
            )
        ], forEventID: ev.id)
        XCTAssertEqual(scanner.pendingCandidates(eventID: ev.id, destinationFolderID: nil).count, 1)

        try scanner.saveLedger([
            initial[0].ledgerKey: WatchlistLedgerEntry(
                key: initial[0].ledgerKey,
                fileSize: Int64(bytesA.count),
                driveFileID: "drv-root",
                shareURL: "https://example.com/root",
                fileModTime: mtime1,
                destinationFolderID: "root",
                contentSHA256: SessionWatchlistScanner.dataSHA256Hex(bytesA)
            )
        ], forEventID: ev.id)
        XCTAssertEqual(scanner.pendingCandidates(eventID: ev.id, destinationFolderID: "folder-A").count, 1)

        try scanner.saveLedger([
            initial[0].ledgerKey: WatchlistLedgerEntry(
                key: initial[0].ledgerKey,
                fileSize: Int64(bytesA.count),
                driveFileID: "drv-same",
                shareURL: "https://example.com/same",
                fileModTime: mtime1,
                destinationFolderID: "folder-A",
                contentSHA256: SessionWatchlistScanner.dataSHA256Hex(bytesA)
            )
        ], forEventID: ev.id)
        try bytesB.write(to: collageURL, options: .atomic)
        let plus200ms = Date(timeIntervalSince1970: (mtime1 ?? Date().timeIntervalSince1970) + 0.2)
        try FileManager.default.setAttributes([.modificationDate: plus200ms], ofItemAtPath: collageURL.path)
        XCTAssertEqual(scanner.pendingCandidates(eventID: ev.id, destinationFolderID: "folder-A").count, 1)

        // Reset clean ledger for two-phase permission retry check
        try FileManager.default.removeItem(at: scanner.ledgerURL(forEventID: ev.id))
        let drive = GoogleDriveClient(paths: paths)
        let acc = DriveAccount(id: "acc-1", email: "studio@test.local", displayName: "Studio", accessToken: "tok", refreshToken: "ref", expiresAt: Date().addingTimeInterval(3600))
        try drive.saveAccounts([acc])

        let fake = FakeDriveTransport()
        fake.failNextPermissionCount = 1

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.driveTransport = fake
        state.selectedDriveAccountID = acc.id
        state.driveMakePublic = true
        state.enterEvent(ev, openTab: .sharing)

        // First scan: uploads bytes once, fails permission grant (HTTP 403), retains driveFileID in ledger
        await state.runWatchlistScanOnce(isManual: true)
        XCTAssertEqual(fake.snapshotUploads().count, 1)
        XCTAssertEqual(fake.snapshotPermissions().count, 0)
        let uploadedFileID = try XCTUnwrap(fake.snapshotUploads().first?.fileID)
        if case .permissionPending(let pendingID, _) = state.sessionDeliveryStatus(for: saved) {
            XCTAssertEqual(pendingID, uploadedFileID)
        } else {
            XCTFail("Expected .permissionPending after 403 permission failure")
        }

        // Retry scan: grants permission on SAME fileID without uploading a duplicate!
        await state.runWatchlistScanOnce(isManual: true)
        XCTAssertEqual(fake.snapshotUploads().count, 1, "Permission retry must NOT upload a duplicate Drive file")
        XCTAssertEqual(fake.snapshotPermissions().count, 1)
        XCTAssertEqual(fake.snapshotPermissions().first?.fileID, uploadedFileID)
        if case .uploaded(_, let isPublicVerified) = state.sessionDeliveryStatus(for: saved) {
            XCTAssertTrue(isPublicVerified)
        } else {
            XCTFail("Expected .uploaded with verified public access after permission repair")
        }

        // Failed ledger write must pause auto-upload and surface error
        let saved2 = try store.saveCompletedSession(event: ev, captureImages: [bytesA], collageJPEG: bytesA)
        XCTAssertNotNil(saved2.fullImageURL)
        state.watchlistLedgerSaveOverride = { _, _ in
            throw NSError(domain: "DiskFull", code: 28, userInfo: [NSLocalizedDescriptionKey: "No space left on device"])
        }
        await state.runWatchlistScanOnce(isManual: true)
        XCTAssertNotNil(state.watchlistPausedReason)
    }

    // H6: Finish-only mode recovers automatically after transient offline failure without another shutter; manual upload drains queued rescan.
    func testH6FinishOnlyOfflineBackoffRecoveryAndManualRescanDrain() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passc-h6")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(
            name: "Offline Recovery",
            settings: EventSettings(driveFolderURL: "https://drive.google.com/drive/folders/FOLDER_OFFLINE")
        )
        try store.saveEvent(ev)
        let jpg = try AppTestFixtures.makeSolidJPEG(r: 0.2, g: 0.7, b: 0.4)
        let saved = try store.saveCompletedSession(event: ev, captureImages: [jpg], collageJPEG: jpg)

        let drive = GoogleDriveClient(paths: paths)
        let acc = DriveAccount(id: "acc-1", email: "studio@test.local", displayName: "Studio", accessToken: "tok", refreshToken: "ref", expiresAt: Date().addingTimeInterval(3600))
        try drive.saveAccounts([acc])

        let fake = FakeDriveTransport()
        fake.failNextUploadCount = 1

        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.driveTransport = fake
        state.selectedDriveAccountID = acc.id
        state.driveAutoUpload = true
        state.watchIntervalSeconds = 0 // Finish-only mode!
        state.watchlistRetryDelayOverride = 0.04
        state.enterEvent(ev, openTab: .capture)

        // Initial scan hits simulated offline error -> schedules finish-only retry -> recovers automatically!
        await state.runWatchlistScanOnce(isManual: false)
        XCTAssertEqual(fake.snapshotUploads().count, 0)

        let recovered = await AppTestFixtures.waitUntil(timeout: 2.0) {
            fake.snapshotUploads().count == 1 && state.watchlistPendingCount == 0
        }
        XCTAssertTrue(recovered, "Finish-only mode must recover automatically after transient offline error without another shutter")
        XCTAssertEqual(fake.snapshotUploads().first?.folderID, "FOLDER_OFFLINE")

        // Queued rescan while manual upload is in flight must drain automatically after manual upload completes
        let saved2 = try store.saveCompletedSession(event: ev, captureImages: [jpg], collageJPEG: jpg)
        fake.uploadDelayNs = 50_000_000
        let manualTask = Task {
            await state.uploadSessionToDriveAsync(saved, forceReupload: true)
        }
        try? await Task.sleep(nanoseconds: 15_000_000)
        await state.runWatchlistScanOnce(isManual: false) // Queues pendingWatchlistRescan
        _ = await manualTask.value

        let drained = await AppTestFixtures.waitUntil(timeout: 2.0) {
            if case .uploaded = state.sessionDeliveryStatus(for: saved2) { return true }
            return false
        }
        XCTAssertTrue(drained, "Queued watchlist rescan must drain after manual upload finishes")
    }

    // H7 + UX-04: Latest Photo QR strictly binds to current guest's (event, session, revision), never falls back, and decodes to exact URL.
    func testH7AndUX04StrictLatestPhotoQRNoFallbackAndDecodedQRMatchesExactGuest() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passc-h7")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(
            name: "QR Strict Event",
            settings: EventSettings(filters: false, shareEnabled: true, driveFolderURL: "https://drive.google.com/drive/folders/ALBUM_FOLDER", generateGIF: false, beautyFilters: false)
        )
        try store.saveEvent(ev)
        let frameURL = store.templatesDir(forEventID: ev.id).appendingPathComponent("one-shot.json")
        try FileManager.default.createDirectory(at: frameURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        try AppTestFixtures.makeFrame(name: "One Shot", slots: 1).save(to: frameURL)

        let drive = GoogleDriveClient(paths: paths)
        let acc = DriveAccount(id: "acc-1", email: "studio@test.local", displayName: "Studio", accessToken: "tok", refreshToken: "ref", expiresAt: Date().addingTimeInterval(3600))
        try drive.saveAccounts([acc])

        let fake = FakeDriveTransport()
        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.driveTransport = fake
        state.selectedDriveAccountID = acc.id
        state.driveMakePublic = true
        state.cameraAvailableOverride = true
        state.countdownTickNanoseconds = 1_000_000

        state.enterEvent(ev, openTab: .capture)
        let ready = await AppTestFixtures.waitUntil { state.isTemplateReadyForActiveEvent }
        XCTAssertTrue(ready)

        // Before any upload, Latest Photo QR MUST be nil (never falls back to Event Album folder URL!)
        XCTAssertEqual(state.resolvedDriveFolderURL, "https://drive.google.com/drive/folders/ALBUM_FOLDER")
        XCTAssertNil(state.latestPhotoQRURL)

        // Guest A shoots & saves; upload is delayed while operator starts Next Guest (Guest B)
        let jpgA = try AppTestFixtures.makeSolidJPEG(r: 0.9, g: 0.2, b: 0.2)
        state.shutterOverride = { _ in jpgA }
        state.startCaptureSequence()
        let savedA = await AppTestFixtures.waitUntil { state.lastSavedReceipt != nil }
        XCTAssertTrue(savedA)
        let receiptA = try XCTUnwrap(state.lastSavedReceipt)

        fake.uploadDelayNs = 80_000_000
        let uploadATask = Task { await state.runWatchlistScanOnce(isManual: true) }
        try? await Task.sleep(nanoseconds: 20_000_000)

        // Operator advances to Guest B before Guest A's upload returns
        state.startNextGuest()
        XCTAssertNil(state.lastSavedReceipt)
        await uploadATask.value

        // Guest A's late upload must update Guest A's ledger ONLY and NEVER show Guest A's QR for Guest B!
        XCTAssertNil(state.latestPhotoQRURL, "Guest A's late upload must never appear as Guest B's Latest Photo QR")
        XCTAssertEqual(fake.snapshotUploads().count, 1)

        // Guest B shoots, saves, and uploads -> QR matches Guest B's exact fake Drive URL
        fake.uploadDelayNs = 0
        let jpgB = try AppTestFixtures.makeSolidJPEG(r: 0.2, g: 0.3, b: 0.9)
        state.shutterOverride = { _ in jpgB }
        state.startCaptureSequence()
        let savedB = await AppTestFixtures.waitUntil {
            state.lastSavedReceipt != nil && state.lastSavedReceipt?.sessionID != receiptA.sessionID
        }
        XCTAssertTrue(savedB)
        await state.runWatchlistScanOnce(isManual: true)

        let guestBURL = try XCTUnwrap(state.latestPhotoQRURL)
        let guestBUpload = try XCTUnwrap(fake.snapshotUploads().last)
        XCTAssertEqual(guestBURL, "https://fake.drive.test/file/d/\(guestBUpload.fileID)/view")

        // Decode actual rendered QR bitmap and confirm exact payload match
        let qrImg = try XCTUnwrap(CollageRenderer.qrCodeImage(for: guestBURL, size: 320))
        XCTAssertEqual(Self.decodeQRPayload(from: qrImg), guestBURL)

        // Disabling event sharing immediately hides Guest B's QR
        state.setSharingEnabled(false, forActiveEvent: true)
        XCTAssertNil(state.latestPhotoQRURL)
    }

    // H8: Signing out the active account when another account exists pauses delivery and never silently switches accounts.
    func testH8SignOutPausesDeliveryAndNeverSwitchesAccount() async throws {
        let (root, paths) = try AppTestFixtures.makeIsolatedPaths(prefix: "passc-h8")
        defer { try? FileManager.default.removeItem(at: root) }
        let store = EventAndSessionStore(paths: paths)
        let ev = EventRecord(name: "Account Isolation")
        try store.saveEvent(ev)
        let jpg = try AppTestFixtures.makeSolidJPEG()
        _ = try store.saveCompletedSession(event: ev, captureImages: [jpg], collageJPEG: jpg)

        let drive = GoogleDriveClient(paths: paths)
        let accA = DriveAccount(id: "acc-a", email: "a@studio.test", displayName: "Studio A", accessToken: "tA", refreshToken: "rA", expiresAt: Date().addingTimeInterval(3600))
        let accB = DriveAccount(id: "acc-b", email: "b@client.test", displayName: "Client B", accessToken: "tB", refreshToken: "rB", expiresAt: Date().addingTimeInterval(3600))
        try drive.saveAccounts([accA, accB])

        let fake = FakeDriveTransport()
        let state = StudioAppState(paths: paths, autoStartServices: false)
        state.driveTransport = fake
        state.selectedDriveAccountID = accA.id
        state.enterEvent(ev, openTab: .sharing)
        XCTAssertEqual(state.activeDriveAccount?.id, accA.id)

        state.signOutGoogleAccount(id: accA.id)
        XCTAssertNil(state.activeDriveAccount)
        XCTAssertFalse(state.isDriveConfigured)

        // Running Watchlist scan must NOT upload using Account B
        await state.runWatchlistScanOnce(isManual: true)
        XCTAssertTrue(fake.snapshotUploads().isEmpty, "Signed-out account must pause uploads instead of falling back to Account B")
    }
}
