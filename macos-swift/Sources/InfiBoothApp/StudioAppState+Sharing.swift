import AppKit
import Foundation
import InfiBoothCore

extension StudioAppState {
    // MARK: - Google Drive Accounts & Watchlist
    public func reloadDriveAccounts(autoSelectSingleIfUnset: Bool = false) {
        driveOAuthClient = drive.loadOAuthClient()
        driveAccounts = drive.loadAccounts()
        hasLegacyDriveToken = FileManager.default.fileExists(atPath: paths.driveTokensFile.path)
        if !selectedDriveAccountID.isEmpty {
            if !driveAccounts.contains(where: { $0.id == selectedDriveAccountID }) {
                // H8: Never silently switch to another account if the selected account disappeared.
                selectedDriveAccountID = ""
            }
        } else if autoSelectSingleIfUnset && driveAccounts.count == 1 {
            selectedDriveAccountID = driveAccounts[0].id
        }
    }

    public func saveDriveOAuthClient(clientID: String, clientSecret: String) {
        let cfg = DriveOAuthClientConfig(
            clientID: clientID.trimmingCharacters(in: .whitespacesAndNewlines),
            clientSecret: clientSecret.trimmingCharacters(in: .whitespacesAndNewlines)
        )
        do {
            try drive.saveOAuthClient(cfg)
            driveOAuthClient = cfg
            driveUploadStatus = "Saved Google OAuth Client credentials."
        } catch {
            driveUploadStatus = error.localizedDescription
        }
    }

    public func importDriveOAuthClientJSON(url: URL) {
        do {
            let data = try Data(contentsOf: url)
            let cfg = try DriveOAuthClientConfig.parse(data: data)
            try drive.saveOAuthClient(cfg)
            driveOAuthClient = cfg
            driveUploadStatus = "Imported OAuth client (\(cfg.clientID.prefix(18))…)."
        } catch {
            driveUploadStatus = error.localizedDescription
        }
    }

    public func signInNewGoogleAccount() {
        guard !isSigningInDrive else { return }
        isSigningInDrive = true
        driveUploadStatus = "Waiting for Google sign-in in your browser…"
        let driveClient = drive
        Task {
            do {
                let account = try await driveClient.signInNewAccount()
                reloadDriveAccounts(autoSelectSingleIfUnset: false)
                selectedDriveAccountID = account.id
                driveUploadStatus = "Signed in as \(account.email)"
            } catch {
                driveUploadStatus = error.localizedDescription
            }
            isSigningInDrive = false
        }
    }

    public func signOutGoogleAccount(id: String) {
        let removedEmail = driveAccounts.first(where: { $0.id == id })?.email ?? "account"
        _ = try? drive.removeAccount(id: id)
        driveAccountGeneration &+= 1
        driveSubfolderIDCache.removeAll()
        watchlistRetryTask?.cancel()
        watchlistRetryTask = nil
        watchlistBackoffUntil = nil
        let wasSelected = (selectedDriveAccountID == id)
        reloadDriveAccounts(autoSelectSingleIfUnset: false)
        if wasSelected {
            selectedDriveAccountID = ""
            driveUploadStatus = driveAccounts.isEmpty
                ? "Signed out of \(removedEmail). Booth remains ready in local-only mode."
                : "Signed out of \(removedEmail). Auto-upload paused until you choose an account in Sharing."
        } else {
            driveUploadStatus = "Removed Google account \(removedEmail)."
        }
    }

    public func assignLegacyWatchFolderToActiveEvent() {
        let legacy = legacyGlobalWatchFolderPath.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !legacy.isEmpty, selectedEventID != nil else { return }
        customWatchFolderPath = legacy
        legacyGlobalWatchFolderPath = ""
        schedulePrefWrite(section: "Sharing", key: "CUSTOM_WATCH_FOLDER", value: "")
        watchlistPausedReason = nil
        driveUploadStatus = "Assigned watched folder to \"\(activeEvent?.name ?? "active event")\"."
    }

    public func clearLegacyWatchFolder() {
        legacyGlobalWatchFolderPath = ""
        schedulePrefWrite(section: "Sharing", key: "CUSTOM_WATCH_FOLDER", value: "")
        watchlistPausedReason = nil
        driveUploadStatus = "Cleared legacy watched folder. Using active Event Sessions."
    }

