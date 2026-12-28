import Foundation

public enum GIFSpeedPreset: Double, CaseIterable, Identifiable, Sendable {
    case fast = 0.40
    case normal = 0.65
    case slow = 1.00

    public var id: Double { rawValue }

    public var label: String {
        switch self {
        case .fast: return "Fast (0.4s)"
        case .normal: return "Normal (0.65s)"
        case .slow: return "Slow (1.0s)"
        }
    }

    public static func nearest(to delay: Double) -> GIFSpeedPreset {
        allCases.min(by: { abs($0.rawValue - delay) < abs($1.rawValue - delay) }) ?? .normal
    }
}

public enum LiveVideoMode: String, CaseIterable, Identifiable, Codable, Sendable {
    case off = "off"
    case motionStrip = "motion_strip"
    case motionStripAndRaws = "motion_strip_and_raws"

    public var id: String { rawValue }

    public init(from decoder: Decoder) throws {
        let raw = (try? decoder.singleValueContainer().decode(String.self)) ?? "off"
        switch raw {
        case "motion_strip", "moving_strip":
            self = .motionStrip
        case "motion_strip_and_raws", "live_reel", "both":
            self = .motionStripAndRaws
        default:
            self = .off
        }
    }

    public var label: String {
        switch self {
        case .off: return "Off (.jpg)"
        case .motionStrip: return "Motion Strip"
        case .motionStripAndRaws: return "Strip + Raws"
        }
    }

    public var summary: String {
        switch self {
        case .off:
            return "Standard lightweight .jpg strips (fastest uploads, best for slow venue Wi-Fi)."
        case .motionStrip:
            return "Embeds the moving strip video directly inside the .jpg (MVIMG Google Motion Photo; plays live in Google Photos & Android, standard picture everywhere else)."
        case .motionStripAndRaws:
            return "Embeds live motion inside both the strip .jpg and each individual raw shot .jpg (no separate .mp4 files)."
        }
    }

    public var recordsLiveMotion: Bool { self != .off }
    public var embedsMotionInStrip: Bool { self == .motionStrip || self == .motionStripAndRaws }
    public var embedsMotionInRaws: Bool { self == .motionStripAndRaws }
}

public struct EventSettings: Codable, Equatable, Sendable {
    public var templates: [String]
    public var countdown: Int
    public var betweenShotDelay: Int
    public var filters: Bool
    public var beautyFilters: Bool
    public var beautyStrength: Double
    public var filterStrength: Double
    public var shareEnabled: Bool
    public var driveFolderURL: String?
    public var customWatchFolderPath: String?
    public var generateGIF: Bool
    public var gifFrameDelay: Double
    public var liveVideoMode: LiveVideoMode

    enum CodingKeys: String, CodingKey {
        case templates, countdown, filters
        case beautyFilters = "beauty_filters"
        case beautyStrength = "beauty_strength"
        case filterStrength = "filter_strength"
        case betweenShotDelay = "between_shot_delay"
        case shareEnabled = "share_enabled"
        case driveFolderURL = "drive_folder_url"
        case customWatchFolderPath = "custom_watch_folder_path"
        case generateGIF = "generate_gif"
        case gifFrameDelay = "gif_frame_delay"
        case liveVideoMode = "live_video_mode"
    }

    public init(
        templates: [String] = [],
        countdown: Int = 5,
        betweenShotDelay: Int = 2,
        filters: Bool = true,
        shareEnabled: Bool = true,
        driveFolderURL: String? = nil,
        customWatchFolderPath: String? = nil,
        generateGIF: Bool = true,
        gifFrameDelay: Double = 0.65,
        liveVideoMode: LiveVideoMode = .off,
        beautyFilters: Bool = false,
        beautyStrength: Double = 0.55,
        filterStrength: Double = 1.0
    ) {
        self.templates = templates
        self.countdown = countdown
        self.betweenShotDelay = betweenShotDelay
        self.filters = filters
        self.beautyFilters = beautyFilters
        self.beautyStrength = max(0.15, min(1.0, beautyStrength))
        self.filterStrength = max(0.2, min(1.0, filterStrength))
        self.shareEnabled = shareEnabled
        self.driveFolderURL = driveFolderURL
        self.customWatchFolderPath = customWatchFolderPath
        self.generateGIF = generateGIF
        self.gifFrameDelay = max(0.2, min(2.0, gifFrameDelay))
        self.liveVideoMode = liveVideoMode
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.templates = try c.decodeIfPresent([String].self, forKey: .templates) ?? []
        self.countdown = try c.decodeIfPresent(Int.self, forKey: .countdown) ?? 5
        self.betweenShotDelay = try c.decodeIfPresent(Int.self, forKey: .betweenShotDelay) ?? 2
        self.filters = try c.decodeIfPresent(Bool.self, forKey: .filters) ?? false
        self.beautyFilters = try c.decodeIfPresent(Bool.self, forKey: .beautyFilters) ?? false
        let rawBeauty = try c.decodeIfPresent(Double.self, forKey: .beautyStrength) ?? 0.55
        self.beautyStrength = max(0.15, min(1.0, rawBeauty))
        let rawFilterStrength = try c.decodeIfPresent(Double.self, forKey: .filterStrength) ?? 1.0
        self.filterStrength = max(0.2, min(1.0, rawFilterStrength))
        self.shareEnabled = try c.decodeIfPresent(Bool.self, forKey: .shareEnabled) ?? true
        self.driveFolderURL = try c.decodeIfPresent(String.self, forKey: .driveFolderURL)
        self.customWatchFolderPath = try c.decodeIfPresent(String.self, forKey: .customWatchFolderPath)
        self.generateGIF = try c.decodeIfPresent(Bool.self, forKey: .generateGIF) ?? true
        let rawDelay = try c.decodeIfPresent(Double.self, forKey: .gifFrameDelay) ?? 0.65
        self.gifFrameDelay = max(0.2, min(2.0, rawDelay))
        self.liveVideoMode = try c.decodeIfPresent(LiveVideoMode.self, forKey: .liveVideoMode) ?? .off
    }

