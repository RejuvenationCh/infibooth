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

    public func runWatchlistScanOnce() async {
        guard !isUploadingToDrive else { return }
        guard let eventID = selectedEventID else { return }
        let customURL: URL? = customWatchFolderPath.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ? nil
            : URL(fileURLWithPath: customWatchFolderPath)
        let includeRaw = uploadOriginalsToRaw
        let folderLayout = driveFolderLayout
        let scanner = watchlistScanner

        let scanResult: ([WatchlistCandidate], [String: WatchlistLedgerEntry]) = await Task.detached(priority: .utility) {
            let pending = scanner.pendingCandidates(
                eventID: eventID,
                customFolderURL: customURL,
                includeRawOriginals: includeRaw,
                folderLayout: folderLayout
            )
            let ledger = scanner.loadLedger(forEventID: eventID)
            return (pending, ledger)
        }.value

        guard selectedEventID == eventID else { return }
        let pending = scanResult.0
        var ledger = scanResult.1
        watchlistUploadedCount = ledger.count
        watchlistPendingCount = pending.count

        guard !pending.isEmpty else { return }
        guard isDriveConfigured else {
            driveUploadStatus = "\(pending.count) pending: sign in to Google Drive to upload."
            return
        }

        isUploadingToDrive = true
        defer { isUploadingToDrive = false }
        let fid = resolvedDriveFolderID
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
                let data = try await Task.detached(priority: .utility) {
                    try Data(contentsOf: fileURL)
                }.value
                if selectedEventID == eventID {
                    driveUploadStatus = "Uploading \(item.uploadFilename)…"
                }
                let res = try await driveClient.uploadJPEG(
                    data: data,
                    filename: item.uploadFilename,
                    folderID: targetFolderID.isEmpty ? nil : targetFolderID,
                    makePublic: makePub,
                    accountID: accID
                )
                let size = Int64(data.count)
                ledger[item.ledgerKey] = WatchlistLedgerEntry(
                    key: item.ledgerKey,
                    fileSize: size,
                    driveFileID: res.fileID,
                    shareURL: res.shareURL
                )
                let ledgerSnapshot = ledger
                await Task.detached(priority: .utility) {
                    try? scanner.saveLedger(ledgerSnapshot, forEventID: eventID)
                }.value
                guard selectedEventID == eventID else { break }
                if !item.isRawOriginal {
                    lastUploadedShareURL = res.shareURL
                }
                watchlistUploadedCount = ledger.count
                watchlistPendingCount = max(0, watchlistPendingCount - 1)
                let prefix = item.subfolderPath.isEmpty ? "" : "[\(item.subfolderPath.joined(separator: "/"))/] "
                watchlistLogs.insert("\(prefix)Uploaded \(item.uploadFilename)", at: 0)
                if watchlistLogs.count > 25 { watchlistLogs.removeLast() }
            } catch {
                if selectedEventID == eventID {
                    driveUploadStatus = "Upload error: \(error.localizedDescription)"
                    watchlistLogs.insert("Failed \(item.uploadFilename): \(error.localizedDescription)", at: 0)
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
        isUploadingToDrive = true
        driveUploadStatus = "Uploading \(session.id.prefix(8).uppercased())…"
        let fid = resolvedDriveFolderID
        let accID = activeDriveAccount?.id
        let makePub = driveMakePublic
        let driveClient = drive
        let prefix = session.hasMotionPhoto ? "MVIMG_" : ""
        let filename = "\(prefix)\(session.eventName)-\(session.id.prefix(8)).jpg"
        Task {
            do {
                let data = try await Task.detached(priority: .utility) {
                    try Data(contentsOf: imgURL)
                }.value
                let result = try await driveClient.uploadJPEG(
                    data: data,
                    filename: filename,
                    folderID: fid.isEmpty ? nil : fid,
                    makePublic: makePub,
                    accountID: accID
                )
                lastUploadedShareURL = result.shareURL
                driveUploadStatus = "Uploaded \(session.id.prefix(8).uppercased()) to Google Drive."
                statusMessage = "Uploaded session to Google Drive"
            } catch {
                driveUploadStatus = error.localizedDescription
            }
            isUploadingToDrive = false
        }
    }
}
