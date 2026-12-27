import AppKit
import Foundation
import InfiBoothCore
import Observation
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

public enum FilterReviewStyle: String, CaseIterable, Identifiable, Sendable {
    case sheet = "sheet"
    case inline = "inline"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .sheet: return "Visitor Review Sheet"
        case .inline: return "Inline in Capture"
        }
    }
}

public enum FrameEditorCommand: Sendable {
    case newCustomFrame
    case importArtwork
    case autoPlaceFromOverlay
    case toggleSamplePreview
    case toggleOverlayVisibility
    case toggleCropMode
    case togglePixelGrid
    case toggleGuides
    case toggleSnap
    case toggleLeftSidebar
    case toggleRightInspector
}

@MainActor
@Observable
public final class StudioAppState {
    public let paths: AppPaths
    public let store: EventAndSessionStore
    public let prefs: StudioPreferencesStore
    public let drive: GoogleDriveClient
    public let watchlistScanner: SessionWatchlistScanner
    public let camera: CameraEngine

    public var hasEnteredEvent: Bool = false {
        didSet {
            updateCameraPreviewActivity()
            if !hasEnteredEvent && isCapturingSequence {
                cancelActiveCountdown()
            }
            if !hasEnteredEvent && (dryRunPreviewImage != nil || isRunningDryRun || !dryRunMetadataText.isEmpty) {
                clearDryRunPreview()
            }
        }
    }
    public var activeTab: StudioTab = .capture {
        didSet {
            updateCameraPreviewActivity()
            if activeTab != .capture && isCapturingSequence {
                cancelActiveCountdown()
            }
            if activeTab != .camera && (dryRunPreviewImage != nil || isRunningDryRun || !dryRunMetadataText.isEmpty) {
                clearDryRunPreview()
            }
        }
    }
    public var themeID: StudioThemeID
    public var customAccent: String
    public private(set) var palette: StudioPalette