    /// Estimated total seconds for a full automatic booth sequence with `shotCount` captures.
    public func estimatedSessionDurationSeconds(shotCount: Int) -> Int {
        let shots = max(1, shotCount)
        let cd = max(1, countdown)
        let gap = max(0, betweenShotDelay)
        return shots * cd + max(0, shots - 1) * gap
    }
}

public struct EventBranding: Codable, Equatable, Sendable {
    public var title: String
    public var subtitle: String
    public var accentColor: String

    enum CodingKeys: String, CodingKey {
        case title, subtitle
        case accentColor = "accent_color"
    }

    public init(title: String = "Photo Booth", subtitle: String = "", accentColor: String = "#D9462F") {
        self.title = title
        self.subtitle = subtitle
        self.accentColor = accentColor
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        self.subtitle = try c.decodeIfPresent(String.self, forKey: .subtitle) ?? ""
        self.accentColor = try c.decodeIfPresent(String.self, forKey: .accentColor) ?? "#D9462F"
    }
}

public struct EventRecord: Codable, Equatable, Identifiable, Sendable {
    public var schemaVersion: Int
    public var id: String
    public var name: String
    public var createdAt: String
    public var updatedAt: String
    public var settings: EventSettings
    public var branding: EventBranding

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case id, name, settings, branding
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }

    public init(
        schemaVersion: Int = 1,
        id: String = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased(),
        name: String,
        createdAt: String = Date().ISO8601Format(),
        updatedAt: String = Date().ISO8601Format(),
        settings: EventSettings = EventSettings(),
        branding: EventBranding = EventBranding()
    ) {
        self.schemaVersion = schemaVersion
        self.id = id
        self.name = name
        self.createdAt = createdAt
        self.updatedAt = updatedAt
        self.settings = settings
        self.branding = branding
    }
}

public struct SessionSummary: Identifiable, Equatable, Sendable {
    public var id: String
    public var eventID: String
    public var eventName: String
    public var createdAt: String
    public var status: String
    public var captureCount: Int
    public var directory: URL
    public var previewImageURL: URL?
    public var fullImageURL: URL?
    public var hasMotionPhoto: Bool
    public var gifURL: URL?
    public var liveStripURL: URL?
    public var liveReelURL: URL?
    public var shareURL: String?

    public init(
        id: String, eventID: String, eventName: String, createdAt: String,
        status: String, captureCount: Int, directory: URL,
        previewImageURL: URL?, fullImageURL: URL? = nil, hasMotionPhoto: Bool = false,
        gifURL: URL? = nil, liveStripURL: URL? = nil, liveReelURL: URL? = nil, shareURL: String? = nil
    ) {
        self.id = id
        self.eventID = eventID
        self.eventName = eventName
        self.createdAt = createdAt
        self.status = status
        self.captureCount = captureCount
        self.directory = directory
        self.previewImageURL = previewImageURL
        self.fullImageURL = fullImageURL ?? previewImageURL
        self.hasMotionPhoto = hasMotionPhoto
        self.gifURL = gifURL
        self.liveStripURL = liveStripURL
        self.liveReelURL = liveReelURL
        self.shareURL = shareURL
    }
}

public struct EventExportSummary: Equatable, Sendable {
    public let destinationURL: URL
    public let collageCount: Int
    public let gifCount: Int
    public let videoCount: Int

    public init(destinationURL: URL, collageCount: Int, gifCount: Int, videoCount: Int = 0) {
        self.destinationURL = destinationURL
        self.collageCount = collageCount
        self.gifCount = gifCount
        self.videoCount = videoCount
    }
}

public struct EventScanReport: Sendable {
    public let events: [EventRecord]
    public let unreadableCount: Int
}

public struct SessionScanReport: Sendable {
    public let sessions: [SessionSummary]
    public let totalCommitted: Int
    public let unreadableCount: Int
}

/// Coordinates active session staging writes with cleanup passes so concurrent writers are never deleted mid-commit.
final class ActiveStagingRegistry: @unchecked Sendable {
    static let shared = ActiveStagingRegistry()
    private let lock = NSLock()
    private var activePaths: Set<String> = []

    func register(_ path: String) {
        lock.lock()
        activePaths.insert(path)
        lock.unlock()
    }

    func unregister(_ path: String) {
        lock.lock()
        activePaths.remove(path)
        lock.unlock()
    }

    func isActive(_ path: String) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return activePaths.contains(path)
    }
}

public struct EventAndSessionStore: Sendable {
    public let paths: AppPaths
    private let trashItemHandler: (@Sendable (URL) throws -> Void)?

    public init(
        paths: AppPaths = AppPaths(),
        trashItemHandler: (@Sendable (URL) throws -> Void)? = nil
    ) {
        self.paths = paths
        self.trashItemHandler = trashItemHandler
    }

