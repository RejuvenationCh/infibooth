import AppKit
import Foundation
import InfiBoothCore

extension StudioAppState {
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

    func regenerateSwatchesForAllCapturedSlots() {
        regenerateSwatches(forSlots: Array(0..<capturedRawJPEGs.count))
    }

    private func regenerateSwatches(forSlots slots: [Int]) {
        let beautyStrength = activeBeautyStrength
        let filterStrength = activeFilterStrength
        let gen = captureSequenceGeneration
        for idx in slots where idx >= 0 && idx < capturedRawJPEGs.count {
            let jpeg = capturedRawJPEGs[idx]
            let beauty = beautyForCapturedSlot(idx)
            let slotRev = (swatchSlotRevisions[idx] ?? 0) &+ 1
            swatchSlotRevisions[idx] = slotRev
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
                guard let self,
                      self.captureSequenceGeneration == gen,
                      self.swatchSlotRevisions[idx] == slotRev,
                      idx < self.capturedRawJPEGs.count else { return }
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
        processedStills: [CGImage?],
        processedRawPhotos: [Data],
        collageJPEG: Data,
        photoFilters: [PhotoFilterPreset],
        photoBeauties: [Bool],
        beautyStrength: Double,
        filterStrength: Double,
        mirrorClips: Bool,
        slotMirrors: [Bool]
    ) async -> (collageJPEG: Data, rawPhotos: [Data], stripMotionFailed: Bool, rawMotionFailedCount: Int) {
        guard mode.recordsLiveMotion, !rawSourceStills.isEmpty else {
            return (collageJPEG, processedRawPhotos, false, 0)
        }
        let fm = FileManager.default
        let tempDir = fm.temporaryDirectory.appendingPathComponent("infibooth-motion-\(UUID().uuidString)", isDirectory: true)
        defer { try? fm.removeItem(at: tempDir) }
        try? fm.createDirectory(at: tempDir, withIntermediateDirectories: true)

        // Decode and filter each slot's live clip once so strip and raw Motion Photos reuse the same frames.
        let clipPixelCap = mode.embedsMotionInRaws ? 960 : 810
        let preparedClips = LiveVideoExporter.prepareProcessedClips(
            slotClips: slotClips,
            photoFilters: photoFilters,
            photoBeauties: photoBeauties,
            beautyStrength: beautyStrength,
            filterStrength: filterStrength,
            mirrorClips: mirrorClips,
            slotMirrors: slotMirrors,
            maxFramesPerSlot: 30,
            maxPixelSize: clipPixelCap
        )

        var finalCollage = collageJPEG
        var stripMotionFailed = false
        if mode.embedsMotionInStrip && slotClips.contains(where: { $0.count >= 2 }) {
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
                preProcessedStills: processedStills,
                preProcessedClips: preparedClips,
                outputURL: stripURL,
                motionDurationSeconds: 2.0,
                stillHoldSeconds: 1.0
            )
            if ok, let mp4Bytes = try? Data(contentsOf: stripURL),
               let packed = MotionPhotoPacker.pack(jpegData: collageJPEG, mp4Data: mp4Bytes, presentationTimestampUs: 2_000_000) {
                finalCollage = packed
            } else {
                stripMotionFailed = true
            }
        }

        var finalRaws = processedRawPhotos
        var rawMotionFailedCount = 0
        if mode.embedsMotionInRaws {
            let rawCount = min(rawSourceStills.count, finalRaws.count)
            await withTaskGroup(of: (Int, Data?, Bool).self) { group in
                for idx in 0..<rawCount {
                    let clip = idx < slotClips.count ? slotClips[idx] : []
                    guard clip.count >= 2 else { continue }
                    let stillData = rawSourceStills[idx]
                    let preStill = idx < processedStills.count ? processedStills[idx] : nil
                    let preClip = idx < preparedClips.count ? preparedClips[idx] : nil
                    let baseRaw = finalRaws[idx]
                    let beauty = idx < photoBeauties.count ? photoBeauties[idx] : false
                    let filter = idx < photoFilters.count ? photoFilters[idx] : .none
                    let slotMirror = idx < slotMirrors.count ? slotMirrors[idx] : mirrorClips
                    let shotURL = tempDir.appendingPathComponent("shot_\(idx).mp4")
                    group.addTask {
                        let ok = await LiveVideoExporter.exportSingleShotMotionMP4(
                            clip: clip,
                            finalStill: stillData,
                            beautyEnabled: beauty,
                            beautyStrength: beautyStrength,
                            filter: filter,
                            filterStrength: filterStrength,
                            mirrorClip: slotMirror,
                            preProcessedStill: preStill,
                            preProcessedClip: preClip,
                            outputURL: shotURL
                        )
                        guard ok, let mp4Bytes = try? Data(contentsOf: shotURL),
                              let packed = MotionPhotoPacker.pack(jpegData: baseRaw, mp4Data: mp4Bytes, presentationTimestampUs: 1_800_000) else {
                            return (idx, nil, true)
                        }
                        return (idx, packed, false)
                    }
                }
                for await (idx, packed, failed) in group {
                    if let packed {
                        finalRaws[idx] = packed
                    } else if failed {
                        rawMotionFailedCount += 1
                    }
                }
            }
        }

        return (finalCollage, finalRaws, stripMotionFailed, rawMotionFailedCount)
    }

