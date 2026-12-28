import AppKit
import Foundation
import InfiBoothCore
import Observation
import SwiftUI

public enum BeautySelectionState: Equatable, Sendable {
    case allOff
    case allOn
    case mixed(onCount: Int, total: Int)
}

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

public enum EventStarterPreset: String, CaseIterable, Identifiable, Sendable {
    case strip2x6ThreeShot = "2×6 Photo Strip · 3 Shots (600×1800)"
    case portrait4x6ThreeShot = "4×6 Portrait · 3 Shots (1200×1800)"
    case landscape4x6OneShot = "4×6 Landscape · 1 Shot (1800×1200)"
    case igStoryThreeShot = "IG Story 9:16 · 3 Shots (1080×1920)"
    case blank = "Start Empty (Import Frame Later)"

    public var id: String { rawValue }

    public var shotCount: Int {
        switch self {
        case .strip2x6ThreeShot, .portrait4x6ThreeShot, .igStoryThreeShot: return 3
        case .landscape4x6OneShot: return 1
        case .blank: return 0
        }
    }

    public var dimensions: (width: Int, height: Int)? {
        switch self {
        case .strip2x6ThreeShot: return (600, 1800)
        case .portrait4x6ThreeShot: return (1200, 1800)
        case .landscape4x6OneShot: return (1800, 1200)
        case .igStoryThreeShot: return (1080, 1920)
        case .blank: return nil
        }
    }

    public var shortSuffix: String {
        switch self {
        case .strip2x6ThreeShot: return "2x6 Strip"
        case .portrait4x6ThreeShot: return "4x6 Portrait"
        case .landscape4x6OneShot: return "4x6 Landscape"
        case .igStoryThreeShot: return "IG Story"
        case .blank: return ""
        }
    }
}

public enum TemplateLoadState: Equatable, Sendable {
    case noEvent
    case loading
    case ready(eventID: String)
    case failed(String)
}

public struct SavedSessionReceipt: Equatable, Sendable {
    public let sessionID: String
    public let eventID: String
    public let eventName: String
    public let shortCode: String
    public let savedAt: Date
    public let hasMotionPhoto: Bool
    public let hasGIF: Bool
    public let finalFileURL: URL?
    public let revisionSHA256: String?

    public init(
        sessionID: String,
        eventID: String,
        eventName: String,
        savedAt: Date = Date(),
        hasMotionPhoto: Bool = false,
        hasGIF: Bool = false,
        finalFileURL: URL? = nil,
        revisionSHA256: String? = nil
    ) {
        self.sessionID = sessionID
        self.eventID = eventID
        self.eventName = eventName
        self.shortCode = String(sessionID.prefix(4)).uppercased()
        self.savedAt = savedAt
        self.hasMotionPhoto = hasMotionPhoto
        self.hasGIF = hasGIF
        self.finalFileURL = finalFileURL
        self.revisionSHA256 = revisionSHA256
    }
}

/// Strictly bound guest download record; never reused across events, guests, or retakes (H7, UX-04).
public struct LatestGuestDelivery: Equatable, Sendable {
    public let eventID: String
    public let sessionID: String
    public let revisionSHA256: String
    public let shareURL: String
    public let isPublicVerified: Bool

    public init(
        eventID: String,
        sessionID: String,
        revisionSHA256: String,
        shareURL: String,
        isPublicVerified: Bool
    ) {
        self.eventID = eventID
        self.sessionID = sessionID
        self.revisionSHA256 = revisionSHA256
        self.shareURL = shareURL
        self.isPublicVerified = isPublicVerified
    }
}

public enum SessionDeliveryStatus: Equatable, Sendable {
    case uploaded(shareURL: String, isPublicVerified: Bool)
    case permissionPending(driveFileID: String, shareURL: String)
    case needsUpload
    case uploading
    case localOnly
}

public struct PendingDriveFolderCollision: Identifiable, Equatable, Sendable {
    public let id: String
    public let eventID: String
    public let eventName: String
    public let existingFolder: DriveFolderItem

    public init(eventID: String, eventName: String, existingFolder: DriveFolderItem) {
        self.id = existingFolder.id
        self.eventID = eventID
        self.eventName = eventName
        self.existingFolder = existingFolder
    }
}