    public func scanEvents() -> EventScanReport {
        let fm = FileManager.default
        guard let dirs = try? fm.contentsOfDirectory(at: paths.eventsDir, includingPropertiesForKeys: nil) else {
            return EventScanReport(events: [], unreadableCount: 0)
        }
        var results: [EventRecord] = []
        var unreadable = 0
        let decoder = JSONDecoder()
        for dir in dirs {
            let name = dir.lastPathComponent
            if name.hasPrefix(".") { continue }
            guard Self.isValidSinglePathComponent(name), !Self.isSymbolicLink(at: dir) else {
                unreadable += 1
                continue
            }
            var isDir: ObjCBool = false
            guard fm.fileExists(atPath: dir.path, isDirectory: &isDir), isDir.boolValue else { continue }
            let file = dir.appendingPathComponent("event.json")
            guard !Self.isSymbolicLink(at: file),
                  let data = try? Data(contentsOf: file),
                  let event = try? decoder.decode(EventRecord.self, from: data),
                  event.id == name else {
                unreadable += 1
                continue
            }
            results.append(event)
        }
        return EventScanReport(
            events: results.sorted { $0.updatedAt > $1.updatedAt },
            unreadableCount: unreadable
        )
    }

    public func listEvents() -> [EventRecord] {
        scanEvents().events
    }

    /// Validates an identifier is a single safe path component (no slashes, traversal, or hidden prefix).
    public static func isValidSinglePathComponent(_ value: String) -> Bool {
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty,
              trimmed == value,
              !trimmed.hasPrefix("."),
              !trimmed.contains("/"),
              !trimmed.contains("\\"),
              !trimmed.contains("..") else {
            return false
        }
        return true
    }

    private static func isSymbolicLink(at url: URL) -> Bool {
        (try? url.resourceValues(forKeys: [.isSymbolicLinkKey]).isSymbolicLink) == true
    }

    private static let eventIOQueue = DispatchQueue(label: "infibooth.events.io")

