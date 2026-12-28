import CryptoKit
import Foundation

public enum DriveFolderLayout: String, CaseIterable, Identifiable, Sendable {
    case flatWithRaw = "flat_with_raw"
    case perSessionRaw = "per_session_raw"
    case perSessionAll = "per_session_all"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .flatWithRaw: return "One folder for all photos"
        case .perSessionRaw: return "Strips together, raw/ per group"
        case .perSessionAll: return "Own folder per group"
        }
    }

    public var summary: String {
        switch self {
        case .flatWithRaw:
            return "All strips and GIFs go straight in your Event folder; raw originals (if enabled) go into one shared raw/ folder."
        case .perSessionRaw:
            return "Strips and GIFs stay together in your Event folder; each group's raw originals get their own raw/session_.../ folder."
        case .perSessionAll:
            return "Each booth session gets its own session_.../ folder holding its strip, GIF, and optional raw/ shots."
        }
    }

    /// Generates a concrete folder tree sample reflecting the active event name, raw toggle, GIF toggle, and Motion Photo mode.
    public func previewTree(
        eventName: String,
        includeRaw: Bool,
        includeGIF: Bool = true,
        liveVideoMode: LiveVideoMode = .off
    ) -> String {
        let trimmed = eventName.trimmingCharacters(in: .whitespacesAndNewlines)
        let root = trimmed.isEmpty ? "Event Folder" : trimmed
        var lines: [String] = ["\(root)/"]

        let stripPrefix = liveVideoMode.embedsMotionInStrip ? "MVIMG_" : ""
        let rawPrefix = liveVideoMode.embedsMotionInRaws ? "MVIMG_" : ""
        let s1Strip = "\(stripPrefix)session_1_collage.jpg"
        let s2Strip = "\(stripPrefix)session_2_collage.jpg"

        switch self {
        case .flatWithRaw:
            lines.append("├── \(s1Strip)")
            if includeGIF { lines.append("├── session_1_animated.gif") }
            if includeRaw {
                lines.append("├── \(s2Strip)")
                lines.append("└── raw/")
                lines.append("    ├── \(rawPrefix)session_1_photo_01.jpg")
                lines.append("    ├── \(rawPrefix)session_1_photo_02.jpg")
                lines.append("    └── \(rawPrefix)session_2_photo_01.jpg")
            } else {
                if includeGIF {
                    lines.append("├── \(s2Strip)")
                    lines.append("└── session_2_animated.gif")
                } else {
                    lines.append("└── \(s2Strip)")
                }
            }

        case .perSessionRaw:
            lines.append("├── \(s1Strip)")
            if includeGIF { lines.append("├── session_1_animated.gif") }
            if includeRaw {
                lines.append("├── \(s2Strip)")
                lines.append("└── raw/")
                lines.append("    ├── session_1/")
                lines.append("    │   ├── \(rawPrefix)photo_01.jpg")
                lines.append("    │   └── \(rawPrefix)photo_02.jpg")
                lines.append("    └── session_2/")
                lines.append("        └── \(rawPrefix)photo_01.jpg")
            } else {
                lines.append("└── \(s2Strip)")
                lines.append("(Enable raw/ above to create raw/session_1/ folders)")
            }

        case .perSessionAll:
            let perSessionStrip = "\(stripPrefix)collage.jpg"
            lines.append("├── session_1/")
            if includeGIF {
                lines.append("│   ├── \(perSessionStrip)")
                lines.append("│   \(includeRaw ? "├──" : "└──") animated.gif")
            } else {
                lines.append("│   \(includeRaw ? "├──" : "└──") \(perSessionStrip)")
            }
            if includeRaw {
                lines.append("│   └── raw/")
                lines.append("│       ├── \(rawPrefix)photo_01.jpg")
                lines.append("│       └── \(rawPrefix)photo_02.jpg")
            }
            lines.append("└── session_2/")
            if includeRaw {
                lines.append("    ├── \(perSessionStrip)")
                lines.append("    └── raw/")
                lines.append("        └── \(rawPrefix)photo_01.jpg")
            } else if includeGIF {
                lines.append("    ├── \(perSessionStrip)")
                lines.append("    └── animated.gif")
            } else {
                lines.append("    └── \(perSessionStrip)")
            }
        }
        return lines.joined(separator: "\n")
    }
}

public struct WatchlistCandidate: Equatable, Sendable {
    public let ledgerKey: String
    public let fileURL: URL
    public let uploadFilename: String
    public let isRawOriginal: Bool
    public let subfolderPath: [String]
    public let sessionID: String?

