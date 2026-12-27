import AppKit
import Foundation
import InfiBoothCore

extension StudioAppState {
    // MARK: - Google Drive Accounts & Watchlist
    public func reloadDriveAccounts() {
        driveOAuthClient = drive.loadOAuthClient()
        driveAccounts = drive.loadAccounts()
        hasLegacyDriveToken = FileManager.default.fileExists(atPath: paths.driveTokensFile.path)
        if selectedDriveAccountID.isEmpty || !driveAccounts.contains(where: { $0.id == selectedDriveAccountID }) {
            selectedDriveAccountID = driveAccounts.first?.id ?? ""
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
                reloadDriveAccounts()
                selectedDriveAccountID = account.id
                driveUploadStatus = "Signed in as \(account.email)"
            } catch {
                driveUploadStatus = error.localizedDescription
            }
            isSigningInDrive = false
        }
    }

    public func signOutGoogleAccount(id: String) {
        _ = try? drive.removeAccount(id: id)
        driveSubfolderIDCache.removeAll()
        reloadDriveAccounts()
        driveUploadStatus = "Removed Google account."
    }

    public func restartWatchlistTimer() {
        watchlistTimerTask?.cancel()
        watchlistTimerTask = nil
        guard driveAutoUpload && watchIntervalSeconds > 0 else { return }
        let interval = max(5, watchIntervalSeconds)
        watchlistTimerTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: UInt64(interval) * 1_000_000_000)
                if Task.isCancelled { break }
                await self?.runWatchlistScanOnce()
            }
        }
    }

    public func enableSharingForActiveEvent() {
        guard let idx = events.firstIndex(where: { $0.id == selectedEventID }) else { return }
        events[idx].settings.shareEnabled = true
        let updated = events[idx]
        let storeCopy = store
        Task { [weak self] in
            let res: Result<Void, Error> = await Task.detached(priority: .utility) {
                Result { try storeCopy.saveEvent(updated) }
            }.value
            if case .failure(let err) = res {
                self?.reportError("Could not enable guest sharing: \(err.localizedDescription)")
            }
        }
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
        } else if let until = watchlistBackoffUntil, Date() < until {
            return
        }
        guard let eventID = selectedEventID else { return }
        let trimmedCustom = customWatchFolderPath.trimmingCharacters(in: .whitespacesAndNewlines)
        let customURL: URL? = trimmedCustom.isEmpty ? nil : URL(fileURLWithPath: trimmedCustom)
        if let customURL, !FileManager.default.fileExists(atPath: customURL.path) {
            let msg = "Watched folder not found: \(customURL.path). Reconnect the drive or reset to Event Sessions."
            driveUploadStatus = msg
            if isManual { reportError(msg) }
            return
        }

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

        let includeRaw = uploadOriginalsToRaw
        let folderLayout = driveFolderLayout
        let fid = resolvedDriveFolderID
        let scanner = watchlistScanner

        let scanResult: (Result<[String: WatchlistLedgerEntry], Error>, [WatchlistCandidate]) = await Task.detached(priority: .utility) {
            let ledgerRes = scanner.loadLedgerResult(forEventID: eventID)
            let pending = scanner.pendingCandidates(
                eventID: eventID,
                customFolderURL: customURL,
                includeRawOriginals: includeRaw,
                folderLayout: folderLayout,
                destinationFolderID: fid.isEmpty ? nil : fid
            )
            return (ledgerRes, pending)
        }.value

        guard selectedEventID == eventID else { return }
        var ledger: [String: WatchlistLedgerEntry]
        switch scanResult.0 {
        case .success(let loaded):
            ledger = loaded
        case .failure(let error):
            let msg = "Upload ledger is unreadable (\(error.localizedDescription)). Auto-upload paused to prevent duplicate uploads."
            driveUploadStatus = msg
            reportError(msg)
            return
        }

        let pending = scanResult.1
        watchlistUploadedCount = ledger.count
        watchlistPendingCount = pending.count

        guard !pending.isEmpty else { return }
        guard isDriveConfigured else {
            driveUploadStatus = "\(pending.count) pending: sign in to Google Drive to upload."
            return
        }

        let accID = activeDriveAccount?.id
        let makePub = driveMakePublic
        let driveClient = drive
        let rootParentID = fid.isEmpty ? "root" : fid
        let cacheScope = "\(accID ?? "default")|\(rootParentID)|"

        for item in pending {
            guard selectedEventID == eventID else { break }
            do {
                var targetFolderID = fid
                if !item.subfolderPath.isEmpty {
                    var currentParent = rootParentID
                    var builtPath: [String] = []
                    for segment in item.subfolderPath {
                        builtPath.append(segment)
                        let key = cacheScope + builtPath.joined(separator: "/")
                        if let cachedID = driveSubfolderIDCache[key] {
                            currentParent = cachedID
                        } else {
                            let created = try await driveClient.ensureSubfolder(
                                named: segment,
                                inParentID: currentParent,
                                accountID: accID
                            )
                            driveSubfolderIDCache[key] = created.id
                            currentParent = created.id
                        }
                    }
                    targetFolderID = currentParent
                }
                let fileURL = item.fileURL
                let fileSnapshot: (Data, Double?) = try await Task.detached(priority: .utility) {
                    let bytes = try Data(contentsOf: fileURL)
                    let mtime = SessionWatchlistScanner.fileModificationTime(at: fileURL)
                    return (bytes, mtime)
                }.value
                if selectedEventID == eventID {
                    driveUploadStatus = "Uploading \(item.uploadFilename)…"
                }
                let res = try await driveClient.uploadJPEG(
                    data: fileSnapshot.0,
                    filename: item.uploadFilename,
                    folderID: targetFolderID.isEmpty ? nil : targetFolderID,
                    makePublic: makePub,
                    accountID: accID
                )
                let size = Int64(fileSnapshot.0.count)
                ledger[item.ledgerKey] = WatchlistLedgerEntry(
                    key: item.ledgerKey,
                    fileSize: size,
                    driveFileID: res.fileID,
                    shareURL: res.shareURL,
                    fileModTime: fileSnapshot.1,
                    destinationFolderID: fid.isEmpty ? nil : fid
                )
                let ledgerSnapshot = ledger
                await Task.detached(priority: .utility) {
                    try? scanner.saveLedger(ledgerSnapshot, forEventID: eventID)
                }.value
                watchlistConsecutiveFailures = 0
                watchlistBackoffUntil = nil
                guard selectedEventID == eventID else { break }
                // H7: Only advertise final collages (not GIFs, MP4s, or raws) as the Latest Photo QR.
                let ext = item.fileURL.pathExtension.lowercased()
                if !item.isRawOriginal && (ext == "jpg" || ext == "jpeg" || ext == "png") {
                    lastUploadedShareURL = res.shareURL
                }
                watchlistUploadedCount = ledger.count
                watchlistPendingCount = max(0, watchlistPendingCount - 1)
                let prefix = item.subfolderPath.isEmpty ? "" : "[\(item.subfolderPath.joined(separator: "/"))/] "
                watchlistLogs.insert("\(prefix)Uploaded \(item.uploadFilename)", at: 0)
                if watchlistLogs.count > 25 { watchlistLogs.removeLast() }
            } catch {
                let nsErr = error as NSError
                if nsErr.code == 404 {
                    // H6: Evict stale cached Drive subfolder IDs so the next scan recreates/rediscovers them.
                    driveSubfolderIDCache.removeAll()
                }
                watchlistConsecutiveFailures += 1
                let delay = min(60.0, 10.0 * Double(1 << min(3, watchlistConsecutiveFailures - 1)))
                watchlistBackoffUntil = Date().addingTimeInterval(delay)
                if selectedEventID == eventID {
                    driveUploadStatus = "Upload error: \(error.localizedDescription)"
                    watchlistLogs.insert("Failed \(item.uploadFilename): \(error.localizedDescription)", at: 0)
                    if isManual {
                        reportError("Drive sync failed: \(error.localizedDescription)")
                    }
                }
                break
            }
        }
        if selectedEventID == eventID && watchlistPendingCount == 0 {
            driveUploadStatus = "All \(watchlistUploadedCount) files synced to Google Drive."
        }
    }

    public func uploadSessionToDrive(_ session: SessionSummary) {
        guard !isUploadingToDrive else { return }
        guard isDriveConfigured else {
            driveUploadStatus = "Sign in to Google Drive in Sharing first."
            return
        }
        guard let imgURL = session.fullImageURL ?? session.previewImageURL else {
            driveUploadStatus = "No session image found to upload."
            return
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
                return
            }
            targetFolderID = parsed
        }
        isUploadingToDrive = true
        driveUploadStatus = "Uploading \(session.id.prefix(8).uppercased())…"
        let accID = activeDriveAccount?.id
        let makePub = driveMakePublic
        let driveClient = drive
        let scanner = watchlistScanner
        let prefix = session.hasMotionPhoto ? "MVIMG_" : ""
        let filename = "\(prefix)\(session.eventName)-\(session.id.prefix(8)).jpg"
        Task {
            defer { isUploadingToDrive = false }
            do {
                let fileSnapshot: (Data, Double?) = try await Task.detached(priority: .utility) {
                    let bytes = try Data(contentsOf: imgURL)
                    let mtime = SessionWatchlistScanner.fileModificationTime(at: imgURL)
                    return (bytes, mtime)
                }.value
                let result = try await driveClient.uploadJPEG(
                    data: fileSnapshot.0,
                    filename: filename,
                    folderID: targetFolderID.isEmpty ? nil : targetFolderID,
                    makePublic: makePub,
                    accountID: accID
                )
                // H5: Record manual upload into the session's event ledger so auto-sync won't upload a duplicate.
                let ledgerKey = "\(session.id)/outputs/\(imgURL.lastPathComponent)"
                let entry = WatchlistLedgerEntry(
                    key: ledgerKey,
                    fileSize: Int64(fileSnapshot.0.count),
                    driveFileID: result.fileID,
                    shareURL: result.shareURL,
                    fileModTime: fileSnapshot.1,
                    destinationFolderID: targetFolderID.isEmpty ? nil : targetFolderID
                )
                let sessionEventID = session.eventID
                await Task.detached(priority: .utility) {
                    var ledger = scanner.loadLedger(forEventID: sessionEventID)
                    ledger[ledgerKey] = entry
                    try? scanner.saveLedger(ledger, forEventID: sessionEventID)
                }.value
                if session.eventID == selectedEventID {
                    lastUploadedShareURL = result.shareURL
                }
                driveUploadStatus = "Uploaded \(session.id.prefix(8).uppercased()) to Google Drive."
                statusMessage = "Uploaded session to Google Drive"
            } catch {
                driveUploadStatus = error.localizedDescription
                reportError("Upload failed: \(error.localizedDescription)")
            }
        }
    }
}
