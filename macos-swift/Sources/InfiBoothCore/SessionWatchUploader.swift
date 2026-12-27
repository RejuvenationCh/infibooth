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

    public init(
        ledgerKey: String,
        fileURL: URL,
        uploadFilename: String,
        isRawOriginal: Bool,
        subfolderPath: [String] = []
    ) {
        self.ledgerKey = ledgerKey
        self.fileURL = fileURL
        self.uploadFilename = uploadFilename
        self.isRawOriginal = isRawOriginal
        self.subfolderPath = subfolderPath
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

    public init(
        key: String,
        fileSize: Int64,
        driveFileID: String,
        shareURL: String,
        uploadedAt: String = Date().ISO8601Format(),
        fileModTime: Double? = nil,
        destinationFolderID: String? = nil
    ) {
        self.key = key
        self.fileSize = fileSize
        self.driveFileID = driveFileID
        self.shareURL = shareURL
        self.uploadedAt = uploadedAt
        self.fileModTime = fileModTime
        self.destinationFolderID = destinationFolderID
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

    public static func fileModificationTime(at url: URL) -> Double? {
        (try? url.resourceValues(forKeys: [.contentModificationDateKey]).contentModificationDate)?.timeIntervalSince1970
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
    /// returning only files not already recorded in `ledger`.
    public func pendingCandidates(
        eventID: String,
        customFolderURL: URL? = nil,
        includeRawOriginals: Bool = false,
        folderLayout: DriveFolderLayout = .flatWithRaw,
        destinationFolderID: String? = nil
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
                    if isAlreadyUploaded(key: key, fileURL: file, destinationFolderID: destinationFolderID, ledger: ledger) { continue }
                    results.append(WatchlistCandidate(ledgerKey: key, fileURL: file, uploadFilename: file.lastPathComponent, isRawOriginal: false, subfolderPath: []))
                }
            }
            if includeRawOriginals {
                let rawDir = customDir.appendingPathComponent("raw", isDirectory: true)
                if let rawFiles = try? fm.contentsOfDirectory(at: rawDir, includingPropertiesForKeys: [.fileSizeKey, .contentModificationDateKey]) {
                    for file in rawFiles.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
                        let ext = file.pathExtension.lowercased()
                        guard ext == "jpg" || ext == "jpeg" || ext == "png" else { continue }
                        let key = "custom/raw/\(file.lastPathComponent)"
                        if isAlreadyUploaded(key: key, fileURL: file, destinationFolderID: destinationFolderID, ledger: ledger) { continue }
                        results.append(WatchlistCandidate(ledgerKey: key, fileURL: file, uploadFilename: file.lastPathComponent, isRawOriginal: true, subfolderPath: ["raw"]))
                    }
                }
            }
            return results
        }

        // Default: active event's completed sessions routed according to `folderLayout`
        let sessionsDir = paths.eventsDir
            .appendingPathComponent(eventID, isDirectory: true)
            .appendingPathComponent("sessions", isDirectory: true)
        guard let sessionDirs = try? fm.contentsOfDirectory(at: sessionsDir, includingPropertiesForKeys: nil) else {
            return []
        }

        for dir in sessionDirs.sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) {
            let sid = dir.lastPathComponent
            if sid.hasPrefix(".") { continue }
            // Only upload committed sessions with a valid session.json manifest (never partial writes).
            let manifestURL = dir.appendingPathComponent("session.json")
            guard let manifestData = try? Data(contentsOf: manifestURL),
                  (try? JSONSerialization.jsonObject(with: manifestData)) as? [String: Any] != nil else {
                continue
            }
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
                if !isAlreadyUploaded(key: key, fileURL: finalFile, destinationFolderID: destinationFolderID, ledger: ledger) {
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
                        subfolderPath: finalSubfolder
                    ))
                }
            }
            let gifFile = outputsDir.appendingPathComponent("animated.gif")
            if fm.fileExists(atPath: gifFile.path) {
                let key = "\(sid)/outputs/animated.gif"
                if !isAlreadyUploaded(key: key, fileURL: gifFile, destinationFolderID: destinationFolderID, ledger: ledger) {
                    let outName = (folderLayout == .perSessionAll)
                        ? "animated.gif"
                        : "\(sessionTag)_animated.gif"
                    results.append(WatchlistCandidate(
                        ledgerKey: key,
                        fileURL: gifFile,
                        uploadFilename: outName,
                        isRawOriginal: false,
                        subfolderPath: finalSubfolder
                    ))
                }
            }

            for videoName in ["live_strip.mp4", "live_reel.mp4"] {
                let videoFile = outputsDir.appendingPathComponent(videoName)
                if fm.fileExists(atPath: videoFile.path) {
                    let key = "\(sid)/outputs/\(videoName)"
                    if !isAlreadyUploaded(key: key, fileURL: videoFile, destinationFolderID: destinationFolderID, ledger: ledger) {
                        let outName = (folderLayout == .perSessionAll)
                            ? videoName
                            : "\(sessionTag)_\(videoName)"
                        results.append(WatchlistCandidate(
                            ledgerKey: key,
                            fileURL: videoFile,
                            uploadFilename: outName,
                            isRawOriginal: false,
                            subfolderPath: finalSubfolder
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
                        if isAlreadyUploaded(key: key, fileURL: raw, destinationFolderID: destinationFolderID, ledger: ledger) { continue }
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
                            subfolderPath: rawSubfolder
                        ))
                    }
                }
            }
        }
        return results
    }

    private func isAlreadyUploaded(
        key: String,
        fileURL: URL,
        destinationFolderID: String?,
        ledger: [String: WatchlistLedgerEntry]
    ) -> Bool {
        guard let existing = ledger[key] else { return false }
        let vals = try? fileURL.resourceValues(forKeys: [.fileSizeKey, .contentModificationDateKey])
        let size = vals?.fileSize.map(Int64.init) ?? 0
        guard existing.fileSize == size else { return false }
        if let savedDest = existing.destinationFolderID, !savedDest.isEmpty,
           let targetDest = destinationFolderID, !targetDest.isEmpty,
           savedDest != targetDest {
            return false
        }
        if let savedMod = existing.fileModTime,
           let currentMod = vals?.contentModificationDate?.timeIntervalSince1970,
           abs(savedMod - currentMod) >= 0.5 {
            return false
        }
        return true
    }
}