@MainActor
@Observable
public final class StudioAppState {
    public let paths: AppPaths
    public let store: EventAndSessionStore
    public let prefs: StudioPreferencesStore
    public let drive: GoogleDriveClient
    @ObservationIgnored public var driveTransport: any DriveTransport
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
            if oldValue != .settings && activeTab == .settings {
                previousTabBeforeSettings = oldValue
            }
            updateCameraPreviewActivity()
            if activeTab != .capture && isCapturingSequence && !isSavingPendingSession {
                cancelActiveCountdown()
            }
            if activeTab != .camera && (dryRunPreviewImage != nil || isRunningDryRun || !dryRunMetadataText.isEmpty) {
                clearDryRunPreview()
            }
        }
    }
    public var previousTabBeforeSettings: StudioTab = .capture
    public var themeID: StudioThemeID
    public var customAccent: String
    public internal(set) var palette: StudioPalette

    // Personalization & Workspace preferences (debounced background writes)
    public var studioName: String {
        didSet { schedulePrefWrite(section: "Operator", key: "STUDIO_NAME", value: studioName) }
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
                capturedSlotMirrors.removeAll()
                capturedPhotoFilters.removeAll()
                capturedPhotoBeauties.removeAll()
                filterSwatchesBySlot.removeAll()
                selectedRetakeSlotIndex = nil
                currentSessionID = nil
                isRetakePendingSave = false
                lastSavedReceipt = nil
                lastProofImage = nil
                proofImage = nil
                lastUploadedShareURL = nil
                latestGuestDelivery = nil
                currentSessionRevisionSHA256 = nil
                pendingDriveFolderCollision = nil
                watchlistPausedReason = nil
                watchlistRetryTask?.cancel()
                watchlistRetryTask = nil
                watchlistBackoffUntil = nil
                watchlistConsecutiveFailures = 0
                loadedTemplateEventID = nil
                if selectedEventID == nil {
                    isLoadingActiveTemplate = false
                    templateLoadState = .noEvent
                } else {
                    isLoadingActiveTemplate = hasEnteredEvent && !suppressSelectionReload
                    templateLoadState = isLoadingActiveTemplate ? .loading : .noEvent
                }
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
    public var isLoadingActiveTemplate: Bool = false
    public var loadedTemplateEventID: String? = nil
    public var templateLoadState: TemplateLoadState = .noEvent

    public var isTemplateReadyForActiveEvent: Bool {
        guard let evID = activeEvent?.id else { return false }
        return !isLoadingActiveTemplate && loadedTemplateEventID == evID && templateLoadState == .ready(eventID: evID)
    }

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
    public var totalSessionsCount: Int = 0
    public var unreadableSessionsCount: Int = 0
    public var unreadableEventsCount: Int = 0
    public var sessionsDisplayLimit: Int = 200
    public var selectedSessionID: String?
    public var sessionsEventFilterID: String?
    public var isExportingSessions: Bool = false

    // Unsaved frame, event draft, and pending session guards
    public var savedEventSnapshots: [String: EventRecord] = [:]
    public var showUnsavedFrameAlert: Bool = false
    @ObservationIgnored private var pendingNavigationAction: (() -> Void)?
    public var showUnsavedEventAlert: Bool = false
    @ObservationIgnored private var pendingEventNavAction: (() -> Void)?
    public var showUnsavedSessionAlert: Bool = false
    public var unsavedSessionAlertTitle: String = ""
    public var unsavedSessionAlertMessage: String = ""
    public var showUnsavedSessionSaveOption: Bool = false
    @ObservationIgnored private var pendingSessionAction: (() -> Void)?
    public var activeErrorBanner: String? = nil

    /// UX-07: True when the given event (or active event) has unsaved edits compared to its last persisted snapshot.
    public func hasUnsavedEventEdits(for eventID: String? = nil) -> Bool {
        guard let id = eventID ?? selectedEventID,
              let current = events.first(where: { $0.id == id }),
              let saved = savedEventSnapshots[id] else {
            return false
        }
        return current.name != saved.name
            || current.settings != saved.settings
            || current.branding != saved.branding
    }

    public var hasAnyUnsavedEventEdits: Bool {
        events.contains { hasUnsavedEventEdits(for: $0.id) }
    }

    public func reportError(_ message: String) {
        statusMessage = message
        activeErrorBanner = message
    }

    public func dismissErrorBanner() {
        activeErrorBanner = nil
    }

    // Google Drive Multi-Account & Watchlist Sharing
    public var driveOAuthClient: DriveOAuthClientConfig = DriveOAuthClientConfig()
    public var driveAccounts: [DriveAccount] = []
    public internal(set) var hasLegacyDriveToken: Bool = false

    public var isDriveConfigured: Bool {
        activeDriveAccount != nil || (driveAccounts.isEmpty && hasLegacyDriveToken)
    }

    public var selectedDriveAccountID: String {
        didSet {
            if selectedDriveAccountID != oldValue {
                driveAccountGeneration &+= 1
                driveSubfolderIDCache.removeAll()
                watchlistRetryTask?.cancel()
                watchlistRetryTask = nil
                watchlistBackoffUntil = nil
                watchlistConsecutiveFailures = 0
            }
            schedulePrefWrite(section: "Sharing", key: "DRIVE_ACCOUNT_ID", value: selectedDriveAccountID)
        }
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
            if !driveAutoUpload {
                watchlistRetryTask?.cancel()
                watchlistRetryTask = nil
            }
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
    /// Per-event custom watch folder override (C1). Stored on the active event record, never shared across events.
    public var customWatchFolderPath: String {
        didSet {
            guard !isHydratingDriveFolder else { return }
            if selectedEventID != nil {
                persistCustomWatchFolderToActiveEvent(customWatchFolderPath)
            }
        }
    }
    /// Legacy global custom watch folder found in config.ini prior to per-event isolation; pauses scanning until assigned or cleared.
    public var legacyGlobalWatchFolderPath: String = ""
    public var driveMakePublic: Bool {
        didSet { schedulePrefWrite(section: "Sharing", key: "MAKE_PUBLIC", value: driveMakePublic ? "true" : "false") }
    }
    public var qrCaption: String {
        didSet { schedulePrefWrite(section: "Sharing", key: "QR_CAPTION", value: qrCaption) }
    }
    public var lastUploadedShareURL: String?
    public var latestGuestDelivery: LatestGuestDelivery? = nil
    public var currentSessionRevisionSHA256: String? = nil
    public var sessionLedgerByEventID: [String: [String: WatchlistLedgerEntry]] = [:]
    public var uploadingSessionIDs: Set<String> = []
    public var pendingDriveFolderCollision: PendingDriveFolderCollision? = nil
    public var watchlistPausedReason: String? = nil
    public var driveUploadStatus: String = ""
    public var isUploadingToDrive: Bool = false
    public var isSigningInDrive: Bool = false
    public var watchlistUploadedCount: Int = 0
    public var watchlistPendingCount: Int = 0
    public var watchlistLogs: [String] = []

    /// H8: Returns ONLY the explicitly selected account (never silently falls back to another account after sign-out).
    public var activeDriveAccount: DriveAccount? {
        guard !selectedDriveAccountID.isEmpty else { return nil }
        return driveAccounts.first(where: { $0.id == selectedDriveAccountID })
    }

    /// H7 / UX-04: Strictly returns the current guest's verified download link, or nil (never falls back to another guest or folder).
    public var latestPhotoQRURL: String? {
        guard let ev = activeEvent, ev.settings.shareEnabled else { return nil }
        guard !isReviewingPendingSession, !isRetakePendingSave else { return nil }
        guard let receipt = lastSavedReceipt,
              receipt.eventID == ev.id,
              let expectedSHA = currentSessionRevisionSHA256,
              let delivery = latestGuestDelivery,
              delivery.eventID == ev.id,
              delivery.sessionID == receipt.sessionID,
              delivery.revisionSHA256 == expectedSHA else {
            return nil
        }
        if driveMakePublic && !delivery.isPublicVerified {
            return nil
        }
        return delivery.shareURL
    }

    /// Extracts a clean Google Drive folder ID from either a full Drive URL or a raw ID.
    public var resolvedDriveFolderID: String {
        GoogleDriveClient.extractFolderID(from: driveFolderInput)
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
    @ObservationIgnored public var capturedSlotMirrors: [Bool] = []
    public var capturedPhotoFilters: [PhotoFilterPreset] = []
    public var capturedPhotoBeauties: [Bool] = []
    public var filterSwatchesBySlot: [Int: [PhotoFilterPreset: NSImage]] = [:]
    public var isReviewingPendingSession: Bool = false
    public var showVisitorReviewSheet: Bool = false
    public var isSavingPendingSession: Bool = false
    public var isPhysicalShutterInFlight: Bool = false
    public var isRetakePendingSave: Bool = false
    public var pendingReviewError: String? = nil
    public var lastSavedReceipt: SavedSessionReceipt? = nil

    public var hasUnsavedPendingCaptures: Bool {
        !capturedPhotos.isEmpty && (isReviewingPendingSession || currentSessionID == nil || isRetakePendingSave)
    }

    public var canSavePendingCapturesNow: Bool {
        let needed = max(1, editor.document.captureCount)
        return activeEvent != nil && isTemplateReadyForActiveEvent && capturedRawJPEGs.count >= needed
    }
    public var selectedRetakeSlotIndex: Int?
    public var currentSessionID: String?
    public var countdownValue: Int?
    public var activeCaptureShotNumber: Int?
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
    @ObservationIgnored var watchlistTimerTask: Task<Void, Never>?
    @ObservationIgnored var watchlistRetryTask: Task<Void, Never>?
    @ObservationIgnored var pendingWatchlistRescan: Bool = false
    @ObservationIgnored var watchlistConsecutiveFailures: Int = 0
    @ObservationIgnored var watchlistBackoffUntil: Date? = nil
    @ObservationIgnored var driveAccountGeneration: UInt64 = 0
    @ObservationIgnored var autoTriggerUploadOnCommit: Bool = true
    @ObservationIgnored var watchlistRetryDelayOverride: TimeInterval? = nil
    @ObservationIgnored var watchlistLedgerSaveOverride: ((_ ledger: [String: WatchlistLedgerEntry], _ eventID: String) throws -> Void)? = nil
    @ObservationIgnored private var pendingPrefWrites: [String: (section: String, key: String, value: String)] = [:]
    @ObservationIgnored private var prefFlushTask: Task<Void, Never>?
    @ObservationIgnored var eventDriveSaveTask: Task<Void, Never>?
    @ObservationIgnored var pendingEventDriveSave: EventRecord?
    @ObservationIgnored var proofRenderTask: Task<Void, Never>?
    @ObservationIgnored var captureTask: Task<Void, Never>?
    @ObservationIgnored var shutterFlashTask: Task<Void, Never>?
    @ObservationIgnored var dryRunTask: Task<Void, Never>?
    @ObservationIgnored let audioPlayer = StudioAudioPlayer()
    @ObservationIgnored var captureSequenceGeneration: UInt64 = 0
    @ObservationIgnored var proofRenderGeneration: UInt64 = 0
    @ObservationIgnored var swatchSlotRevisions: [Int: UInt64] = [:]
    @ObservationIgnored var dryRunGeneration: UInt64 = 0
    @ObservationIgnored var savePendingGeneration: UInt64 = 0
    @ObservationIgnored var returnToReviewSheetAfterRetake: Bool = false
    @ObservationIgnored var templateLoadTask: Task<Void, Never>?
    @ObservationIgnored var activeTemplateLoadTask: Task<Void, Never>?
    @ObservationIgnored var libraryLoadTask: Task<Void, Never>?
    @ObservationIgnored var templateLoadGeneration: UInt64 = 0
    @ObservationIgnored var activeTemplateSaveToken: UInt64 = 0
    @ObservationIgnored var inFlightTemplateSaveTask: Task<Bool, Never>?
    @ObservationIgnored var sessionsLoadGeneration: UInt64 = 0
    @ObservationIgnored var suppressSelectionReload: Bool = false
    @ObservationIgnored var isHydratingDriveFolder: Bool = false
    @ObservationIgnored var globalDriveFolderFallback: String = ""
    @ObservationIgnored var driveSubfolderIDCache: [String: String] = [:]

    // Test isolation seams (nil/true in production; never bypass production state transitions)
    @ObservationIgnored var autoStartServices: Bool = true
    @ObservationIgnored var cameraAvailableOverride: Bool? = nil
    @ObservationIgnored var shutterOverride: ((_ bakeFilter: Bool) async -> Data?)? = nil
    @ObservationIgnored var saveDelayHook: (@MainActor () async -> Void)? = nil
    @ObservationIgnored var countdownTickNanoseconds: UInt64 = 1_000_000_000

    public var isCameraAvailableForBooth: Bool {
        cameraAvailableOverride ?? camera.status.available
    }

    public init(paths: AppPaths = AppPaths(), autoStartServices: Bool = true) {
        self.paths = paths
        self.autoStartServices = autoStartServices
        self.autoTriggerUploadOnCommit = autoStartServices
        self.store = EventAndSessionStore(paths: paths)
        self.prefs = StudioPreferencesStore(paths: paths)
        let driveClient = GoogleDriveClient(paths: paths)
        self.drive = driveClient
        self.driveTransport = driveClient
        self.watchlistScanner = SessionWatchlistScanner(paths: paths)
        self.camera = CameraEngine()

        try? paths.ensureDirectories()
        let resolvedTheme = StudioThemeID.resolve(prefs.readValue(section: "Operator", key: "THEME", default: "studio_stone"))
        let savedAccent = prefs.readValue(section: "Operator", key: "ACCENT", default: "")
        self.themeID = resolvedTheme
        self.customAccent = savedAccent
        self.palette = StudioPalette.palette(for: resolvedTheme, customAccent: savedAccent.isEmpty ? nil : savedAccent)

        self.studioName = prefs.readValue(section: "Operator", key: "STUDIO_NAME", default: "InfiBooth")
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
        self.customWatchFolderPath = ""
        self.legacyGlobalWatchFolderPath = prefs.readValue(section: "Sharing", key: "CUSTOM_WATCH_FOLDER", default: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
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
        reloadDriveAccounts(autoSelectSingleIfUnset: true)
        self.events = store.listEvents()
        self.savedEventSnapshots = Dictionary(uniqueKeysWithValues: self.events.map { ($0.id, $0) })
        self.selectedEventID = self.events.first?.id
        self.sessionsEventFilterID = self.selectedEventID
        hydrateDriveFolderForSelectedEvent()
        syncFilterWithActiveEvent()
        if autoStartServices {
            preloadConfiguredCustomAudio()
            reloadLibraryAsync()
            camera.connect(backend: cameraBackend)
            restartWatchlistTimer()
        }
    }

    // MARK: - Debounced Preference Persistence
    func schedulePrefWrite(section: String, key: String, value: String) {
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

    public func prepareForTermination() {
        flushPendingPreferences()
        MotionPhotoPacker.cleanupPreviewTempFiles()
        camera.shutdownForTermination()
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

    // MARK: - Per-Event Drive Folder & Custom Watch Folder Sync
    func hydrateDriveFolderForSelectedEvent() {
        isHydratingDriveFolder = true
        defer { isHydratingDriveFolder = false }
        if let active = activeEvent {
            // Strictly isolate per-event folders and watched folders so an event never inherits another event's config (C1).
            driveFolderInput = active.settings.driveFolderURL ?? ""
            customWatchFolderPath = active.settings.customWatchFolderPath ?? ""
        } else {
            driveFolderInput = globalDriveFolderFallback
            customWatchFolderPath = ""
        }
    }

    func persistCustomWatchFolderToActiveEvent(_ value: String) {
        guard let idx = events.firstIndex(where: { $0.id == selectedEventID }) else { return }
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalized: String? = trimmed.isEmpty ? nil : trimmed
        guard events[idx].settings.customWatchFolderPath != normalized else { return }
        events[idx].settings.customWatchFolderPath = normalized
        if !legacyGlobalWatchFolderPath.isEmpty {
            legacyGlobalWatchFolderPath = ""
            schedulePrefWrite(section: "Sharing", key: "CUSTOM_WATCH_FOLDER", value: "")
        }
        watchlistPausedReason = nil
        let targetEventID = events[idx].id
        var mergedRecord = savedEventSnapshots[targetEventID] ?? events[idx]
        mergedRecord.settings.customWatchFolderPath = normalized
        pendingEventDriveSave = mergedRecord
        let storeCopy = store
        eventDriveSaveTask?.cancel()
        eventDriveSaveTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 250_000_000)
            guard let self, !Task.isCancelled else { return }
            guard let live = self.events.first(where: { $0.id == targetEventID }) else { return }
            var toSave = self.savedEventSnapshots[targetEventID] ?? live
            toSave.settings.driveFolderURL = live.settings.driveFolderURL
            toSave.settings.customWatchFolderPath = live.settings.customWatchFolderPath
            let snapshot = toSave
            let saveResult: Result<Void, Error> = await Task.detached(priority: .utility) {
                Result { try storeCopy.saveEvent(snapshot) }
            }.value
            if self.pendingEventDriveSave?.id == targetEventID {
                self.pendingEventDriveSave = nil
            }
            switch saveResult {
            case .success:
                self.savedEventSnapshots[targetEventID] = snapshot
            case .failure(let error):
                self.reportError("Could not save watched folder for \"\(snapshot.name)\": \(error.localizedDescription)")
            }
        }
    }

    func persistDriveFolderToActiveEvent(_ value: String) {
        guard let idx = events.firstIndex(where: { $0.id == selectedEventID }) else { return }
        let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalized: String? = trimmed.isEmpty ? nil : trimmed
        guard events[idx].settings.driveFolderURL != normalized else { return }
        events[idx].settings.driveFolderURL = normalized
        let targetEventID = events[idx].id
        // Merge Drive folder into the persisted snapshot so unrelated unsaved countdown drafts stay explicitly dirty (H10).
        var mergedRecord = savedEventSnapshots[targetEventID] ?? events[idx]
        mergedRecord.settings.driveFolderURL = normalized
        pendingEventDriveSave = mergedRecord
        let storeCopy = store
        eventDriveSaveTask?.cancel()
        eventDriveSaveTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 350_000_000)
            guard let self, !Task.isCancelled else { return }
            guard let live = self.events.first(where: { $0.id == targetEventID }) else { return }
            var toSave = self.savedEventSnapshots[targetEventID] ?? live
            toSave.settings.driveFolderURL = live.settings.driveFolderURL
            toSave.settings.customWatchFolderPath = live.settings.customWatchFolderPath
            let snapshot = toSave
            let saveResult: Result<Void, Error> = await Task.detached(priority: .utility) {
                Result { try storeCopy.saveEvent(snapshot) }
            }.value
            if self.pendingEventDriveSave?.id == targetEventID {
                self.pendingEventDriveSave = nil
            }
            switch saveResult {
            case .success:
                self.savedEventSnapshots[targetEventID] = snapshot
            case .failure(let error):
                self.reportError("Could not save Google Drive folder for \"\(snapshot.name)\": \(error.localizedDescription)")
            }
        }
    }

    // MARK: - Unified Workspace Entry & Guards
    public func openWorkspaceTab(_ tab: StudioTab) {
        if tab == .settings {
            requestGuardedNavigation {
                self.activeTab = .settings
            }
            return
        }
        requestGuardedNavigation {
            if !self.hasEnteredEvent {
                if let ev = self.activeEvent {
                    self.enterEvent(ev, openTab: tab)
                } else {
                    self.hasEnteredEvent = true
                    self.activeTab = tab
                    self.isLoadingActiveTemplate = false
                    self.loadedTemplateEventID = nil
                    self.templateLoadState = .noEvent
                }
            } else {
                self.activeTab = tab
                if let evID = self.activeEvent?.id,
                   !self.isLoadingActiveTemplate,
                   self.loadedTemplateEventID != evID {
                    self.reloadTemplatesForActiveEventAsync()
                }
            }
        }
    }

    public func beautySelectionState(forSlot slot: Int?) -> BeautySelectionState {
        let total = capturedPhotos.count
        guard total > 0 else { return .allOff }
        if let slot, slot >= 0, slot < total {
            return beautyForCapturedSlot(slot) ? .allOn : .allOff
        }
        let onCount = (0..<total).filter { beautyForCapturedSlot($0) }.count
        if onCount == 0 { return .allOff }
        if onCount == total { return .allOn }
        return .mixed(onCount: onCount, total: total)
    }

    public func closeSettings() {
        activeTab = previousTabBeforeSettings
    }

    public func requestSelectEvent(id eventID: String, openTab: StudioTab? = nil) {
        guard !isSavingPendingSession, !isCapturingSequence else { return }
        if eventID == selectedEventID {
            if let tab = openTab, let ev = events.first(where: { $0.id == eventID }) {
                if !hasEnteredEvent {
                    enterEvent(ev, openTab: tab)
                } else {
                    openWorkspaceTab(tab)
                }
            }
            return
        }
        let targetName = events.first(where: { $0.id == eventID })?.name ?? "another event"
        let performSwitch = {
            if let tab = openTab, let ev = self.events.first(where: { $0.id == eventID }) {
                self.enterEvent(ev, openTab: tab)
            } else {
                self.selectedEventID = eventID
            }
        }
        requestGuardedNavigation {
            self.requestSessionProtectedAction(
                title: "Switch to \"\(targetName)\"?",
                message: "You have \(self.capturedPhotos.count) unsaved photo\(self.capturedPhotos.count == 1 ? "" : "s") for \"\(self.activeEvent?.name ?? "this event")\". Stay, save them first, or discard them?",
                allowSaveAndContinue: self.canSavePendingCapturesNow
            ) {
                performSwitch()
            }
        }
    }

    public func requestGuardedNavigation(_ action: @escaping () -> Void) {
        guard !isSavingPendingSession else { return }
        if hasEnteredEvent && activeTab == .frames && editor.isDirty {
            pendingNavigationAction = action
            showUnsavedFrameAlert = true
        } else if hasEnteredEvent && activeTab == .events && hasUnsavedEventEdits() {
            pendingEventNavAction = action
            showUnsavedEventAlert = true
        } else {
            action()
        }
    }

    public func confirmSaveAndContinueEventNavigation() {
        let action = pendingEventNavAction
        showUnsavedEventAlert = false
        Task { @MainActor [weak self] in
            guard let self else { return }
            let saved = await self.saveActiveEventAsync()
            if saved {
                self.pendingEventNavAction = nil
                action?()
            }
        }
    }

    public func confirmDiscardAndContinueEventNavigation() {
        if let id = selectedEventID,
           let saved = savedEventSnapshots[id],
           let idx = events.firstIndex(where: { $0.id == id }) {
            events[idx] = saved
            syncFilterWithActiveEvent()
            hydrateDriveFolderForSelectedEvent()
        }
        let action = pendingEventNavAction
        pendingEventNavAction = nil
        showUnsavedEventAlert = false
        action?()
    }

    public func cancelPendingEventNavigation() {
        pendingEventNavAction = nil
        showUnsavedEventAlert = false
    }

    public func confirmSaveAndContinueNavigation() {
        let action = pendingNavigationAction
        showUnsavedFrameAlert = false
        Task { @MainActor [weak self] in
            guard let self else { return }
            let saved = await self.saveCurrentTemplateAsync(asCopy: false)
            if saved {
                self.pendingNavigationAction = nil
                action?()
            }
        }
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

    public func requestSessionProtectedAction(
        title: String,
        message: String,
        allowSaveAndContinue: Bool = false,
        _ action: @escaping () -> Void
    ) {
        guard !isSavingPendingSession, !isCapturingSequence else { return }
        if hasUnsavedPendingCaptures {
            unsavedSessionAlertTitle = title
            unsavedSessionAlertMessage = message
            showUnsavedSessionSaveOption = allowSaveAndContinue && canSavePendingCapturesNow
            pendingSessionAction = action
            showUnsavedSessionAlert = true
        } else {
            action()
        }
    }

    public func confirmSaveAndRunPendingSessionAction() {
        let action = pendingSessionAction
        showUnsavedSessionAlert = false
        showUnsavedSessionSaveOption = false
        Task { @MainActor [weak self] in
            guard let self else { return }
            let ok = await self.savePendingSessionAsync()
            if ok {
                self.pendingSessionAction = nil
                action?()
            }
        }
    }

    public func confirmPendingSessionAction() {
        let action = pendingSessionAction
        pendingSessionAction = nil
        showUnsavedSessionAlert = false
        showUnsavedSessionSaveOption = false
        action?()
    }

    public func cancelPendingSessionAction() {
        pendingSessionAction = nil
        showUnsavedSessionAlert = false
        showUnsavedSessionSaveOption = false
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