    public func restartWatchlistTimer() {
        watchlistTimerTask?.cancel()
        watchlistTimerTask = nil
        guard autoStartServices, driveAutoUpload && watchIntervalSeconds > 0 else { return }
        let interval = max(5, watchIntervalSeconds)
        watchlistTimerTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: UInt64(interval) * 1_000_000_000)
                if Task.isCancelled { break }
                await self?.runWatchlistScanOnce()
            }
        }
    }

    /// H6: Schedules a single cancellable backoff retry after transient failure, even in finish-only mode (`watchIntervalSeconds == 0`).
    func scheduleWatchlistRetry(delaySeconds: TimeInterval) {
        watchlistRetryTask?.cancel()
        watchlistRetryTask = nil
        guard driveAutoUpload else { return }
        let effectiveDelay = max(0.01, watchlistRetryDelayOverride ?? delaySeconds)
        let targetEventID = selectedEventID
        let targetAccountGen = driveAccountGeneration
        watchlistRetryTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(effectiveDelay * 1_000_000_000))
            guard let self, !Task.isCancelled else { return }
            guard self.driveAutoUpload,
                  self.selectedEventID == targetEventID,
                  self.driveAccountGeneration == targetAccountGen else { return }
            self.watchlistBackoffUntil = nil
            await self.runWatchlistScanOnce(isManual: false)
        }
    }

    public func enableSharingForActiveEvent() {
        setSharingEnabled(true, forActiveEvent: true)
    }

    public func setSharingEnabled(_ enabled: Bool, forActiveEvent: Bool = true) {
        guard forActiveEvent, let idx = events.firstIndex(where: { $0.id == selectedEventID }) else { return }
        events[idx].settings.shareEnabled = enabled
        if !enabled {
            latestGuestDelivery = nil
            lastUploadedShareURL = nil
        }
        let updated = events[idx]
        let storeCopy = store
        Task { [weak self] in
            let res: Result<Void, Error> = await Task.detached(priority: .utility) {
                Result { try storeCopy.saveEvent(updated) }
            }.value
            if case .failure(let err) = res {
                self?.reportError("Could not update guest sharing setting: \(err.localizedDescription)")
            }
        }
    }

    // MARK: - Event Folder Creation with Collision Check (C1)
    public func requestCreateEventFolder(allowReuseExisting: Bool = false) async {
        guard let ev = activeEvent else {
            reportError("Select or create an event before creating a Drive folder.")
            return
        }
        guard isDriveConfigured else {
            driveUploadStatus = "Sign in to Google Drive first."
            return
        }
        let startedEventID = ev.id
        let evName = ev.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "InfiBooth Event" : ev.name
        let accID = activeDriveAccount?.id
        let accGen = driveAccountGeneration
        let makePub = driveMakePublic
        let transport = driveTransport
        pendingDriveFolderCollision = nil
        driveUploadStatus = "Checking Google Drive for \"InfiBooth/\(evName)\"…"
        do {
            let root = try await transport.ensureSubfolder(named: "InfiBooth", inParentID: "root", accountID: accID)
            guard driveAccountGeneration == accGen else { return }
            let existingPage = try await transport.listFoldersPage(parentID: root.id, accountID: accID)
            guard driveAccountGeneration == accGen else { return }
            if let existing = existingPage.items.first(where: { $0.name.caseInsensitiveCompare(evName) == .orderedSame }) {
                if !allowReuseExisting {
                    // C1: Never infer permission to reuse another event's Drive folder from display name alone.
                    if selectedEventID == startedEventID {
                        pendingDriveFolderCollision = PendingDriveFolderCollision(
                            eventID: startedEventID,
                            eventName: evName,
                            existingFolder: existing
                        )
                        driveUploadStatus = "A folder named \"\(existing.name)\" already exists in Drive. Confirm reuse or create a new folder."
                    }
                    return
                }
                try await finalizeAssignedEventFolder(
                    existing,
                    forEventID: startedEventID,
                    makePublic: makePub,
                    accountID: accID,
                    accountGen: accGen,
                    transport: transport
                )
                return
            }
            let created = try await transport.createFolder(named: evName, inParentID: root.id, accountID: accID)
            try await finalizeAssignedEventFolder(
                created,
                forEventID: startedEventID,
                makePublic: makePub,
                accountID: accID,
                accountGen: accGen,
                transport: transport
            )
        } catch {
            if selectedEventID == startedEventID {
                driveUploadStatus = error.localizedDescription
                reportError("Could not create Drive folder: \(error.localizedDescription)")
            }
        }
    }

    public func confirmReuseCollidingDriveFolder() async {
        guard let collision = pendingDriveFolderCollision else { return }
        pendingDriveFolderCollision = nil
        let accID = activeDriveAccount?.id
        let accGen = driveAccountGeneration
        let makePub = driveMakePublic
        let transport = driveTransport
        do {
            try await finalizeAssignedEventFolder(
                collision.existingFolder,
                forEventID: collision.eventID,
                makePublic: makePub,
                accountID: accID,
                accountGen: accGen,
                transport: transport
            )
        } catch {
            if selectedEventID == collision.eventID {
                driveUploadStatus = error.localizedDescription
                reportError("Could not link existing Drive folder: \(error.localizedDescription)")
            }
        }
    }

    public func confirmCreateUniqueEventFolder() async {
        guard let collision = pendingDriveFolderCollision else { return }
        pendingDriveFolderCollision = nil
        let accID = activeDriveAccount?.id
        let accGen = driveAccountGeneration
        let makePub = driveMakePublic
        let transport = driveTransport
        let uniqueName = "\(collision.eventName) (\(collision.eventID.prefix(4).uppercased()))"
        do {
            let root = try await transport.ensureSubfolder(named: "InfiBooth", inParentID: "root", accountID: accID)
            guard driveAccountGeneration == accGen else { return }
            let created = try await transport.createFolder(named: uniqueName, inParentID: root.id, accountID: accID)
            try await finalizeAssignedEventFolder(
                created,
                forEventID: collision.eventID,
                makePublic: makePub,
                accountID: accID,
                accountGen: accGen,
                transport: transport
            )
        } catch {
            if selectedEventID == collision.eventID {
                driveUploadStatus = error.localizedDescription
                reportError("Could not create new Drive folder: \(error.localizedDescription)")
            }
        }
    }

    private func finalizeAssignedEventFolder(
        _ folder: DriveFolderItem,
        forEventID startedEventID: String,
        makePublic: Bool,
        accountID: String?,
        accountGen: UInt64,
        transport: any DriveTransport
    ) async throws {
        guard driveAccountGeneration == accountGen else { return }
        if makePublic {
            try await transport.grantPublicReadPermission(fileID: folder.id, accountID: accountID)
            guard driveAccountGeneration == accountGen else { return }
        }
        let folderURL = "https://drive.google.com/drive/folders/\(folder.id)"
        // H7: Guard against event switches mid-request so Client A's folder never overwrites Client B.
        if selectedEventID == startedEventID {
            driveFolderInput = folderURL
            driveUploadStatus = "Ready: InfiBooth/\(folder.name)"
        } else if let idx = events.firstIndex(where: { $0.id == startedEventID }) {
            events[idx].settings.driveFolderURL = folderURL
            let savedEv = events[idx]
            let storeCopy = store
            await Task.detached(priority: .utility) {
                try? storeCopy.saveEvent(savedEv)
            }.value
            driveUploadStatus = "Configured Drive folder for \"\(savedEv.name)\"."
        }
    }

    // MARK: - Unified Two-Phase Ledger & Upload Pipeline (H5, H6, H7, H8)
    private enum LedgerSaveError: LocalizedError {
        case writeFailed(Error)
        var errorDescription: String? {
            switch self {
            case .writeFailed(let err):
                return "Could not save upload ledger (\(err.localizedDescription)). Auto-upload paused to prevent duplicates."
            }
        }
    }

    private func persistLedger(_ ledger: [String: WatchlistLedgerEntry], forEventID eventID: String) async throws {
        if let override = watchlistLedgerSaveOverride {
            do {
                try override(ledger, eventID)
                return
            } catch {
                throw LedgerSaveError.writeFailed(error)
            }
        }
        let scannerCopy = watchlistScanner
        let result: Result<Void, Error> = await Task.detached(priority: .utility) {
            Result { try scannerCopy.saveLedger(ledger, forEventID: eventID) }
        }.value
        if case .failure(let err) = result {
            throw LedgerSaveError.writeFailed(err)
        }
    }

    private func isAccountStillValid(expectedAccountID: String?, expectedGeneration: UInt64) -> Bool {
        guard driveAccountGeneration == expectedGeneration else { return false }
        if let expectedAccountID, !expectedAccountID.isEmpty {
            return driveAccounts.contains(where: { $0.id == expectedAccountID }) && selectedDriveAccountID == expectedAccountID
        }
        return driveAccounts.isEmpty && hasLegacyDriveToken
    }

    private enum SingleUploadOutcome {
        case uploaded(entry: WatchlistLedgerEntry, sha256: String)
        case permissionRepaired(entry: WatchlistLedgerEntry, sha256: String)
        case skippedAlreadyComplete(entry: WatchlistLedgerEntry, sha256: String)
        case cancelledStaleAccount
    }

    private func uploadSingleFileWithTwoPhaseLedger(
        eventID: String,
        sessionID: String?,
        ledgerKey: String,
        fileURL: URL,
        uploadFilename: String,
        isRawOriginal: Bool,
        subfolderPath: [String],
        destinationFolderID: String,
        accountID: String?,
        accountGen: UInt64,
        folderLayout: DriveFolderLayout,
        makePublic: Bool,
        forceReupload: Bool,
        ledger: inout [String: WatchlistLedgerEntry]
    ) async throws -> SingleUploadOutcome {
        guard isAccountStillValid(expectedAccountID: accountID, expectedGeneration: accountGen) else {
            return .cancelledStaleAccount
        }
        let fileSnapshot: (Data, Double?, String) = try await Task.detached(priority: .utility) {
            let bytes = try Data(contentsOf: fileURL)
            let mtime = SessionWatchlistScanner.fileModificationTime(at: fileURL)
            let sha = SessionWatchlistScanner.dataSHA256Hex(bytes)
            return (bytes, mtime, sha)
        }.value
        guard isAccountStillValid(expectedAccountID: accountID, expectedGeneration: accountGen) else {
            return .cancelledStaleAccount
        }

        let normalizedDest = SessionWatchlistScanner.normalizedDestinationID(destinationFolderID)
        let transport = driveTransport

        if !forceReupload {
            let match = watchlistScanner.ledgerMatch(
                key: ledgerKey,
                fileURL: fileURL,
                destinationFolderID: destinationFolderID.isEmpty ? nil : destinationFolderID,
                accountID: accountID,
                folderLayout: folderLayout,
                makePublic: makePublic,
                ledger: ledger,
                precomputedSHA256: fileSnapshot.2
            )
            switch match {
            case .complete(let existing):
                publishGuestDeliveryIfCurrent(
                    eventID: eventID,
                    sessionID: sessionID,
                    fileURL: fileURL,
                    isRawOriginal: isRawOriginal,
                    revisionSHA256: fileSnapshot.2,
                    entry: existing
                )
                return .skippedAlreadyComplete(entry: existing, sha256: fileSnapshot.2)
            case .permissionPending(var existing):
                // H5: File already uploaded; retry ONLY the public permission grant on the same file ID.
                try await transport.grantPublicReadPermission(fileID: existing.driveFileID, accountID: accountID)
                existing.publicPermissionRequested = true
                existing.publicPermissionGranted = true
                ledger[ledgerKey] = existing
                try await persistLedger(ledger, forEventID: eventID)
                sessionLedgerByEventID[eventID] = ledger
                publishGuestDeliveryIfCurrent(
                    eventID: eventID,
                    sessionID: sessionID,
                    fileURL: fileURL,
                    isRawOriginal: isRawOriginal,
                    revisionSHA256: fileSnapshot.2,
                    entry: existing
                )
                return .permissionRepaired(entry: existing, sha256: fileSnapshot.2)
            case .needsUpload:
                break
            }
        }

        // Resolve optional Drive subfolder hierarchy for this event destination.
        let rootParentID = destinationFolderID.isEmpty ? "root" : destinationFolderID
        let cacheScope = "\(accountID ?? "default")|\(rootParentID)|"
        var targetFolderID = destinationFolderID
        if !subfolderPath.isEmpty {
            var currentParent = rootParentID
            var builtPath: [String] = []
            for segment in subfolderPath {
                builtPath.append(segment)
                let cacheKey = cacheScope + builtPath.joined(separator: "/")
                if let cachedID = driveSubfolderIDCache[cacheKey] {
                    currentParent = cachedID
                } else {
                    guard isAccountStillValid(expectedAccountID: accountID, expectedGeneration: accountGen) else {
                        return .cancelledStaleAccount
                    }
                    let created = try await transport.ensureSubfolder(
                        named: segment,
                        inParentID: currentParent,
                        accountID: accountID
                    )
                    driveSubfolderIDCache[cacheKey] = created.id
                    currentParent = created.id
                }
            }
            targetFolderID = currentParent
        }

        guard isAccountStillValid(expectedAccountID: accountID, expectedGeneration: accountGen) else {
            return .cancelledStaleAccount
        }
        if selectedEventID == eventID {
            driveUploadStatus = "Uploading \(uploadFilename)…"
        }

        // Phase 1: Upload bytes and persist remote fileID BEFORE requesting public link permission.
        let uploaded = try await transport.uploadFileData(
            data: fileSnapshot.0,
            filename: uploadFilename,
            folderID: targetFolderID.isEmpty ? nil : targetFolderID,
            accountID: accountID
        )
        var entry = WatchlistLedgerEntry(
            key: ledgerKey,
            fileSize: Int64(fileSnapshot.0.count),
            driveFileID: uploaded.fileID,
            shareURL: uploaded.shareURL,
            fileModTime: fileSnapshot.1,
            destinationFolderID: normalizedDest,
            contentSHA256: fileSnapshot.2,
            accountID: accountID,
            folderLayout: folderLayout.rawValue,
            publicPermissionRequested: makePublic,
            publicPermissionGranted: makePublic ? false : true
        )
        ledger[ledgerKey] = entry
        try await persistLedger(ledger, forEventID: eventID)
        sessionLedgerByEventID[eventID] = ledger

        // Phase 2: Grant public read permission if requested; if rejected, keep fileID so retry never duplicates.
        if makePublic {
            do {
                try await transport.grantPublicReadPermission(fileID: uploaded.fileID, accountID: accountID)
                entry.publicPermissionGranted = true
                ledger[ledgerKey] = entry
                try await persistLedger(ledger, forEventID: eventID)
                sessionLedgerByEventID[eventID] = ledger
            } catch {
                if selectedEventID == eventID && sessionID == (lastSavedReceipt?.sessionID ?? currentSessionID) {
                    latestGuestDelivery = nil
                    lastUploadedShareURL = nil
                }
                throw error
            }
        }

        publishGuestDeliveryIfCurrent(
            eventID: eventID,
            sessionID: sessionID,
            fileURL: fileURL,
            isRawOriginal: isRawOriginal,
            revisionSHA256: fileSnapshot.2,
            entry: entry
        )
        return .uploaded(entry: entry, sha256: fileSnapshot.2)
    }

    /// H7 / UX-04: Advertises a download link ONLY when event, session, revision hash, sharing flag, and access state all match the current guest.
    private func publishGuestDeliveryIfCurrent(
        eventID: String,
        sessionID: String?,
        fileURL: URL,
        isRawOriginal: Bool,
        revisionSHA256: String,
        entry: WatchlistLedgerEntry
    ) {
        let ext = fileURL.pathExtension.lowercased()
        guard !isRawOriginal, ext == "jpg" || ext == "jpeg" || ext == "png" else { return }
        guard let ev = activeEvent, ev.id == eventID, ev.settings.shareEnabled else { return }
        guard !isReviewingPendingSession, !isRetakePendingSave else { return }
        guard let targetSessionID = sessionID,
              let receipt = lastSavedReceipt,
              receipt.eventID == eventID,
              receipt.sessionID == targetSessionID,
              currentSessionRevisionSHA256 == revisionSHA256 else {
            return
        }
        let publicVerified = (entry.publicPermissionRequested == true)
            ? (entry.publicPermissionGranted == true)
            : false
        let delivery = LatestGuestDelivery(
            eventID: eventID,
            sessionID: targetSessionID,
            revisionSHA256: revisionSHA256,
            shareURL: entry.shareURL,
            isPublicVerified: publicVerified
        )
        latestGuestDelivery = delivery
        lastUploadedShareURL = (driveMakePublic && !publicVerified) ? nil : entry.shareURL
    }

    public func runWatchlistScanOnce(isManual: Bool = false) async {
        // H5: Claim the single upload gate BEFORE scanning so concurrent timer/manual/finish calls never overlap.
        if isUploadingToDrive {
            pendingWatchlistRescan = true
            return
        }
        if isManual {
            watchlistConsecutiveFailures = 0
            watchlistBackoffUntil = nil
            watchlistRetryTask?.cancel()
            watchlistRetryTask = nil
            watchlistPausedReason = nil
        } else if let until = watchlistBackoffUntil, Date() < until {
            return
        }
        guard let activeEv = activeEvent else { return }
        let eventID = activeEv.id

        // C1: Pause ambiguous legacy global watch folder until assigned to an event or cleared.
        let trimmedCustom = customWatchFolderPath.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmedCustom.isEmpty && !legacyGlobalWatchFolderPath.isEmpty {
            let msg = "Legacy watched folder paused until assigned to an event or cleared in Sharing."
            watchlistPausedReason = msg
            driveUploadStatus = msg
            if isManual { reportError(msg) }
            return
        }

        let customURL: URL? = trimmedCustom.isEmpty ? nil : URL(fileURLWithPath: trimmedCustom)
        if let customURL, !FileManager.default.fileExists(atPath: customURL.path) {
            let msg = "Watched folder not found: \(customURL.path). Reconnect the drive or reset to Event Sessions."
            watchlistPausedReason = msg
            driveUploadStatus = msg
            if isManual { reportError(msg) }
            return
        }

        // Snapshot full delivery scope before any async work (C1, H6, H8).
        let includeRaw = uploadOriginalsToRaw
        let folderLayout = driveFolderLayout
        let fid = resolvedDriveFolderID
        let accID = activeDriveAccount?.id
        let accGen = driveAccountGeneration
        let makePub = driveMakePublic
        let scanner = watchlistScanner

        isUploadingToDrive = true
        defer {
            isUploadingToDrive = false
            if pendingWatchlistRescan {
                pendingWatchlistRescan = false
                Task { [weak self] in
                    await self?.runWatchlistScanOnce(isManual: false)
                }
            }
        }

        let scanResult: (Result<[String: WatchlistLedgerEntry], Error>, [WatchlistCandidate]) = await Task.detached(priority: .utility) {
            let ledgerRes = scanner.loadLedgerResult(forEventID: eventID)
            let pending = scanner.pendingCandidates(
                eventID: eventID,
                customFolderURL: customURL,
                includeRawOriginals: includeRaw,
                folderLayout: folderLayout,
                destinationFolderID: fid.isEmpty ? nil : fid,
                accountID: accID,
                makePublic: makePub
            )
            return (ledgerRes, pending)
        }.value

        guard selectedEventID == eventID, driveAccountGeneration == accGen else { return }
        var ledger: [String: WatchlistLedgerEntry]
        switch scanResult.0 {
        case .success(let loaded):
            ledger = loaded
            sessionLedgerByEventID[eventID] = loaded
        case .failure(let error):
            let msg = "Upload ledger is unreadable (\(error.localizedDescription)). Auto-upload paused to prevent duplicate uploads."
            watchlistPausedReason = msg
            driveUploadStatus = msg
            reportError(msg)
            return
        }

        let pending = scanResult.1
        watchlistUploadedCount = ledger.count
        watchlistPendingCount = pending.count

        guard !pending.isEmpty else {
            watchlistPausedReason = nil
            return
        }
        guard isDriveConfigured else {
            driveUploadStatus = "\(pending.count) pending: sign in to Google Drive to upload."
            return
        }

        for item in pending {
            guard selectedEventID == eventID,
                  isAccountStillValid(expectedAccountID: accID, expectedGeneration: accGen) else {
                break
            }
            if let sid = item.sessionID { uploadingSessionIDs.insert(sid) }
            defer {
                if let sid = item.sessionID { uploadingSessionIDs.remove(sid) }
            }
            do {
                let outcome = try await uploadSingleFileWithTwoPhaseLedger(
                    eventID: eventID,
                    sessionID: item.sessionID,
                    ledgerKey: item.ledgerKey,
                    fileURL: item.fileURL,
                    uploadFilename: item.uploadFilename,
                    isRawOriginal: item.isRawOriginal,
                    subfolderPath: item.subfolderPath,
                    destinationFolderID: fid,
                    accountID: accID,
                    accountGen: accGen,
                    folderLayout: folderLayout,
                    makePublic: makePub,
                    forceReupload: false,
                    ledger: &ledger
                )
                if case .cancelledStaleAccount = outcome { break }
                watchlistConsecutiveFailures = 0
                watchlistBackoffUntil = nil
                watchlistPausedReason = nil
                guard selectedEventID == eventID else { break }
                watchlistUploadedCount = ledger.count
                watchlistPendingCount = max(0, watchlistPendingCount - 1)
                let prefix = item.subfolderPath.isEmpty ? "" : "[\(item.subfolderPath.joined(separator: "/"))/] "
                switch outcome {
                case .permissionRepaired:
                    watchlistLogs.insert("\(prefix)Fixed public link for \(item.uploadFilename)", at: 0)
                case .uploaded:
                    watchlistLogs.insert("\(prefix)Uploaded \(item.uploadFilename)", at: 0)
                case .skippedAlreadyComplete, .cancelledStaleAccount:
                    break
                }
                if watchlistLogs.count > 25 { watchlistLogs.removeLast() }
            } catch let ledgerErr as LedgerSaveError {
                watchlistPausedReason = ledgerErr.localizedDescription
                if selectedEventID == eventID {
                    driveUploadStatus = ledgerErr.localizedDescription
                    reportError(ledgerErr.localizedDescription)
                }
                break
            } catch {
                let nsErr = error as NSError
                if nsErr.code == 404 {
                    // H6: Evict stale cached Drive subfolder IDs so the next scan recreates/rediscovers them.
                    driveSubfolderIDCache.removeAll()
                }
                watchlistConsecutiveFailures += 1
                let baseDelay = min(60.0, 10.0 * Double(1 << min(3, watchlistConsecutiveFailures - 1)))
                let effectiveDelay = max(0.01, watchlistRetryDelayOverride ?? baseDelay)
                watchlistBackoffUntil = Date().addingTimeInterval(effectiveDelay)
                if selectedEventID == eventID {
                    driveUploadStatus = "Upload error: \(error.localizedDescription)"
                    watchlistLogs.insert("Failed \(item.uploadFilename): \(error.localizedDescription)", at: 0)
                    if isManual {
                        reportError("Drive sync failed: \(error.localizedDescription)")
                    }
                    // H6: Automatically retry transient errors even in finish-only mode (`watchIntervalSeconds == 0`).
                    if driveAutoUpload && isAccountStillValid(expectedAccountID: accID, expectedGeneration: accGen) {
                        scheduleWatchlistRetry(delaySeconds: effectiveDelay)
                    }
                }
                break
            }
        }
        if selectedEventID == eventID && watchlistPendingCount == 0 && watchlistPausedReason == nil {
            driveUploadStatus = "All \(watchlistUploadedCount) files synced to Google Drive."
        }
    }

    public func uploadSessionToDrive(_ session: SessionSummary, forceReupload: Bool = false) {
        Task { @MainActor [weak self] in
            _ = await self?.uploadSessionToDriveAsync(session, forceReupload: forceReupload)
        }
    }

    @discardableResult
    public func uploadSessionToDriveAsync(_ session: SessionSummary, forceReupload: Bool = false) async -> Bool {
        guard !isUploadingToDrive else {
            pendingWatchlistRescan = true
            return false
        }
        guard isDriveConfigured else {
            driveUploadStatus = "Sign in to Google Drive in Sharing first."
            return false
        }
        guard let imgURL = session.fullImageURL ?? session.previewImageURL else {
            driveUploadStatus = "No session image found to upload."
            return false
        }
        // C1: Always resolve the target Drive folder from the session's own event, never the active booth event.
        let targetEvent = events.first(where: { $0.id == session.eventID })
        let targetFolderID: String
        if session.eventID == selectedEventID {
            targetFolderID = resolvedDriveFolderID
        } else {
            let rawEventFolder = targetEvent?.settings.driveFolderURL ?? ""
            let parsed = GoogleDriveClient.extractFolderID(from: rawEventFolder)
            guard !parsed.isEmpty else {
                let msg = "Set a Google Drive folder for \"\(session.eventName)\" before uploading its archived sessions."
                driveUploadStatus = msg
                reportError(msg)
                return false
            }
            targetFolderID = parsed
        }

        let accID = activeDriveAccount?.id
        let accGen = driveAccountGeneration
        let makePub = driveMakePublic
        let folderLayout = driveFolderLayout
        let sessionEventID = session.eventID
        let scanner = watchlistScanner
        let sessionTag = "session_\(session.id.prefix(8))"
        let finalSubfolder: [String] = (folderLayout == .perSessionAll) ? [sessionTag] : []
        let mvPrefix = session.hasMotionPhoto ? "MVIMG_" : ""
        let uploadFilename = (folderLayout == .perSessionAll)
            ? "\(mvPrefix)\(imgURL.lastPathComponent)"
            : "\(mvPrefix)\(sessionTag)_\(imgURL.lastPathComponent)"
        let ledgerKey = "\(session.id)/outputs/\(imgURL.lastPathComponent)"

        isUploadingToDrive = true
        uploadingSessionIDs.insert(session.id)
        driveUploadStatus = "Uploading \(session.id.prefix(4).uppercased())…"
        defer {
            uploadingSessionIDs.remove(session.id)
            isUploadingToDrive = false
            // H6: Drain queued rescans after manual upload completes just like Watchlist scans.
            if pendingWatchlistRescan {
                pendingWatchlistRescan = false
                Task { [weak self] in
                    await self?.runWatchlistScanOnce(isManual: false)
                }
            }
        }

        let ledgerRes = await Task.detached(priority: .utility) {
            scanner.loadLedgerResult(forEventID: sessionEventID)
        }.value
        var ledger: [String: WatchlistLedgerEntry]
        switch ledgerRes {
        case .success(let loaded):
            ledger = loaded
        case .failure(let error):
            let msg = "Upload ledger for \"\(session.eventName)\" is unreadable (\(error.localizedDescription))."
            driveUploadStatus = msg
            reportError(msg)
            return false
        }

        do {
            let outcome = try await uploadSingleFileWithTwoPhaseLedger(
                eventID: sessionEventID,
                sessionID: session.id,
                ledgerKey: ledgerKey,
                fileURL: imgURL,
                uploadFilename: uploadFilename,
                isRawOriginal: false,
                subfolderPath: finalSubfolder,
                destinationFolderID: targetFolderID,
                accountID: accID,
                accountGen: accGen,
                folderLayout: folderLayout,
                makePublic: makePub,
                forceReupload: forceReupload,
                ledger: &ledger
            )
            if case .cancelledStaleAccount = outcome { return false }
            watchlistConsecutiveFailures = 0
            watchlistBackoffUntil = nil
            driveUploadStatus = "Uploaded \(session.id.prefix(4).uppercased()) to Google Drive."
            statusMessage = "Uploaded session \(session.id.prefix(4).uppercased()) to Google Drive"
            return true
        } catch {
            driveUploadStatus = error.localizedDescription
            reportError("Upload failed: \(error.localizedDescription)")
            return false
        }
    }

    // MARK: - Unified Delivery Status for Sessions / Sharing / Capture (UX-10)
    public func sessionDeliveryStatus(for session: SessionSummary) -> SessionDeliveryStatus {
        if uploadingSessionIDs.contains(session.id) {
            return .uploading
        }
        guard let imgURL = session.fullImageURL ?? session.previewImageURL,
              FileManager.default.fileExists(atPath: imgURL.path) else {
            return .localOnly
        }
        let ledgerKey = "\(session.id)/outputs/\(imgURL.lastPathComponent)"
        let ledger = sessionLedgerByEventID[session.eventID] ?? [:]
        let targetEvent = events.first(where: { $0.id == session.eventID })
        let destID: String? = (session.eventID == selectedEventID)
            ? (resolvedDriveFolderID.isEmpty ? nil : resolvedDriveFolderID)
            : {
                let id = GoogleDriveClient.extractFolderID(from: targetEvent?.settings.driveFolderURL ?? "")
                return id.isEmpty ? nil : id
            }()

        let match = watchlistScanner.ledgerMatch(
            key: ledgerKey,
            fileURL: imgURL,
            destinationFolderID: destID,
            accountID: activeDriveAccount?.id,
            folderLayout: driveFolderLayout,
            makePublic: driveMakePublic,
            ledger: ledger
        )
        switch match {
        case .complete(let entry):
            let publicOK = (entry.publicPermissionRequested == true)
                ? (entry.publicPermissionGranted == true)
                : false
            return .uploaded(shareURL: entry.shareURL, isPublicVerified: publicOK)
        case .permissionPending(let entry):
            return .permissionPending(driveFileID: entry.driveFileID, shareURL: entry.shareURL)
        case .needsUpload:
            return isDriveConfigured ? .needsUpload : .localOnly
        }
    }
}