    // Personalization & Workspace preferences (debounced background writes)
    public var studioName: String {
        didSet { schedulePrefWrite(section: "Operator", key: "STUDIO_NAME", value: studioName) }
    }
    public var uiDensity: StudioDensity {
        didSet { schedulePrefWrite(section: "Operator", key: "UI_DENSITY", value: uiDensity.rawValue) }
    }
    /// User-adjustable overall UI zoom/scale (0.90 ... 1.40, default 1.10 for comfortable legibility).
    public var uiScale: Double {
        didSet { schedulePrefWrite(section: "Operator", key: "UI_SCALE", value: String(format: "%.2f", uiScale)) }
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

    public var canvasBackdrop: CanvasBackdropStyle {
        didSet { schedulePrefWrite(section: "Operator", key: "CANVAS_BACKDROP", value: canvasBackdrop.rawValue) }
    }
    public var panelsSwapped: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "PANELS_SWAPPED", value: panelsSwapped ? "true" : "false") }
    }
    public var filterReviewStyle: FilterReviewStyle {
        didSet {
            schedulePrefWrite(section: "Operator", key: "FILTER_REVIEW_STYLE", value: filterReviewStyle.rawValue)
            if isReviewingPendingSession && isFiltersAllowedForActiveEvent {
                showVisitorReviewSheet = (filterReviewStyle == .sheet)
            }
        }
    }
    /// Master booth audio switch (also toggled from the Capture toolbar speaker button).
    public var countdownAudioEnabled: Bool {
        didSet {
            schedulePrefWrite(section: "Operator", key: "COUNTDOWN_AUDIO", value: countdownAudioEnabled ? "true" : "false")
            if !countdownAudioEnabled { audioPlayer.stopAll() }
        }
    }
    public var countdownSoundEnabled: Bool {
        didSet { schedulePrefWrite(section: "Audio", key: "COUNTDOWN_ENABLED", value: countdownSoundEnabled ? "true" : "false") }
    }
    public var countdownAudioMode: CountdownAudioMode {
        didSet { schedulePrefWrite(section: "Audio", key: "COUNTDOWN_MODE", value: countdownAudioMode.rawValue) }
    }
    public var shutterSoundEnabled: Bool {
        didSet { schedulePrefWrite(section: "Audio", key: "SHUTTER_ENABLED", value: shutterSoundEnabled ? "true" : "false") }
    }
    public var photoTakenSoundEnabled: Bool {
        didSet { schedulePrefWrite(section: "Audio", key: "PHOTO_TAKEN_ENABLED", value: photoTakenSoundEnabled ? "true" : "false") }
    }
    public var skippedSoundEnabled: Bool {
        didSet { schedulePrefWrite(section: "Audio", key: "SKIPPED_ENABLED", value: skippedSoundEnabled ? "true" : "false") }
    }
    public var customCountdownAudioPath: String {
        didSet { schedulePrefWrite(section: "Audio", key: "COUNTDOWN_FILE", value: customCountdownAudioPath) }
    }
    public var customShutterAudioPath: String {
        didSet { schedulePrefWrite(section: "Audio", key: "SHUTTER_FILE", value: customShutterAudioPath) }
    }
    public var customPhotoTakenAudioPath: String {
        didSet { schedulePrefWrite(section: "Audio", key: "PHOTO_TAKEN_FILE", value: customPhotoTakenAudioPath) }
    }
    public var customSkippedAudioPath: String {
        didSet { schedulePrefWrite(section: "Audio", key: "SKIPPED_FILE", value: customSkippedAudioPath) }
    }
    public var shutterFlashEnabled: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "SHUTTER_FLASH", value: shutterFlashEnabled ? "true" : "false") }
    }
    public var showCaptureCropGuide: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "CAPTURE_CROP_GUIDE", value: showCaptureCropGuide ? "true" : "false") }
    }

    // Customizable Top Header items
    public var showVersionInToolbar: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "TOOLBAR_VERSION", value: showVersionInToolbar ? "true" : "false") }
    }
    public var showCameraChipInToolbar: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "TOOLBAR_CAMERA", value: showCameraChipInToolbar ? "true" : "false") }
    }
    public var showPhotosInToolbar: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "TOOLBAR_PHOTOS", value: showPhotosInToolbar ? "true" : "false") }
    }
    public var showSettingsLabel: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "TOOLBAR_SETTINGS_LABEL", value: showSettingsLabel ? "true" : "false") }
    }

    // Canvas default aids
    public var defaultSnap: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "DEFAULT_SNAP", value: defaultSnap ? "true" : "false") }
    }
    public var defaultGuides: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "DEFAULT_GUIDES", value: defaultGuides ? "true" : "false") }
    }
    public var defaultMeasurements: Bool {
        didSet { schedulePrefWrite(section: "Operator", key: "DEFAULT_MEASUREMENTS", value: defaultMeasurements ? "true" : "false") }
    }

    public var events: [EventRecord] = []
    /// Cached per-event `(frames, sessions)` counts so SwiftUI views never hit disk during render.
    public var eventStats: [String: (frames: Int, sessions: Int)] = [:]
    public var selectedEventID: String? {
        didSet {
            if selectedEventID != oldValue {
                if isCapturingSequence {
                    cancelActiveCountdown()
                }
                resetPendingReviewState()
                capturedPhotos.removeAll()
                capturedRawJPEGs.removeAll()
                capturedLiveClips.removeAll()
                capturedPhotoFilters.removeAll()
                capturedPhotoBeauties.removeAll()
                filterSwatchesBySlot.removeAll()
                selectedRetakeSlotIndex = nil
                currentSessionID = nil
                lastProofImage = nil
                flushPendingEventDriveSave()
                sessionsEventFilterID = selectedEventID
                hydrateDriveFolderForSelectedEvent()
                syncFilterWithActiveEvent()
                if hasEnteredEvent && !suppressSelectionReload {
                    reloadTemplatesForActiveEventAsync()
                    refreshSessionsAsync()
                }
            }
        }
    }
    /// Frames belonging strictly to the currently selected event.
    public var templates: [(filename: String, url: URL, name: String)] = []
    /// Shared/legacy templates in `templates/` available for one-click import into an event.
    public var sharedTemplates: [(filename: String, url: URL, name: String)] = []
    public var activeTemplateURL: URL?
    public var templateThumbnailRevision: Int = 0

    public var activeEvent: EventRecord? {
        events.first(where: { $0.id == selectedEventID })
    }

    public var editor: LayoutEditorEngine = LayoutEditorEngine()
    public var layerClipboard: [LayoutLayer] = []
    public var frameCommandSeq: Int = 0
    public var pendingFrameCommand: FrameEditorCommand?
    public var editorToastSeq: Int = 0
    public var editorToastMessage: String = ""
    public var sessions: [SessionSummary] = []
    public var selectedSessionID: String?
    public var sessionsEventFilterID: String?
    public var isExportingSessions: Bool = false

    // Unsaved frame guard for navigation actions
    public var showUnsavedFrameAlert: Bool = false
    @ObservationIgnored private var pendingNavigationAction: (() -> Void)?

    // Google Drive Multi-Account & Watchlist Sharing
    public var driveOAuthClient: DriveOAuthClientConfig = DriveOAuthClientConfig()
    public var driveAccounts: [DriveAccount] = []
    public private(set) var hasLegacyDriveToken: Bool = false

    public var isDriveConfigured: Bool {
        !driveAccounts.isEmpty || hasLegacyDriveToken
    }

    public var selectedDriveAccountID: String {
        didSet { schedulePrefWrite(section: "Sharing", key: "DRIVE_ACCOUNT_ID", value: selectedDriveAccountID) }
    }
    public var driveFolderInput: String {
        didSet {
            guard !isHydratingDriveFolder else { return }
            if selectedEventID != nil {
                persistDriveFolderToActiveEvent(driveFolderInput)
            } else {
                globalDriveFolderFallback = driveFolderInput
                schedulePrefWrite(section: "Sharing", key: "DRIVE_FOLDER", value: driveFolderInput)
            }
        }
    }
    public var driveAutoUpload: Bool {
        didSet {
            schedulePrefWrite(section: "Sharing", key: "AUTO_UPLOAD", value: driveAutoUpload ? "true" : "false")
            restartWatchlistTimer()
        }
    }
    public var watchIntervalSeconds: Int {
        didSet {
            schedulePrefWrite(section: "Sharing", key: "WATCH_INTERVAL", value: String(watchIntervalSeconds))
            restartWatchlistTimer()
        }
    }
    public var uploadOriginalsToRaw: Bool {
        didSet { schedulePrefWrite(section: "Sharing", key: "UPLOAD_RAW", value: uploadOriginalsToRaw ? "true" : "false") }
    }
    public var driveFolderLayout: DriveFolderLayout {
        didSet { schedulePrefWrite(section: "Sharing", key: "DRIVE_FOLDER_LAYOUT", value: driveFolderLayout.rawValue) }
    }
    public var customWatchFolderPath: String {
        didSet { schedulePrefWrite(section: "Sharing", key: "CUSTOM_WATCH_FOLDER", value: customWatchFolderPath) }
    }
    public var driveMakePublic: Bool {
        didSet { schedulePrefWrite(section: "Sharing", key: "MAKE_PUBLIC", value: driveMakePublic ? "true" : "false") }
    }
    public var qrCaption: String {
        didSet { schedulePrefWrite(section: "Sharing", key: "QR_CAPTION", value: qrCaption) }
    }
    public var lastUploadedShareURL: String?
    public var driveUploadStatus: String = ""
    public var isUploadingToDrive: Bool = false
    public var isSigningInDrive: Bool = false
    public var watchlistUploadedCount: Int = 0
    public var watchlistPendingCount: Int = 0
    public var watchlistLogs: [String] = []

    public var activeDriveAccount: DriveAccount? {
        driveAccounts.first(where: { $0.id == selectedDriveAccountID }) ?? driveAccounts.first
    }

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

    public var cameraBackend: CameraBackendMode = .auto
    public var statusMessage: String = "Ready"

    // Shared zoom state for Cmd+ / Cmd- / Cmd0 across Event Launcher, Frames, and Sessions
    public var canvasZoom: CGFloat = 1.0
    public var browserZoom: CGFloat = 1.0

    // Capture session & non-destructive per-photo beauty + color filter review state
    public var capturedPhotos: [NSImage] = []
    @ObservationIgnored public var capturedRawJPEGs: [Data] = []
    @ObservationIgnored public var capturedLiveClips: [[LiveMotionFrame]] = []
    public var capturedPhotoFilters: [PhotoFilterPreset] = []
    public var capturedPhotoBeauties: [Bool] = []
    public var filterSwatchesBySlot: [Int: [PhotoFilterPreset: NSImage]] = [:]
    public var isReviewingPendingSession: Bool = false
    public var showVisitorReviewSheet: Bool = false
    public var isSavingPendingSession: Bool = false
    public var pendingReviewError: String? = nil
    public var selectedRetakeSlotIndex: Int?
    public var currentSessionID: String?
    public var countdownValue: Int?
    public var isWaitingForShutter: Bool = false
    public var isShutterFlashVisible: Bool = false
    public var isCapturingSequence: Bool = false
    public var captureModeAutomatic: Bool = true
    public var lastProofImage: NSImage?
    public var proofImage: NSImage?

    // Camera dry-run state (never written to sessions/ or uploaded)
    public var isRunningDryRun: Bool = false
    public var dryRunPreviewImage: NSImage?
    public var dryRunMetadataText: String = ""

    // Private async task bookkeeping
    @ObservationIgnored private var watchlistTimerTask: Task<Void, Never>?
    @ObservationIgnored private var pendingPrefWrites: [String: (section: String, key: String, value: String)] = [:]
    @ObservationIgnored private var prefFlushTask: Task<Void, Never>?
    @ObservationIgnored private var eventDriveSaveTask: Task<Void, Never>?
    @ObservationIgnored private var pendingEventDriveSave: EventRecord?
    @ObservationIgnored private var proofRenderTask: Task<Void, Never>?
    @ObservationIgnored private var captureTask: Task<Void, Never>?
    @ObservationIgnored private var shutterFlashTask: Task<Void, Never>?
    @ObservationIgnored private var dryRunTask: Task<Void, Never>?
    @ObservationIgnored private let audioPlayer = StudioAudioPlayer()
    @ObservationIgnored private var captureSequenceGeneration: UInt64 = 0
    @ObservationIgnored private var dryRunGeneration: UInt64 = 0
    @ObservationIgnored private var savePendingGeneration: UInt64 = 0
    @ObservationIgnored private var returnToReviewSheetAfterRetake: Bool = false
    @ObservationIgnored private var templateLoadTask: Task<Void, Never>?
    @ObservationIgnored private var activeTemplateLoadTask: Task<Void, Never>?
    @ObservationIgnored private var libraryLoadTask: Task<Void, Never>?
    @ObservationIgnored private var templateLoadGeneration: UInt64 = 0
    @ObservationIgnored private var sessionsLoadGeneration: UInt64 = 0
    @ObservationIgnored private var suppressSelectionReload: Bool = false
    @ObservationIgnored private var isHydratingDriveFolder: Bool = false
    @ObservationIgnored private var globalDriveFolderFallback: String = ""

    public init(paths: AppPaths = AppPaths()) {
        self.paths = paths
        self.store = EventAndSessionStore(paths: paths)
        self.prefs = StudioPreferencesStore(paths: paths)
        self.drive = GoogleDriveClient(paths: paths)
        self.watchlistScanner = SessionWatchlistScanner(paths: paths)
        self.camera = CameraEngine()

        try? paths.ensureDirectories()
        let resolvedTheme = StudioThemeID.resolve(prefs.readValue(section: "Operator", key: "THEME", default: "studio_stone"))
        let savedAccent = prefs.readValue(section: "Operator", key: "ACCENT", default: "")
        self.themeID = resolvedTheme
        self.customAccent = savedAccent
        self.palette = StudioPalette.palette(for: resolvedTheme, customAccent: savedAccent.isEmpty ? nil : savedAccent)

        self.studioName = prefs.readValue(section: "Operator", key: "STUDIO_NAME", default: "InfiBooth")
        self.uiDensity = StudioDensity(rawValue: prefs.readValue(section: "Operator", key: "UI_DENSITY", default: "standard")) ?? .standard
        let savedScale = Double(prefs.readValue(section: "Operator", key: "UI_SCALE", default: "1.10")) ?? 1.10
        self.uiScale = min(1.40, max(0.90, savedScale))
        self.canvasBackdrop = CanvasBackdropStyle(rawValue: prefs.readValue(section: "Operator", key: "CANVAS_BACKDROP", default: "dot_grid")) ?? .dotGrid
        self.panelsSwapped = prefs.readValue(section: "Operator", key: "PANELS_SWAPPED", default: "false").lowercased() == "true"
        self.filterReviewStyle = FilterReviewStyle(rawValue: prefs.readValue(section: "Operator", key: "FILTER_REVIEW_STYLE", default: "sheet")) ?? .sheet
        self.countdownAudioEnabled = prefs.readValue(section: "Operator", key: "COUNTDOWN_AUDIO", default: "true").lowercased() != "false"
        self.countdownSoundEnabled = prefs.readValue(section: "Audio", key: "COUNTDOWN_ENABLED", default: "true").lowercased() != "false"
        self.countdownAudioMode = CountdownAudioMode(rawValue: prefs.readValue(section: "Audio", key: "COUNTDOWN_MODE", default: CountdownAudioMode.perSecond.rawValue)) ?? .perSecond
        self.shutterSoundEnabled = prefs.readValue(section: "Audio", key: "SHUTTER_ENABLED", default: "true").lowercased() != "false"
        self.photoTakenSoundEnabled = prefs.readValue(section: "Audio", key: "PHOTO_TAKEN_ENABLED", default: "false").lowercased() == "true"
        self.skippedSoundEnabled = prefs.readValue(section: "Audio", key: "SKIPPED_ENABLED", default: "false").lowercased() == "true"
        self.customCountdownAudioPath = prefs.readValue(section: "Audio", key: "COUNTDOWN_FILE", default: "")
        self.customShutterAudioPath = prefs.readValue(section: "Audio", key: "SHUTTER_FILE", default: "")
        self.customPhotoTakenAudioPath = prefs.readValue(section: "Audio", key: "PHOTO_TAKEN_FILE", default: "")
        self.customSkippedAudioPath = prefs.readValue(section: "Audio", key: "SKIPPED_FILE", default: "")
        self.shutterFlashEnabled = prefs.readValue(section: "Operator", key: "SHUTTER_FLASH", default: "true").lowercased() != "false"
        self.showCaptureCropGuide = prefs.readValue(section: "Operator", key: "CAPTURE_CROP_GUIDE", default: "false").lowercased() == "true"

        self.showVersionInToolbar = prefs.readValue(section: "Operator", key: "TOOLBAR_VERSION", default: "true").lowercased() != "false"
        self.showCameraChipInToolbar = prefs.readValue(section: "Operator", key: "TOOLBAR_CAMERA", default: "true").lowercased() != "false"
        self.showPhotosInToolbar = prefs.readValue(section: "Operator", key: "TOOLBAR_PHOTOS", default: "true").lowercased() != "false"
        self.showSettingsLabel = prefs.readValue(section: "Operator", key: "TOOLBAR_SETTINGS_LABEL", default: "false").lowercased() == "true"

        self.defaultSnap = prefs.readValue(section: "Operator", key: "DEFAULT_SNAP", default: "true").lowercased() != "false"
        self.defaultGuides = prefs.readValue(section: "Operator", key: "DEFAULT_GUIDES", default: "true").lowercased() != "false"
        self.defaultMeasurements = prefs.readValue(section: "Operator", key: "DEFAULT_MEASUREMENTS", default: "true").lowercased() != "false"

        self.selectedDriveAccountID = prefs.readValue(section: "Sharing", key: "DRIVE_ACCOUNT_ID", default: "")
        let savedFolder = prefs.readValue(section: "Sharing", key: "DRIVE_FOLDER", default: "")
        self.globalDriveFolderFallback = savedFolder
        self.driveFolderInput = savedFolder
        self.driveAutoUpload = prefs.readValue(section: "Sharing", key: "AUTO_UPLOAD", default: "false").lowercased() == "true"
        self.watchIntervalSeconds = Int(prefs.readValue(section: "Sharing", key: "WATCH_INTERVAL", default: "10")) ?? 10
        self.uploadOriginalsToRaw = prefs.readValue(section: "Sharing", key: "UPLOAD_RAW", default: "false").lowercased() == "true"
        self.driveFolderLayout = DriveFolderLayout(
            rawValue: prefs.readValue(section: "Sharing", key: "DRIVE_FOLDER_LAYOUT", default: DriveFolderLayout.flatWithRaw.rawValue)
        ) ?? .flatWithRaw
        self.customWatchFolderPath = prefs.readValue(section: "Sharing", key: "CUSTOM_WATCH_FOLDER", default: "")
        self.driveMakePublic = prefs.readValue(section: "Sharing", key: "MAKE_PUBLIC", default: "true").lowercased() != "false"
        self.qrCaption = prefs.readValue(section: "Sharing", key: "QR_CAPTION", default: "Scan to download your photos")

        let savedBackend = prefs.readValue(section: "Camera", key: "BACKEND", default: "auto").lowercased()
        self.cameraBackend = CameraBackendMode(rawValue: savedBackend) ?? .auto
        let savedRes = prefs.readValue(section: "Camera", key: "RESOLUTION", default: "photo").lowercased()
        self.camera.setResolutionPreset(CameraResolutionPreset(rawValue: savedRes) ?? .maxPhoto)
        let savedDeviceID = prefs.readValue(section: "Camera", key: "DEVICE_ID", default: "")
        self.camera.selectedVideoDeviceID = savedDeviceID
        let savedMirror = prefs.readValue(section: "Camera", key: "MIRROR_PHOTOS", default: "false").lowercased() == "true"
        self.camera.setMirrorPhotos(savedMirror)
        let savedFilter = prefs.readValue(section: "Camera", key: "PHOTO_FILTER", default: "none").lowercased()
        self.camera.setActiveFilter(PhotoFilterPreset(rawValue: savedFilter) ?? .none)
        _ = self.camera.refreshVideoDevices()

        // Start paused on Event Launcher until user opens Capture or Camera tab
        self.camera.setPreviewActive(false)
        reloadDriveAccounts()
        self.events = store.listEvents()
        self.selectedEventID = self.events.first?.id
        self.sessionsEventFilterID = self.selectedEventID
        hydrateDriveFolderForSelectedEvent()
        syncFilterWithActiveEvent()
        reloadLibraryAsync()
        camera.connect(backend: cameraBackend)
        restartWatchlistTimer()
    }

    // MARK: - Debounced Preference Persistence
    private func schedulePrefWrite(section: String, key: String, value: String) {
        pendingPrefWrites["\(section).\(key)"] = (section, key, value)
        prefFlushTask?.cancel()
        let prefsStore = prefs
        prefFlushTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 250_000_000)
            guard let self, !Task.isCancelled else { return }
            let batch = Array(self.pendingPrefWrites.values)
            self.pendingPrefWrites.removeAll()
            guard !batch.isEmpty else { return }
            await Task.detached(priority: .utility) {
                prefsStore.writeBatch(batch)
            }.value
        }
    }

    public func flushPendingPreferences() {
        prefFlushTask?.cancel()
        prefFlushTask = nil
        let batch = Array(pendingPrefWrites.values)
        pendingPrefWrites.removeAll()
        if !batch.isEmpty {
            prefs.writeBatch(batch)
        }
        flushPendingEventDriveSave()
    }

    private func flushPendingEventDriveSave() {
        eventDriveSaveTask?.cancel()
        eventDriveSaveTask = nil
        guard let pending = pendingEventDriveSave else { return }
        pendingEventDriveSave = nil
        try? store.saveEvent(pending)
    }

    private func updateCameraPreviewActivity() {
        let shouldRun = hasEnteredEvent && (activeTab == .capture || activeTab == .camera)
        camera.setPreviewActive(shouldRun)
    }

    // MARK: - Per-Event Drive Folder Sync
    private func hydrateDriveFolderForSelectedEvent() {
        isHydratingDriveFolder = true
        defer { isHydratingDriveFolder = false }
        if let active = activeEvent {
            // Strictly isolate per-event folders so a new event never inherits another event's folder.
            driveFolderInput = active.settings.driveFolderURL ?? ""
        } else {
            driveFolderInput = globalDriveFolderFallback
        }
    }

    private func persistDriveFolderToActiveEvent(_ value: String) {
        guard let idx = events.firstIndex(where: { $0.id == selectedEventID }) else { return }
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalized: String? = trimmed.isEmpty ? nil : trimmed
        guard events[idx].settings.driveFolderURL != normalized else { return }
        events[idx].settings.driveFolderURL = normalized
        let updatedEvent = events[idx]
        pendingEventDriveSave = updatedEvent
        let storeCopy = store
        eventDriveSaveTask?.cancel()
        eventDriveSaveTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 350_000_000)
            guard !Task.isCancelled else { return }
            await Task.detached(priority: .utility) {
                try? storeCopy.saveEvent(updatedEvent)
            }.value
            if let self, self.pendingEventDriveSave?.id == updatedEvent.id {
                self.pendingEventDriveSave = nil
            }
        }
    }

    // MARK: - Unsaved Frame Guard
    public func requestGuardedNavigation(_ action: @escaping () -> Void) {
        guard !isSavingPendingSession else { return }
        if hasEnteredEvent && activeTab == .frames && editor.isDirty {
            pendingNavigationAction = action
            showUnsavedFrameAlert = true
        } else {
            action()
        }
    }

    public func confirmSaveAndContinueNavigation() {
        saveCurrentTemplate(asCopy: false)
        let action = pendingNavigationAction
        pendingNavigationAction = nil
        showUnsavedFrameAlert = false
        action?()
    }

    public func confirmDiscardAndContinueNavigation() {
        editor.isDirty = false
        let action = pendingNavigationAction
        pendingNavigationAction = nil
        showUnsavedFrameAlert = false
        action?()
    }

    public func cancelPendingNavigation() {
        pendingNavigationAction = nil
        showUnsavedFrameAlert = false
    }

    // MARK: - Zoom Helpers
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
        var folderIDCache: [String: String] = ["": rootParentID]

        for item in pending {
            guard selectedEventID == eventID else { break }
            do {
                var targetFolderID = fid
                if !item.subfolderPath.isEmpty {
                    var currentParent = rootParentID
                    var builtPath: [String] = []
                    for segment in item.subfolderPath {
                        builtPath.append(segment)
                        let key = builtPath.joined(separator: "/")
                        if let cachedID = folderIDCache[key] {
                            currentParent = cachedID
                        } else {
                            let created = try await driveClient.ensureSubfolder(
                                named: segment,
                                inParentID: currentParent,
                                accountID: accID
                            )
                            folderIDCache[key] = created.id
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

    // MARK: - Event & Template Library (Async, Zero Double-Reload)
    public func enterEvent(_ event: EventRecord, openTab: StudioTab = .capture) {
        suppressSelectionReload = true
        selectedEventID = event.id
        sessionsEventFilterID = event.id
        hasEnteredEvent = true
        activeTab = openTab
        suppressSelectionReload = false
        hydrateDriveFolderForSelectedEvent()
        reloadTemplatesForActiveEventAsync()
        refreshSessionsAsync()
    }

    public func returnToEventLauncher() {
        hasEnteredEvent = false
        reloadLibraryAsync()
    }

    public func reloadLibrary() {
        reloadLibraryAsync()
    }

    public func reloadLibraryAsync() {
        libraryLoadTask?.cancel()
        let storeCopy = store
        libraryLoadTask = Task { [weak self] in
            let loaded = await Task.detached(priority: .userInitiated) {
                let evs = storeCopy.listEvents()
                var stats: [String: (frames: Int, sessions: Int)] = [:]
                for ev in evs {
                    stats[ev.id] = (
                        frames: storeCopy.countTemplates(forEventID: ev.id),
                        sessions: storeCopy.countSessions(eventID: ev.id)
                    )
                }
                let shared = storeCopy.listTemplates()
                return (evs, stats, shared)
            }.value
            guard let self, !Task.isCancelled else { return }
            self.suppressSelectionReload = true
            self.events = loaded.0
            self.eventStats = loaded.1
            self.sharedTemplates = loaded.2
            if self.selectedEventID == nil || !self.events.contains(where: { $0.id == self.selectedEventID }) {
                self.selectedEventID = self.events.first?.id
            }
            if self.sessionsEventFilterID == nil {
                self.sessionsEventFilterID = self.selectedEventID
            }
            self.suppressSelectionReload = false
            self.hydrateDriveFolderForSelectedEvent()
            if self.hasEnteredEvent {
                self.reloadTemplatesForActiveEventAsync()
                self.refreshSessionsAsync()
            }
        }
    }

    public func refreshEventStats() {
        let evs = events
        let storeCopy = store
        Task { [weak self] in
            let next = await Task.detached(priority: .utility) {
                var result: [String: (frames: Int, sessions: Int)] = [:]
                for ev in evs {
                    result[ev.id] = (
                        frames: storeCopy.countTemplates(forEventID: ev.id),
                        sessions: storeCopy.countSessions(eventID: ev.id)
                    )
                }
                return result
            }.value
            guard let self else { return }
            self.eventStats = next
        }
    }

    public func reloadTemplatesForActiveEvent() {
        reloadTemplatesForActiveEventAsync()
    }

    public func reloadTemplatesForActiveEventAsync() {
        templateLoadTask?.cancel()
        guard let eventID = selectedEventID else {
            activeTemplateLoadTask?.cancel()
            templateLoadGeneration &+= 1
            templates = []
            activeTemplateURL = nil
            var eng = LayoutEditorEngine(document: LayoutDocument(name: "Untitled 2x6 Strip", page: LayoutPage(width: 600, height: 1800)))
            _ = eng.addPhotoLayer()
            eng.isDirty = false
            eng.isUntouchedStarter = true
            editor = eng
            refreshProofImageAsync()
            return
        }
        let storeCopy = store
        let currentActive = activeTemplateURL
        templateLoadTask = Task { [weak self] in
            let list = await Task.detached(priority: .userInitiated) {
                storeCopy.listTemplates(forEventID: eventID)
            }.value
            guard let self, !Task.isCancelled, self.selectedEventID == eventID else { return }
            self.templates = list
            if let active = currentActive, list.contains(where: { $0.url == active }) {
                return
            }
            if let first = list.first {
                self.loadTemplate(url: first.url)
            } else {
                self.activeTemplateLoadTask?.cancel()
                self.templateLoadGeneration &+= 1
                self.activeTemplateURL = nil
                self.selectedRetakeSlotIndex = nil
                self.currentSessionID = nil
                var eng = LayoutEditorEngine(document: LayoutDocument(name: "Untitled 2x6 Strip", page: LayoutPage(width: 600, height: 1800)))
                _ = eng.addPhotoLayer()
                eng.isDirty = false
                eng.isUntouchedStarter = true
                self.editor = eng
                self.trimCapturesToActiveTemplate()
                self.refreshProofImageAsync()
            }
        }
    }

    private func trimCapturesToActiveTemplate() {
        let cap = max(1, editor.document.captureCount)
        if capturedPhotos.count > cap {
            capturedPhotos = Array(capturedPhotos.prefix(cap))
        }
        if capturedRawJPEGs.count > cap {
            capturedRawJPEGs = Array(capturedRawJPEGs.prefix(cap))
        }
        if capturedPhotoFilters.count > cap {
            capturedPhotoFilters = Array(capturedPhotoFilters.prefix(cap))
        }
        if capturedPhotoBeauties.count > cap {
            capturedPhotoBeauties = Array(capturedPhotoBeauties.prefix(cap))
        }
        filterSwatchesBySlot = filterSwatchesBySlot.filter { $0.key < cap }
        if capturedPhotos.count < cap {
            resetPendingReviewState()
        }
        if let sel = selectedRetakeSlotIndex, sel >= capturedPhotos.count {
            selectedRetakeSlotIndex = nil
        }
    }

    private func resetPendingReviewState() {
        savePendingGeneration &+= 1
        isSavingPendingSession = false
        isReviewingPendingSession = false
        showVisitorReviewSheet = false
        pendingReviewError = nil
        returnToReviewSheetAfterRetake = false
    }

    public func loadTemplate(url: URL) {
        activeTemplateLoadTask?.cancel()
        templateLoadGeneration &+= 1
        let gen = templateLoadGeneration
        let expectedEventID = selectedEventID
        let targetURL = url
        activeTemplateLoadTask = Task { [weak self] in
            let doc = await Task.detached(priority: .userInitiated) {
                guard let loaded = try? LayoutDocument.load(from: targetURL) else { return nil as LayoutDocument? }
                CollageRenderer.prewarmDocumentAssets(loaded)
                return loaded
            }.value
            guard let self, !Task.isCancelled,
                  self.templateLoadGeneration == gen,
                  self.selectedEventID == expectedEventID,
                  let doc else { return }
            self.editor = LayoutEditorEngine(document: doc)
            self.activeTemplateURL = targetURL
            self.selectedRetakeSlotIndex = nil
            self.currentSessionID = nil
            self.lastProofImage = nil
            self.trimCapturesToActiveTemplate()
            self.statusMessage = "Loaded \(doc.name)"
            self.refreshProofImageAsync()
        }
    }

    @discardableResult
    public func createNewTemplate(name: String, width: Int, height: Int, dpi: Int = 300) -> URL? {
        activeTemplateLoadTask?.cancel()
        templateLoadGeneration &+= 1
        var engine = LayoutEditorEngine(document: LayoutDocument(name: name, page: LayoutPage(width: width, height: height, dpi: dpi)))
        _ = engine.addPhotoLayer()
        engine.isUntouchedStarter = true
        editor = engine
        activeTemplateURL = nil
        saveCurrentTemplate(asCopy: true)
        refreshProofImageAsync()
        return activeTemplateURL
    }

    public func dispatchFrameCommand(_ command: FrameEditorCommand) {
        guard hasEnteredEvent, activeTab == .frames else { return }
        pendingFrameCommand = command
        frameCommandSeq &+= 1
    }

    public func postEditorToast(_ message: String) {
        editorToastMessage = message
        editorToastSeq &+= 1
    }

    /// Commits any focused inspector input field before saving so Cmd+S never drops a pending edit.
    public func commitAndSaveCurrentTemplate(asCopy: Bool = false, switchToCapture: Bool = false) {
        if NSApp.keyWindow?.firstResponder is NSTextView {
            NSApp.keyWindow?.makeFirstResponder(nil)
            Task { @MainActor [weak self] in
                await Task.yield()
                guard let self else { return }
                self.saveCurrentTemplate(asCopy: asCopy)
                if switchToCapture {
                    self.activeTab = .capture
                }
            }
        } else {
            saveCurrentTemplate(asCopy: asCopy)
            if switchToCapture {
                activeTab = .capture
            }
        }
    }

    public func saveCurrentTemplate(asCopy: Bool = false) {
        let baseDir: URL
        let eventID = selectedEventID
        if let eventID {
            baseDir = store.templatesDir(forEventID: eventID)
        } else {
            baseDir = paths.templatesDir
        }
        let filename: String
        if asCopy || activeTemplateURL == nil || activeTemplateURL?.deletingLastPathComponent() != baseDir {
            let safe = editor.document.name
                .replacingOccurrences(of: "/", with: "-")
                .replacingOccurrences(of: "..", with: "-")
            filename = "\(safe)-\(Int(Date().timeIntervalSince1970)).json"
        } else {
            filename = activeTemplateURL!.lastPathComponent
        }
        let target = baseDir.appendingPathComponent(filename)
        let docSnapshot = editor.document
        let storeCopy = store
        editor.isDirty = false
        activeTemplateURL = target
        statusMessage = "Saving \(docSnapshot.name)…"

        Task { [weak self] in
            let result: Result<[(filename: String, url: URL, name: String)], Error> = await Task.detached(priority: .userInitiated) {
                do {
                    try FileManager.default.createDirectory(at: baseDir, withIntermediateDirectories: true)
                    try docSnapshot.save(to: target)
                    let updatedList = eventID != nil ? storeCopy.listTemplates(forEventID: eventID!) : storeCopy.listTemplates()
                    return .success(updatedList)
                } catch {
                    return .failure(error)
                }
            }.value
            guard let self else { return }
            switch result {
            case .success(let updatedList):
                if self.selectedEventID == eventID {
                    self.templates = updatedList
                }
                self.templateThumbnailRevision &+= 1
                if eventID != nil { self.refreshEventStats() }
                let msg = asCopy ? "Saved copy of \(docSnapshot.name)" : "Saved \(docSnapshot.name)"
                self.statusMessage = msg
                self.postEditorToast(msg)
                if self.activeTemplateURL == target {
                    self.refreshProofImageAsync()
                }
            case .failure(let error):
                if self.activeTemplateURL == target {
                    self.editor.isDirty = true
                }
                let msg = "Save failed: \(error.localizedDescription)"
                self.statusMessage = msg
                self.postEditorToast(msg)
            }
        }
    }

    public func importSharedTemplate(url: URL) {
        guard let eventID = selectedEventID else { return }
        let storeCopy = store
        Task { [weak self] in
            let imported = await Task.detached(priority: .userInitiated) {
                try? storeCopy.importSharedTemplate(url: url, toEventID: eventID)
            }.value
            guard let self, let imported else { return }
            let updatedList = await Task.detached(priority: .userInitiated) {
                storeCopy.listTemplates(forEventID: eventID)
            }.value
            self.templates = updatedList
            self.loadTemplate(url: imported)
            self.refreshEventStats()
            self.statusMessage = "Imported frame into event"
        }
    }

    public func duplicateTemplate(url: URL) {
        let eventID = selectedEventID
        let storeCopy = store
        Task { [weak self] in
            let copyURL = await Task.detached(priority: .userInitiated) {
                try? storeCopy.duplicateTemplate(url: url, forEventID: eventID)
            }.value
            guard let self, let copyURL else { return }
            self.reloadTemplatesForActiveEventAsync()
            self.loadTemplate(url: copyURL)
            self.refreshEventStats()
        }
    }

    public func deleteTemplate(url: URL) {
        let storeCopy = store
        if activeTemplateURL == url { activeTemplateURL = nil }
        Task { [weak self] in
            await Task.detached(priority: .userInitiated) {
                try? storeCopy.deleteTemplate(url: url)
            }.value
            guard let self else { return }
            self.reloadTemplatesForActiveEventAsync()
            self.refreshEventStats()
            self.statusMessage = "Deleted frame"
        }
    }

    public func applyTheme(_ id: StudioThemeID, accent: String? = nil) {
        themeID = id
        schedulePrefWrite(section: "Operator", key: "THEME", value: id.rawValue)
        if let acc = accent {
            customAccent = acc
            schedulePrefWrite(section: "Operator", key: "ACCENT", value: acc)
        }
        palette = StudioPalette.palette(for: themeID, customAccent: customAccent.isEmpty ? nil : customAccent)
    }

    public func setCameraBackend(_ mode: CameraBackendMode) {
        clearDryRunPreview()
        cameraBackend = mode
        schedulePrefWrite(section: "Camera", key: "BACKEND", value: mode.rawValue)
        camera.connect(backend: mode)
    }

    public func setCameraResolutionPreset(_ preset: CameraResolutionPreset) {
        camera.setResolutionPreset(preset)
        schedulePrefWrite(section: "Camera", key: "RESOLUTION", value: preset.rawValue)
    }

    public func setSelectedCameraDeviceID(_ deviceID: String) {
        clearDryRunPreview()
        camera.setSelectedVideoDeviceID(deviceID)
        schedulePrefWrite(section: "Camera", key: "DEVICE_ID", value: deviceID)
    }

    public func setMirrorPhotos(_ enabled: Bool) {
        camera.setMirrorPhotos(enabled)
        schedulePrefWrite(section: "Camera", key: "MIRROR_PHOTOS", value: enabled ? "true" : "false")
    }

    public var isFiltersAllowedForActiveEvent: Bool {
        activeEvent?.settings.filters ?? true
    }

    public var isBeautyAllowedForActiveEvent: Bool {
        activeEvent?.settings.beautyFilters ?? false
    }

    public var activeBeautyStrength: Double {
        activeEvent?.settings.beautyStrength ?? 0.55
    }

    public var activeFilterStrength: Double {
        activeEvent?.settings.filterStrength ?? 1.0
    }

    public var isReviewEnabledForActiveEvent: Bool {
        isFiltersAllowedForActiveEvent || isBeautyAllowedForActiveEvent
    }

    public func syncFilterWithActiveEvent() {
        camera.setBeautyStrength(activeBeautyStrength)
        camera.setFilterStrength(activeFilterStrength)

        if !isFiltersAllowedForActiveEvent {
            if camera.activeFilter != .none {
                camera.setActiveFilter(.none)
            }
            if !capturedPhotoFilters.isEmpty {
                capturedPhotoFilters = Array(repeating: .none, count: capturedPhotoFilters.count)
            }
            filterSwatchesBySlot.removeAll()
        }
        if !isBeautyAllowedForActiveEvent {
            if camera.activeBeautyEnabled {
                camera.setActiveBeautyEnabled(false)
            }
            if !capturedPhotoBeauties.isEmpty {
                capturedPhotoBeauties = Array(repeating: false, count: capturedPhotoBeauties.count)
            }
        }
        if !isReviewEnabledForActiveEvent && isReviewingPendingSession {
            resetPendingReviewState()
        }
        if !capturedRawJPEGs.isEmpty {
            refreshProofImageAsync()
            if isFiltersAllowedForActiveEvent {
                regenerateSwatchesForAllCapturedSlots()
            }
        }
    }

    public func enableFiltersForActiveEvent() {
        guard let idx = events.firstIndex(where: { $0.id == selectedEventID }) else { return }
        events[idx].settings.filters = true
        let updated = events[idx]
        let storeCopy = store
        Task.detached(priority: .utility) {
            try? storeCopy.saveEvent(updated)
        }
        syncFilterWithActiveEvent()
    }

    public func setPhotoFilter(_ filter: PhotoFilterPreset) {
        guard isFiltersAllowedForActiveEvent || filter == .none else { return }
        camera.setActiveFilter(filter)
        schedulePrefWrite(section: "Camera", key: "PHOTO_FILTER", value: filter.rawValue)
    }

    public func setBeautyEnabled(_ enabled: Bool) {
        guard isBeautyAllowedForActiveEvent || !enabled else { return }
        camera.setActiveBeautyEnabled(enabled)
    }

    public func retryCameraConnection() {
        clearDryRunPreview()
        camera.connect(backend: cameraBackend)
    }

    public func refreshVideoDevices() {
        _ = camera.refreshVideoDevices()
    }

    public func clearDryRunPreview() {
        dryRunGeneration &+= 1
        dryRunTask?.cancel()
        dryRunTask = nil
        isRunningDryRun = false
        dryRunPreviewImage = nil
        dryRunMetadataText = ""
    }

    public func runCameraDryRunTestShot() {
        guard !isRunningDryRun, !isCapturingSequence, camera.status.available else { return }
        dryRunGeneration &+= 1
        let gen = dryRunGeneration
        dryRunTask?.cancel()
        dryRunPreviewImage = nil
        isRunningDryRun = true
        dryRunMetadataText = "Capturing test shot…"
        dryRunTask = Task { [weak self] in
            guard let self else { return }
            defer {
                if self.dryRunGeneration == gen {
                    self.isRunningDryRun = false
                }
            }
            guard let shot = await self.camera.captureDryRunTestShot(),
                  !Task.isCancelled,
                  self.dryRunGeneration == gen else {
                if !Task.isCancelled && self.dryRunGeneration == gen {
                    self.dryRunMetadataText = "Test shot failed. \(CameraEngine.shutterFailureHint(for: self.camera.status.backend))"
                }
                return
            }
            let cg: CGImage? = await Task.detached(priority: .userInitiated) {
                PhotoProcessor.decodeOrientedCGImage(from: shot.imageData, maxPixelSize: 1600)
            }.value
            guard !Task.isCancelled, self.dryRunGeneration == gen else { return }
            let preview = cg.map { NSImage(cgImage: $0, size: NSSize(width: $0.width, height: $0.height)) }
                ?? NSImage(data: shot.imageData)
            self.dryRunPreviewImage = preview
            let dims = (shot.pixelWidth > 0 && shot.pixelHeight > 0)
                ? "\(shot.pixelWidth) × \(shot.pixelHeight) px · "
                : ""
            self.dryRunMetadataText = "\(dims)\(String(format: "%.2fs", shot.durationSeconds)) · Dry Run (not saved)"
        }
    }

    public func refreshSessions() {
        refreshSessionsAsync()
    }

    public func refreshSessionsAsync() {
        sessionsLoadGeneration &+= 1
        let gen = sessionsLoadGeneration
        let filterID = sessionsEventFilterID
        let storeCopy = store
        Task.detached(priority: .userInitiated) {
            let loaded = storeCopy.listSessions(eventID: filterID)
            await MainActor.run { [weak self] in
                guard let self,
                      self.sessionsLoadGeneration == gen,
                      self.sessionsEventFilterID == filterID else { return }
                self.sessions = loaded
                if self.selectedSessionID == nil || !loaded.contains(where: { $0.id == self.selectedSessionID }) {
                    self.selectedSessionID = loaded.first?.id
                }
            }
        }
    }

    public func deleteSession(_ session: SessionSummary) {
        let storeCopy = store
        Task.detached(priority: .userInitiated) {
            do {
                try storeCopy.deleteSession(session)
                await MainActor.run { [weak self] in
                    guard let self else { return }
                    self.sessions.removeAll { $0.id == session.id }
                    if self.selectedSessionID == session.id {
                        self.selectedSessionID = self.sessions.first?.id
                    }
                    self.refreshEventStats()
                    self.statusMessage = "Deleted session \(session.id.prefix(8).uppercased())"
                }
            } catch {
                let msg = error.localizedDescription
                await MainActor.run { [weak self] in
                    self?.statusMessage = "Delete failed: \(msg)"
                }
            }
        }
    }

    public func exportFilteredSessions() {
        guard !isExportingSessions, !sessions.isEmpty else { return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        panel.prompt = "Export Here"
        panel.message = "Choose a folder to export final collages and animated GIFs for client handoff."
        if FileManager.default.fileExists(atPath: paths.exportsDir.path) {
            panel.directoryURL = paths.exportsDir
        }
        guard panel.runModal() == .OK, let destinationParent = panel.url else { return }

        let filterID = sessionsEventFilterID
        let eventName = events.first(where: { $0.id == filterID })?.name ?? "All Events"
        let storeCopy = store
        isExportingSessions = true
        statusMessage = "Exporting sessions..."

        Task.detached(priority: .userInitiated) {
            do {
                let result = try storeCopy.exportEventSessions(
                    eventID: filterID,
                    eventName: eventName,
                    to: destinationParent
                )
                await MainActor.run { [weak self] in
                    guard let self else { return }
                    self.isExportingSessions = false
                    let gifNote = result.gifCount > 0 ? " + \(result.gifCount) GIFs" : ""
                    let vidNote = result.videoCount > 0 ? " + \(result.videoCount) videos" : ""
                    self.statusMessage = "Exported \(result.collageCount) collages\(gifNote)\(vidNote)"
                    NSWorkspace.shared.activateFileViewerSelecting([result.destinationURL])
                }
            } catch {
                let msg = error.localizedDescription
                await MainActor.run { [weak self] in
                    guard let self else { return }
                    self.isExportingSessions = false
                    self.statusMessage = "Export failed: \(msg)"
                }
            }
        }
    }

    public func openPhotosFolder() {
        let dir = paths.exportsDir
        Task.detached(priority: .utility) {
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            _ = await MainActor.run {
                NSWorkspace.shared.open(dir)
            }
        }
    }

    public func openTemplatesFolder() {
        let dir = paths.templatesDir
        Task.detached(priority: .utility) {
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            _ = await MainActor.run {
                NSWorkspace.shared.open(dir)
            }
        }
    }

    public func openDataRootFolder() {
        let p = paths
        Task.detached(priority: .utility) {
            try? p.ensureDirectories()
            _ = await MainActor.run {
                NSWorkspace.shared.open(p.dataRoot)
            }
        }
    }

    // MARK: - Async Proof Rendering & Capture Pipeline
    public func refreshProofImageAsync() {
        proofRenderTask?.cancel()
        let doc = editor.document
        let rawJPEGs = capturedRawJPEGs
        let filters = capturedPhotoFilters
        let beauties = capturedPhotoBeauties
        let beautyStrength = activeBeautyStrength
        let filterStrength = activeFilterStrength
        let hasPhotos = !rawJPEGs.isEmpty
        proofRenderTask = Task { [weak self] in
            let cg = await Task.detached(priority: .userInitiated) {
                CollageRenderer.renderCGImage(
                    document: doc,
                    photoJPEGs: rawJPEGs,
                    photoFilters: filters,
                    photoBeauties: beauties,
                    beautyStrength: beautyStrength,
                    filterStrength: filterStrength,
                    scale: hasPhotos ? 0.4 : 0.32
                )
            }.value
            guard let self, !Task.isCancelled else { return }
            if let cg {
                let ns = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
                self.proofImage = ns
                if hasPhotos {
                    self.lastProofImage = ns
                }
            }
        }
    }

    public func filterForCapturedSlot(_ index: Int) -> PhotoFilterPreset {
        guard index >= 0, index < capturedPhotoFilters.count else { return .none }
        return capturedPhotoFilters[index]
    }

    public func beautyForCapturedSlot(_ index: Int) -> Bool {
        guard index >= 0, index < capturedPhotoBeauties.count else { return false }
        return capturedPhotoBeauties[index]
    }

    /// Sets a color filter for one captured slot, or for all captured slots when `slot == nil`.
    public func setFilter(_ preset: PhotoFilterPreset, forCapturedSlot slot: Int?) {
        guard !isSavingPendingSession, !capturedPhotos.isEmpty else { return }
        pendingReviewError = nil
        if capturedPhotoFilters.count < capturedPhotos.count {
            capturedPhotoFilters.append(contentsOf: Array(repeating: .none, count: capturedPhotos.count - capturedPhotoFilters.count))
        }
        if let slot {
            guard slot >= 0, slot < capturedPhotoFilters.count else { return }
            capturedPhotoFilters[slot] = preset
        } else {
            for idx in 0..<capturedPhotoFilters.count {
                capturedPhotoFilters[idx] = preset
            }
        }
        refreshProofImageAsync()
    }

    /// Toggles Beauty (Photo -> Beauty -> Color) for one captured slot, or for all slots when `slot == nil`.
    public func setBeauty(_ enabled: Bool, forCapturedSlot slot: Int?) {
        guard !isSavingPendingSession, !capturedPhotos.isEmpty else { return }
        guard isBeautyAllowedForActiveEvent || !enabled else { return }
        pendingReviewError = nil
        if capturedPhotoBeauties.count < capturedPhotos.count {
            capturedPhotoBeauties.append(contentsOf: Array(repeating: false, count: capturedPhotos.count - capturedPhotoBeauties.count))
        }
        let affectedSlots: [Int]
        if let slot {
            guard slot >= 0, slot < capturedPhotoBeauties.count else { return }
            capturedPhotoBeauties[slot] = enabled
            affectedSlots = [slot]
        } else {
            for idx in 0..<capturedPhotoBeauties.count {
                capturedPhotoBeauties[idx] = enabled
            }
            affectedSlots = Array(0..<capturedPhotoBeauties.count)
        }
        refreshProofImageAsync()
        if isFiltersAllowedForActiveEvent {
            regenerateSwatches(forSlots: affectedSlots)
        }
    }

    private func regenerateSwatchesForAllCapturedSlots() {
        regenerateSwatches(forSlots: Array(0..<capturedRawJPEGs.count))
    }

    private func regenerateSwatches(forSlots slots: [Int]) {
        let beautyStrength = activeBeautyStrength
        let filterStrength = activeFilterStrength
        let gen = captureSequenceGeneration
        for idx in slots where idx >= 0 && idx < capturedRawJPEGs.count {
            let jpeg = capturedRawJPEGs[idx]
            let beauty = beautyForCapturedSlot(idx)
            Task { [weak self] in
                let swatches = await Task.detached(priority: .userInitiated) {
                    PhotoProcessor.generateFilterSwatches(
                        from: jpeg,
                        maxPixelSize: 180,
                        beautyEnabled: beauty,
                        beautyStrength: beautyStrength,
                        filterStrength: filterStrength
                    )
                }.value
                guard let self, self.captureSequenceGeneration == gen, idx < self.capturedRawJPEGs.count else { return }
                var swatchNS: [PhotoFilterPreset: NSImage] = [:]
                for (preset, cg) in swatches {
                    swatchNS[preset] = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
                }
                self.filterSwatchesBySlot[idx] = swatchNS
            }
        }
    }

    /// Re-shoots a specific slot from the Visitor Review Sheet and returns to Review once captured.
    public func retakeSlotFromReview(_ slot: Int) {
        guard camera.status.available,
              !isCapturingSequence, !isSavingPendingSession,
              slot >= 0, slot < capturedPhotos.count, slot < capturedRawJPEGs.count else { return }
        pendingReviewError = nil
        returnToReviewSheetAfterRetake = showVisitorReviewSheet || (filterReviewStyle == .sheet)
        showVisitorReviewSheet = false
        selectedRetakeSlotIndex = slot
        Task { @MainActor [weak self] in
            await Task.yield()
            self?.startCaptureSequence()
        }
    }

    /// Packs embedded Motion Photo H.264 clips directly inside the finished strip `.jpg` (and optional raw `.jpg` shots).
    private nonisolated static func packMotionPhotosIfNeeded(
        mode: LiveVideoMode,
        document: LayoutDocument,
        slotClips: [[LiveMotionFrame]],
        rawSourceStills: [Data],
        processedRawPhotos: [Data],
        collageJPEG: Data,
        photoFilters: [PhotoFilterPreset],
        photoBeauties: [Bool],
        beautyStrength: Double,
        filterStrength: Double,
        mirrorClips: Bool
    ) async -> (collageJPEG: Data, rawPhotos: [Data]) {
        guard mode.recordsLiveMotion, !rawSourceStills.isEmpty else {
            return (collageJPEG, processedRawPhotos)
        }
        let fm = FileManager.default
        let tempDir = fm.temporaryDirectory.appendingPathComponent("infibooth-motion-\(UUID().uuidString)", isDirectory: true)
        defer { try? fm.removeItem(at: tempDir) }
        try? fm.createDirectory(at: tempDir, withIntermediateDirectories: true)

        var finalCollage = collageJPEG
        if mode.embedsMotionInStrip {
            let stripURL = tempDir.appendingPathComponent("strip.mp4")
            let ok = await LiveVideoExporter.exportMovingStripMP4(
                document: document,
                slotClips: slotClips,
                finalStills: rawSourceStills,
                photoFilters: photoFilters,
                photoBeauties: photoBeauties,
                beautyStrength: beautyStrength,
                filterStrength: filterStrength,
                mirrorClips: mirrorClips,
                outputURL: stripURL,
                motionDurationSeconds: 2.0,
                stillHoldSeconds: 1.0
            )
            if ok, let mp4Bytes = try? Data(contentsOf: stripURL),
               let packed = MotionPhotoPacker.pack(jpegData: collageJPEG, mp4Data: mp4Bytes, presentationTimestampUs: 2_000_000) {
                finalCollage = packed
            }
        }

        var finalRaws = processedRawPhotos
        if mode.embedsMotionInRaws {
            for idx in 0..<min(rawSourceStills.count, finalRaws.count) {
                let clip = idx < slotClips.count ? slotClips[idx] : []
                guard !clip.isEmpty else { continue }
                let shotURL = tempDir.appendingPathComponent("shot_\(idx).mp4")
                let ok = await LiveVideoExporter.exportSingleShotMotionMP4(
                    clip: clip,
                    finalStill: rawSourceStills[idx],
                    beautyEnabled: idx < photoBeauties.count ? photoBeauties[idx] : false,
                    beautyStrength: beautyStrength,
                    filter: idx < photoFilters.count ? photoFilters[idx] : .none,
                    filterStrength: filterStrength,
                    mirrorClip: mirrorClips,
                    outputURL: shotURL
                )
                if ok, let mp4Bytes = try? Data(contentsOf: shotURL),
                   let packed = MotionPhotoPacker.pack(jpegData: finalRaws[idx], mp4Data: mp4Bytes, presentationTimestampUs: 1_800_000) {
                    finalRaws[idx] = packed
                }
            }
        }

        return (finalCollage, finalRaws)
    }

    /// Commits the pending reviewed session: bakes Photo -> Beauty -> Color into collage, GIF, Motion Photo .jpg, and originals once.
    public func savePendingSession() {
        guard !isSavingPendingSession, !isCapturingSequence, !isRunningDryRun else { return }
        let needed = max(1, editor.document.captureCount)
        guard capturedRawJPEGs.count >= needed,
              let ev = events.first(where: { $0.id == selectedEventID }) else { return }

        savePendingGeneration &+= 1
        let gen = savePendingGeneration
        isSavingPendingSession = true
        pendingReviewError = nil

        let rawDatas = Array(capturedRawJPEGs.prefix(needed))
        let clipDatas = Array(capturedLiveClips.prefix(needed))
        let chosenFilters: [PhotoFilterPreset] = (0..<needed).map { idx in
            idx < capturedPhotoFilters.count ? capturedPhotoFilters[idx] : .none
        }
        let chosenBeauties: [Bool] = (0..<needed).map { idx in
            (ev.settings.beautyFilters && idx < capturedPhotoBeauties.count) ? capturedPhotoBeauties[idx] : false
        }
        let beautyStrength = ev.settings.beautyStrength
        let filterStrength = ev.settings.filterStrength
        let docSnapshot = editor.document
        let storeCopy = store
        let wantsGIF = ev.settings.generateGIF && rawDatas.count >= 2
        let liveMode = ev.settings.liveVideoMode
        let mirrorClips = camera.mirrorPhotos
        let existingID = currentSessionID

        Task { [weak self] in
            guard let self else { return }
            let saved: (SessionSummary, CGImage?)? = await Task.detached(priority: .userInitiated) {
                guard let finalCG = CollageRenderer.renderCGImage(
                    document: docSnapshot,
                    photoJPEGs: rawDatas,
                    photoFilters: chosenFilters,
                    photoBeauties: chosenBeauties,
                    beautyStrength: beautyStrength,
                    filterStrength: filterStrength,
                    scale: 1.0
                ),
                      let baseCollageData = CollageRenderer.jpegData(from: finalCG, quality: 0.92) else {
                    return nil
                }
                let filteredPhotos: [Data] = rawDatas.enumerated().map { idx, data in
                    PhotoProcessor.processJPEGData(
                        data,
                        mirror: false,
                        beautyEnabled: chosenBeauties[idx],
                        beautyStrength: beautyStrength,
                        filter: chosenFilters[idx],
                        filterStrength: filterStrength,
                        quality: 0.94
                    )
                }
                let gifData = wantsGIF ? PhotoProcessor.exportAnimatedGIF(
                    from: rawDatas,
                    filters: chosenFilters,
                    beautyFlags: chosenBeauties,
                    beautyStrength: beautyStrength,
                    filterStrength: filterStrength,
                    frameDelay: ev.settings.gifFrameDelay
                ) : nil
                let packed = await Self.packMotionPhotosIfNeeded(
                    mode: liveMode,
                    document: docSnapshot,
                    slotClips: clipDatas,
                    rawSourceStills: rawDatas,
                    processedRawPhotos: filteredPhotos,
                    collageJPEG: baseCollageData,
                    photoFilters: chosenFilters,
                    photoBeauties: chosenBeauties,
                    beautyStrength: beautyStrength,
                    filterStrength: filterStrength,
                    mirrorClips: mirrorClips
                )
                guard let summary = try? storeCopy.saveCompletedSession(
                    event: ev,
                    captureImages: packed.rawPhotos,
                    collageJPEG: packed.collageJPEG,
                    animatedGIF: gifData,
                    existingSessionID: existingID
                ) else {
                    return nil
                }
                let proofCG = CollageRenderer.downscaleCGImage(finalCG, scale: 0.4)
                return (summary, proofCG)
            }.value

            if self.savePendingGeneration == gen {
                self.isSavingPendingSession = false
            }

            guard let (summary, proofCG) = saved else {
                if self.savePendingGeneration == gen {
                    let msg = "Could not save session. Please try again."
                    self.pendingReviewError = msg
                    self.statusMessage = msg
                }
                return
            }

            // Always refresh event stats & sessions once disk write succeeded, even if navigation changed.
            self.refreshEventStats()
            self.refreshSessionsAsync()

            if self.savePendingGeneration == gen {
                self.proofRenderTask?.cancel()
                self.showVisitorReviewSheet = false
                self.isReviewingPendingSession = false
                self.pendingReviewError = nil
                self.returnToReviewSheetAfterRetake = false
                self.selectedRetakeSlotIndex = nil
                self.currentSessionID = nil
                self.capturedPhotos.removeAll()
                self.capturedRawJPEGs.removeAll()
                self.capturedLiveClips.removeAll()
                self.capturedPhotoFilters.removeAll()
                self.capturedPhotoBeauties.removeAll()
                self.filterSwatchesBySlot.removeAll()
                if let proofCG {
                    let ns = NSImage(cgImage: proofCG, size: NSSize(width: proofCG.width, height: proofCG.height))
                    self.lastProofImage = ns
                    self.proofImage = ns
                }
                var extras: [String] = []
                if summary.hasMotionPhoto { extras.append("Motion Photo") }
                if summary.gifURL != nil { extras.append("GIF") }
                let suffix = extras.isEmpty ? "" : " + " + extras.joined(separator: " + ")
                self.statusMessage = "Saved session \(summary.id.prefix(8).uppercased())\(suffix)"
            }

            // Decouple Google Drive network sync from `isSavingPendingSession` so the booth is immediately ready.
            if self.driveAutoUpload {
                Task { [weak self] in
                    await self?.runWatchlistScanOnce()
                }
            }
        }
    }

    public func discardPendingSession() {
        guard !isSavingPendingSession else { return }
        clearCaptureSession()
        playSkippedCue()
        statusMessage = "Session discarded"
    }

    public func toggleRetakeSlot(_ index: Int) {
        guard !isCapturingSequence, !isSavingPendingSession,
              index >= 0, index < capturedPhotos.count, index < capturedRawJPEGs.count else {
            return
        }
        selectedRetakeSlotIndex = (selectedRetakeSlotIndex == index) ? nil : index
    }

    public func retakeLastPhoto() {
        guard !isCapturingSequence, !isSavingPendingSession, countdownValue == nil, !capturedPhotos.isEmpty else { return }
        let removedIndex = capturedPhotos.count - 1
        capturedPhotos.removeLast()
        if !capturedRawJPEGs.isEmpty { capturedRawJPEGs.removeLast() }
        if !capturedLiveClips.isEmpty { capturedLiveClips.removeLast() }
        if !capturedPhotoFilters.isEmpty { capturedPhotoFilters.removeLast() }
        if !capturedPhotoBeauties.isEmpty { capturedPhotoBeauties.removeLast() }
        filterSwatchesBySlot.removeValue(forKey: removedIndex)
        resetPendingReviewState()
        if let sel = selectedRetakeSlotIndex, sel >= capturedPhotos.count {
            selectedRetakeSlotIndex = nil
        }
        lastProofImage = nil
        playSkippedCue()
        refreshProofImageAsync()
    }

    public func clearCaptureSession() {
        guard !isSavingPendingSession else { return }
        cancelActiveCountdown(playCue: false)
        resetPendingReviewState()
        selectedRetakeSlotIndex = nil
        currentSessionID = nil
        capturedPhotos.removeAll()
        capturedRawJPEGs.removeAll()
        capturedLiveClips.removeAll()
        capturedPhotoFilters.removeAll()
        capturedPhotoBeauties.removeAll()
        filterSwatchesBySlot.removeAll()
        lastProofImage = nil
        refreshProofImageAsync()
    }

    public func cancelActiveCountdown(playCue: Bool = true) {
        let wasActive = isCapturingSequence || countdownValue != nil || isWaitingForShutter
        captureSequenceGeneration &+= 1
        captureTask?.cancel()
        captureTask = nil
        shutterFlashTask?.cancel()
        shutterFlashTask = nil
        audioPlayer.stop(cue: .countdown)
        isShutterFlashVisible = false
        camera.setLiveMotionCaptureEnabled(false)
        countdownValue = nil
        isWaitingForShutter = false
        isCapturingSequence = false
        if playCue && wasActive {
            playSkippedCue()
        }
        let shouldReturnToSheet = returnToReviewSheetAfterRetake && isReviewingPendingSession
        returnToReviewSheetAfterRetake = false
        if isReviewingPendingSession {
            selectedRetakeSlotIndex = nil
            if shouldReturnToSheet {
                showVisitorReviewSheet = true
            }
        }
    }

    // MARK: - Custom Audio Cue Controls & Playback
    public func customAudioPath(for cue: StudioAudioCue) -> String {
        switch cue {
        case .countdown: return customCountdownAudioPath
        case .shutter: return customShutterAudioPath
        case .photoTaken: return customPhotoTakenAudioPath
        case .skipped: return customSkippedAudioPath
        }
    }

    public func customAudioDisplayName(for cue: StudioAudioCue) -> String {
        let raw = customAudioPath(for: cue).trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty, FileManager.default.fileExists(atPath: raw) else {
            return cue.builtInLabel
        }
        let name = URL(fileURLWithPath: raw).lastPathComponent
        let prefix = "\(cue.rawValue)_"
        return name.hasPrefix(prefix) ? String(name.dropFirst(prefix.count)) : name
    }

    public func hasCustomAudio(for cue: StudioAudioCue) -> Bool {
        let raw = customAudioPath(for: cue).trimmingCharacters(in: .whitespacesAndNewlines)
        return !raw.isEmpty && FileManager.default.fileExists(atPath: raw)
    }

    public func importCustomAudio(from sourceURL: URL, for cue: StudioAudioCue) {
        guard let imported = AudioCueStorage.importCustomAudio(from: sourceURL, for: cue, paths: paths) else {
            statusMessage = "Could not import audio file"
            return
        }
        switch cue {
        case .countdown:
            customCountdownAudioPath = imported.path
            countdownSoundEnabled = true
        case .shutter:
            customShutterAudioPath = imported.path
            shutterSoundEnabled = true
        case .photoTaken:
            customPhotoTakenAudioPath = imported.path
            photoTakenSoundEnabled = true
        case .skipped:
            customSkippedAudioPath = imported.path
            skippedSoundEnabled = true
        }
        statusMessage = "Loaded custom \(cue.title.lowercased()) audio"
    }

    public func clearCustomAudio(for cue: StudioAudioCue) {
        audioPlayer.stop(cue: cue)
        AudioCueStorage.removeCustomAudio(for: cue, paths: paths)
        switch cue {
        case .countdown: customCountdownAudioPath = ""
        case .shutter: customShutterAudioPath = ""
        case .photoTaken: customPhotoTakenAudioPath = ""
        case .skipped: customSkippedAudioPath = ""
        }
    }

    public func previewAudioCue(_ cue: StudioAudioCue) {
        audioPlayer.play(cue: cue, customPath: customAudioPath(for: cue), isFinalTick: false)
    }

    private func playCountdownCue(secondsRemaining: Int, countdownTotal: Int, shotOffset: Int) {
        guard countdownAudioEnabled && countdownSoundEnabled else { return }
        guard countdownAudioMode.shouldPlay(atSecond: secondsRemaining, countdownTotal: countdownTotal, shotOffset: shotOffset) else {
            return
        }
        audioPlayer.play(
            cue: .countdown,
            customPath: customCountdownAudioPath,
            isFinalTick: secondsRemaining <= 1
        )
    }

    private func playPhotoTakenCue() {
        guard countdownAudioEnabled && photoTakenSoundEnabled else { return }
        audioPlayer.play(cue: .photoTaken, customPath: customPhotoTakenAudioPath)
    }

    private func playSkippedCue() {
        guard countdownAudioEnabled && skippedSoundEnabled else { return }
        audioPlayer.play(cue: .skipped, customPath: customSkippedAudioPath)
    }

    private func triggerShutterFeedback() {
        if countdownAudioEnabled && shutterSoundEnabled {
            audioPlayer.play(cue: .shutter, customPath: customShutterAudioPath)
        }
        guard shutterFlashEnabled else { return }
        shutterFlashTask?.cancel()
        isShutterFlashVisible = true
        shutterFlashTask = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 180_000_000)
            guard !Task.isCancelled else { return }
            self?.isShutterFlashVisible = false
        }
    }

    public func startCaptureSequence() {
        guard camera.status.available, !isCapturingSequence, countdownValue == nil, !isRunningDryRun, !isSavingPendingSession else { return }
        let needed = max(1, editor.document.captureCount)
        let activeEv = events.first(where: { $0.id == selectedEventID })
        let countdownSeconds = max(1, activeEv?.settings.countdown ?? 3)
        let betweenDelay = max(0, activeEv?.settings.betweenShotDelay ?? 1)
        let useColorReview = isFiltersAllowedForActiveEvent
        let useBeautyReview = isBeautyAllowedForActiveEvent
        let useReview = useColorReview || useBeautyReview
        let defaultFilter = useColorReview ? camera.activeFilter : .none
        let defaultBeauty = useBeautyReview ? camera.activeBeautyEnabled : false
        let beautyStrength = activeBeautyStrength
        let filterStrength = activeFilterStrength
        let liveMode = activeEv?.settings.liveVideoMode ?? .off
        let wantsLiveVideo = liveMode.recordsLiveMotion
        let mirrorClips = camera.mirrorPhotos
        let docSnapshot = editor.document
        let storeCopy = store

        // If the operator tapped a specific slot thumbnail, retake ONLY that slot.
        let retakeSlot: Int? = {
            guard let sel = selectedRetakeSlotIndex,
                  sel >= 0,
                  sel < capturedPhotos.count,
                  sel < capturedRawJPEGs.count,
                  sel < needed else {
                return nil
            }
            return sel
        }()
        if retakeSlot == nil {
            selectedRetakeSlotIndex = nil
        }

        captureSequenceGeneration &+= 1
        let seqGen = captureSequenceGeneration
        captureTask?.cancel()
        isCapturingSequence = true
        camera.setLiveMotionCaptureEnabled(wantsLiveVideo)
        captureTask = Task { [weak self] in
            guard let self else { return }
            defer {
                if self.captureSequenceGeneration == seqGen {
                    self.countdownValue = nil
                    self.isWaitingForShutter = false
                    self.isCapturingSequence = false
                    self.camera.setLiveMotionCaptureEnabled(false)
                }
            }

            let targetSlots: [Int]
            if let slot = retakeSlot {
                targetSlots = [slot]
            } else {
                let startIndex = self.capturedPhotos.count < needed ? self.capturedPhotos.count : 0
                if startIndex == 0 {
                    self.resetPendingReviewState()
                    self.currentSessionID = nil
                    if !self.capturedPhotos.isEmpty {
                        self.capturedPhotos.removeAll()
                        self.capturedRawJPEGs.removeAll()
                        self.capturedLiveClips.removeAll()
                        self.capturedPhotoFilters.removeAll()
                        self.capturedPhotoBeauties.removeAll()
                        self.filterSwatchesBySlot.removeAll()
                    }
                }
                targetSlots = Array(startIndex..<needed)
            }

            var didCaptureAny = false

            for (offset, take) in targetSlots.enumerated() {
                if Task.isCancelled || self.captureSequenceGeneration != seqGen { return }
                if offset > 0 && betweenDelay > 0 {
                    try? await Task.sleep(nanoseconds: UInt64(betweenDelay) * 1_000_000_000)
                }
                if wantsLiveVideo {
                    self.camera.clearLiveBurst()
                }
                for sec in stride(from: countdownSeconds, through: 1, by: -1) {
                    if Task.isCancelled || self.captureSequenceGeneration != seqGen { return }
                    self.countdownValue = sec
                    self.playCountdownCue(secondsRemaining: sec, countdownTotal: countdownSeconds, shotOffset: offset)
                    try? await Task.sleep(nanoseconds: 1_000_000_000)
                }
                if Task.isCancelled || self.captureSequenceGeneration != seqGen { return }
                self.countdownValue = nil
                self.isWaitingForShutter = true
                let shotLiveClip = wantsLiveVideo ? self.camera.snapshotLiveBurst(windowSeconds: 2.0) : []

                var didCaptureShot = false
                // Non-destructive when review is enabled: keep clean mirrored color so guests can toggle beauty & filters freely.
                let capturedJPEG = await self.camera.captureStillJPEGAsync(bakeFilter: !useReview)
                if self.captureSequenceGeneration == seqGen {
                    self.isWaitingForShutter = false
                }
                if let jpeg = capturedJPEG {
                    if Task.isCancelled || self.captureSequenceGeneration != seqGen { return }
                    self.triggerShutterFeedback()
                    self.playPhotoTakenCue()
                    let slotBeauty = (take < self.capturedPhotoBeauties.count) ? self.capturedPhotoBeauties[take] : defaultBeauty
                    let decoded: (CGImage?, [PhotoFilterPreset: CGImage]) = await Task.detached(priority: .userInitiated) {
                        let thumb = PhotoProcessor.decodeOrientedCGImage(from: jpeg, maxPixelSize: 640)
                        let swatches = useColorReview ? PhotoProcessor.generateFilterSwatches(
                            from: jpeg,
                            maxPixelSize: 180,
                            beautyEnabled: slotBeauty,
                            beautyStrength: beautyStrength,
                            filterStrength: filterStrength
                        ) : [:]
                        return (thumb, swatches)
                    }.value
                    if Task.isCancelled || self.captureSequenceGeneration != seqGen { return }
                    let img = decoded.0.map { NSImage(cgImage: $0, size: NSSize(width: $0.width, height: $0.height)) }
                        ?? NSImage(data: jpeg)
                    if let img {
                        didCaptureShot = true
                        didCaptureAny = true
                        if take < self.capturedPhotos.count && take < self.capturedRawJPEGs.count {
                            self.capturedPhotos[take] = img
                            self.capturedRawJPEGs[take] = jpeg
                            while self.capturedLiveClips.count <= take {
                                self.capturedLiveClips.append([])
                            }
                            self.capturedLiveClips[take] = shotLiveClip
                            if take >= self.capturedPhotoFilters.count {
                                self.capturedPhotoFilters.append(defaultFilter)
                            }
                            if take >= self.capturedPhotoBeauties.count {
                                self.capturedPhotoBeauties.append(defaultBeauty)
                            }
                        } else {
                            self.capturedPhotos.append(img)
                            self.capturedRawJPEGs.append(jpeg)
                            self.capturedLiveClips.append(shotLiveClip)
                            self.capturedPhotoFilters.append(defaultFilter)
                            self.capturedPhotoBeauties.append(defaultBeauty)
                        }
                        if !decoded.1.isEmpty {
                            var swatchNS: [PhotoFilterPreset: NSImage] = [:]
                            for (preset, cg) in decoded.1 {
                                swatchNS[preset] = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
                            }
                            self.filterSwatchesBySlot[take] = swatchNS
                        } else {
                            self.filterSwatchesBySlot.removeValue(forKey: take)
                        }
                    }
                }
                if Task.isCancelled || self.captureSequenceGeneration != seqGen { return }

                if !didCaptureShot {
                    self.audioPlayer.stop(cue: .countdown)
                    self.playSkippedCue()
                    let hint = CameraEngine.shutterFailureHint(for: self.camera.status.backend)
                    let errMsg = retakeSlot != nil
                        ? "Retake failed. \(hint)"
                        : "Capture failed on Photo \(take + 1). \(hint)"
                    self.statusMessage = errMsg
                    self.pendingReviewError = errMsg
                    if retakeSlot != nil {
                        self.selectedRetakeSlotIndex = nil
                    }
                    if self.returnToReviewSheetAfterRetake && self.isReviewingPendingSession {
                        self.returnToReviewSheetAfterRetake = false
                        self.showVisitorReviewSheet = true
                    }
                    return
                }

                let currentJPEGs = self.capturedRawJPEGs
                let currentFilters = self.capturedPhotoFilters
                let currentBeauties = self.capturedPhotoBeauties
                let proofCG = await Task.detached(priority: .userInitiated) {
                    CollageRenderer.renderCGImage(
                        document: docSnapshot,
                        photoJPEGs: currentJPEGs,
                        photoFilters: currentFilters,
                        photoBeauties: currentBeauties,
                        beautyStrength: beautyStrength,
                        filterStrength: filterStrength,
                        scale: 0.4
                    )
                }.value
                if Task.isCancelled || self.captureSequenceGeneration != seqGen { return }
                if let proofCG {
                    let proofNS = NSImage(cgImage: proofCG, size: NSSize(width: proofCG.width, height: proofCG.height))
                    self.lastProofImage = proofNS
                    self.proofImage = proofNS
                }
                if retakeSlot != nil {
                    self.selectedRetakeSlotIndex = nil
                    break
                }
                if !self.captureModeAutomatic { break }
            }

            if Task.isCancelled || self.captureSequenceGeneration != seqGen || !didCaptureAny { return }
            if self.capturedRawJPEGs.count >= needed, let ev = activeEv {
                if useReview {
                    self.isReviewingPendingSession = true
                    if self.filterReviewStyle == .sheet || self.returnToReviewSheetAfterRetake {
                        self.showVisitorReviewSheet = true
                    }
                    self.returnToReviewSheetAfterRetake = false
                    self.statusMessage = "Review photos and pick filters, then click Save & Finish"
                    return
                }

                // Filters & Beauty disabled for this event: keep instant auto-save behavior.
                let rawDatas = Array(self.capturedRawJPEGs.prefix(needed))
                let clipDatas = Array(self.capturedLiveClips.prefix(needed))
                let wantsGIF = ev.settings.generateGIF && rawDatas.count >= 2
                let existingID = retakeSlot != nil ? self.currentSessionID : nil
                let saved: SessionSummary? = await Task.detached(priority: .userInitiated) {
                    guard let finalCG = CollageRenderer.renderCGImage(document: docSnapshot, photoJPEGs: rawDatas, scale: 1.0),
                          let baseCollageData = CollageRenderer.jpegData(from: finalCG, quality: 0.92) else {
                        return nil
                    }
                    let gifData = wantsGIF ? PhotoProcessor.exportAnimatedGIF(from: rawDatas, frameDelay: ev.settings.gifFrameDelay) : nil
                    let packed = await Self.packMotionPhotosIfNeeded(
                        mode: liveMode,
                        document: docSnapshot,
                        slotClips: clipDatas,
                        rawSourceStills: rawDatas,
                        processedRawPhotos: rawDatas,
                        collageJPEG: baseCollageData,
                        photoFilters: Array(repeating: .none, count: rawDatas.count),
                        photoBeauties: Array(repeating: false, count: rawDatas.count),
                        beautyStrength: beautyStrength,
                        filterStrength: filterStrength,
                        mirrorClips: mirrorClips
                    )
                    return try? storeCopy.saveCompletedSession(
                        event: ev,
                        captureImages: packed.rawPhotos,
                        collageJPEG: packed.collageJPEG,
                        animatedGIF: gifData,
                        existingSessionID: existingID
                    )
                }.value

                if !Task.isCancelled, self.captureSequenceGeneration == seqGen, let saved {
                    self.resetPendingReviewState()
                    self.currentSessionID = saved.id
                    var extras: [String] = []
                    if saved.hasMotionPhoto { extras.append("Motion Photo") }
                    if saved.gifURL != nil { extras.append("GIF") }
                    let suffix = extras.isEmpty ? "" : " + " + extras.joined(separator: " + ")
                    let verb = existingID != nil ? "Updated" : "Saved"
                    self.statusMessage = "\(verb) session \(saved.id.prefix(8).uppercased())\(suffix)"
                    self.refreshEventStats()
                    self.refreshSessionsAsync()
                    if self.driveAutoUpload {
                        Task { [weak self] in
                            await self?.runWatchlistScanOnce()
                        }
                    }
                }
            }
        }
    }

    public func uploadLatestSessionToDrive() {
        guard let latest = sessions.first else {
            driveUploadStatus = "No completed session image found to upload."
            return
        }
        uploadSessionToDrive(latest)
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
