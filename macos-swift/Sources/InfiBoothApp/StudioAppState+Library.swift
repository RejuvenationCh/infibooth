import AppKit
import Foundation
import InfiBoothCore

extension StudioAppState {
    // MARK: - Event & Template Library (Async, Zero Double-Reload)
    public func enterEvent(_ event: EventRecord, openTab: StudioTab = .capture) {
        suppressSelectionReload = true
        selectedEventID = event.id
        sessionsEventFilterID = event.id
        hasEnteredEvent = true
        activeTab = openTab
        isLoadingActiveTemplate = true
        loadedTemplateEventID = nil
        proofImage = nil
        lastProofImage = nil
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
                storeCopy.cleanupInterruptedStaging()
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
            loadedTemplateEventID = nil
            isLoadingActiveTemplate = false
            var eng = LayoutEditorEngine(document: LayoutDocument(name: "Untitled 2x6 Strip", page: LayoutPage(width: 600, height: 1800)))
            _ = eng.addPhotoLayer()
            eng.isDirty = false
            eng.isUntouchedStarter = true
            editor = eng
            refreshProofImageAsync()
            return
        }
        isLoadingActiveTemplate = true
        let storeCopy = store
        let currentActive = activeTemplateURL
        templateLoadTask = Task { [weak self] in
            let list = await Task.detached(priority: .userInitiated) {
                storeCopy.listTemplates(forEventID: eventID)
            }.value
            guard let self, !Task.isCancelled, self.selectedEventID == eventID else { return }
            self.templates = list
            if let active = currentActive, list.contains(where: { $0.url == active }) {
                if self.loadedTemplateEventID == eventID {
                    self.isLoadingActiveTemplate = false
                    return
                }
                self.loadTemplate(url: active)
                return
            }
            if let first = list.first {
                self.loadTemplate(url: first.url)
            } else {
                self.activeTemplateLoadTask?.cancel()
                self.templateLoadGeneration &+= 1
                self.activeTemplateURL = nil
                self.loadedTemplateEventID = eventID
                self.isLoadingActiveTemplate = false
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

    func trimCapturesToActiveTemplate() {
        let cap = max(1, editor.document.captureCount)
        if capturedPhotos.count > cap {
            capturedPhotos = Array(capturedPhotos.prefix(cap))
        }
        if capturedRawJPEGs.count > cap {
            capturedRawJPEGs = Array(capturedRawJPEGs.prefix(cap))
        }
        if capturedLiveClips.count > cap {
            capturedLiveClips = Array(capturedLiveClips.prefix(cap))
        }
        if capturedSlotMirrors.count > cap {
            capturedSlotMirrors = Array(capturedSlotMirrors.prefix(cap))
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

    func resetPendingReviewState() {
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
        isLoadingActiveTemplate = true
        loadedTemplateEventID = nil
        proofImage = nil
        lastProofImage = nil
        activeTemplateLoadTask = Task { [weak self] in
            let loadResult: Result<LayoutDocument, Error> = await Task.detached(priority: .userInitiated) {
                do {
                    let loaded = try LayoutDocument.load(from: targetURL)
                    CollageRenderer.prewarmDocumentAssets(loaded)
                    return .success(loaded)
                } catch {
                    return .failure(error)
                }
            }.value
            guard let self, !Task.isCancelled,
                  self.templateLoadGeneration == gen,
                  self.selectedEventID == expectedEventID else { return }
            switch loadResult {
            case .success(let doc):
                self.editor = LayoutEditorEngine(document: doc)
                self.activeTemplateURL = targetURL
                self.loadedTemplateEventID = expectedEventID
                self.isLoadingActiveTemplate = false
                self.selectedRetakeSlotIndex = nil
                self.currentSessionID = nil
                self.lastProofImage = nil
                self.trimCapturesToActiveTemplate()
                self.statusMessage = "Loaded \(doc.name)"
                self.refreshProofImageAsync()
            case .failure(let error):
                self.isLoadingActiveTemplate = false
                self.loadedTemplateEventID = nil
                self.activeTemplateURL = nil
                self.reportError("Could not load frame \"\(targetURL.lastPathComponent)\": \(error.localizedDescription)")
            }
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
        loadedTemplateEventID = selectedEventID
        isLoadingActiveTemplate = false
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
        let needsBlur = NSApp.keyWindow?.firstResponder is NSTextView
        if needsBlur {
            NSApp.keyWindow?.makeFirstResponder(nil)
        }
        Task { @MainActor [weak self] in
            if needsBlur { await Task.yield() }
            guard let self else { return }
            let saved = await self.saveCurrentTemplateAsync(asCopy: asCopy)
            if saved && switchToCapture {
                self.activeTab = .capture
            }
        }
    }

    public func saveCurrentTemplate(asCopy: Bool = false) {
        Task { @MainActor [weak self] in
            _ = await self?.saveCurrentTemplateAsync(asCopy: asCopy)
        }
    }

    @discardableResult
    public func saveCurrentTemplateAsync(asCopy: Bool = false) async -> Bool {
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
            let suffix = UUID().uuidString.prefix(6).lowercased()
            filename = "\(safe)-\(Int(Date().timeIntervalSince1970))-\(suffix).json"
        } else {
            filename = activeTemplateURL!.lastPathComponent
        }
        let target = baseDir.appendingPathComponent(filename)
        let docSnapshot = editor.document
        let storeCopy = store
        statusMessage = "Saving \(docSnapshot.name)…"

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

        switch result {
        case .success(let updatedList):
            if self.selectedEventID == eventID {
                self.templates = updatedList
                self.activeTemplateURL = target
                self.loadedTemplateEventID = eventID
                self.editor.markSaved(docSnapshot)
            }
            self.templateThumbnailRevision &+= 1
            if eventID != nil { self.refreshEventStats() }
            let msg = asCopy ? "Saved copy of \(docSnapshot.name)" : "Saved \(docSnapshot.name)"
            self.statusMessage = msg
            self.postEditorToast(msg)
            if self.activeTemplateURL == target {
                self.refreshProofImageAsync()
            }
            return true
        case .failure(let error):
            let msg = "Save failed: \(error.localizedDescription)"
            self.reportError(msg)
            self.postEditorToast(msg)
            return false
        }
    }

    public func importSharedTemplate(url: URL) {
        guard let eventID = selectedEventID else { return }
        let storeCopy = store
        Task { [weak self] in
            let imported: Result<URL, Error> = await Task.detached(priority: .userInitiated) {
                Result { try storeCopy.importSharedTemplate(url: url, toEventID: eventID) }
            }.value
            guard let self else { return }
            switch imported {
            case .success(let importedURL):
                let updatedList = await Task.detached(priority: .userInitiated) {
                    storeCopy.listTemplates(forEventID: eventID)
                }.value
                self.refreshEventStats()
                guard self.selectedEventID == eventID else { return }
                self.templates = updatedList
                self.loadTemplate(url: importedURL)
                self.statusMessage = "Imported frame into event"
            case .failure(let error):
                self.reportError("Could not import frame: \(error.localizedDescription)")
            }
        }
    }

    public func duplicateTemplate(url: URL) {
        let eventID = selectedEventID
        let storeCopy = store
        Task { [weak self] in
            let copyResult: Result<URL, Error> = await Task.detached(priority: .userInitiated) {
                Result { try storeCopy.duplicateTemplate(url: url, forEventID: eventID) }
            }.value
            guard let self else { return }
            switch copyResult {
            case .success(let copyURL):
                self.refreshEventStats()
                guard self.selectedEventID == eventID else { return }
                self.reloadTemplatesForActiveEventAsync()
                self.loadTemplate(url: copyURL)
            case .failure(let error):
                self.reportError("Could not duplicate frame: \(error.localizedDescription)")
            }
        }
    }

    public func deleteTemplate(url: URL) {
        let storeCopy = store
        if activeTemplateURL == url { activeTemplateURL = nil }
        Task { [weak self] in
            let result: Result<Void, Error> = await Task.detached(priority: .userInitiated) {
                Result { try storeCopy.deleteTemplate(url: url) }
            }.value
            guard let self else { return }
            switch result {
            case .success:
                self.reloadTemplatesForActiveEventAsync()
                self.refreshEventStats()
                self.statusMessage = "Deleted frame"
            case .failure(let error):
                self.reportError("Could not delete frame: \(error.localizedDescription)")
            }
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
            showVisitorReviewSheet = false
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
        guard !isRunningDryRun, !isCapturingSequence, !isPhysicalShutterInFlight, camera.status.available else { return }
        dryRunGeneration &+= 1
        let gen = dryRunGeneration
        let startedBackend = camera.status.backend
        dryRunTask?.cancel()
        dryRunPreviewImage = nil
        isRunningDryRun = true
        isPhysicalShutterInFlight = true
        dryRunMetadataText = "Capturing test shot…"
        dryRunTask = Task { [weak self] in
            guard let self else { return }
            defer {
                self.isPhysicalShutterInFlight = false
                if self.dryRunGeneration == gen {
                    self.isRunningDryRun = false
                }
            }
            guard let shot = await self.camera.captureDryRunTestShot(),
                  !Task.isCancelled,
                  self.dryRunGeneration == gen,
                  self.camera.status.backend == startedBackend else {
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

    public func loadMoreSessions() {
        sessionsDisplayLimit += 200
        refreshSessionsAsync()
    }

    public func refreshSessionsAsync() {
        sessionsLoadGeneration &+= 1
        let gen = sessionsLoadGeneration
        let filterID = sessionsEventFilterID
        let limit = max(200, sessionsDisplayLimit)
        let storeCopy = store
        Task.detached(priority: .userInitiated) {
            let loaded = storeCopy.listSessions(eventID: filterID, limit: limit)
            let total = max(loaded.count, storeCopy.totalSessionCount(eventID: filterID))
            await MainActor.run { [weak self] in
                guard let self,
                      self.sessionsLoadGeneration == gen,
                      self.sessionsEventFilterID == filterID else { return }
                self.sessions = loaded
                self.totalSessionsCount = total
                if self.selectedSessionID == nil || !loaded.contains(where: { $0.id == self.selectedSessionID }) {
                    self.selectedSessionID = loaded.first?.id
                }
            }
        }
    }

    public func deleteEvent(_ event: EventRecord) {
        let storeCopy = store
        Task.detached(priority: .userInitiated) {
            do {
                try storeCopy.deleteEvent(id: event.id)
                await MainActor.run { [weak self] in
                    guard let self else { return }
                    if self.selectedEventID == event.id {
                        self.hasEnteredEvent = false
                        self.selectedEventID = nil
                    }
                    self.statusMessage = "Moved \"\(event.name)\" to Trash"
                    self.reloadLibraryAsync()
                }
            } catch {
                let msg = error.localizedDescription
                await MainActor.run { [weak self] in
                    self?.reportError("Could not delete \"\(event.name)\": \(msg)")
                }
            }
        }
    }

    public func deleteSession(_ session: SessionSummary) {
        let storeCopy = store
        Task.detached(priority: .userInitiated) {
            do {
                try storeCopy.deleteSession(session)
                MotionPhotoPacker.cleanupPreviewTempFiles(sessionID: session.id)
                await MainActor.run { [weak self] in
                    guard let self else { return }
                    self.sessions.removeAll { $0.id == session.id }
                    self.totalSessionsCount = max(self.sessions.count, self.totalSessionsCount - 1)
                    if self.selectedSessionID == session.id {
                        self.selectedSessionID = self.sessions.first?.id
                    }
                    self.refreshEventStats()
                    self.statusMessage = "Deleted session \(session.id.prefix(8).uppercased())"
                }
            } catch {
                let msg = error.localizedDescription
                await MainActor.run { [weak self] in
                    self?.reportError("Delete failed: \(msg)")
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
                    self.reportError("Export failed: \(msg)")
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
}
