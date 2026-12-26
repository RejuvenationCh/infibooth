import Foundation

public struct WatchlistCandidate: Equatable, Sendable {
    public let ledgerKey: String
    public let fileURL: URL
    public let uploadFilename: String
    public let isRawOriginal: Bool

    public init(ledgerKey: String, fileURL: URL, uploadFilename: String, isRawOriginal: Bool) {
        self.ledgerKey = ledgerKey
        self.fileURL = fileURL
        self.uploadFilename = uploadFilename
        self.isRawOriginal = isRawOriginal
    }
}

public struct WatchlistLedgerEntry: Codable, Equatable, Sendable {
    public var key: String
    public var fileSize: Int64
    public var driveFileID: String
    public var shareURL: String
    public var uploadedAt: String

    public init(key: String, fileSize: Int64, driveFileID: String, shareURL: String, uploadedAt: String = ISO8601DateFormatter().string(from: Date())) {
        self.key = key
        self.fileSize = fileSize
        self.driveFileID = driveFileID
        self.shareURL = shareURL
        self.uploadedAt = uploadedAt
    }
}

/// Discovers new final exports (and optional `raw/` camera originals) for an event or custom folder,
/// deduplicating against a persistent per-event `upload_ledger.json`.
public struct SessionWatchlistScanner: Sendable {
    public let paths: AppPaths

    public init(paths: AppPaths = AppPaths()) {
        self.paths = paths
    }

    public func ledgerURL(forEventID eventID: String) -> URL {
        paths.eventsDir
            .appendingPathComponent(eventID, isDirectory: true)
            .appendingPathComponent("upload_ledger.json")
    }

    public func loadLedger(forEventID eventID: String) -> [String: WatchlistLedgerEntry] {
        guard let data = try? Data(contentsOf: ledgerURL(forEventID: eventID)),
              let entries = try? JSONDecoder().decode([String: WatchlistLedgerEntry].self, from: data) else {
            return [:]
        }
        return entries
    }

    public func saveLedger(_ ledger: [String: WatchlistLedgerEntry], forEventID eventID: String) throws {
        let url = ledgerURL(forEventID: eventID)
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(ledger)
        try data.write(to: url, options: .atomic)
    }

    /// Scans either the active event's `sessions/` folder (default) or a custom local folder override,
    /// returning only files not already recorded in `ledger`.
    public func pendingCandidates(
        eventID: String,
        customFolderURL: URL? = nil,
        includeRawOriginals: Bool = false
    ) -> [WatchlistCandidate] {
        let ledger = loadLedger(forEventID: eventID)
        let fm = FileManager.default
        var results: [WatchlistCandidate] = []

        if let customDir = customFolderURL, fm.fileExists(atPath: customDir.path) {
            if let files = try? fm.contentsOfDirectory(at: customDir, includingPropertiesForKeys: [.fileSizeKey]) {
                for file in files.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                    let ext = file.pathExtension.lowercased()
                    guard ext == "jpg" || ext == "jpeg" || ext == "png" || ext == "gif" else { continue }
                    let key = "custom/\(file.lastPathComponent)"
                    if isAlreadyUploaded(key: key, fileURL: file, ledger: ledger) { continue }
                    results.append(WatchlistCandidate(ledgerKey: key, fileURL: file, uploadFilename: file.lastPathComponent, isRawOriginal: false))
                }
            }
            if includeRawOriginals {
                let rawDir = customDir.appendingPathComponent("raw", isDirectory: true)
                if let rawFiles = try? fm.contentsOfDirectory(at: rawDir, includingPropertiesForKeys: [.fileSizeKey]) {
                    for file in rawFiles.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                        let ext = file.pathExtension.lowercased()
                        guard ext == "jpg" || ext == "jpeg" || ext == "png" else { continue }
                        let key = "custom/raw/\(file.lastPathComponent)"
                        if isAlreadyUploaded(key: key, fileURL: file, ledger: ledger) { continue }
                        results.append(WatchlistCandidate(ledgerKey: key, fileURL: file, uploadFilename: file.lastPathComponent, isRawOriginal: true))
                    }
                }
            }
            return results
        }

        // Default: active event's completed sessions (`outputs/collage.jpg` + optional `originals/*.jpg` -> `raw/`)
        let sessionsDir = paths.eventsDir
            .appendingPathComponent(eventID, isDirectory: true)
            .appendingPathComponent("sessions", isDirectory: true)
        guard let sessionDirs = try? fm.contentsOfDirectory(at: sessionsDir, includingPropertiesForKeys: nil) else {
            return []
        }

        for dir in sessionDirs.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
            let sid = dir.lastPathComponent
            if sid.hasPrefix(".") { continue }

            // Final framed collage + optional animated GIF
            let outputsDir = dir.appendingPathComponent("outputs", isDirectory: true)
            let finalFile = ["collage.jpg", "collage.png"].map { outputsDir.appendingPathComponent($0) }
                .first { fm.fileExists(atPath: $0.path) }
            if let finalFile {
                let key = "\(sid)/outputs/\(finalFile.lastPathComponent)"
                if !isAlreadyUploaded(key: key, fileURL: finalFile, ledger: ledger) {
                    let outName = "session_\(sid.prefix(8))_\(finalFile.lastPathComponent)"
                    results.append(WatchlistCandidate(ledgerKey: key, fileURL: finalFile, uploadFilename: outName, isRawOriginal: false))
                }
            }
            let gifFile = outputsDir.appendingPathComponent("animated.gif")
            if fm.fileExists(atPath: gifFile.path) {
                let key = "\(sid)/outputs/animated.gif"
                if !isAlreadyUploaded(key: key, fileURL: gifFile, ledger: ledger) {
                    let outName = "session_\(sid.prefix(8))_animated.gif"
                    results.append(WatchlistCandidate(ledgerKey: key, fileURL: gifFile, uploadFilename: outName, isRawOriginal: false))
                }
            }

            // Optional camera originals -> `raw/` subfolder on Google Drive
            if includeRawOriginals {
                let originalsDir = dir.appendingPathComponent("originals", isDirectory: true)
                if let rawFiles = try? fm.contentsOfDirectory(at: originalsDir, includingPropertiesForKeys: [.fileSizeKey]) {
                    for raw in rawFiles.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                        let ext = raw.pathExtension.lowercased()
                        guard ext == "jpg" || ext == "jpeg" || ext == "png" else { continue }
                        let key = "\(sid)/originals/\(raw.lastPathComponent)"
                        if isAlreadyUploaded(key: key, fileURL: raw, ledger: ledger) { continue }
                        let outName = "session_\(sid.prefix(8))_\(raw.lastPathComponent)"
                        results.append(WatchlistCandidate(ledgerKey: key, fileURL: raw, uploadFilename: outName, isRawOriginal: true))
                    }
                }
            }
        }
        return results
    }

    private func isAlreadyUploaded(key: String, fileURL: URL, ledger: [String: WatchlistLedgerEntry]) -> Bool {
        guard let existing = ledger[key] else { return false }
        let size = (try? fileURL.resourceValues(forKeys: [.fileSizeKey]).fileSize).map(Int64.init) ?? 0
        return existing.fileSize == size
    }
}