    public func saveEvent(_ event: EventRecord) throws {
        guard Self.isValidSinglePathComponent(event.id) else {
            throw NSError(domain: "InfiBooth.EventStore", code: 400, userInfo: [NSLocalizedDescriptionKey: "Invalid event ID."])
        }
        try Self.eventIOQueue.sync {
            var updated = event
            updated.updatedAt = Date().ISO8601Format()
            let dir = paths.eventsDir.appendingPathComponent(updated.id, isDirectory: true)
            if Self.isSymbolicLink(at: dir) {
                throw NSError(domain: "InfiBooth.EventStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to write through a symbolic link."])
            }
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            let data = try encoder.encode(updated)
            try data.write(to: dir.appendingPathComponent("event.json"), options: .atomic)
        }
    }

    @discardableResult
    public func duplicateEvent(_ event: EventRecord) throws -> EventRecord {
        var copy = event
        copy.id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        copy.name = "\(event.name) Copy"
        // Never inherit the source event's Google Drive folder or custom watch folder so duplicated events cannot leak photos across clients.
        copy.settings.driveFolderURL = nil
        copy.settings.customWatchFolderPath = nil
        let now = Date().ISO8601Format()
        copy.createdAt = now
        copy.updatedAt = now
        try saveEvent(copy)

        // Clone event-specific templates if present
        let fm = FileManager.default
        let srcTemplates = templatesDir(forEventID: event.id)
        if fm.fileExists(atPath: srcTemplates.path) {
            let dstTemplates = templatesDir(forEventID: copy.id)
            try fm.createDirectory(at: dstTemplates, withIntermediateDirectories: true)
            if let files = try? fm.contentsOfDirectory(at: srcTemplates, includingPropertiesForKeys: nil) {
                for file in files where file.pathExtension.lowercased() == "json" {
                    try? fm.copyItem(at: file, to: dstTemplates.appendingPathComponent(file.lastPathComponent))
                }
            }
        }
        return copy
    }

    public func deleteEvent(id: String) throws {
        guard Self.isValidSinglePathComponent(id) else {
            throw NSError(domain: "InfiBooth.EventStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to delete an invalid event ID."])
        }
        let fm = FileManager.default
        let dir = paths.eventsDir.appendingPathComponent(id, isDirectory: true)
        guard !Self.isSymbolicLink(at: dir) else {
            throw NSError(domain: "InfiBooth.EventStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to delete a symlinked event directory."])
        }
        let expectedParent = paths.eventsDir.resolvingSymlinksInPath().standardizedFileURL.path
        let actualParent = dir.deletingLastPathComponent().resolvingSymlinksInPath().standardizedFileURL.path
        guard actualParent == expectedParent else {
            throw NSError(domain: "InfiBooth.EventStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to delete outside the events directory."])
        }
        guard fm.fileExists(atPath: dir.path) else { return }
        // C2: Never fall back to irreversible removeItem when Trash fails; keep every file intact and surface the error.
        if let handler = trashItemHandler {
            try handler(dir)
        } else {
            try fm.trashItem(at: dir, resultingItemURL: nil)
        }
    }

    /// Directory holding frames/strips belonging exclusively to a single event.
    public func templatesDir(forEventID eventID: String) -> URL {
        paths.eventsDir
            .appendingPathComponent(eventID, isDirectory: true)
            .appendingPathComponent("templates", isDirectory: true)
    }

    /// Fast directory-only counts for UI lists (avoids parsing JSON on render).
    public func countTemplates(forEventID eventID: String) -> Int {
        let dir = templatesDir(forEventID: eventID)
        guard let files = try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil) else {
            return 0
        }
        return files.filter { $0.pathExtension.lowercased() == "json" }.count
    }

    public func countSessions(eventID: String) -> Int {
        scanSessions(eventID: eventID, limit: Int.max).totalCommitted
    }

    public func totalSessionCount(eventID: String?) -> Int {
        scanSessions(eventID: eventID, limit: Int.max).totalCommitted
    }

    /// Lists shared/global templates in `templates/` (used for one-click import into an event).
    public func listTemplates() -> [(filename: String, url: URL, name: String)] {
        listTemplates(in: paths.templatesDir)
    }

    /// Lists frames/strips belonging exclusively to the given event.
    public func listTemplates(forEventID eventID: String) -> [(filename: String, url: URL, name: String)] {
        listTemplates(in: templatesDir(forEventID: eventID))
    }

    private struct TemplateHeader: Decodable {
        let name: String?
    }

    private func listTemplates(in directory: URL) -> [(filename: String, url: URL, name: String)] {
        let fm = FileManager.default
        guard let files = try? fm.contentsOfDirectory(at: directory, includingPropertiesForKeys: nil) else {
            return []
        }
        let decoder = JSONDecoder()
        return files
            .filter { $0.pathExtension.lowercased() == "json" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
            .map { url in
                let headerName: String? = (try? Data(contentsOf: url, options: .mappedIfSafe))
                    .flatMap { try? decoder.decode(TemplateHeader.self, from: $0).name }
                let trimmed = headerName?.trimmingCharacters(in: .whitespacesAndNewlines)
                let name = (trimmed?.isEmpty == false ? trimmed! : url.deletingPathExtension().lastPathComponent)
                return (url.lastPathComponent, url, name)
            }
    }

    @discardableResult
    public func duplicateTemplate(url: URL, forEventID eventID: String? = nil) throws -> URL {
        var doc = try LayoutDocument.load(from: url)
        doc.id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        doc.name = "\(doc.name) Copy"
        let safe = doc.name
            .replacingOccurrences(of: "/", with: "-")
            .replacingOccurrences(of: "..", with: "-")
        let baseDir = eventID.map { templatesDir(forEventID: $0) } ?? url.deletingLastPathComponent()
        try FileManager.default.createDirectory(at: baseDir, withIntermediateDirectories: true)
        let suffix = UUID().uuidString.prefix(6).lowercased()
        let target = baseDir.appendingPathComponent("\(safe)-\(Int(Date().timeIntervalSince1970))-\(suffix).json")
        try doc.save(to: target)
        return target
    }

    /// Copies a shared/global template into a specific event's private templates folder.
    @discardableResult
    public func importSharedTemplate(url: URL, toEventID eventID: String) throws -> URL {
        var doc = try LayoutDocument.load(from: url)
        doc.id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        let baseDir = templatesDir(forEventID: eventID)
        try FileManager.default.createDirectory(at: baseDir, withIntermediateDirectories: true)
        let safe = doc.name
            .replacingOccurrences(of: "/", with: "-")
            .replacingOccurrences(of: "..", with: "-")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let stem = safe.isEmpty ? "Frame" : safe
        let suffix = UUID().uuidString.prefix(6).lowercased()
        let target = baseDir.appendingPathComponent("\(stem)-\(Int(Date().timeIntervalSince1970))-\(suffix).json")
        try doc.save(to: target)
        return target
    }

    public func deleteTemplate(url: URL) throws {
        guard !Self.isSymbolicLink(at: url), url.pathExtension.lowercased() == "json" else {
            throw NSError(domain: "InfiBooth.TemplateStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to delete an invalid template path."])
        }
        let parentPath = url.deletingLastPathComponent().resolvingSymlinksInPath().standardizedFileURL.path
        let sharedRoot = paths.templatesDir.resolvingSymlinksInPath().standardizedFileURL.path
        let eventsRoot = paths.eventsDir.resolvingSymlinksInPath().standardizedFileURL.path
        let inShared = parentPath == sharedRoot
        let inEventTemplates = parentPath.hasPrefix(eventsRoot + "/") && url.deletingLastPathComponent().lastPathComponent == "templates"
        guard inShared || inEventTemplates else {
            throw NSError(domain: "InfiBooth.TemplateStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to delete a template outside the templates archive."])
        }
        if FileManager.default.fileExists(atPath: url.path) {
            try FileManager.default.removeItem(at: url)
        }
    }

    /// Safely cleans up interrupted `.staging-*` directories while skipping active writers
    /// and quarantining any orphan staging directory that already finished writing its manifest and collage.
    public func cleanupInterruptedStaging(eventID: String? = nil) {
        let fm = FileManager.default
        let targetEvents: [EventRecord]
        if let eventID {
            guard Self.isValidSinglePathComponent(eventID) else { return }
            targetEvents = listEvents().filter { $0.id == eventID }
        } else {
            targetEvents = listEvents()
        }
        for event in targetEvents {
            let eventDir = paths.eventsDir.appendingPathComponent(event.id, isDirectory: true)
            guard !Self.isSymbolicLink(at: eventDir) else { continue }
            let sessionsDir = eventDir.appendingPathComponent("sessions", isDirectory: true)
            guard !Self.isSymbolicLink(at: sessionsDir),
                  let items = try? fm.contentsOfDirectory(at: sessionsDir, includingPropertiesForKeys: nil) else { continue }
            for item in items where item.lastPathComponent.hasPrefix(".staging-") {
                guard !Self.isSymbolicLink(at: item),
                      !ActiveStagingRegistry.shared.isActive(item.standardizedFileURL.path) else {
                    continue
                }
                if isCompleteOrphanStaging(at: item, event: event) {
                    let quarantineName = ".quarantine-" + String(item.lastPathComponent.dropFirst(".staging-".count))
                    let quarantineURL = sessionsDir.appendingPathComponent(quarantineName, isDirectory: true)
                    if !fm.fileExists(atPath: quarantineURL.path) {
                        try? fm.moveItem(at: item, to: quarantineURL)
                    }
                } else {
                    try? fm.removeItem(at: item)
                }
            }
        }
    }

    private func isCompleteOrphanStaging(at dir: URL, event: EventRecord) -> Bool {
        let fm = FileManager.default
        let jsonFile = dir.appendingPathComponent("session.json")
        guard !Self.isSymbolicLink(at: jsonFile),
              let data = try? Data(contentsOf: jsonFile),
              let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              (raw["status"] as? String) == "completed" else {
            return false
        }
        if let rawEventID = raw["event_id"] as? String, rawEventID != event.id {
            return false
        }
        let outputsDir = dir.appendingPathComponent("outputs", isDirectory: true)
        return ["collage.jpg", "collage.png"].contains { name in
            let url = outputsDir.appendingPathComponent(name)
            return !Self.isSymbolicLink(at: url) && fm.fileExists(atPath: url.path)
        }
    }

    /// Single source of truth for committed-session eligibility across Archive, Count, Export, and Watchlist (C4, H11, M1).
    public func validateCommittedSession(at dir: URL, event: EventRecord) -> SessionSummary? {
        let fm = FileManager.default
        let dirName = dir.lastPathComponent
        guard Self.isValidSinglePathComponent(dirName), !Self.isSymbolicLink(at: dir) else { return nil }
        var isDir: ObjCBool = false
        guard fm.fileExists(atPath: dir.path, isDirectory: &isDir), isDir.boolValue else { return nil }

        let jsonFile = dir.appendingPathComponent("session.json")
        guard !Self.isSymbolicLink(at: jsonFile),
              let data = try? Data(contentsOf: jsonFile),
              let raw = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            return nil
        }
        guard let status = raw["status"] as? String, status == "completed" else {
            return nil
        }
        let sid: String
        if let rawID = raw["id"] as? String {
            guard rawID == dirName else { return nil }
            sid = rawID
        } else {
            sid = dirName
        }
        if let rawEventID = raw["event_id"] as? String, !rawEventID.isEmpty, rawEventID != event.id {
            return nil
        }

        let outputsDir = dir.appendingPathComponent("outputs", isDirectory: true)
        guard !Self.isSymbolicLink(at: outputsDir) else { return nil }
        let previewCandidates = [
            outputsDir.appendingPathComponent("collage_small.jpg"),
            outputsDir.appendingPathComponent("collage.jpg"),
            outputsDir.appendingPathComponent("collage.png"),
        ]
        let fullCandidates = [
            outputsDir.appendingPathComponent("collage.jpg"),
            outputsDir.appendingPathComponent("collage.png"),
            outputsDir.appendingPathComponent("collage_small.jpg"),
        ]
        let preview = previewCandidates.first { !Self.isSymbolicLink(at: $0) && fm.fileExists(atPath: $0.path) }
        let full = fullCandidates.first { !Self.isSymbolicLink(at: $0) && fm.fileExists(atPath: $0.path) }
        guard full != nil else { return nil }

        let created = (raw["created_at"] as? String) ?? ""
        let captures = (raw["captures"] as? [Any])?.count ?? (raw["capture_count"] as? Int) ?? 0
        let shareURL = (raw["share_url"] as? String) ?? ((raw["delivery"] as? [String: Any])?["url"] as? String)
        let hasMotion: Bool
        if let persisted = raw["has_motion_photo"] as? Bool {
            hasMotion = persisted
        } else {
            hasMotion = full.map { MotionPhotoPacker.hasMotionPhotoHeader(at: $0) } ?? false
        }
        let gifCandidate = outputsDir.appendingPathComponent("animated.gif")
        let gif = (!Self.isSymbolicLink(at: gifCandidate) && fm.fileExists(atPath: gifCandidate.path)) ? gifCandidate : nil
        let liveStripCandidate = outputsDir.appendingPathComponent("live_strip.mp4")
        let liveStrip = (!Self.isSymbolicLink(at: liveStripCandidate) && fm.fileExists(atPath: liveStripCandidate.path)) ? liveStripCandidate : nil
        let liveReelCandidate = outputsDir.appendingPathComponent("live_reel.mp4")
        let liveReel = (!Self.isSymbolicLink(at: liveReelCandidate) && fm.fileExists(atPath: liveReelCandidate.path)) ? liveReelCandidate : nil

        return SessionSummary(
            id: sid, eventID: event.id, eventName: event.name,
            createdAt: created, status: status, captureCount: captures,
            directory: dir, previewImageURL: preview, fullImageURL: full, hasMotionPhoto: hasMotion,
            gifURL: gif, liveStripURL: liveStrip, liveReelURL: liveReel, shareURL: shareURL
        )
    }

    public func scanSessions(eventID: String? = nil, limit: Int = 200) -> SessionScanReport {
        let fm = FileManager.default
        let events = listEvents()
        let filteredEvents = eventID == nil ? events : events.filter { $0.id == eventID }
        var summaries: [SessionSummary] = []
        var unreadableCount = 0

        for event in filteredEvents {
            let eventDir = paths.eventsDir.appendingPathComponent(event.id, isDirectory: true)
            let sessionsDir = eventDir.appendingPathComponent("sessions", isDirectory: true)
            guard !Self.isSymbolicLink(at: eventDir),
                  !Self.isSymbolicLink(at: sessionsDir),
                  let dirs = try? fm.contentsOfDirectory(at: sessionsDir, includingPropertiesForKeys: nil) else {
                continue
            }
            for dir in dirs {
                let name = dir.lastPathComponent
                if name.hasPrefix(".") { continue }
                if let valid = validateCommittedSession(at: dir, event: event) {
                    summaries.append(valid)
                } else {
                    var isDir: ObjCBool = false
                    if fm.fileExists(atPath: dir.path, isDirectory: &isDir), isDir.boolValue {
                        unreadableCount += 1
                    }
                }
            }
        }
        let sorted = summaries.sorted { $0.createdAt > $1.createdAt }
        let limited = limit >= sorted.count ? sorted : Array(sorted.prefix(max(0, limit)))
        return SessionScanReport(sessions: limited, totalCommitted: sorted.count, unreadableCount: unreadableCount)
    }

    /// Fast read-only listing of committed sessions for a specific event (or all events when `eventID == nil`).
    public func listSessions(eventID: String? = nil, limit: Int = 200) -> [SessionSummary] {
        scanSessions(eventID: eventID, limit: limit).sessions
    }

    /// Saves a completed capture session atomically by staging all files + `session.json` into a hidden sibling
    /// directory and swapping it into `sessions/<sid>/` so Watchlist scans and crashes never observe partial revisions.
    public func saveCompletedSession(
        event: EventRecord,
        captureImages: [Data],
        collageJPEG: Data,
        animatedGIF: Data? = nil,
        liveStripMP4: Data? = nil,
        liveReelMP4: Data? = nil,
        shareURL: String? = nil,
        existingSessionID: String? = nil
    ) throws -> SessionSummary {
        guard Self.isValidSinglePathComponent(event.id) else {
            throw NSError(domain: "InfiBooth.SessionStore", code: 400, userInfo: [NSLocalizedDescriptionKey: "Invalid event ID."])
        }
        let sanitizedExisting: String? = existingSessionID.flatMap { raw in
            let cleaned = raw
                .trimmingCharacters(in: .whitespacesAndNewlines)
                .replacingOccurrences(of: "/", with: "")
                .replacingOccurrences(of: "..", with: "")
            return Self.isValidSinglePathComponent(cleaned) ? cleaned : nil
        }
        let sid = sanitizedExisting ?? String(UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(12).lowercased())
        let eventDir = paths.eventsDir.appendingPathComponent(event.id, isDirectory: true)
        let sessionsRoot = eventDir.appendingPathComponent("sessions", isDirectory: true)
        guard !Self.isSymbolicLink(at: paths.eventsDir),
              !Self.isSymbolicLink(at: eventDir),
              !Self.isSymbolicLink(at: sessionsRoot) else {
            throw NSError(domain: "InfiBooth.SessionStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to save session through a symbolic link."])
        }
        let sessionDir = sessionsRoot.appendingPathComponent(sid, isDirectory: true)
        guard !Self.isSymbolicLink(at: sessionDir) else {
            throw NSError(domain: "InfiBooth.SessionStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to overwrite a symlinked session directory."])
        }
        let stagingDir = sessionsRoot.appendingPathComponent(".staging-\(sid)-\(UUID().uuidString.prefix(8).lowercased())", isDirectory: true)
        let originalsDir = stagingDir.appendingPathComponent("originals", isDirectory: true)
        let outputsDir = stagingDir.appendingPathComponent("outputs", isDirectory: true)
        let fm = FileManager.default
        let stagingPathKey = stagingDir.standardizedFileURL.path
        ActiveStagingRegistry.shared.register(stagingPathKey)
        try fm.createDirectory(at: originalsDir, withIntermediateDirectories: true)
        try fm.createDirectory(at: outputsDir, withIntermediateDirectories: true)

        var committed = false
        defer {
            ActiveStagingRegistry.shared.unregister(stagingPathKey)
            if !committed {
                try? fm.removeItem(at: stagingDir)
            }
        }

        var captureNames: [String] = []
        for (idx, imgData) in captureImages.enumerated() {
            let name = String(format: "photo_%02d.jpg", idx + 1)
            try imgData.write(to: originalsDir.appendingPathComponent(name), options: .atomic)
            captureNames.append("originals/\(name)")
        }
        try collageJPEG.write(to: outputsDir.appendingPathComponent("collage.jpg"), options: .atomic)
        var hasSmallPreview = false
        if let smallJPEG = CollageRenderer.thumbnailJPEGData(from: collageJPEG, maxPixelSize: 360) {
            if (try? smallJPEG.write(to: outputsDir.appendingPathComponent("collage_small.jpg"), options: .atomic)) != nil {
                hasSmallPreview = true
            }
        }
        var outputs: [[String: String]] = [["path": "outputs/collage.jpg", "kind": "collage"]]
        var hasGIF = false
        if let gifData = animatedGIF, !gifData.isEmpty {
            try gifData.write(to: outputsDir.appendingPathComponent("animated.gif"), options: .atomic)
            hasGIF = true
            outputs.append(["path": "outputs/animated.gif", "kind": "gif"])
        }
        var hasLiveStrip = false
        if let stripData = liveStripMP4, !stripData.isEmpty {
            try stripData.write(to: outputsDir.appendingPathComponent("live_strip.mp4"), options: .atomic)
            hasLiveStrip = true
            outputs.append(["path": "outputs/live_strip.mp4", "kind": "live_strip"])
        }
        var hasLiveReel = false
        if let reelData = liveReelMP4, !reelData.isEmpty {
            try reelData.write(to: outputsDir.appendingPathComponent("live_reel.mp4"), options: .atomic)
            hasLiveReel = true
            outputs.append(["path": "outputs/live_reel.mp4", "kind": "live_reel"])
        }

        let hasMotion = MotionPhotoPacker.hasMotionPhotoHeader(in: collageJPEG)
        let now = Date().ISO8601Format()
        var record: [String: Any] = [
            "schema_version": 1,
            "id": sid,
            "event_id": event.id,
            "created_at": now,
            "status": "completed",
            "capture_count": captureImages.count,
            "has_motion_photo": hasMotion,
            "captures": captureNames,
            "outputs": outputs,
        ]
        if let url = shareURL { record["share_url"] = url }
        let jsonData = try JSONSerialization.data(withJSONObject: record, options: [.prettyPrinted, .sortedKeys])
        try jsonData.write(to: stagingDir.appendingPathComponent("session.json"), options: .atomic)

        if fm.fileExists(atPath: sessionDir.path) {
            guard !Self.isSymbolicLink(at: sessionDir) else {
                throw NSError(domain: "InfiBooth.SessionStore", code: 403, userInfo: [NSLocalizedDescriptionKey: "Refusing to overwrite a symlinked session directory."])
            }
            _ = try fm.replaceItemAt(sessionDir, withItemAt: stagingDir)
        } else {
            try fm.moveItem(at: stagingDir, to: sessionDir)
        }
        committed = true

        let finalOutputs = sessionDir.appendingPathComponent("outputs", isDirectory: true)
        let collageURL = finalOutputs.appendingPathComponent("collage.jpg")
        let previewURL = hasSmallPreview ? finalOutputs.appendingPathComponent("collage_small.jpg") : collageURL
        let gifURL = hasGIF ? finalOutputs.appendingPathComponent("animated.gif") : nil
        let liveStripURL = hasLiveStrip ? finalOutputs.appendingPathComponent("live_strip.mp4") : nil
        let liveReelURL = hasLiveReel ? finalOutputs.appendingPathComponent("live_reel.mp4") : nil

        return SessionSummary(
            id: sid, eventID: event.id, eventName: event.name,
            createdAt: now, status: "completed", captureCount: captureImages.count,
            directory: sessionDir, previewImageURL: previewURL, fullImageURL: collageURL, hasMotionPhoto: hasMotion,
            gifURL: gifURL, liveStripURL: liveStripURL, liveReelURL: liveReelURL, shareURL: shareURL
        )
    }

    /// Deletes a single session folder safely after verifying exact event+session path match and no symlinks in the parent chain.
    public func deleteSession(_ session: SessionSummary) throws {
        let fm = FileManager.default
        guard Self.isValidSinglePathComponent(session.eventID),
              Self.isValidSinglePathComponent(session.id),
              !Self.isSymbolicLink(at: session.directory) else {
            throw NSError(
                domain: "InfiBooth.SessionStore",
                code: 403,
                userInfo: [NSLocalizedDescriptionKey: "Refusing to delete an invalid or symlinked session directory."]
            )
        }
        let eventDir = paths.eventsDir.appendingPathComponent(session.eventID, isDirectory: true)
        let sessionsDir = eventDir.appendingPathComponent("sessions", isDirectory: true)
        guard !Self.isSymbolicLink(at: paths.eventsDir),
              !Self.isSymbolicLink(at: eventDir),
              !Self.isSymbolicLink(at: sessionsDir) else {
            throw NSError(
                domain: "InfiBooth.SessionStore",
                code: 403,
                userInfo: [NSLocalizedDescriptionKey: "Refusing to delete through a symlinked archive directory."]
            )
        }
        let expectedDir = sessionsDir.appendingPathComponent(session.id, isDirectory: true)
        let expectedPath = expectedDir.resolvingSymlinksInPath().standardizedFileURL.path
        let actualPath = session.directory.resolvingSymlinksInPath().standardizedFileURL.path
        guard actualPath == expectedPath else {
            throw NSError(
                domain: "InfiBooth.SessionStore",
                code: 403,
                userInfo: [NSLocalizedDescriptionKey: "Refusing to delete a session directory that does not match its event and session ID."]
            )
        }
        if fm.fileExists(atPath: expectedDir.path) {
            try fm.removeItem(at: expectedDir)
        }
    }

    /// Exports all final collages (and optional GIFs under `GIFs/`) into a client-ready folder.
    public func exportEventSessions(
        eventID: String?,
        eventName: String,
        to parentDirectory: URL
    ) throws -> EventExportSummary {
        let fm = FileManager.default
        try fm.createDirectory(at: parentDirectory, withIntermediateDirectories: true)

        let safeName = eventName
            .replacingOccurrences(of: "/", with: "-")
            .replacingOccurrences(of: ":", with: "-")
            .replacingOccurrences(of: "..", with: "-")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        let baseLabel = safeName.isEmpty ? "InfiBooth" : safeName

        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.dateFormat = "yyyyMMdd-HHmmss"
        let stamp = formatter.string(from: Date())

        var destDir = parentDirectory.appendingPathComponent("\(baseLabel)-Export-\(stamp)", isDirectory: true)
        var suffix = 2
        while fm.fileExists(atPath: destDir.path) {
            destDir = parentDirectory.appendingPathComponent("\(baseLabel)-Export-\(stamp)-\(suffix)", isDirectory: true)
            suffix += 1
        }
        try fm.createDirectory(at: destDir, withIntermediateDirectories: true)

        // M1: Export all committed sessions without an arbitrary cap.
        let ordered = listSessions(eventID: eventID, limit: Int.max).sorted { $0.createdAt < $1.createdAt }
        var collageCount = 0
        var gifCount = 0
        var videoCount = 0
        let gifDir = destDir.appendingPathComponent("GIFs", isDirectory: true)
        let videoDir = destDir.appendingPathComponent("Videos", isDirectory: true)

        for (index, sess) in ordered.enumerated() {
            let shortID = String(sess.id.prefix(8)).lowercased()
            let seq = String(format: "%03d", index + 1)
            if let src = sess.fullImageURL ?? sess.previewImageURL, fm.fileExists(atPath: src.path) {
                let ext = src.pathExtension.isEmpty ? "jpg" : src.pathExtension.lowercased()
                let prefix = sess.hasMotionPhoto ? "MVIMG_" : ""
                let dst = destDir.appendingPathComponent("\(prefix)\(seq)_\(shortID).\(ext)")
                try fm.copyItem(at: src, to: dst)
                collageCount += 1
            }
            if let gifSrc = sess.gifURL, fm.fileExists(atPath: gifSrc.path) {
                if !fm.fileExists(atPath: gifDir.path) {
                    try fm.createDirectory(at: gifDir, withIntermediateDirectories: true)
                }
                let gifDst = gifDir.appendingPathComponent("\(seq)_\(shortID).gif")
                try fm.copyItem(at: gifSrc, to: gifDst)
                gifCount += 1
            }
            for (videoSrc, suffix) in [(sess.liveStripURL, "live_strip"), (sess.liveReelURL, "live_reel")] {
                if let videoSrc, fm.fileExists(atPath: videoSrc.path) {
                    if !fm.fileExists(atPath: videoDir.path) {
                        try fm.createDirectory(at: videoDir, withIntermediateDirectories: true)
                    }
                    let videoDst = videoDir.appendingPathComponent("\(seq)_\(shortID)_\(suffix).mp4")
                    try fm.copyItem(at: videoSrc, to: videoDst)
                    videoCount += 1
                }
            }
        }

        return EventExportSummary(destinationURL: destDir, collageCount: collageCount, gifCount: gifCount, videoCount: videoCount)
    }
}

