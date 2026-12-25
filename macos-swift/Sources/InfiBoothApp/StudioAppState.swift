import AppKit
import Foundation
import InfiBoothCore
import SwiftUI

public enum StudioTab: String, CaseIterable, Identifiable, Sendable {
    case capture = "Capture"
    case frames = "Frames"
    case events = "Events"
    case sessions = "Sessions"
    case sharing = "Sharing"
    case camera = "Camera"
    case settings = "Settings"

    public var id: String { rawValue }

    /// The 6 operational workspaces shown in the center segmented bar.
    public static let primaryTabs: [StudioTab] = [.capture, .frames, .events, .sessions, .sharing, .camera]
}

public enum StudioDensity: String, CaseIterable, Identifiable, Sendable {
    case compact = "compact"
    case standard = "standard"
    case comfortable = "comfortable"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .compact: return "Compact"
        case .standard: return "Standard"
        case .comfortable: return "Comfortable"
        }
    }

    public var scaleFactor: CGFloat {
        switch self {
        case .compact: return 0.90
        case .standard: return 1.00
        case .comfortable: return 1.14
        }
    }

    public var dynamicTypeSize: DynamicTypeSize {
        switch self {
        case .compact: return .small
        case .standard: return .medium
        case .comfortable: return .large
        }
    }

    public var preferredControlSize: ControlSize {
        switch self {
        case .compact: return .small
        case .standard: return .regular
        case .comfortable: return .large
        }
    }
}

public enum CanvasBackdropStyle: String, CaseIterable, Identifiable, Sendable {
    case dotGrid = "dot_grid"
    case crosshair = "crosshair"
    case plain = "plain"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .dotGrid: return "Dot Grid"
        case .crosshair: return "Crosshair"
        case .plain: return "Clean Matte"
        }
    }
}

@MainActor
public final class StudioAppState: ObservableObject {
    public let paths: AppPaths
    public let store: EventAndSessionStore
    public let prefs: StudioPreferencesStore
    public let drive: GoogleDriveClient
    public let camera: CameraEngine

    @Published public var hasEnteredEvent: Bool = false
    @Published public var activeTab: StudioTab = .capture
    @Published public var themeID: StudioThemeID
    @Published public var customAccent: String

    // Personalization & Workspace preferences
    @Published public var studioName: String {
        didSet { prefs.writeValue(section: "Operator", key: "STUDIO_NAME", value: studioName) }
    }
    @Published public var uiDensity: StudioDensity {
        didSet { prefs.writeValue(section: "Operator", key: "UI_DENSITY", value: uiDensity.rawValue) }
    }
    /// User-adjustable overall UI zoom/scale (0.90 ... 1.40, default 1.10 for comfortable legibility).
    @Published public var uiScale: Double {
        didSet { prefs.writeValue(section: "Operator", key: "UI_SCALE", value: String(format: "%.2f", uiScale)) }
    }

    public var effectiveScaleFactor: CGFloat {
        CGFloat(uiScale)
    }

    public var effectiveDynamicTypeSize: DynamicTypeSize {
        switch uiScale {
        case ..<0.95: return .small
        case 0.95..<1.05: return .medium
        case 1.05..<1.18: return .large
        case 1.18..<1.30: return .xLarge
        default: return .xxLarge
        }
    }

    public var effectiveControlSize: ControlSize {
        switch uiScale {
        case ..<0.98: return .small
        case 0.98..<1.22: return .regular
        default: return .large
        }
    }
    @Published public var canvasBackdrop: CanvasBackdropStyle {
        didSet { prefs.writeValue(section: "Operator", key: "CANVAS_BACKDROP", value: canvasBackdrop.rawValue) }
    }
    @Published public var panelsSwapped: Bool {
        didSet { prefs.writeValue(section: "Operator", key: "PANELS_SWAPPED", value: panelsSwapped ? "true" : "false") }
    }

    // Customizable Top Header items
    @Published public var showVersionInToolbar: Bool {
        didSet { prefs.writeValue(section: "Operator", key: "TOOLBAR_VERSION", value: showVersionInToolbar ? "true" : "false") }
    }
    @Published public var showCameraChipInToolbar: Bool {
        didSet { prefs.writeValue(section: "Operator", key: "TOOLBAR_CAMERA", value: showCameraChipInToolbar ? "true" : "false") }
    }
    @Published public var showPhotosInToolbar: Bool {
        didSet { prefs.writeValue(section: "Operator", key: "TOOLBAR_PHOTOS", value: showPhotosInToolbar ? "true" : "false") }
    }
    @Published public var showSettingsLabel: Bool {
        didSet { prefs.writeValue(section: "Operator", key: "TOOLBAR_SETTINGS_LABEL", value: showSettingsLabel ? "true" : "false") }
    }