    public init(
        ledgerKey: String,
        fileURL: URL,
        uploadFilename: String,
        isRawOriginal: Bool,
        subfolderPath: [String] = [],
        sessionID: String? = nil
    ) {
        self.ledgerKey = ledgerKey
        self.fileURL = fileURL
        self.uploadFilename = uploadFilename
        self.isRawOriginal = isRawOriginal
        self.subfolderPath = subfolderPath
        self.sessionID = sessionID
    }
}

public struct WatchlistLedgerEntry: Codable, Equatable, Sendable {
    public var key: String
    public var fileSize: Int64
    public var driveFileID: String
    public var shareURL: String
    public var uploadedAt: String
    public var fileModTime: Double?
    public var destinationFolderID: String?
    public var contentSHA256: String?
    public var accountID: String?
    public var folderLayout: String?
    public var publicPermissionRequested: Bool?
    public var publicPermissionGranted: Bool?

    public init(
        key: String,
        fileSize: Int64,
        driveFileID: String,
        shareURL: String,
        uploadedAt: String = Date().ISO8601Format(),
        fileModTime: Double? = nil,
        destinationFolderID: String? = nil,
        contentSHA256: String? = nil,
        accountID: String? = nil,
        folderLayout: String? = nil,
        publicPermissionRequested: Bool? = nil,
        publicPermissionGranted: Bool? = nil
    ) {
        self.key = key
        self.fileSize = fileSize
        self.driveFileID = driveFileID
        self.shareURL = shareURL
        self.uploadedAt = uploadedAt
        self.fileModTime = fileModTime
        self.destinationFolderID = destinationFolderID
        self.contentSHA256 = contentSHA256
        self.accountID = accountID
        self.folderLayout = folderLayout
        self.publicPermissionRequested = publicPermissionRequested
        self.publicPermissionGranted = publicPermissionGranted
    }
}

public enum WatchlistLedgerMatch: Equatable, Sendable {
    case needsUpload
    case permissionPending(WatchlistLedgerEntry)
    case complete(WatchlistLedgerEntry)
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

    public static func fileModificationTime(at url: URL) -> Double? {
        (try? url.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate)?.timeIntervalSince1970
    }