/// Comment-preserving INI reader/writer for `config.ini` (`[Operator]` theme/accent + `[Camera]` backend).
public struct StudioPreferencesStore: Sendable {
    public let paths: AppPaths

    public init(paths: AppPaths = AppPaths()) {
        self.paths = paths
    }

    public func readValue(section: String, key: String, default defaultValue: String = "") -> String {
        guard let text = try? String(contentsOf: paths.configFile, encoding: .utf8) else {
            return defaultValue
        }
        let lines = text.components(separatedBy: .newlines)
        var inSection = false
        for line in lines {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if trimmed.hasPrefix("[") && trimmed.hasSuffix("]") {
                inSection = trimmed.lowercased() == "[\(section.lowercased())]"
                continue
            }
            guard inSection, !trimmed.isEmpty, !trimmed.hasPrefix("#"), !trimmed.hasPrefix(";"),
                  let eq = trimmed.firstIndex(of: "=") else { continue }
            let k = trimmed[..<eq].trimmingCharacters(in: .whitespaces)
            if k.caseInsensitiveCompare(key) == .orderedSame {
                let raw = trimmed[trimmed.index(after: eq)...].trimmingCharacters(in: .whitespaces)
                return raw.isEmpty ? defaultValue : raw
            }
        }
        return defaultValue
    }