    // Canvas default aids
    @Published public var defaultSnap: Bool {
        didSet { prefs.writeValue(section: "Operator", key: "DEFAULT_SNAP", value: defaultSnap ? "true" : "false") }
    }
    @Published public var defaultGuides: Bool {
        didSet { prefs.writeValue(section: "Operator", key: "DEFAULT_GUIDES", value: defaultGuides ? "true" : "false") }
    }
    @Published public var defaultMeasurements: Bool {
        didSet { prefs.writeValue(section: "Operator", key: "DEFAULT_MEASUREMENTS", value: defaultMeasurements ? "true" : "false") }
    }

    @Published public var events: [EventRecord] = []
    /// Cached per-event `(frames, sessions)` counts so SwiftUI views never hit the disk during render.
    @Published public var eventStats: [String: (frames: Int, sessions: Int)] = [:]
    @Published public var selectedEventID: String? {
        didSet {
            if selectedEventID != oldValue {
                sessionsEventFilterID = selectedEventID
                // Only load heavy templates/sessions when inside an event workspace;
                // clicking cards in the Event Launcher stays 0ms instantaneous.
                if hasEnteredEvent {
                    reloadTemplatesForActiveEvent()
                    refreshSessionsAsync()
                }
            }
        }
    }
    /// Frames belonging strictly to the currently selected event.
    @Published public var templates: [(filename: String, url: URL, name: String)] = []
    /// Shared/legacy templates in `templates/` available for one-click import into an event.
    @Published public var sharedTemplates: [(filename: String, url: URL, name: String)] = []
    @Published public var activeTemplateURL: URL?

    public var activeEvent: EventRecord? {
        events.first(where: { $0.id == selectedEventID })
    }

    @Published public var editor: LayoutEditorEngine = LayoutEditorEngine()
    @Published public var sessions: [SessionSummary] = []
    @Published public var selectedSessionID: String?
    @Published public var sessionsEventFilterID: String?

    // Google Drive & Sharing preferences
    @Published public var driveFolderInput: String {
        didSet { prefs.writeValue(section: "Sharing", key: "DRIVE_FOLDER", value: driveFolderInput) }
    }
    @Published public var driveAutoUpload: Bool {
        didSet { prefs.writeValue(section: "Sharing", key: "AUTO_UPLOAD", value: driveAutoUpload ? "true" : "false") }
    }
    @Published public var driveMakePublic: Bool {
        didSet { prefs.writeValue(section: "Sharing", key: "MAKE_PUBLIC", value: driveMakePublic ? "true" : "false") }
    }
    @Published public var qrCaption: String {
        didSet { prefs.writeValue(section: "Sharing", key: "QR_CAPTION", value: qrCaption) }
    }
    @Published public var lastUploadedShareURL: String?
    @Published public var driveUploadStatus: String = ""
    @Published public var isUploadingToDrive: Bool = false