    /// Commits the pending reviewed session: bakes Photo -> Beauty -> Color into collage, GIF, Motion Photo .jpg, and originals once.
    public func savePendingSession() {
        guard !isSavingPendingSession, !isCapturingSequence, !isRunningDryRun, !isPhysicalShutterInFlight else { return }
        guard isTemplateReadyForActiveEvent else {
            reportError("Frame is still loading for this event. Wait a moment before saving.")
            return
        }
        let needed = max(1, editor.document.captureCount)
        guard capturedRawJPEGs.count >= needed,
              let ev = events.first(where: { $0.id == selectedEventID }) else { return }

        savePendingGeneration &+= 1
        let gen = savePendingGeneration
        isSavingPendingSession = true
        pendingReviewError = nil

        let rawDatas = Array(capturedRawJPEGs.prefix(needed))
        let clipDatas = Array(capturedLiveClips.prefix(needed))
        let slotMirrors: [Bool] = (0..<needed).map { idx in
            idx < capturedSlotMirrors.count ? capturedSlotMirrors[idx] : camera.mirrorPhotos
        }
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
            let saved: (SessionSummary, CGImage?, [String])? = await Task.detached(priority: .userInitiated) {
                // Single-pass decode + Photo -> Beauty -> Color shared across collage, originals, GIF, and Motion Photos.
                let processedStills: [CGImage?] = rawDatas.enumerated().map { idx, data in
                    guard let base = PhotoProcessor.decodeOrientedCGImage(from: data) else { return nil }
                    return PhotoProcessor.process(
                        cgImage: base,
                        mirror: false,
                        beautyEnabled: chosenBeauties[idx],
                        beautyStrength: beautyStrength,
                        filter: chosenFilters[idx],
                        filterStrength: filterStrength
                    )
                }
                // H13: Never commit a collage with a missing/gray slot if any required still failed to decode.
                guard processedStills.allSatisfy({ $0 != nil }),
                      let finalCG = CollageRenderer.renderCGImage(
                        document: docSnapshot,
                        photoCGImages: processedStills,
                        scale: 1.0
                      ),
                      let baseCollageData = CollageRenderer.jpegData(from: finalCG, quality: 0.92) else {
                    return nil
                }
                var filteredPhotos: [Data] = []
                filteredPhotos.reserveCapacity(rawDatas.count)
                for (idx, data) in rawDatas.enumerated() {
                    let needsBeauty = chosenBeauties[idx] && beautyStrength > 0.01
                    let needsColor = chosenFilters[idx] != .none && filterStrength > 0.01
                    if needsBeauty || needsColor {
                        guard let processedCG = processedStills[idx],
                              let encoded = CollageRenderer.jpegData(from: processedCG, quality: 0.94) else {
                            return nil
                        }
                        filteredPhotos.append(encoded)
                    } else {
                        filteredPhotos.append(data)
                    }
                }
                var warnings: [String] = []
                let gifData = wantsGIF ? PhotoProcessor.exportAnimatedGIF(
                    from: processedStills.compactMap { $0 },
                    frameDelay: ev.settings.gifFrameDelay
                ) : nil
                if wantsGIF && gifData == nil {
                    warnings.append("Animated GIF could not be generated")
                }
                let packed = await Self.packMotionPhotosIfNeeded(
                    mode: liveMode,
                    document: docSnapshot,
                    slotClips: clipDatas,
                    rawSourceStills: rawDatas,
                    processedStills: processedStills,
                    processedRawPhotos: filteredPhotos,
                    collageJPEG: baseCollageData,
                    photoFilters: chosenFilters,
                    photoBeauties: chosenBeauties,
                    beautyStrength: beautyStrength,
                    filterStrength: filterStrength,
                    mirrorClips: mirrorClips,
                    slotMirrors: slotMirrors
                )
                if packed.stripMotionFailed {
                    warnings.append("Motion Photo strip video could not be embedded")
                }
                if packed.rawMotionFailedCount > 0 {
                    warnings.append("\(packed.rawMotionFailedCount) raw Motion Photo video(s) could not be embedded")
                }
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
                return (summary, proofCG, warnings)
            }.value

            if self.savePendingGeneration == gen {
                self.isSavingPendingSession = false
            }

            guard let (summary, proofCG, warnings) = saved else {
                if self.savePendingGeneration == gen {
                    let msg = "Could not save session. Check disk space or retake any corrupted photo, then retry."
                    self.pendingReviewError = msg
                    self.reportError(msg)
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
                self.capturedSlotMirrors.removeAll()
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
                if !warnings.isEmpty {
                    self.reportError("Saved session \(summary.id.prefix(8).uppercased()), with warning: \(warnings.joined(separator: "; ")).")
                }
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
        guard !isCapturingSequence, !isSavingPendingSession, !isPhysicalShutterInFlight, countdownValue == nil, !capturedPhotos.isEmpty else { return }
        let removedIndex = capturedPhotos.count - 1
        capturedPhotos.removeLast()
        if !capturedRawJPEGs.isEmpty { capturedRawJPEGs.removeLast() }
        if !capturedLiveClips.isEmpty { capturedLiveClips.removeLast() }
        if !capturedSlotMirrors.isEmpty { capturedSlotMirrors.removeLast() }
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
        capturedSlotMirrors.removeAll()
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


    public func startCaptureSequence() {
        guard camera.status.available, !isCapturingSequence, countdownValue == nil, !isRunningDryRun, !isSavingPendingSession, !isPhysicalShutterInFlight else { return }
        guard isTemplateReadyForActiveEvent else {
            reportError("Frame is still loading for this event. Wait a moment before capturing.")
            return
        }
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
        let startedBackend = camera.status.backend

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
        // C3: Never clear unsaved pending review/failed-save photos on Start; require Save, Retake, or Discard.
        if isReviewingPendingSession && retakeSlot == nil {
            statusMessage = "Save or discard the current pending photos before starting a new sequence."
            return
        }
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
                    self.lastProofImage = nil
                    if !self.capturedPhotos.isEmpty {
                        self.capturedPhotos.removeAll()
                        self.capturedRawJPEGs.removeAll()
                        self.capturedLiveClips.removeAll()
                        self.capturedSlotMirrors.removeAll()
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
                let shotMirror = self.camera.mirrorPhotos
                let shotLiveClip = wantsLiveVideo ? self.camera.snapshotLiveBurst(windowSeconds: 2.0) : []

                var didCaptureShot = false
                // H12: Keep physical shutter busy through completion even if cancelled mid-exposure.
                self.isPhysicalShutterInFlight = true
                // Non-destructive when review is enabled: keep clean mirrored color so guests can toggle beauty & filters freely.
                let capturedJPEG = await self.camera.captureStillJPEGAsync(bakeFilter: !useReview)
                self.isPhysicalShutterInFlight = false
                if self.captureSequenceGeneration == seqGen {
                    self.isWaitingForShutter = false
                }
                if self.camera.status.backend != startedBackend { return }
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
                            while self.capturedSlotMirrors.count <= take {
                                self.capturedSlotMirrors.append(shotMirror)
                            }
                            self.capturedSlotMirrors[take] = shotMirror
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
                            self.capturedSlotMirrors.append(shotMirror)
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
                let slotMirrors: [Bool] = (0..<needed).map { idx in
                    idx < self.capturedSlotMirrors.count ? self.capturedSlotMirrors[idx] : mirrorClips
                }
                let wantsGIF = ev.settings.generateGIF && rawDatas.count >= 2
                // M4: Preserve existing session ID across both slot retakes and R-key replacements.
                let existingID = self.currentSessionID
                let saved: (SessionSummary, [String])? = await Task.detached(priority: .userInitiated) {
                    let decodedStills: [CGImage?] = rawDatas.map { PhotoProcessor.decodeOrientedCGImage(from: $0) }
                    guard decodedStills.allSatisfy({ $0 != nil }),
                          let finalCG = CollageRenderer.renderCGImage(document: docSnapshot, photoCGImages: decodedStills, scale: 1.0),
                          let baseCollageData = CollageRenderer.jpegData(from: finalCG, quality: 0.92) else {
                        return nil
                    }
                    var warnings: [String] = []
                    let gifData = wantsGIF ? PhotoProcessor.exportAnimatedGIF(
                        from: decodedStills.compactMap { $0 },
                        frameDelay: ev.settings.gifFrameDelay
                    ) : nil
                    if wantsGIF && gifData == nil {
                        warnings.append("Animated GIF could not be generated")
                    }
                    let packed = await Self.packMotionPhotosIfNeeded(
                        mode: liveMode,
                        document: docSnapshot,
                        slotClips: clipDatas,
                        rawSourceStills: rawDatas,
                        processedStills: decodedStills,
                        processedRawPhotos: rawDatas,
                        collageJPEG: baseCollageData,
                        photoFilters: Array(repeating: .none, count: rawDatas.count),
                        photoBeauties: Array(repeating: false, count: rawDatas.count),
                        beautyStrength: beautyStrength,
                        filterStrength: filterStrength,
                        mirrorClips: mirrorClips,
                        slotMirrors: slotMirrors
                    )
                    if packed.stripMotionFailed {
                        warnings.append("Motion Photo strip video could not be embedded")
                    }
                    if packed.rawMotionFailedCount > 0 {
                        warnings.append("\(packed.rawMotionFailedCount) raw Motion Photo video(s) could not be embedded")
                    }
                    guard let summary = try? storeCopy.saveCompletedSession(
                        event: ev,
                        captureImages: packed.rawPhotos,
                        collageJPEG: packed.collageJPEG,
                        animatedGIF: gifData,
                        existingSessionID: existingID
                    ) else {
                        return nil
                    }
                    return (summary, warnings)
                }.value

                if !Task.isCancelled, self.captureSequenceGeneration == seqGen {
                    if let (saved, warnings) = saved {
                        self.resetPendingReviewState()
                        self.currentSessionID = saved.id
                        var extras: [String] = []
                        if saved.hasMotionPhoto { extras.append("Motion Photo") }
                        if saved.gifURL != nil { extras.append("GIF") }
                        let suffix = extras.isEmpty ? "" : " + " + extras.joined(separator: " + ")
                        let verb = existingID != nil ? "Updated" : "Saved"
                        self.statusMessage = "\(verb) session \(saved.id.prefix(8).uppercased())\(suffix)"
                        if !warnings.isEmpty {
                            self.reportError("\(verb) session \(saved.id.prefix(8).uppercased()), with warning: \(warnings.joined(separator: "; ")).")
                        }
                        self.refreshEventStats()
                        self.refreshSessionsAsync()
                        if self.driveAutoUpload {
                            Task { [weak self] in
                                await self?.runWatchlistScanOnce()
                            }
                        }
                    } else {
                        // C3: Never silently lose captured photos when disk save fails; keep them pending for Retry/Discard.
                        let msg = "Could not save session to disk (check free space and folder permissions). Retry Save or Discard."
                        self.isReviewingPendingSession = true
                        self.pendingReviewError = msg
                        self.reportError(msg)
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