    private static let ioQueue = DispatchQueue(label: "infibooth.prefs.io")

    public func writeValue(section: String, key: String, value: String) {
        writeBatch([(section: section, key: key, value: value)])
    }

    public func writeBatch(_ updates: [(section: String, key: String, value: String)]) {
        guard !updates.isEmpty else { return }
        Self.ioQueue.sync {
            let fm = FileManager.default
            var existing = ""
            if fm.fileExists(atPath: paths.configFile.path) {
                if let text = try? String(contentsOf: paths.configFile, encoding: .utf8) {
                    existing = text
                } else {
                    // H10: Back up malformed/non-UTF8 config.ini before overwriting with clean preferences.
                    let backup = paths.configFile
                        .deletingLastPathComponent()
                        .appendingPathComponent("config.ini.corrupt-\(Int(Date().timeIntervalSince1970))")
                    try? fm.copyItem(at: paths.configFile, to: backup)
                }
            }
            var lines = existing.isEmpty ? [] : existing.components(separatedBy: .newlines)

            for update in updates {
                let header = "[\(update.section)]"
                var sectionStart: Int?
                var sectionEnd = lines.count

                for (i, line) in lines.enumerated() {
                    let trimmed = line.trimmingCharacters(in: .whitespaces)
                    if trimmed.caseInsensitiveCompare(header) == .orderedSame {
                        sectionStart = i
                    } else if sectionStart != nil && trimmed.hasPrefix("[") && trimmed.hasSuffix("]") {
                        sectionEnd = i
                        break
                    }
                }

                let replacement = "\(update.key) = \(update.value)"
                if let start = sectionStart {
                    var replaced = false
                    for i in (start + 1)..<sectionEnd {
                        let trimmed = lines[i].trimmingCharacters(in: .whitespaces)
                        if !trimmed.hasPrefix("#"), let eq = trimmed.firstIndex(of: "=") {
                            let k = trimmed[..<eq].trimmingCharacters(in: .whitespaces)
                            if k.caseInsensitiveCompare(update.key) == .orderedSame {
                                lines[i] = replacement
                                replaced = true
                                break
                            }
                        }
                    }
                    if !replaced {
                        lines.insert(replacement, at: sectionEnd)
                    }
                } else {
                    if let last = lines.last, !last.trimmingCharacters(in: .whitespaces).isEmpty {
                        lines.append("")
                    }
                    lines.append(header)
                    lines.append(replacement)
                }
            }

            try? FileManager.default.createDirectory(at: paths.configFile.deletingLastPathComponent(), withIntermediateDirectories: true)
            try? (lines.joined(separator: "\n") + "\n").write(to: paths.configFile, atomically: true, encoding: .utf8)
        }
    }
}