    /// Extracts a clean Google Drive folder ID from either a full Drive URL or a raw ID.
    public var resolvedDriveFolderID: String {
        let trimmed = driveFolderInput.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "" }
        if let range = trimmed.range(of: "/folders/") {
            let after = trimmed[range.upperBound...]
            let idPart = after.split(whereSeparator: { $0 == "?" || $0 == "/" || $0 == "#" }).first
            return idPart.map(String.init) ?? ""
        }
        return trimmed
    }

    public var resolvedDriveFolderURL: String? {
        let fid = resolvedDriveFolderID
        guard !fid.isEmpty else { return nil }
        return "https://drive.google.com/drive/folders/\(fid)"
    }

    @Published public var cameraBackend: CameraBackendMode = .auto
    @Published public var statusMessage: String = "Ready"

    // Shared zoom state for Cmd+ / Cmd- / Cmd0 across Event Launcher, Frames, and Sessions
    @Published public var canvasZoom: CGFloat = 1.0
    @Published public var browserZoom: CGFloat = 1.0

    public func zoomIn() {
        if hasEnteredEvent && activeTab == .frames {
            canvasZoom = min(3.0, round((canvasZoom + 0.15) * 100) / 100)
        } else {
            browserZoom = min(1.8, round((browserZoom + 0.15) * 100) / 100)
        }
    }

    public func zoomOut() {
        if hasEnteredEvent && activeTab == .frames {
            canvasZoom = max(0.35, round((canvasZoom - 0.15) * 100) / 100)
        } else {
            browserZoom = max(0.7, round((browserZoom - 0.15) * 100) / 100)
        }
    }

    public func resetZoom() {
        if hasEnteredEvent && activeTab == .frames {
            canvasZoom = 1.0
        } else {
            browserZoom = 1.0
        }
    }

    // Capture session state
    @Published public var capturedPhotos: [NSImage] = []
    @Published public var countdownValue: Int?
    @Published public var captureModeAutomatic: Bool = true
    @Published public var lastProofImage: NSImage?

    public var palette: StudioPalette {
        StudioPalette.palette(for: themeID, customAccent: customAccent.isEmpty ? nil : customAccent)
    }

    public init(paths: AppPaths = AppPaths()) {
        self.paths = paths
        self.store = EventAndSessionStore(paths: paths)
        self.prefs = StudioPreferencesStore(paths: paths)
        self.drive = GoogleDriveClient(paths: paths)
        self.camera = CameraEngine()

        try? paths.ensureDirectories()
        self.themeID = StudioThemeID.resolve(prefs.readValue(section: "Operator", key: "THEME", default: "studio_stone"))
        self.customAccent = prefs.readValue(section: "Operator", key: "ACCENT", default: "")
        self.studioName = prefs.readValue(section: "Operator", key: "STUDIO_NAME", default: "InfiBooth")
        self.uiDensity = StudioDensity(rawValue: prefs.readValue(section: "Operator", key: "UI_DENSITY", default: "standard")) ?? .standard
        let savedScale = Double(prefs.readValue(section: "Operator", key: "UI_SCALE", default: "1.10")) ?? 1.10
        self.uiScale = min(1.40, max(0.90, savedScale))
        self.canvasBackdrop = CanvasBackdropStyle(rawValue: prefs.readValue(section: "Operator", key: "CANVAS_BACKDROP", default: "dot_grid")) ?? .dotGrid
        self.panelsSwapped = prefs.readValue(section: "Operator", key: "PANELS_SWAPPED", default: "false").lowercased() == "true"

        self.showVersionInToolbar = prefs.readValue(section: "Operator", key: "TOOLBAR_VERSION", default: "true").lowercased() != "false"
        self.showCameraChipInToolbar = prefs.readValue(section: "Operator", key: "TOOLBAR_CAMERA", default: "true").lowercased() != "false"
        self.showPhotosInToolbar = prefs.readValue(section: "Operator", key: "TOOLBAR_PHOTOS", default: "true").lowercased() != "false"
        self.showSettingsLabel = prefs.readValue(section: "Operator", key: "TOOLBAR_SETTINGS_LABEL", default: "false").lowercased() == "true"

        self.defaultSnap = prefs.readValue(section: "Operator", key: "DEFAULT_SNAP", default: "true").lowercased() != "false"
        self.defaultGuides = prefs.readValue(section: "Operator", key: "DEFAULT_GUIDES", default: "true").lowercased() != "false"
        self.defaultMeasurements = prefs.readValue(section: "Operator", key: "DEFAULT_MEASUREMENTS", default: "true").lowercased() != "false"

        self.driveFolderInput = prefs.readValue(section: "Sharing", key: "DRIVE_FOLDER", default: "")
        self.driveAutoUpload = prefs.readValue(section: "Sharing", key: "AUTO_UPLOAD", default: "false").lowercased() == "true"
        self.driveMakePublic = prefs.readValue(section: "Sharing", key: "MAKE_PUBLIC", default: "true").lowercased() != "false"
        self.qrCaption = prefs.readValue(section: "Sharing", key: "QR_CAPTION", default: "Scan to download your photos")

        let savedBackend = prefs.readValue(section: "Camera", key: "BACKEND", default: "auto").lowercased()
        self.cameraBackend = CameraBackendMode(rawValue: savedBackend) ?? .auto

        reloadLibrary()
        camera.connect(backend: cameraBackend)
    }

    public func enterEvent(_ event: EventRecord, openTab: StudioTab = .capture) {
        hasEnteredEvent = true
        selectedEventID = event.id
        sessionsEventFilterID = event.id
        reloadTemplatesForActiveEvent()
        refreshSessionsAsync()
        activeTab = openTab
    }

    public func returnToEventLauncher() {
        hasEnteredEvent = false
        reloadLibrary()
    }

    public func reloadLibrary() {
        events = store.listEvents()
        refreshEventStats()
        if selectedEventID == nil || !events.contains(where: { $0.id == selectedEventID }) {
            selectedEventID = events.first?.id
        }
        if sessionsEventFilterID == nil {
            sessionsEventFilterID = selectedEventID
        }
        sharedTemplates = store.listTemplates()
        reloadTemplatesForActiveEvent()
        refreshSessions()
    }

    public func refreshEventStats() {
        var next: [String: (frames: Int, sessions: Int)] = [:]
        for ev in events {
            next[ev.id] = (
                frames: store.countTemplates(forEventID: ev.id),
                sessions: store.countSessions(eventID: ev.id)
            )
        }
        eventStats = next
    }

    public func reloadTemplatesForActiveEvent() {
        if let eventID = selectedEventID {
            templates = store.listTemplates(forEventID: eventID)
        } else {
            templates = []
        }

        if let active = activeTemplateURL, templates.contains(where: { $0.url == active }) {
            return
        }
        if let first = templates.first {
            loadTemplate(url: first.url)
        } else {
            activeTemplateURL = nil
            editor = LayoutEditorEngine(document: LayoutDocument(name: "Untitled 2x6 Strip", page: LayoutPage(width: 600, height: 1800)))
            _ = editor.addPhotoLayer()
            editor.isDirty = false
        }
    }

    public func loadTemplate(url: URL) {
        if let doc = try? LayoutDocument.load(from: url) {
            editor = LayoutEditorEngine(document: doc)
            activeTemplateURL = url
            statusMessage = "Loaded \(doc.name)"
        }
    }

    @discardableResult
    public func createNewTemplate(name: String, width: Int, height: Int, dpi: Int = 300) -> URL? {
        var engine = LayoutEditorEngine(document: LayoutDocument(name: name, page: LayoutPage(width: width, height: height, dpi: dpi)))
        _ = engine.addPhotoLayer()
        editor = engine
        activeTemplateURL = nil
        saveCurrentTemplate(asCopy: true)
        return activeTemplateURL
    }

    public func saveCurrentTemplate(asCopy: Bool = false) {
        let baseDir: URL
        if let eventID = selectedEventID {
            baseDir = store.templatesDir(forEventID: eventID)
        } else {
            baseDir = paths.templatesDir
        }
        let filename: String
        if asCopy || activeTemplateURL == nil || activeTemplateURL?.deletingLastPathComponent() != baseDir {
            let safe = editor.document.name.replacingOccurrences(of: "/", with: "-")
            filename = "\(safe)-\(Int(Date().timeIntervalSince1970)).json"
        } else {
            filename = activeTemplateURL!.lastPathComponent
        }
        let target = baseDir.appendingPathComponent(filename)
        do {
            try FileManager.default.createDirectory(at: baseDir, withIntermediateDirectories: true)
            try editor.document.save(to: target)
            editor.isDirty = false
            activeTemplateURL = target
            if let eventID = selectedEventID {
                templates = store.listTemplates(forEventID: eventID)
                refreshEventStats()
            } else {
                templates = store.listTemplates()
            }
            statusMessage = "Saved \(editor.document.name)"
        } catch {
            statusMessage = "Save failed: \(error.localizedDescription)"
        }
    }

    public func importSharedTemplate(url: URL) {
        guard let eventID = selectedEventID else { return }
        if let imported = try? store.importSharedTemplate(url: url, toEventID: eventID) {
            templates = store.listTemplates(forEventID: eventID)
            loadTemplate(url: imported)
            refreshEventStats()
            statusMessage = "Imported frame into event"
        }
    }

    public func duplicateTemplate(url: URL) {
        if let copyURL = try? store.duplicateTemplate(url: url, forEventID: selectedEventID) {
            reloadTemplatesForActiveEvent()
            loadTemplate(url: copyURL)
            refreshEventStats()
        }
    }

    public func deleteTemplate(url: URL) {
        try? store.deleteTemplate(url: url)
        if activeTemplateURL == url { activeTemplateURL = nil }
        reloadTemplatesForActiveEvent()
        refreshEventStats()
        statusMessage = "Deleted frame"
    }

    public func applyTheme(_ id: StudioThemeID, accent: String? = nil) {
        themeID = id
        prefs.writeValue(section: "Operator", key: "THEME", value: id.rawValue)
        if let acc = accent {
            customAccent = acc
            prefs.writeValue(section: "Operator", key: "ACCENT", value: acc)
        }
    }

    public func setCameraBackend(_ mode: CameraBackendMode) {
        cameraBackend = mode
        prefs.writeValue(section: "Camera", key: "BACKEND", value: mode.rawValue)
        camera.connect(backend: mode)
    }

    public func refreshSessions() {
        refreshSessionsAsync()
    }

    public func refreshSessionsAsync() {
        let filterID = sessionsEventFilterID
        let storeCopy = store
        Task.detached(priority: .userInitiated) {
            let loaded = storeCopy.listSessions(eventID: filterID)
            await MainActor.run { [weak self] in
                guard let self else { return }
                self.sessions = loaded
                if self.selectedSessionID == nil || !loaded.contains(where: { $0.id == self.selectedSessionID }) {
                    self.selectedSessionID = loaded.first?.id
                }
            }
        }
    }

    public func openPhotosFolder() {
        try? FileManager.default.createDirectory(at: paths.exportsDir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(paths.exportsDir)
    }

    public func openTemplatesFolder() {
        try? FileManager.default.createDirectory(at: paths.templatesDir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(paths.templatesDir)
    }

    public func openDataRootFolder() {
        try? paths.ensureDirectories()
        NSWorkspace.shared.open(paths.dataRoot)
    }

    public func startCaptureSequence() {
        guard countdownValue == nil else { return }
        let needed = max(1, editor.document.captureCount)
        let activeEvent = events.first(where: { $0.id == selectedEventID })
        let countdownSeconds = max(1, activeEvent?.settings.countdown ?? 3)
        let betweenDelay = max(0, activeEvent?.settings.betweenShotDelay ?? 1)
        Task {
            for take in 0..<needed {
                if take > 0 && betweenDelay > 0 {
                    try? await Task.sleep(nanoseconds: UInt64(betweenDelay) * 1_000_000_000)
                }
                for sec in stride(from: countdownSeconds, through: 1, by: -1) {
                    countdownValue = sec
                    try? await Task.sleep(nanoseconds: 700_000_000)
                }
                countdownValue = nil
                if let jpeg = camera.captureStillJPEG(), let img = NSImage(data: jpeg) {
                    if take < capturedPhotos.count {
                        capturedPhotos[take] = img
                    } else {
                        capturedPhotos.append(img)
                    }
                }
                lastProofImage = CollageRenderer.render(document: editor.document, photos: capturedPhotos, scale: 0.4)
                if !captureModeAutomatic { break }
            }
            if capturedPhotos.count >= needed, let ev = activeEvent,
               let finalImg = CollageRenderer.render(document: editor.document, photos: capturedPhotos, scale: 1.0),
               let collageData = CollageRenderer.jpegData(from: finalImg) {
                var uploadedURL: String?
                if driveAutoUpload && drive.isConfigured {
                    let fname = "\(ev.name)-\(Int(Date().timeIntervalSince1970)).jpg"
                    let fid = resolvedDriveFolderID
                    if let res = try? await drive.uploadJPEG(
                        data: collageData,
                        filename: fname,
                        folderID: fid.isEmpty ? nil : fid,
                        makePublic: driveMakePublic
                    ) {
                        uploadedURL = res.shareURL
                        lastUploadedShareURL = res.shareURL
                    }
                }
                let rawDatas = capturedPhotos.compactMap { CollageRenderer.jpegData(from: $0) }
                if let saved = try? store.saveCompletedSession(event: ev, captureImages: rawDatas, collageJPEG: collageData, shareURL: uploadedURL) {
                    statusMessage = "Saved session \(saved.id.prefix(8).uppercased())"
                    refreshEventStats()
                    refreshSessions()
                }
            }
        }
    }
    public func uploadLatestSessionToDrive() {
        guard !isUploadingToDrive else { return }
        guard drive.isConfigured else {
            driveUploadStatus = "Google Drive not signed in (missing gdrive_tokens.json)."
            return
        }
        guard let latest = sessions.first, let imgURL = latest.previewImageURL,
              let data = try? Data(contentsOf: imgURL) else {
            driveUploadStatus = "No completed session image found to upload."
            return
        }
        isUploadingToDrive = true
        driveUploadStatus = "Uploading \(latest.id.prefix(8).uppercased())…"
        let fid = resolvedDriveFolderID
        let makePub = driveMakePublic
        let driveClient = drive
        let filename = "\(latest.eventName)-\(latest.id.prefix(8)).jpg"
        Task {
            do {
                let result = try await driveClient.uploadJPEG(
                    data: data,
                    filename: filename,
                    folderID: fid.isEmpty ? nil : fid,
                    makePublic: makePub
                )
                lastUploadedShareURL = result.shareURL
                driveUploadStatus = "Uploaded to Google Drive."
            } catch {
                driveUploadStatus = error.localizedDescription
            }
            isUploadingToDrive = false
        }
    }
}

public extension Color {
    func toStudioHex() -> String? {
        let ns = NSColor(self).usingColorSpace(.sRGB)
        guard let c = ns else { return nil }
        let r = Int(round(c.redComponent * 255))
        let g = Int(round(c.greenComponent * 255))
        let b = Int(round(c.blueComponent * 255))
        return String(format: "#%02X%02X%02X", r, g, b)
    }
}
