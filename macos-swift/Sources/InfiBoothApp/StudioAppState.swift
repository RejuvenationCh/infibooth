import AppKit
import Foundation
import InfiBoothCore
import SwiftUI

public enum StudioTab: String, CaseIterable, Identifiable {
    case capture = "Capture"
    case frames = "Frames"
    case events = "Events"
    case sessions = "Sessions"
    case camera = "Camera"

    public var id: String { rawValue }
}

@MainActor
public final class StudioAppState: ObservableObject {
    public let paths: AppPaths
    public let store: EventAndSessionStore
    public let prefs: StudioPreferencesStore
    public let drive: GoogleDriveClient
    public let camera: CameraEngine

    @Published public var activeTab: StudioTab = .frames
    @Published public var themeID: StudioThemeID
    @Published public var customAccent: String
    @Published public var panelsSwapped: Bool = false

    @Published public var events: [EventRecord] = []
    @Published public var selectedEventID: String?
    @Published public var templates: [(filename: String, url: URL, name: String)] = []
    @Published public var activeTemplateURL: URL?

    @Published public var editor: LayoutEditorEngine = LayoutEditorEngine()
    @Published public var sessions: [SessionSummary] = []
    @Published public var selectedSessionID: String?
    @Published public var sessionsEventFilterID: String?

    @Published public var cameraBackend: CameraBackendMode = .auto
    @Published public var statusMessage: String = "Ready"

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
        let savedBackend = prefs.readValue(section: "Camera", key: "BACKEND", default: "auto").lowercased()
        self.cameraBackend = CameraBackendMode(rawValue: savedBackend) ?? .auto

        reloadLibrary()
        camera.connect(backend: cameraBackend)
    }

    public func reloadLibrary() {
        events = store.listEvents()
        if selectedEventID == nil || !events.contains(where: { $0.id == selectedEventID }) {
            selectedEventID = events.first?.id
        }
        if sessionsEventFilterID == nil {
            sessionsEventFilterID = selectedEventID
        }
        templates = store.listTemplates()
        if activeTemplateURL == nil, let first = templates.first {
            loadTemplate(url: first.url)
        } else if templates.isEmpty && editor.document.layers.isEmpty {
            _ = editor.addPhotoLayer()
            editor.isDirty = false
        }
        refreshSessions()
    }

    public func loadTemplate(url: URL) {
        if let doc = try? LayoutDocument.load(from: url) {
            editor = LayoutEditorEngine(document: doc)
            activeTemplateURL = url
            statusMessage = "Loaded \(doc.name)"
        }
    }

    public func saveCurrentTemplate(asCopy: Bool = false) {
        let filename: String
        if asCopy || activeTemplateURL == nil {
            let safe = editor.document.name.replacingOccurrences(of: "/", with: "-")
            filename = "\(safe)-\(Int(Date().timeIntervalSince1970)).json"
        } else {
            filename = activeTemplateURL!.lastPathComponent
        }
        let target = paths.templatesDir.appendingPathComponent(filename)
        do {
            try editor.document.save(to: target)
            editor.isDirty = false
            activeTemplateURL = target
            templates = store.listTemplates()
            statusMessage = "Saved \(editor.document.name)"
        } catch {
            statusMessage = "Save failed: \(error.localizedDescription)"
        }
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
        sessions = store.listSessions(eventID: sessionsEventFilterID)
        if selectedSessionID == nil || !sessions.contains(where: { $0.id == selectedSessionID }) {
            selectedSessionID = sessions.first?.id
        }
    }

    public func openPhotosFolder() {
        try? FileManager.default.createDirectory(at: paths.exportsDir, withIntermediateDirectories: true)
        NSWorkspace.shared.open(paths.exportsDir)
    }

    public func startCaptureSequence() {
        guard countdownValue == nil else { return }
        let needed = max(1, editor.document.captureCount)
        Task {
            for take in 0..<needed {
                for sec in stride(from: 3, through: 1, by: -1) {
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
            if capturedPhotos.count >= needed, let ev = events.first(where: { $0.id == selectedEventID }),
               let finalImg = CollageRenderer.render(document: editor.document, photos: capturedPhotos, scale: 1.0),
               let collageData = CollageRenderer.jpegData(from: finalImg) {
                let rawDatas = capturedPhotos.compactMap { CollageRenderer.jpegData(from: $0) }
                if let saved = try? store.saveCompletedSession(event: ev, captureImages: rawDatas, collageJPEG: collageData) {
                    statusMessage = "Saved session \(saved.id.prefix(8).uppercased())"
                    refreshSessions()
                }
            }
        }
    }
}