    public static func normalizedDestinationID(_ folderID: String?) -> String {
        let trimmed = (folderID ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? "root" : trimmed
    }

    public static func dataSHA256Hex(_ data: Data) -> String {
        let digest = SHA256.hash(data: data)
        return digest.map { String(format: "%02x", $0) }.joined()
    }

    public static func fileSHA256Hex(at url: URL) -> String? {
        guard let data = try? Data(contentsOf: url) else { return nil }
        return dataSHA256Hex(data)
    }

    public func loadLedgerResult(forEventID eventID: String) -> Result<[String: WatchlistLedgerEntry], Error> {
        let url = ledgerURL(forEventID: eventID)
        guard FileManager.default.fileExists(atPath: url.path) else {
            return .success([:])
        }
        do {
            let data = try Data(contentsOf: url)
            let entries = try JSONDecoder().decode([String: WatchlistLedgerEntry].self, from: data)
            return .success(entries)
        } catch {
            return .failure(error)
        }
    }

    public func loadLedger(forEventID eventID: String) -> [String: WatchlistLedgerEntry] {
        (try? loadLedgerResult(forEventID: eventID).get()) ?? [:]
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
    /// returning only files not already recorded cleanly in `ledger` for the active destination/account/layout/access scope.
    public func pendingCandidates(
        eventID: String,
        customFolderURL: URL? = nil,
        includeRawOriginals: Bool = false,
        folderLayout: DriveFolderLayout = .flatWithRaw,
        destinationFolderID: String? = nil,
        accountID: String? = nil,
        makePublic: Bool = false
    ) -> [WatchlistCandidate] {
        let ledger = loadLedger(forEventID: eventID)
        let fm = FileManager.default
        var results: [WatchlistCandidate] = []

        // H6: If a custom watch folder is configured, never silently fall back to event sessions when missing/unmounted.
        if let customDir = customFolderURL {
            guard fm.fileExists(atPath: customDir.path) else { return [] }
            if let files = try? fm.contentsOfDirectory(at: customDir, includingPropertiesForKeys: [.fileSizeKey, .contentModificationDateKey]) {
                for file in files.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                    let ext = file.pathExtension.lowercased()
                    guard ext == "jpg" || ext == "jpeg" || ext == "png" || ext == "gif" || ext == "mp4" else { continue }
                    let key = "custom/\(file.lastPathComponent)"
                    if case .complete = ledgerMatch(
                        key: key,
                        fileURL: file,
                        destinationFolderID: destinationFolderID,
                        accountID: accountID,
                        folderLayout: folderLayout,
                        makePublic: makePublic,
                        ledger: ledger
                    ) { continue }
                    results.append(WatchlistCandidate(ledgerKey: key, fileURL: file, uploadFilename: file.lastPathComponent, isRawOriginal: false, subfolderPath: [], sessionID: nil))
                }
            }
            if includeRawOriginals {
                let rawDir = customDir.appendingPathComponent("raw", isDirectory: true)
                if let rawFiles = try? fm.contentsOfDirectory(at: rawDir, includingPropertiesForKeys: [.fileSizeKey, .contentModificationDateKey]) {
                    for file in rawFiles.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                        let ext = file.pathExtension.lowercased()
                        guard ext == "jpg" || ext == "jpeg" || ext == "png" else { continue }
                        let key = "custom/raw/\(file.lastPathComponent)"
                        if case .complete = ledgerMatch(
                            key: key,
                            fileURL: file,
                            destinationFolderID: destinationFolderID,
                            accountID: accountID,
                            folderLayout: folderLayout,
                            makePublic: makePublic,
                            ledger: ledger
                        ) { continue }
                        results.append(WatchlistCandidate(ledgerKey: key, fileURL: file, uploadFilename: file.lastPathComponent, isRawOriginal: true, subfolderPath: ["raw"], sessionID: nil))
                    }
                }
            }
            return results
        }

        // Default: active event's committed sessions routed via the shared EventAndSessionStore validator (C4).
        let store = EventAndSessionStore(paths: paths)
        let committedSessions = store.scanSessions(eventID: eventID, limit: Int.max).sessions
            .sorted { $0.createdAt < $1.createdAt }

        for session in committedSessions {
            let dir = session.directory
            let sid = session.id
            let sessionTag = "session_\(sid.prefix(8))"

            let finalSubfolder: [String] = (folderLayout == .perSessionAll) ? [sessionTag] : []
            let rawSubfolder: [String] = {
                switch folderLayout {
                case .flatWithRaw: return ["raw"]
                case .perSessionRaw: return ["raw", sessionTag]
                case .perSessionAll: return [sessionTag, "raw"]
                }
            }()

            // Final framed collage + optional animated GIF (Motion Photo strips use MVIMG_ prefix for broad Android/Google Photos detection)
            let outputsDir = dir.appendingPathComponent("outputs", isDirectory: true)
            let finalFile = ["collage.jpg", "collage.png"].map { outputsDir.appendingPathComponent($0) }
                .first { fm.fileExists(atPath: $0.path) }
            if let finalFile {
                let key = "\(sid)/outputs/\(finalFile.lastPathComponent)"
                if case .complete = ledgerMatch(
                    key: key,
                    fileURL: finalFile,
                    destinationFolderID: destinationFolderID,
                    accountID: accountID,
                    folderLayout: folderLayout,
                    makePublic: makePublic,
                    ledger: ledger
                ) {
                    // Already synced
                } else {
                    let isMotion = MotionPhotoPacker.hasMotionPhotoHeader(at: finalFile)
                    let mvPrefix = isMotion ? "MVIMG_" : ""
                    let outName = (folderLayout == .perSessionAll)
                        ? "\(mvPrefix)\(finalFile.lastPathComponent)"
                        : "\(mvPrefix)\(sessionTag)_\(finalFile.lastPathComponent)"
                    results.append(WatchlistCandidate(
                        ledgerKey: key,
                        fileURL: finalFile,
                        uploadFilename: outName,
                        isRawOriginal: false,
                        subfolderPath: finalSubfolder,
                        sessionID: sid
                    ))
                }
            }
            let gifFile = outputsDir.appendingPathComponent("animated.gif")
            if fm.fileExists(atPath: gifFile.path) {
                let key = "\(sid)/outputs/animated.gif"
                if case .complete = ledgerMatch(
                    key: key,
                    fileURL: gifFile,
                    destinationFolderID: destinationFolderID,
                    accountID: accountID,
                    folderLayout: folderLayout,
                    makePublic: makePublic,
                    ledger: ledger
                ) {
                    // Already synced
                } else {
                    let outName = (folderLayout == .perSessionAll)
                        ? "animated.gif"
                        : "\(sessionTag)_animated.gif"
                    results.append(WatchlistCandidate(
                        ledgerKey: key,
                        fileURL: gifFile,
                        uploadFilename: outName,
                        isRawOriginal: false,
                        subfolderPath: finalSubfolder,
                        sessionID: sid
                    ))
                }
            }

            for videoName in ["live_strip.mp4", "live_reel.mp4"] {
                let videoFile = outputsDir.appendingPathComponent(videoName)
                if fm.fileExists(atPath: videoFile.path) {
                    let key = "\(sid)/outputs/\(videoName)"
                    if case .complete = ledgerMatch(
                        key: key,
                        fileURL: videoFile,
                        destinationFolderID: destinationFolderID,
                        accountID: accountID,
                        folderLayout: folderLayout,
                        makePublic: makePublic,
                        ledger: ledger
                    ) {
                        // Already synced
                    } else {
                        let outName = (folderLayout == .perSessionAll)
                            ? videoName
                            : "\(sessionTag)_\(videoName)"
                        results.append(WatchlistCandidate(
                            ledgerKey: key,
                            fileURL: videoFile,
                            uploadFilename: outName,
                            isRawOriginal: false,
                            subfolderPath: finalSubfolder,
                            sessionID: sid
                        ))
                    }
                }
            }

            // Optional camera originals (preserve MVIMG_ prefix when raw shot carries an embedded Motion Photo clip)
            if includeRawOriginals {
                let originalsDir = dir.appendingPathComponent("originals", isDirectory: true)
                if let rawFiles = try? fm.contentsOfDirectory(at: originalsDir, includingPropertiesForKeys: [.fileSizeKey, .contentModificationDateKey]) {
                    for raw in rawFiles.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                        let ext = raw.pathExtension.lowercased()
                        guard ext == "jpg" || ext == "jpeg" || ext == "png" else { continue }
                        let key = "\(sid)/originals/\(raw.lastPathComponent)"
                        if case .complete = ledgerMatch(
                            key: key,
                            fileURL: raw,
                            destinationFolderID: destinationFolderID,
                            accountID: accountID,
                            folderLayout: folderLayout,
                            makePublic: makePublic,
                            ledger: ledger
                        ) { continue }
                        let isMotionRaw = MotionPhotoPacker.hasMotionPhotoHeader(at: raw)
                        let mvPrefix = isMotionRaw ? "MVIMG_" : ""
                        let outName = (folderLayout == .flatWithRaw)
                            ? "\(mvPrefix)\(sessionTag)_\(raw.lastPathComponent)"
                            : "\(mvPrefix)\(raw.lastPathComponent)"
                        results.append(WatchlistCandidate(
                            ledgerKey: key,
                            fileURL: raw,
                            uploadFilename: outName,
                            isRawOriginal: true,
                            subfolderPath: rawSubfolder,
                            sessionID: sid
                        ))
                    }
                }
            }
        }
        return results
    }

    /// Evaluates whether a local file matches an existing ledger record for the exact destination, account, layout, and content hash.
    public func ledgerMatch(
        key: String,
        fileURL: URL,
        destinationFolderID: String?,
        accountID: String? = nil,
        folderLayout: DriveFolderLayout? = nil,
        makePublic: Bool = false,
        ledger: [String: WatchlistLedgerEntry],
        precomputedSHA256: String? = nil
    ) -> WatchlistLedgerMatch {
        guard let existing = ledger[key] else { return .needsUpload }
        let vals = try? fileURL.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
        let size = vals?.fileSize.map(Int64.init) ?? 0
        guard existing.fileSize == size else { return .needsUpload }

        // H5: Normalize root ("root") vs explicit folder ID in BOTH directions so changing destination always re-syncs.
        let savedDest = Self.normalizedDestinationID(existing.destinationFolderID)
        let targetDest = Self.normalizedDestinationID(destinationFolderID)
        guard savedDest == targetDest else { return .needsUpload }

        if let savedAcc = existing.accountID, !savedAcc.isEmpty,
           let targetAcc = accountID, !targetAcc.isEmpty,
           savedAcc != targetAcc {
            return .needsUpload
        }
        if let savedLayout = existing.folderLayout, !savedLayout.isEmpty,
           let targetLayout = folderLayout?.rawValue,
           savedLayout != targetLayout {
            return .needsUpload
        }

        // H5: Content hash catches equal-size rapid rewrites (e.g. 200ms apart) regardless of filesystem mtime granularity.
        if let savedSHA = existing.contentSHA256, !savedSHA.isEmpty {
            let currentSHA = precomputedSHA256 ?? Self.fileSHA256Hex(at: fileURL)
            guard currentSHA == savedSHA else { return .needsUpload }
        } else if let savedMod = existing.fileModTime,
                  let currentMod = vals?.contentModificationDate?.timeIntervalSince1970,
                  abs(savedMod - currentMod) >= 0.001 {
            return .needsUpload
        }

        // H5: If the file was uploaded previously but public read permission failed, retry ONLY permission grant on the same file ID.
        if makePublic && existing.publicPermissionGranted == false {
            return .permissionPending(existing)
        }
        return .complete(existing)
    }
}
