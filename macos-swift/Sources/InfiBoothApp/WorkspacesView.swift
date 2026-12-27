import AppKit
import AVFoundation
import AVKit
import InfiBoothCore
import SwiftUI

// MARK: - Async Cached Session Thumbnail View
private struct AsyncSessionThumbnailView: View {
    let url: URL?
    let maxPixelSize: CGFloat
    var contentMode: ContentMode = .fill

    @State private var loadedCG: CGImage?

    var body: some View {
        let displayCG = loadedCG ?? url.flatMap { CollageRenderer.cachedThumbnailCGImage(at: $0, maxPixelSize: maxPixelSize) }
        Group {
            if let cg = displayCG {
                Image(decorative: cg, scale: 1.0)
                    .resizable()
                    .aspectRatio(contentMode: contentMode)
            } else {
                Image(systemName: "photo")
                    .foregroundStyle(.secondary)
                    .accessibilityHidden(true)
            }
        }
        .task(id: "\(url?.path ?? ""):\(Int(round(maxPixelSize)))") {
            guard let url else {
                loadedCG = nil
                return
            }
            let maxPx = maxPixelSize
            let cg: CGImage? = await Task.detached(priority: .utility) {
                CollageRenderer.thumbnailCGImage(at: url, maxPixelSize: maxPx)
            }.value
            if !Task.isCancelled {
                loadedCG = cg
            }
        }
    }
}

// MARK: - Capture Workspace
struct CaptureWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @ScaledMetric(relativeTo: .body) private var thumbWidth: CGFloat = 96
    @ScaledMetric(relativeTo: .body) private var thumbHeight: CGFloat = 60
    @ScaledMetric(relativeTo: .caption) private var inlineSwatchWidth: CGFloat = 68
    @ScaledMetric(relativeTo: .caption) private var inlineSwatchHeight: CGFloat = 44
    @ScaledMetric(relativeTo: .largeTitle) private var countdownFontSize: CGFloat = 112
    @State private var keyMonitor: Any?
    /// `nil` targets all photos in inline review; otherwise targets a specific photo index.
    @State private var inlineFilterTargetSlot: Int? = nil
    @State private var showFramePickerPopover: Bool = false
    @State private var showFilterPickerPopover: Bool = false

    private var proofKey: String {
        "\(state.editor.document.id):\(state.editor.document.layers.count):\(state.capturedPhotos.count):\(state.activeTemplateURL?.lastPathComponent ?? "")"
    }

    var body: some View {
        @Bindable var state = state
        let p = state.palette
        VStack(spacing: 0) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 14) {
                    captureContextControls
                    Spacer(minLength: 8)
                    Text(state.isReviewingPendingSession
                         ? "Enter: Save & Finish  ·  Click Photo: Filter or Retake"
                         : "Space: Capture  ·  R: Retake  ·  Esc: Cancel")
                        .font(.caption2.monospaced())
                        .foregroundStyle(.secondary)
                }
                HStack(spacing: 10) {
                    captureContextControls
                    Spacer(minLength: 0)
                }
            }
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .background(Color(studioHex: p.bgChrome))
            Divider()

            HSplitView {
                if state.panelsSwapped {
                    sessionRail(p).frame(minWidth: 210, idealWidth: 290, maxWidth: 400)
                    monitorPane(p).frame(minWidth: 260, maxWidth: .infinity)
                } else {
                    monitorPane(p).frame(minWidth: 260, maxWidth: .infinity)
                    sessionRail(p).frame(minWidth: 210, idealWidth: 290, maxWidth: 400)
                }
            }
        }
        .sensoryFeedback(.success, trigger: state.capturedPhotos.count)
        .task(id: proofKey) {
            state.refreshProofImageAsync()
        }
        .onChange(of: state.capturedPhotos.count) { _, newCount in
            if let sel = inlineFilterTargetSlot, sel >= newCount {
                inlineFilterTargetSlot = nil
            }
        }
        .onAppear {
            installCaptureKeyMonitor()
        }
        .onDisappear {
            removeCaptureKeyMonitor()
        }
        .sheet(isPresented: $state.showVisitorReviewSheet) {
            VisitorFilterReviewSheet()
                .environment(state)
                .interactiveDismissDisabled(state.isSavingPendingSession)
        }
    }

    private func installCaptureKeyMonitor() {
        removeCaptureKeyMonitor()
        let appState = state
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            guard appState.hasEnteredEvent, appState.activeTab == .capture else { return event }
            guard event.window == NSApp.mainWindow,
                  !(NSApp.keyWindow is NSPanel),
                  NSApp.keyWindow?.attachedSheet == nil,
                  !(NSApp.keyWindow?.firstResponder is NSTextView) else {
                return event
            }
            let mods = event.modifierFlags.intersection([.command, .option, .control])
            guard mods.isEmpty else { return event }

            switch event.keyCode {
            case 36, 76: // Return / Enter saves pending review session when sheet is not open and not retaking
                if appState.isReviewingPendingSession && !appState.showVisitorReviewSheet
                    && appState.selectedRetakeSlotIndex == nil
                    && !appState.isCapturingSequence && !appState.isSavingPendingSession {
                    appState.savePendingSession()
                    return nil
                }
            case 49: // Space
                if appState.camera.status.available && !appState.isCapturingSequence
                    && !appState.isRunningDryRun && !appState.isSavingPendingSession {
                    // Guard against accidentally wiping an unsaved review session on stray Space press.
                    if appState.isReviewingPendingSession && appState.selectedRetakeSlotIndex == nil {
                        return nil
                    }
                    appState.startCaptureSequence()
                    return nil
                }
            case 15: // R
                if !appState.capturedPhotos.isEmpty && !appState.isCapturingSequence
                    && !appState.isRunningDryRun && !appState.isSavingPendingSession {
                    if appState.selectedRetakeSlotIndex != nil {
                        appState.startCaptureSequence()
                    } else {
                        appState.retakeLastPhoto()
                    }
                    return nil
                }
            case 53: // Escape
                if appState.isCapturingSequence || appState.countdownValue != nil {
                    appState.cancelActiveCountdown()
                    return nil
                }
                if appState.selectedRetakeSlotIndex != nil {
                    appState.selectedRetakeSlotIndex = nil
                    return nil
                }
            default:
                break
            }
            return event
        }
    }

    private func removeCaptureKeyMonitor() {
        if let monitor = keyMonitor {
            NSEvent.removeMonitor(monitor)
            keyMonitor = nil
        }
    }

    @ViewBuilder
    private var captureContextControls: some View {
        @Bindable var state = state
        let p = state.palette
        HStack(spacing: 6) {
            Text("Event")
                .font(.caption)
                .foregroundStyle(.secondary)
            Menu {
                ForEach(state.events) { ev in
                    Button(ev.name) { state.selectedEventID = ev.id }
                }
            } label: {
                HStack(spacing: 6) {
                    Text(state.activeEvent?.name ?? "Select Event")
                        .font(.callout.weight(.medium))
                        .foregroundStyle(Color(studioHex: p.text))
                        .lineLimit(1)
                    Image(systemName: "chevron.up.chevron.down")
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(.secondary)
                }
            }
            .menuStyle(.borderlessButton)
            .studioMenuChrome(p)
            .frame(maxWidth: 200, alignment: .leading)
            .disabled(state.isSavingPendingSession)
        }

        HStack(spacing: 6) {
            Text("Frame")
                .font(.caption)
                .foregroundStyle(.secondary)
            Button {
                showFramePickerPopover.toggle()
            } label: {
                HStack(spacing: 6) {
                    Text(state.editor.document.name)
                        .font(.callout.weight(.medium))
                        .foregroundStyle(Color(studioHex: p.text))
                        .lineLimit(1)
                    Image(systemName: "chevron.up.chevron.down")
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(.secondary)
                }
                .studioMenuChrome(p)
            }
            .buttonStyle(.plain)
            .frame(maxWidth: 200, alignment: .leading)
            .disabled(state.isSavingPendingSession)
            .help("Choose a frame visually for this event")
            .popover(isPresented: $showFramePickerPopover, arrowEdge: .bottom) {
                CaptureFramePickerPopover(
                    templates: state.templates,
                    activeURL: state.activeTemplateURL,
                    revision: state.templateThumbnailRevision,
                    palette: p,
                    onPick: { url in
                        state.loadTemplate(url: url)
                        showFramePickerPopover = false
                    },
                    onOpenFramesTab: {
                        showFramePickerPopover = false
                        state.activeTab = .frames
                    }
                )
            }
        }

        HStack(spacing: 6) {
            Text("Filter")
                .font(.caption)
                .foregroundStyle(.secondary)
            if state.isFiltersAllowedForActiveEvent {
                Button {
                    showFilterPickerPopover.toggle()
                } label: {
                    HStack(spacing: 5) {
                        Text(state.camera.activeFilter.label)
                            .font(.callout.weight(.medium))
                            .foregroundStyle(Color(studioHex: p.text))
                            .lineLimit(1)
                        Image(systemName: "chevron.up.chevron.down")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(.secondary)
                    }
                    .studioMenuChrome(p)
                }
                .buttonStyle(.plain)
                .frame(maxWidth: 145, alignment: .leading)
                .help("Preview and pick a photo filter")
                .popover(isPresented: $showFilterPickerPopover, arrowEdge: .bottom) {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Photo Filter")
                            .font(.subheadline.weight(.semibold))
                        LiveFilterSwatchGrid(
                            selected: state.camera.activeFilter,
                            sourceCG: state.camera.currentUnfilteredPreviewCGImage(),
                            beautyEnabled: state.camera.activeBeautyEnabled,
                            beautyStrength: state.activeBeautyStrength,
                            filterStrength: state.activeFilterStrength,
                            palette: p,
                            onSelect: { preset in
                                state.setPhotoFilter(preset)
                                showFilterPickerPopover = false
                            }
                        )
                    }
                    .padding(14)
                    .frame(width: 340)
                    .background(Color(studioHex: p.bgPanel))
                }
            } else {
                Button("Enable") {
                    state.enableFiltersForActiveEvent()
                }
                .studioButton(p, variant: .secondary, compact: true)
                .help("Photo filters are turned off for this event; click to enable")
            }
        }

        if state.isBeautyAllowedForActiveEvent {
            Toggle("Beauty", isOn: Binding(
                get: { state.camera.activeBeautyEnabled },
                set: { state.setBeautyEnabled($0) }
            ))
            .toggleStyle(.switch)
            .controlSize(.small)
            .help("Toggle face-aware skin smoothing and glow (strength set per event)")
        }

        Toggle("Mirror", isOn: Binding(
            get: { state.camera.mirrorPhotos },
            set: { state.setMirrorPhotos($0) }
        ))
        .toggleStyle(.switch)
        .controlSize(.small)
        .help("Mirrors both live preview and saved photos identically")

        Toggle("Auto", isOn: $state.captureModeAutomatic)
            .toggleStyle(.switch)
            .controlSize(.small)

        Button {
            state.showCaptureCropGuide.toggle()
        } label: {
            Image(systemName: "crop")
                .symbolRenderingMode(.hierarchical)
        }
        .studioButton(p, variant: state.showCaptureCropGuide ? .primary : .subtle, compact: true)
        .help(state.showCaptureCropGuide ? "Hide frame photo-slot crop guide" : "Show frame photo-slot crop guide on live preview")
        .accessibilityLabel(state.showCaptureCropGuide ? "Slot crop guide on" : "Slot crop guide off")

        Button {
            state.countdownAudioEnabled.toggle()
        } label: {
            Image(systemName: state.countdownAudioEnabled ? "speaker.wave.2.fill" : "speaker.slash.fill")
                .symbolRenderingMode(.hierarchical)
        }
        .studioButton(p, variant: .subtle, compact: true)
        .help(state.countdownAudioEnabled ? "Mute countdown & shutter sounds" : "Enable countdown & shutter sounds")
        .accessibilityLabel(state.countdownAudioEnabled ? "Countdown sounds enabled" : "Countdown sounds muted")
    }

    private func monitorPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            ZStack {
                Color(red: 0.07, green: 0.08, blue: 0.09)

                if let img = state.camera.previewImage {
                    Image(nsImage: img)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .overlay {
                            if state.showCaptureCropGuide,
                               let ratio = state.editor.document.primaryPhotoAspectRatio {
                                SlotCropGuideOverlay(aspectRatio: ratio)
                            }
                        }
                } else {
                    ContentUnavailableView {
                        Label(
                            state.camera.status.connecting ? "Reconnecting Camera…" : "Camera Unavailable",
                            systemImage: state.camera.status.connecting ? "cable.connector" : "camera.aperture"
                        )
                            .foregroundStyle(.white)
                    } description: {
                        Text(state.camera.status.message)
                            .foregroundStyle(.white.opacity(0.7))
                    } actions: {
                        Button("Open Camera Setup") {
                            state.activeTab = .camera
                        }
                        .buttonStyle(.borderedProminent)
                    }
                    .frame(maxWidth: 460)
                }

                VStack {
                    HStack {
                        HStack(spacing: 6) {
                            Circle()
                                .fill(Color(studioHex: state.camera.status.available ? p.success : (state.camera.status.connecting ? p.warning : p.error)))
                                .frame(width: 7, height: 7)
                                .accessibilityHidden(true)
                            Text(
                                state.camera.status.available
                                ? "LIVE · \(state.camera.status.model)"
                                : (state.camera.status.connecting ? "Reconnecting…" : "No signal")
                            )
                                .font(.caption.weight(.medium))
                                .foregroundStyle(.white)
                        }
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .adaptiveGlassCapsule(
                            interactive: false,
                            clearOverMedia: true,
                            fallbackColor: Color.black.opacity(0.72)
                        )

                        if state.camera.activeBeautyEnabled {
                            Text("Beauty")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.white)
                                .padding(.horizontal, 9)
                                .padding(.vertical, 5)
                                .adaptiveGlassCapsule(
                                    interactive: false,
                                    clearOverMedia: true,
                                    fallbackColor: Color.black.opacity(0.68)
                                )
                        }

                        if state.camera.activeFilter != .none {
                            Text(state.camera.activeFilter.label)
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.white)
                                .padding(.horizontal, 9)
                                .padding(.vertical, 5)
                                .adaptiveGlassCapsule(
                                    interactive: false,
                                    clearOverMedia: true,
                                    fallbackColor: Color.black.opacity(0.68)
                                )
                        }

                        if state.camera.mirrorPhotos {
                            Text("Mirrored")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.white)
                                .padding(.horizontal, 9)
                                .padding(.vertical, 5)
                                .adaptiveGlassCapsule(
                                    interactive: false,
                                    clearOverMedia: true,
                                    fallbackColor: Color.black.opacity(0.68)
                                )
                        }
                        Spacer()
                    }
                    .padding(14)
                    Spacer()
                }

                if let count = state.countdownValue {
                    ZStack {
                        Color.black.opacity(0.45)
                        VStack(spacing: 12) {
                            // True vector font size avoids bitmap blur from scaleEffect on large Retina digits.
                            Text("\(count)")
                                .font(.system(size: countdownFontSize, weight: .bold, design: .rounded).monospacedDigit())
                                .foregroundStyle(.white)
                                .shadow(color: .black.opacity(0.35), radius: 12, y: 4)
                                .contentTransition(.numericText())
                            Text("Press Esc to cancel")
                                .font(.caption)
                                .foregroundStyle(.white.opacity(0.80))
                        }
                    }
                } else if state.isWaitingForShutter {
                    VStack {
                        Spacer()
                        HStack(spacing: 8) {
                            ProgressView()
                                .controlSize(.small)
                                .tint(.white)
                            Text("Hold still · Capturing…")
                                .font(.callout.weight(.semibold))
                                .foregroundStyle(.white)
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 9)
                        .adaptiveGlassCapsule(
                            interactive: false,
                            clearOverMedia: true,
                            fallbackColor: Color.black.opacity(0.76)
                        )
                        .padding(.bottom, 22)
                    }
                }

                if state.isShutterFlashVisible {
                    (reduceMotion ? Color.white.opacity(0.28) : Color.white.opacity(0.88))
                        .allowsHitTesting(false)
                        .transition(.opacity)
                }
            }
            .animation(reduceMotion ? nil : .easeOut(duration: 0.18), value: state.isShutterFlashVisible)

            if let err = state.pendingReviewError, !state.showVisitorReviewSheet {
                Divider()
                HStack(spacing: 8) {
                    Image(systemName: "exclamationmark.triangle.fill")
                        .font(.caption)
                        .foregroundStyle(Color(studioHex: p.error))
                    Text(err)
                        .font(.caption)
                        .foregroundStyle(Color(studioHex: p.error))
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("Dismiss") {
                        state.pendingReviewError = nil
                    }
                    .buttonStyle(.link)
                    .font(.caption)
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                .background(Color(studioHex: p.bgChrome))
            }

            if state.isReviewingPendingSession && state.isReviewEnabledForActiveEvent
                && !state.showVisitorReviewSheet && !state.capturedPhotos.isEmpty {
                Divider()
                inlineFilterReviewStrip(p)
            }

            Divider()

            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 10) {
                    let total = max(1, state.editor.document.captureCount)
                    ForEach(0..<total, id: \.self) { idx in
                        let isCaptured = idx < state.capturedPhotos.count
                        let isRetakeTarget = isCaptured && state.selectedRetakeSlotIndex == idx
                        let isFilterFocus = isCaptured && state.isReviewingPendingSession && inlineFilterTargetSlot == idx
                        let slotFilter = state.filterForCapturedSlot(idx)
                        let displayThumb = state.filterSwatchesBySlot[idx]?[slotFilter] ?? (isCaptured ? state.capturedPhotos[idx] : nil)
                        VStack(spacing: 4) {
                            if isCaptured, let displayThumb {
                                Button {
                                    if state.isReviewingPendingSession && state.isReviewEnabledForActiveEvent {
                                        // In review mode, clicking a filmstrip thumbnail selects it for filtering cleanly (no accidental retake arm).
                                        state.selectedRetakeSlotIndex = nil
                                        inlineFilterTargetSlot = (inlineFilterTargetSlot == idx) ? nil : idx
                                    } else {
                                        state.toggleRetakeSlot(idx)
                                    }
                                } label: {
                                    ZStack(alignment: .topTrailing) {
                                        Image(nsImage: displayThumb)
                                            .resizable()
                                            .aspectRatio(contentMode: .fill)
                                            .frame(width: thumbWidth, height: thumbHeight)
                                            .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                                            .overlay(
                                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                                    .stroke((isRetakeTarget || isFilterFocus) ? Color(studioHex: p.accent) : Color.clear, lineWidth: 2)
                                            )
                                        if isRetakeTarget {
                                            Text("Retake")
                                                .font(.caption2.weight(.semibold))
                                                .foregroundStyle(.white)
                                                .padding(.horizontal, 5)
                                                .padding(.vertical, 1)
                                                .background(Color(studioHex: p.accent), in: Capsule())
                                                .padding(3)
                                        }
                                    }
                                }
                                .buttonStyle(.plain)
                                .help(
                                    state.isReviewingPendingSession
                                    ? "Click to pick a filter for Photo \(idx + 1)"
                                    : (isRetakeTarget ? "Click again to cancel retaking Photo \(idx + 1)" : "Click to retake Photo \(idx + 1)")
                                )
                            } else {
                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                    .fill(Color(studioHex: p.bgRaised))
                                    .frame(width: thumbWidth, height: thumbHeight)
                                    .overlay(
                                        Text(String(format: "%02d", idx + 1))
                                            .font(.headline.monospacedDigit())
                                            .foregroundStyle(.secondary)
                                    )
                            }
                            Text(isRetakeTarget
                                 ? "Retake #\(idx + 1)"
                                 : (isCaptured && slotFilter != .none ? "Photo \(idx + 1) · \(slotFilter.label)" : "Photo \(idx + 1)"))
                                .font(.caption2.weight(isRetakeTarget ? .semibold : .regular))
                                .foregroundStyle(isRetakeTarget ? Color(studioHex: p.accent) : .secondary)
                                .lineLimit(1)
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityLabel(
                            isRetakeTarget
                            ? "Photo \(idx + 1), selected for retake"
                            : (isCaptured ? "Photo \(idx + 1), captured. Activate to retake." : "Photo \(idx + 1), empty slot")
                        )
                        .accessibilityAction(named: isRetakeTarget ? "Cancel Retake" : "Select for Retake") {
                            if isCaptured { state.toggleRetakeSlot(idx) }
                        }
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 10)
            }
            .background(Color(studioHex: p.bgPanel))
        }
    }

    private func sessionRail(_ p: StudioPalette) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Current Session")
                    .font(.headline)
                Spacer()
                Text("\(state.capturedPhotos.count) / \(max(1, state.editor.document.captureCount))")
                    .font(.callout.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .contentTransition(.numericText())
            }

            ZStack {
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(Color(studioHex: p.bgCanvas))
                if let proof = state.lastProofImage ?? state.proofImage {
                    Image(nsImage: proof)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .padding(12)
                        .shadow(color: .black.opacity(0.15), radius: 10, y: 4)
                } else {
                    ProgressView()
                        .controlSize(.small)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            let targetedSlot: Int? = {
                let needed = max(1, state.editor.document.captureCount)
                guard let sel = state.selectedRetakeSlotIndex,
                      sel >= 0,
                      sel < state.capturedPhotos.count,
                      sel < state.capturedRawJPEGs.count,
                      sel < needed else { return nil }
                return sel
            }()

            if state.isReviewingPendingSession && targetedSlot == nil {
                Button {
                    state.savePendingSession()
                } label: {
                    Label(
                        state.isSavingPendingSession ? "Saving…" : "Save & Finish",
                        systemImage: "checkmark.circle.fill"
                    )
                }
                .studioButton(p, variant: .primary, compact: false, fullWidth: true)
                .disabled(state.isSavingPendingSession || state.isCapturingSequence)

                Button {
                    state.showVisitorReviewSheet = true
                } label: {
                    Label("Open Review Sheet", systemImage: "rectangle.expand.vertical")
                }
                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                .disabled(state.isSavingPendingSession || state.isCapturingSequence)

                Button(role: .destructive) {
                    state.discardPendingSession()
                } label: {
                    Text("Discard Session")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderless)
                .controlSize(.small)
                .disabled(state.isSavingPendingSession)
            } else {
                Button {
                    state.startCaptureSequence()
                } label: {
                    Label(
                        state.isCapturingSequence
                            ? "Capturing..."
                            : (targetedSlot.map { "Retake Photo \($0 + 1)" } ?? "Start Sequence"),
                        systemImage: targetedSlot != nil ? "arrow.counterclockwise.circle.fill" : "camera.shutter.button.fill"
                    )
                }
                .studioButton(p, variant: .primary, compact: false, fullWidth: true)
                .disabled(!state.camera.status.available || state.isCapturingSequence || state.isRunningDryRun || state.isSavingPendingSession)

                if targetedSlot != nil {
                    Button {
                        state.selectedRetakeSlotIndex = nil
                    } label: {
                        Label("Cancel Retake Selection", systemImage: "xmark")
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    .disabled(state.isCapturingSequence)
                } else {
                    Button {
                        state.retakeLastPhoto()
                    } label: {
                        Label("Retake Last Photo", systemImage: "arrow.counterclockwise")
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    .disabled(state.capturedPhotos.isEmpty || state.isCapturingSequence || state.isSavingPendingSession)
                }

                Button(role: .destructive) {
                    state.clearCaptureSession()
                } label: {
                    Text("Clear Session")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderless)
                .controlSize(.small)
                .disabled((state.capturedPhotos.isEmpty && state.lastProofImage == nil && !state.isCapturingSequence) || state.isSavingPendingSession)
            }
        }
        .padding(14)
        .background(Color(studioHex: p.bgPanel))
    }

    private func inlineFilterReviewStrip(_ p: StudioPalette) -> some View {
        let previewSlot = inlineFilterTargetSlot ?? 0
        let swatches = state.filterSwatchesBySlot[previewSlot] ?? [:]
        let activePreset: PhotoFilterPreset? = {
            if let slot = inlineFilterTargetSlot {
                return state.filterForCapturedSlot(slot)
            }
            guard let first = state.capturedPhotoFilters.first else { return PhotoFilterPreset.none }
            return state.capturedPhotoFilters.allSatisfy({ $0 == first }) ? first : nil
        }()

        let activeBeauty: Bool = {
            if let slot = inlineFilterTargetSlot {
                return state.beautyForCapturedSlot(slot)
            }
            return !state.capturedPhotoBeauties.isEmpty && state.capturedPhotoBeauties.allSatisfy { $0 }
        }()

        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        Text(state.isFiltersAllowedForActiveEvent ? "Pick Filter" : "Beauty")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)

                        Button("All") {
                            inlineFilterTargetSlot = nil
                        }
                        .studioButton(p, variant: inlineFilterTargetSlot == nil ? .primary : .secondary, compact: true)
                        .accessibilityAddTraits(inlineFilterTargetSlot == nil ? .isSelected : [])

                        ForEach(0..<state.capturedPhotos.count, id: \.self) { idx in
                            let isSelected = inlineFilterTargetSlot == idx
                            Button("Photo \(idx + 1)") {
                                inlineFilterTargetSlot = idx
                            }
                            .studioButton(p, variant: isSelected ? .primary : .secondary, compact: true)
                            .accessibilityAddTraits(isSelected ? .isSelected : [])
                        }
                    }
                }

                if state.isBeautyAllowedForActiveEvent {
                    Button {
                        state.setBeauty(!activeBeauty, forCapturedSlot: inlineFilterTargetSlot)
                    } label: {
                        Label(activeBeauty ? "Beauty On" : "Beauty Off", systemImage: activeBeauty ? "face.smiling.inverse" : "face.smiling")
                    }
                    .studioButton(p, variant: activeBeauty ? .primary : .secondary, compact: true)
                    .disabled(state.isSavingPendingSession)
                    .fixedSize()
                }

                if let slot = inlineFilterTargetSlot, slot < state.capturedPhotos.count {
                    Button {
                        state.retakeSlotFromReview(slot)
                    } label: {
                        Label("Retake #\(slot + 1)", systemImage: "arrow.counterclockwise")
                    }
                    .studioButton(p, variant: .secondary, compact: true)
                    .disabled(!state.camera.status.available || state.isSavingPendingSession || state.isCapturingSequence)
                    .fixedSize()
                }

                Button {
                    state.showVisitorReviewSheet = true
                } label: {
                    Label("Visitor Sheet", systemImage: "rectangle.expand.vertical")
                }
                .studioButton(p, variant: .subtle, compact: true)
                .fixedSize()
            }

            if state.isFiltersAllowedForActiveEvent {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) {
                        ForEach(PhotoFilterPreset.allCases) { preset in
                            let isSelected = activePreset == preset
                            Button {
                                state.setFilter(preset, forCapturedSlot: inlineFilterTargetSlot)
                            } label: {
                                VStack(spacing: 3) {
                                    Group {
                                        if let swatch = swatches[preset] {
                                            Image(nsImage: swatch)
                                                .resizable()
                                                .aspectRatio(contentMode: .fill)
                                        } else {
                                            Color(studioHex: p.bgRaised)
                                        }
                                    }
                                    .frame(width: inlineSwatchWidth, height: inlineSwatchHeight)
                                    .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                                            .stroke(isSelected ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: isSelected ? 2 : 1)
                                    )

                                    Text(preset.label)
                                        .font(.caption2.weight(isSelected ? .semibold : .regular))
                                        .foregroundStyle(isSelected ? Color(studioHex: p.accent) : Color(studioHex: p.text2))
                                        .lineLimit(1)
                                }
                            }
                            .buttonStyle(.plain)
                            .disabled(state.isSavingPendingSession)
                            .accessibilityAddTraits(isSelected ? .isSelected : [])
                        }
                    }
                }
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .background(Color(studioHex: p.bgChrome))
    }
}

// MARK: - Distraction-Free Visitor Per-Photo Filter Review Sheet
private struct VisitorFilterReviewSheet: View {
    @Environment(StudioAppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @ScaledMetric(relativeTo: .body) private var slotCardWidth: CGFloat = 78
    @ScaledMetric(relativeTo: .body) private var slotCardHeight: CGFloat = 52
    @ScaledMetric(relativeTo: .body) private var swatchHeight: CGFloat = 76

    private enum ReviewFocusTarget: Hashable {
        case allPhotos
        case slot(Int)
        case preset(PhotoFilterPreset)
    }

    /// `nil` = Apply filter to all photos; `0..<count` = Apply filter to that single photo.
    @State private var selectedTargetSlot: Int? = nil
    @FocusState private var focusedControl: ReviewFocusTarget?

    private var previewSourceSlot: Int {
        if let slot = selectedTargetSlot, slot >= 0, slot < state.capturedPhotos.count {
            return slot
        }
        return 0
    }

    private var activePreset: PhotoFilterPreset? {
        if let slot = selectedTargetSlot {
            return state.filterForCapturedSlot(slot)
        }
        guard let first = state.capturedPhotoFilters.first else { return PhotoFilterPreset.none }
        return state.capturedPhotoFilters.allSatisfy({ $0 == first }) ? first : nil
    }

    private var activeBeauty: Bool {
        if let slot = selectedTargetSlot {
            return state.beautyForCapturedSlot(slot)
        }
        return !state.capturedPhotoBeauties.isEmpty && state.capturedPhotoBeauties.allSatisfy { $0 }
    }

    private var hasNonOriginalFilter: Bool {
        state.capturedPhotoFilters.contains { $0 != .none }
    }

    var body: some View {
        let p = state.palette
        let swatches = state.filterSwatchesBySlot[previewSourceSlot] ?? [:]

        VStack(spacing: 0) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Choose Your Photo Filter")
                        .font(.title3.weight(.semibold))
                    Text("Pick one look for the whole strip, or select each photo individually before saving.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Button {
                    dismiss()
                } label: {
                    Image(systemName: "xmark")
                        .font(.callout.weight(.medium))
                }
                .studioButton(p, variant: .subtle, compact: true)
                .disabled(state.isSavingPendingSession)
                .help("Minimize to Capture workspace (keeps unsaved photos)")
                .accessibilityLabel("Close review sheet")
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 12)
            .background(Color(studioHex: p.bgChrome))

            Divider()

            HStack(spacing: 0) {
                // Left: Large Live Strip Proof
                VStack(spacing: 10) {
                    ZStack {
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .fill(Color(studioHex: p.bgCanvas))
                        if let proof = state.lastProofImage ?? state.proofImage {
                            Image(nsImage: proof)
                                .resizable()
                                .aspectRatio(contentMode: .fit)
                                .padding(16)
                                .shadow(color: .black.opacity(0.18), radius: 14, y: 6)
                        } else {
                            ProgressView()
                                .controlSize(.small)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)

                    Text(state.editor.document.name)
                        .font(.caption.weight(.medium))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                .padding(16)
                .frame(minWidth: 280, maxWidth: .infinity)
                .background(Color(studioHex: p.bgApp))

                Divider()

                // Right: Photo Selector + 6 Visual Filter Previews + Retake (scrollable for 140% UI scale)
                ScrollView(.vertical, showsIndicators: true) {
                    VStack(alignment: .leading, spacing: 14) {
                        if let err = state.pendingReviewError {
                            HStack(spacing: 6) {
                                Image(systemName: "exclamationmark.triangle.fill")
                                    .font(.caption)
                                    .foregroundStyle(Color(studioHex: p.error))
                                Text(err)
                                    .font(.caption)
                                    .foregroundStyle(Color(studioHex: p.error))
                                    .fixedSize(horizontal: false, vertical: true)
                                Spacer()
                                Button("Dismiss") {
                                    state.pendingReviewError = nil
                                }
                                .buttonStyle(.link)
                                .font(.caption2)
                            }
                            .padding(8)
                            .background(Color(studioHex: p.error).opacity(0.10), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                        }

                        VStack(alignment: .leading, spacing: 8) {
                            Text("1. Select Photo")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.secondary)

                            ScrollView(.horizontal, showsIndicators: false) {
                                HStack(spacing: 8) {
                                    let allFocused = focusedControl == .allPhotos
                                    Button {
                                        selectedTargetSlot = nil
                                    } label: {
                                        VStack(spacing: 4) {
                                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                                .fill(selectedTargetSlot == nil ? Color(studioHex: p.accent).opacity(0.14) : Color(studioHex: p.bgRaised))
                                                .frame(width: slotCardWidth, height: slotCardHeight)
                                                .overlay(
                                                    VStack(spacing: 2) {
                                                        Image(systemName: "photo.stack")
                                                            .font(.callout)
                                                        Text("All \(state.capturedPhotos.count)")
                                                            .font(.caption2.weight(.semibold).monospacedDigit())
                                                    }
                                                    .foregroundStyle(selectedTargetSlot == nil ? Color(studioHex: p.accent) : Color(studioHex: p.text))
                                                )
                                                .overlay(
                                                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                                                        .stroke(
                                                            (selectedTargetSlot == nil || allFocused) ? Color(studioHex: p.accent) : Color(studioHex: p.border),
                                                            lineWidth: (selectedTargetSlot == nil || allFocused) ? 2 : 1
                                                        )
                                                )
                                            Text("All Photos")
                                                .font(.caption2.weight(selectedTargetSlot == nil ? .semibold : .regular))
                                                .foregroundStyle(selectedTargetSlot == nil ? Color(studioHex: p.accent) : .secondary)
                                        }
                                    }
                                    .buttonStyle(.plain)
                                    .focused($focusedControl, equals: .allPhotos)
                                    .accessibilityAddTraits(selectedTargetSlot == nil ? .isSelected : [])

                                    ForEach(0..<state.capturedPhotos.count, id: \.self) { idx in
                                        let isSelected = selectedTargetSlot == idx
                                        let isFocused = focusedControl == .slot(idx)
                                        let chosen = state.filterForCapturedSlot(idx)
                                        let thumb = state.filterSwatchesBySlot[idx]?[chosen] ?? state.capturedPhotos[idx]
                                        Button {
                                            selectedTargetSlot = idx
                                        } label: {
                                            VStack(spacing: 4) {
                                                Image(nsImage: thumb)
                                                    .resizable()
                                                    .aspectRatio(contentMode: .fill)
                                                    .frame(width: slotCardWidth, height: slotCardHeight)
                                                    .clipShape(RoundedRectangle(cornerRadius: 7, style: .continuous))
                                                    .overlay(
                                                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                                                            .stroke(
                                                                (isSelected || isFocused) ? Color(studioHex: p.accent) : Color(studioHex: p.border),
                                                                lineWidth: (isSelected || isFocused) ? 2 : 1
                                                            )
                                                    )
                                                Text("Photo \(idx + 1) · \(chosen.label)")
                                                    .font(.caption2.weight(isSelected ? .semibold : .regular))
                                                    .foregroundStyle(isSelected ? Color(studioHex: p.accent) : .secondary)
                                                    .lineLimit(1)
                                                    .frame(maxWidth: slotCardWidth + 14)
                                            }
                                        }
                                        .buttonStyle(.plain)
                                        .focused($focusedControl, equals: .slot(idx))
                                        .accessibilityAddTraits(isSelected ? .isSelected : [])
                                    }
                                }
                                .padding(.vertical, 2)
                            }
                        }

                        if state.isBeautyAllowedForActiveEvent {
                            HStack(spacing: 10) {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(selectedTargetSlot.map { "Beauty Filter (Photo \($0 + 1))" } ?? "Beauty Filter (All Photos)")
                                        .font(.caption.weight(.semibold))
                                        .foregroundStyle(.primary)
                                    Text("Smooth skin and studio glow before color filter.")
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Toggle("", isOn: Binding(
                                    get: { activeBeauty },
                                    set: { state.setBeauty($0, forCapturedSlot: selectedTargetSlot) }
                                ))
                                .toggleStyle(.switch)
                                .labelsHidden()
                                .disabled(state.isSavingPendingSession)
                            }
                            .padding(10)
                            .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                            .overlay(
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .stroke(activeBeauty ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: activeBeauty ? 1.5 : 1)
                            )
                            .accessibilityElement(children: .combine)
                        }

                        if state.isFiltersAllowedForActiveEvent {
                            VStack(alignment: .leading, spacing: 8) {
                                HStack {
                                    Text(selectedTargetSlot.map { "2. Color Filter for Photo \($0 + 1)" } ?? "2. Color Filter for All Photos")
                                        .font(.caption.weight(.semibold))
                                        .foregroundStyle(.secondary)
                                    Spacer()
                                    if hasNonOriginalFilter {
                                        Button("Reset All to Original") {
                                            state.setFilter(.none, forCapturedSlot: nil)
                                        }
                                        .buttonStyle(.link)
                                        .font(.caption2)
                                        .disabled(state.isSavingPendingSession)
                                    }
                                }

                                LazyVGrid(columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)], spacing: 10) {
                                    ForEach(PhotoFilterPreset.allCases) { preset in
                                        let isSelected = activePreset == preset
                                        let isFocused = focusedControl == .preset(preset)
                                        Button {
                                            state.setFilter(preset, forCapturedSlot: selectedTargetSlot)
                                        } label: {
                                            VStack(spacing: 5) {
                                                ZStack(alignment: .topTrailing) {
                                                    Group {
                                                        if let swatch = swatches[preset] {
                                                            Image(nsImage: swatch)
                                                                .resizable()
                                                                .aspectRatio(contentMode: .fill)
                                                        } else {
                                                            Color(studioHex: p.bgRaised)
                                                        }
                                                    }
                                                    .frame(maxWidth: .infinity)
                                                    .frame(height: swatchHeight)
                                                    .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                                    .overlay(
                                                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                                                            .stroke(
                                                                (isSelected || isFocused) ? Color(studioHex: p.accent) : Color(studioHex: p.border),
                                                                lineWidth: (isSelected || isFocused) ? 2 : 1
                                                            )
                                                    )

                                                    if isSelected {
                                                        Image(systemName: "checkmark.circle.fill")
                                                            .font(.caption)
                                                            .foregroundStyle(.white, Color(studioHex: p.accent))
                                                            .padding(5)
                                                    }
                                                }

                                                Text(preset.label)
                                                    .font(.caption.weight(isSelected ? .semibold : .medium))
                                                    .foregroundStyle(isSelected ? Color(studioHex: p.accent) : Color(studioHex: p.text))
                                                    .lineLimit(1)
                                            }
                                        }
                                        .buttonStyle(.plain)
                                        .focused($focusedControl, equals: .preset(preset))
                                        .disabled(state.isSavingPendingSession)
                                        .accessibilityAddTraits(isSelected ? .isSelected : [])
                                    }
                                }
                            }
                        }

                        if let slot = selectedTargetSlot, slot < state.capturedPhotos.count {
                            HStack {
                                Text("Want to redo Photo \(slot + 1)?")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                                Spacer()
                                Button {
                                    state.retakeSlotFromReview(slot)
                                } label: {
                                    Label("Retake Photo \(slot + 1)", systemImage: "arrow.counterclockwise")
                                }
                                .studioButton(p, variant: .secondary, compact: true)
                                .disabled(!state.camera.status.available || state.isSavingPendingSession || state.isCapturingSequence)
                            }
                            .padding(.top, 4)
                        }
                    }
                    .padding(16)
                }
                .frame(width: 440)
                .background(Color(studioHex: p.bgPanel))
            }

            Divider()

            HStack(spacing: 10) {
                Button(role: .destructive) {
                    state.discardPendingSession()
                } label: {
                    Label("Discard", systemImage: "trash")
                }
                .studioButton(p, variant: .destructive, compact: false)
                .disabled(state.isSavingPendingSession)

                Spacer()

                if state.isSavingPendingSession {
                    ProgressView()
                        .controlSize(.small)
                }

                Button {
                    state.savePendingSession()
                } label: {
                    Label(
                        state.isSavingPendingSession ? "Saving…" : "Save & Finish",
                        systemImage: "checkmark.circle.fill"
                    )
                }
                .keyboardShortcut(.defaultAction)
                .studioButton(p, variant: .primary, compact: false)
                .disabled(state.isSavingPendingSession || state.isCapturingSequence)
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 12)
            .background(Color(studioHex: p.bgChrome))
        }
        .frame(minWidth: 800, idealWidth: 880, minHeight: 540, idealHeight: 600)
        .background(Color(studioHex: p.bgPanel))
        .onChange(of: state.capturedPhotos.count) { _, newCount in
            if let sel = selectedTargetSlot, sel >= newCount {
                selectedTargetSlot = nil
            }
        }
    }
}

// MARK: - Events Workspace
struct EventsWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @State private var searchText: String = ""
    @State private var pendingDeleteEvent: EventRecord?
    @State private var pendingDeleteFrame: (filename: String, url: URL, name: String)?
    @State private var savedBannerVisible: Bool = false

    private var filteredEvents: [EventRecord] {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return state.events }
        return state.events.filter {
            $0.name.lowercased().contains(q) || $0.branding.title.lowercased().contains(q)
        }
    }

    var body: some View {
        @Bindable var state = state
        let p = state.palette
        HSplitView {
            VStack(spacing: 0) {
                VStack(spacing: 6) {
                    Button {
                        let ev = EventRecord(
                            name: "New Event \(state.events.count + 1)",
                            branding: EventBranding(
                                title: state.studioName.isEmpty ? "Photo Booth" : state.studioName,
                                subtitle: "Tap to start your session",
                                accentColor: state.palette.accent
                            )
                        )
                        try? state.store.saveEvent(ev)
                        state.events.insert(ev, at: 0)
                        state.selectedEventID = ev.id
                        state.refreshEventStats()
                    } label: {
                        Label("New Event", systemImage: "plus")
                    }
                    .studioButton(p, variant: .primary, compact: true, fullWidth: true)

                    HStack(spacing: 6) {
                        Image(systemName: "magnifyingglass")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        TextField("Filter events…", text: $searchText)
                            .textFieldStyle(.plain)
                            .font(.caption)
                    }
                    .padding(.horizontal, 8)
                    .padding(.vertical, 5)
                    .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                }
                .padding(8)
                .background(Color(studioHex: p.bgChrome))

                Divider()

                if filteredEvents.isEmpty {
                    ContentUnavailableView {
                        Label(searchText.isEmpty ? "No Events" : "No Matching Events", systemImage: "calendar.badge.plus")
                    } description: {
                        Text(searchText.isEmpty ? "Create an event to organize strips, branding, countdowns, and sharing." : "Try another search term.")
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    List(filteredEvents) { ev in
                        let sel = state.selectedEventID == ev.id
                        HStack(spacing: 8) {
                            Circle()
                                .fill(Color(studioHex: ev.branding.accentColor))
                                .frame(width: 8, height: 8)
                                .accessibilityHidden(true)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(ev.name)
                                    .font(.callout.weight(sel ? .semibold : .regular))
                                    .lineLimit(1)
                                Text("\(state.eventStats[ev.id]?.frames ?? 0) frames · Updated \(ev.updatedAt.prefix(10))")
                                    .font(.caption2.monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                            Spacer()
                        }
                        .padding(.vertical, 5)
                        .padding(.horizontal, 8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                .fill(sel ? Color(studioHex: p.selected) : .clear)
                        )
                        .contentShape(Rectangle())
                        .onTapGesture { state.selectedEventID = ev.id }
                        .contextMenu {
                            Button("Duplicate Event") {
                                if let copy = try? state.store.duplicateEvent(ev) {
                                    state.reloadLibraryAsync()
                                    state.selectedEventID = copy.id
                                }
                            }
                            Divider()
                            Button("Delete Event", role: .destructive) {
                                pendingDeleteEvent = ev
                            }
                        }
                        .accessibilityElement(children: .combine)
                        .listRowBackground(Color.clear)
                        .listRowSeparator(.hidden)
                    }
                    .listStyle(.plain)
                    .scrollContentBackground(.hidden)
                }
            }
            .frame(minWidth: 175, idealWidth: 235, maxWidth: 320)
            .background(Color(studioHex: p.bgPanel))

            if let idx = state.events.firstIndex(where: { $0.id == state.selectedEventID }) {
                VStack(spacing: 0) {
                    HStack(spacing: 8) {
                        Circle()
                            .fill(Color(studioHex: state.events[idx].branding.accentColor))
                            .frame(width: 9, height: 9)
                            .accessibilityHidden(true)
                        Text(state.events[idx].name)
                            .font(.headline)
                            .lineLimit(1)
                        if savedBannerVisible {
                            Label("Saved", systemImage: "checkmark.circle.fill")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(Color(studioHex: p.success))
                        }
                        Spacer(minLength: 4)

                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 6) {
                                Button("Duplicate") {
                                    if let copy = try? state.store.duplicateEvent(state.events[idx]) {
                                        state.reloadLibraryAsync()
                                        state.selectedEventID = copy.id
                                    }
                                }
                                .studioButton(p, variant: .secondary, compact: true)

                                Button("Delete") {
                                    pendingDeleteEvent = state.events[idx]
                                }
                                .studioButton(p, variant: .destructive, compact: true)

                                Button("Open in Capture") {
                                    saveEventAsync(state.events[idx])
                                    state.activeTab = .capture
                                }
                                .studioButton(p, variant: .secondary, compact: true)

                                Button("Save") {
                                    saveEventAsync(state.events[idx])
                                }
                                .studioButton(p, variant: .primary, compact: true)
                            }

                            HStack(spacing: 6) {
                                Menu {
                                    Button("Open in Capture") {
                                        saveEventAsync(state.events[idx])
                                        state.activeTab = .capture
                                    }
                                    Button("Duplicate Event") {
                                        if let copy = try? state.store.duplicateEvent(state.events[idx]) {
                                            state.reloadLibraryAsync()
                                            state.selectedEventID = copy.id
                                        }
                                    }
                                    Divider()
                                    Button("Delete Event", role: .destructive) {
                                        pendingDeleteEvent = state.events[idx]
                                    }
                                } label: {
                                    Image(systemName: "ellipsis")
                                        .foregroundStyle(Color(studioHex: p.text))
                                }
                                .menuStyle(.borderlessButton)
                                .studioMenuChrome(p)
                                .fixedSize()

                                Button("Save") {
                                    saveEventAsync(state.events[idx])
                                }
                                .studioButton(p, variant: .primary, compact: true)
                            }
                        }
                    }
                    .padding(.horizontal, 12)
                    .padding(.vertical, 6)
                    .background(Color(studioHex: p.bgChrome))
                    Divider()

                    Form {
                        Section("Guest Branding & Identity") {
                            HStack(spacing: 12) {
                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                    .fill(Color(studioHex: state.events[idx].branding.accentColor))
                                    .frame(width: 6, height: 42)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(state.events[idx].branding.title.isEmpty ? state.events[idx].name : state.events[idx].branding.title)
                                        .font(.headline)
                                    Text(state.events[idx].branding.subtitle.isEmpty ? "Welcome to the Photo Booth" : state.events[idx].branding.subtitle)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Text("\(state.events[idx].settings.countdown)s")
                                    .font(.caption.weight(.semibold).monospacedDigit())
                                    .padding(.horizontal, 8)
                                    .padding(.vertical, 3)
                                    .background(Color(studioHex: state.events[idx].branding.accentColor).opacity(0.16), in: Capsule())
                            }
                            .padding(.vertical, 4)

                            TextField("Event Name (Internal)", text: $state.events[idx].name)
                            TextField("Guest Display Title", text: $state.events[idx].branding.title)
                            TextField("Guest Subtitle / Prompt", text: $state.events[idx].branding.subtitle)

                            LabeledContent("Event Accent Color") {
                                HStack(spacing: 8) {
                                    Text(state.events[idx].branding.accentColor)
                                        .font(.caption.monospaced())
                                        .foregroundStyle(.secondary)
                                    ColorPicker("", selection: Binding(
                                        get: { Color(studioHex: state.events[idx].branding.accentColor) },
                                        set: { col in
                                            if let hex = col.toStudioHex() {
                                                state.events[idx].branding.accentColor = hex
                                            }
                                        }
                                    ), supportsOpacity: false)
                                    .labelsHidden()
                                }
                            }
                        }

                        Section {
                            let eventTemplates = state.templates
                            let cardMinWidth = round(160 * state.browserZoom)
                            let cardThumbHeight = round(135 * state.browserZoom)

                            if eventTemplates.isEmpty {
                                Text("No frames in this event yet. Create a new frame or import one from your shared library below.")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            } else {
                                LazyVGrid(columns: [GridItem(.adaptive(minimum: cardMinWidth), spacing: 10)], spacing: 10) {
                                    ForEach(eventTemplates, id: \.filename) { item in
                                        let isActiveFrame = state.activeTemplateURL == item.url
                                        VStack(alignment: .leading, spacing: 6) {
                                            ZStack(alignment: .topLeading) {
                                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                                    .fill(Color(studioHex: p.bgCanvas))
                                                AsyncTemplateCanvasThumb(
                                                    url: item.url,
                                                    revision: state.templateThumbnailRevision,
                                                    maxPixelSize: 260,
                                                    isDark: p.isDark
                                                )
                                                .padding(8)
                                                if isActiveFrame {
                                                    HStack(spacing: 3) {
                                                        Image(systemName: "checkmark.circle.fill")
                                                            .font(.caption2)
                                                        Text("Active")
                                                            .font(.caption2.weight(.semibold))
                                                    }
                                                    .foregroundStyle(.white)
                                                    .padding(.horizontal, 6)
                                                    .padding(.vertical, 2)
                                                    .background(Color(studioHex: p.accent), in: Capsule())
                                                    .padding(6)
                                                }
                                            }
                                            .frame(height: cardThumbHeight)

                                            Text(item.name)
                                                .font(.caption.weight(isActiveFrame ? .semibold : .medium))
                                                .lineLimit(2)

                                            HStack(spacing: 5) {
                                                Button(isActiveFrame ? "Edit" : "Use") {
                                                    state.loadTemplate(url: item.url)
                                                    if isActiveFrame {
                                                        state.activeTab = .frames
                                                    }
                                                }
                                                .studioButton(p, variant: isActiveFrame ? .primary : .secondary, compact: true, fullWidth: true)

                                                Button {
                                                    state.duplicateTemplate(url: item.url)
                                                } label: {
                                                    Image(systemName: "plus.square.on.square")
                                                }
                                                .studioButton(p, variant: .secondary, compact: true)
                                                .help("Duplicate \(item.name)")

                                                Button {
                                                    pendingDeleteFrame = item
                                                } label: {
                                                    Image(systemName: "trash")
                                                }
                                                .studioButton(p, variant: .destructive, compact: true)
                                                .help("Delete \(item.name)")
                                            }
                                        }
                                        .padding(8)
                                        .background(Color(studioHex: isActiveFrame ? p.selected : p.bgPanel), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 8, style: .continuous)
                                                .stroke(isActiveFrame ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: isActiveFrame ? 1.5 : 1)
                                        )
                                    }
                                }
                                .padding(.vertical, 4)
                            }

                            HStack(spacing: 8) {
                                Button {
                                    _ = state.createNewTemplate(name: "\(state.events[idx].name) 2x6", width: 600, height: 1800)
                                    state.activeTab = .frames
                                } label: {
                                    Label("New 2×6 Strip", systemImage: "plus.rectangle.portrait")
                                }
                                .studioButton(p, variant: .secondary, compact: true)

                                Button {
                                    _ = state.createNewTemplate(name: "\(state.events[idx].name) 4x6", width: 1200, height: 1800)
                                    state.activeTab = .frames
                                } label: {
                                    Label("New 4×6 Frame", systemImage: "plus.rectangle")
                                }
                                .studioButton(p, variant: .secondary, compact: true)

                                Button {
                                    _ = state.createNewTemplate(name: "\(state.events[idx].name) IG Story", width: 1080, height: 1920)
                                    state.activeTab = .frames
                                } label: {
                                    Label("New IG Story", systemImage: "rectangle.portrait")
                                }
                                .studioButton(p, variant: .secondary, compact: true)

                                if !state.sharedTemplates.isEmpty {
                                    Menu {
                                        ForEach(state.sharedTemplates, id: \.filename) { shared in
                                            Button(shared.name) {
                                                state.importSharedTemplate(url: shared.url)
                                            }
                                        }
                                    } label: {
                                        HStack(spacing: 5) {
                                            Image(systemName: "square.and.arrow.down")
                                                .font(.caption)
                                            Text("Import Shared")
                                                .font(.callout.weight(.medium))
                                            Image(systemName: "chevron.down")
                                                .font(.caption2)
                                                .foregroundStyle(.secondary)
                                        }
                                        .foregroundStyle(Color(studioHex: p.text))
                                    }
                                    .menuStyle(.borderlessButton)
                                    .studioMenuChrome(p)
                                    .fixedSize()
                                }
                            }
                        } header: {
                            HStack {
                                Text("Frames for This Event")
                                Spacer()
                                StudioGridZoomRocker(
                                    value: $state.browserZoom,
                                    range: 0.7...1.8,
                                    palette: p,
                                    showPercentage: false
                                )
                            }
                        }

                        Section("Booth Behavior & Delivery") {
                            Stepper(value: $state.events[idx].settings.countdown, in: 1...15) {
                                LabeledContent("Countdown Timer") {
                                    Text("\(state.events[idx].settings.countdown) sec")
                                        .monospacedDigit()
                                        .contentTransition(.numericText())
                                }
                            }
                            Stepper(value: $state.events[idx].settings.betweenShotDelay, in: 0...10) {
                                LabeledContent("Delay Between Shots") {
                                    Text("\(state.events[idx].settings.betweenShotDelay) sec")
                                        .monospacedDigit()
                                        .contentTransition(.numericText())
                                }
                            }
                            SessionPacingTimelineView(
                                settings: state.events[idx].settings,
                                shotCount: max(1, state.editor.document.captureCount),
                                palette: p
                            )

                            Toggle("Allow Color Filters", isOn: Binding(
                                get: { state.events[idx].settings.filters },
                                set: { val in
                                    state.events[idx].settings.filters = val
                                    state.syncFilterWithActiveEvent()
                                }
                            ))
                            if state.events[idx].settings.filters {
                                VStack(alignment: .leading, spacing: 4) {
                                    HStack {
                                        Text("Color Filter Strength (Operator Only)")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                        Spacer()
                                        Text("\(Int(round(state.events[idx].settings.filterStrength * 100)))%")
                                            .font(.caption.weight(.semibold).monospacedDigit())
                                    }
                                    Slider(
                                        value: Binding(
                                            get: { state.events[idx].settings.filterStrength },
                                            set: { val in
                                                state.events[idx].settings.filterStrength = val
                                                state.syncFilterWithActiveEvent()
                                            }
                                        ),
                                        in: 0.2...1.0,
                                        step: 0.05
                                    )
                                }
                            }

                            Toggle("Allow Beauty Filter (Skin Smooth & Glow)", isOn: Binding(
                                get: { state.events[idx].settings.beautyFilters },
                                set: { val in
                                    state.events[idx].settings.beautyFilters = val
                                    state.syncFilterWithActiveEvent()
                                }
                            ))
                            if state.events[idx].settings.beautyFilters {
                                let strength = state.events[idx].settings.beautyStrength
                                let tierLabel = strength < 0.40 ? "Light" : (strength < 0.72 ? "Natural" : "Soft Glow")
                                VStack(alignment: .leading, spacing: 4) {
                                    HStack {
                                        Text("Beauty Strength (Operator Only)")
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                        Spacer()
                                        Text("\(tierLabel) · \(Int(round(strength * 100)))%")
                                            .font(.caption.weight(.semibold).monospacedDigit())
                                    }
                                    Slider(
                                        value: Binding(
                                            get: { state.events[idx].settings.beautyStrength },
                                            set: { val in
                                                state.events[idx].settings.beautyStrength = val
                                                state.syncFilterWithActiveEvent()
                                            }
                                        ),
                                        in: 0.15...1.0,
                                        step: 0.05
                                    )
                                    Text("Runs before color filter using native Vision face detection + CoreImage. Guests only see Beauty On / Off.")
                                        .font(.caption2)
                                        .foregroundStyle(.secondary)
                                }
                            }

                            Toggle("Generate Animated GIF", isOn: $state.events[idx].settings.generateGIF)
                            if state.events[idx].settings.generateGIF {
                                GIFSpeedPreviewBar(
                                    frameDelay: $state.events[idx].settings.gifFrameDelay,
                                    palette: p
                                )
                            }

                            LiveVideoModeSelector(
                                selection: $state.events[idx].settings.liveVideoMode,
                                palette: p
                            )

                            Toggle("Enable Guest Share QR", isOn: $state.events[idx].settings.shareEnabled)
                        }
                    }
                    .formStyle(.grouped)
                    .scrollContentBackground(.hidden)
                    .background(Color(studioHex: p.bgApp))
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ContentUnavailableView(
                    "Select an Event",
                    systemImage: "calendar",
                    description: Text("Choose an event from the sidebar or click + to create one.")
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(studioHex: p.bgApp))
            }
        }
        .alert("Delete Event?", isPresented: Binding(
            get: { pendingDeleteEvent != nil },
            set: { if !$0 { pendingDeleteEvent = nil } }
        )) {
            Button("Cancel", role: .cancel) { pendingDeleteEvent = nil }
            Button("Delete", role: .destructive) {
                if let ev = pendingDeleteEvent {
                    try? state.store.deleteEvent(id: ev.id)
                    state.reloadLibraryAsync()
                }
                pendingDeleteEvent = nil
            }
        } message: {
            Text("This removes \"\(pendingDeleteEvent?.name ?? "")\" and its event configuration from disk.")
        }
        .confirmationDialog(
            "Delete Frame \"\(pendingDeleteFrame?.name ?? "")\"?",
            isPresented: Binding(
                get: { pendingDeleteFrame != nil },
                set: { if !$0 { pendingDeleteFrame = nil } }
            ),
            titleVisibility: .visible
        ) {
            Button("Delete Frame", role: .destructive) {
                if let frame = pendingDeleteFrame {
                    state.deleteTemplate(url: frame.url)
                }
                pendingDeleteFrame = nil
            }
            Button("Cancel", role: .cancel) {
                pendingDeleteFrame = nil
            }
        } message: {
            Text("This permanently deletes this frame template from the event.")
        }
    }

    private func saveEventAsync(_ ev: EventRecord) {
        let storeCopy = state.store
        state.statusMessage = "Saved event \(ev.name)"
        savedBannerVisible = true
        Task {
            await Task.detached(priority: .utility) {
                try? storeCopy.saveEvent(ev)
            }.value
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            savedBannerVisible = false
        }
    }
}

// MARK: - Async Native Looping Animated GIF View (Off-Main Load, Reduce Motion Aware)
private struct AnimatedGIFView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let url: URL

    @State private var loadedImage: NSImage?
    @State private var loadFailed: Bool = false

    var body: some View {
        Group {
            if let img = loadedImage {
                AnimatedGIFImageRepresentable(image: img, animates: !reduceMotion)
            } else if loadFailed {
                ContentUnavailableView(
                    "Unable to Load GIF",
                    systemImage: "exclamationmark.triangle",
                    description: Text("The animated GIF could not be read from disk.")
                )
            } else {
                ProgressView()
                    .controlSize(.small)
            }
        }
        .task(id: url.path) {
            loadedImage = nil
            loadFailed = false
            let targetURL = url
            let data: Data? = await Task.detached(priority: .utility) {
                try? Data(contentsOf: targetURL)
            }.value
            guard !Task.isCancelled else { return }
            if let data, let img = NSImage(data: data) {
                loadedImage = img
            } else {
                loadFailed = true
            }
        }
    }
}

private struct AnimatedGIFImageRepresentable: NSViewRepresentable {
    let image: NSImage
    let animates: Bool

    func makeNSView(context: Context) -> NSImageView {
        let iv = NSImageView()
        iv.animates = animates
        iv.imageScaling = .scaleProportionallyUpOrDown
        iv.imageAlignment = .alignCenter
        iv.setContentHuggingPriority(.defaultLow, for: .horizontal)
        iv.setContentHuggingPriority(.defaultLow, for: .vertical)
        iv.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        iv.setContentCompressionResistancePriority(.defaultLow, for: .vertical)
        iv.setAccessibilityLabel("Animated session GIF")
        return iv
    }

    func updateNSView(_ nsView: NSImageView, context: Context) {
        if nsView.image !== image {
            nsView.image = image
        }
        nsView.animates = animates
    }

    static func dismantleNSView(_ nsView: NSImageView, coordinator: ()) {
        nsView.animates = false
        nsView.image = nil
    }
}

private enum SessionAssetTab: String, Identifiable {
    case collage = "Collage"
    case gif = "GIF"
    case liveStrip = "Live Strip"
    case liveReel = "Live Reel"

    var id: String { rawValue }
}

// MARK: - Sessions Workspace
struct SessionsWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @State private var showQR: Bool = false
    @State private var activeAssetTab: SessionAssetTab = .collage
    @State private var sessionPendingDelete: SessionSummary?
    @State private var playingMotionSessionID: String?
    @State private var extractedMotionURL: URL?

    var body: some View {
        @Bindable var state = state
        let p = state.palette
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Text("Event")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Menu {
                    Button("All Events") {
                        state.sessionsEventFilterID = nil
                        state.refreshSessions()
                    }
                    Divider()
                    ForEach(state.events) { ev in
                        Button(ev.name) {
                            state.sessionsEventFilterID = ev.id
                            state.refreshSessions()
                        }
                    }
                } label: {
                    let currentLabel = state.events.first(where: { $0.id == state.sessionsEventFilterID })?.name ?? "All Events"
                    HStack(spacing: 6) {
                        Text(currentLabel)
                            .font(.callout.weight(.medium))
                            .foregroundStyle(Color(studioHex: p.text))
                            .lineLimit(1)
                        Image(systemName: "chevron.up.chevron.down")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(.secondary)
                    }
                }
                .menuStyle(.borderlessButton)
                .studioMenuChrome(p)
                .frame(maxWidth: 230, alignment: .leading)

                Text("\(state.sessions.count) sessions")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .contentTransition(.numericText())

                Spacer()

                Button {
                    state.exportFilteredSessions()
                } label: {
                    Label(state.isExportingSessions ? "Exporting…" : "Export All…", systemImage: "square.and.arrow.up")
                }
                .studioButton(p, variant: .primary, compact: true)
                .disabled(state.sessions.isEmpty || state.isExportingSessions)
                .help("Export all collages and animated GIFs in this view into a client folder")

                Button {
                    state.refreshSessions()
                } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                }
                .studioButton(p, variant: .secondary, compact: true)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .background(Color(studioHex: p.bgChrome))
            Divider()

            if state.sessions.isEmpty {
                ContentUnavailableView(
                    "No Saved Sessions",
                    systemImage: "photo.on.rectangle.angled",
                    description: Text("Completed capture sessions for this event will appear here automatically.")
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(studioHex: p.bgCanvas))
            } else {
                HSplitView {
                    ScrollView {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: round(145 * state.browserZoom)), spacing: 12)], spacing: 12) {
                            ForEach(state.sessions) { sess in
                                let sel = state.selectedSessionID == sess.id
                                VStack(alignment: .leading, spacing: 6) {
                                    ZStack(alignment: .topLeading) {
                                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                                            .fill(Color(studioHex: p.bgRaised))
                                        AsyncSessionThumbnailView(url: sess.previewImageURL, maxPixelSize: 360, contentMode: .fill)
                                            .frame(height: 124)
                                            .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                                        if sess.hasMotionPhoto {
                                            HStack(spacing: 3) {
                                                Image(systemName: "livephoto")
                                                    .font(.system(size: 9, weight: .semibold))
                                                Text("LIVE")
                                                    .font(.system(size: 9, weight: .bold))
                                            }
                                            .foregroundStyle(.white)
                                            .padding(.horizontal, 6)
                                            .padding(.vertical, 2)
                                            .background(Color.black.opacity(0.68), in: Capsule())
                                            .padding(5)
                                        }
                                    }
                                    .frame(height: 124)

                                    Text("Session \(sess.id.prefix(8).uppercased())")
                                        .font(.callout.weight(.semibold).monospacedDigit())
                                    Text("\(sess.createdAt.prefix(10)) · \(sess.status.capitalized)")
                                        .font(.caption2.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                                .padding(8)
                                .background(Color(studioHex: p.bgPanel), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                                        .stroke(sel ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: sel ? 1.5 : 1)
                                )
                                .contentShape(Rectangle())
                                .onTapGesture { state.selectedSessionID = sess.id }
                                .accessibilityElement(children: .combine)
                            }
                        }
                        .padding(16)
                    }
                    .background(Color(studioHex: p.bgCanvas))
                    .frame(minWidth: 240, maxWidth: .infinity)

                    if let sess = state.sessions.first(where: { $0.id == state.selectedSessionID }) {
                        let availableTabs: [SessionAssetTab] = {
                            var tabs: [SessionAssetTab] = [.collage]
                            if sess.gifURL != nil { tabs.append(.gif) }
                            if sess.liveStripURL != nil { tabs.append(.liveStrip) }
                            if sess.liveReelURL != nil { tabs.append(.liveReel) }
                            return tabs
                        }()
                        let effectiveTab = availableTabs.contains(activeAssetTab) ? activeAssetTab : .collage
                        let assetBadgeParts: [String] = {
                            var parts = ["\(sess.captureCount) photos"]
                            if sess.hasMotionPhoto { parts.append("Motion Photo") }
                            if sess.gifURL != nil { parts.append("GIF") }
                            if sess.liveStripURL != nil || sess.liveReelURL != nil { parts.append("MP4") }
                            return parts
                        }()
                        VStack(alignment: .leading, spacing: 12) {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text("Session \(sess.id.prefix(8).uppercased())")
                                        .font(.headline.monospacedDigit())
                                    Text("\(sess.eventName) · \(assetBadgeParts.joined(separator: " · "))")
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button {
                                    sessionPendingDelete = sess
                                } label: {
                                    Image(systemName: "trash")
                                        .foregroundStyle(Color(studioHex: p.error))
                                }
                                .studioButton(p, variant: .subtle, compact: true)
                                .help("Delete this session from disk")
                                .accessibilityLabel("Delete session \(sess.id.prefix(8).uppercased())")
                            }

                            if availableTabs.count > 1 {
                                Picker("Preview Asset", selection: $activeAssetTab) {
                                    ForEach(availableTabs) { tab in
                                        Text(tab.rawValue).tag(tab)
                                    }
                                }
                                .pickerStyle(.segmented)
                                .labelsHidden()
                                .controlSize(.small)
                            }

                            ZStack {
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .fill(Color(studioHex: p.bgCanvas))
                                switch effectiveTab {
                                case .collage:
                                    let previewTarget = sess.fullImageURL ?? sess.previewImageURL
                                    let isPlayingLive = playingMotionSessionID == sess.id && extractedMotionURL != nil
                                    ZStack(alignment: .topLeading) {
                                        if isPlayingLive, let motionURL = extractedMotionURL {
                                            LoopingVideoPlayerView(url: motionURL)
                                                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                                .padding(10)
                                        } else {
                                            AsyncSessionThumbnailView(url: previewTarget, maxPixelSize: 960, contentMode: .fit)
                                                .padding(12)
                                        }
                                        if sess.hasMotionPhoto, let sourceURL = sess.fullImageURL {
                                            Button {
                                                if isPlayingLive {
                                                    playingMotionSessionID = nil
                                                    extractedMotionURL = nil
                                                } else {
                                                    let sid = sess.id
                                                    let tempOut = FileManager.default.temporaryDirectory
                                                        .appendingPathComponent("infibooth-motion-preview", isDirectory: true)
                                                        .appendingPathComponent("\(sid).mp4")
                                                    Task {
                                                        let ok = await Task.detached(priority: .userInitiated) {
                                                            MotionPhotoPacker.extractEmbeddedMP4(at: sourceURL, to: tempOut)
                                                        }.value
                                                        if ok && state.selectedSessionID == sid {
                                                            extractedMotionURL = tempOut
                                                            playingMotionSessionID = sid
                                                        }
                                                    }
                                                }
                                            } label: {
                                                HStack(spacing: 4) {
                                                    Image(systemName: isPlayingLive ? "stop.fill" : "livephoto")
                                                        .font(.caption2.weight(.semibold))
                                                    Text(isPlayingLive ? "STOP" : "LIVE")
                                                        .font(.caption2.weight(.bold))
                                                }
                                                .foregroundStyle(.white)
                                                .padding(.horizontal, 9)
                                                .padding(.vertical, 5)
                                                .adaptiveGlassCapsule(
                                                    interactive: true,
                                                    clearOverMedia: true,
                                                    fallbackColor: Color.black.opacity(0.72)
                                                )
                                            }
                                            .buttonStyle(.plain)
                                            .padding(14)
                                            .help(isPlayingLive ? "Return to still photo" : "Play embedded Motion Photo clip")
                                        }
                                    }
                                case .gif:
                                    if let gifURL = sess.gifURL {
                                        AnimatedGIFView(url: gifURL)
                                            .padding(12)
                                    }
                                case .liveStrip:
                                    if let stripURL = sess.liveStripURL {
                                        LoopingVideoPlayerView(url: stripURL)
                                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                            .padding(10)
                                    }
                                case .liveReel:
                                    if let reelURL = sess.liveReelURL {
                                        LoopingVideoPlayerView(url: reelURL)
                                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                            .padding(10)
                                    }
                                }
                            }
                            .frame(maxWidth: .infinity, maxHeight: .infinity)

                            HStack(spacing: 8) {
                                let shareAssetURL: URL = {
                                    switch effectiveTab {
                                    case .gif: return sess.gifURL ?? sess.fullImageURL ?? sess.directory
                                    case .liveStrip: return sess.liveStripURL ?? sess.fullImageURL ?? sess.directory
                                    case .liveReel: return sess.liveReelURL ?? sess.fullImageURL ?? sess.directory
                                    case .collage: return sess.fullImageURL ?? sess.previewImageURL ?? sess.directory
                                    }
                                }()
                                let revealLabel: String = {
                                    switch effectiveTab {
                                    case .gif: return "Reveal GIF"
                                    case .liveStrip, .liveReel: return "Reveal MP4"
                                    case .collage: return "Show in Finder"
                                    }
                                }()
                                let shareLabel: String = {
                                    switch effectiveTab {
                                    case .gif: return "Share GIF"
                                    case .liveStrip, .liveReel: return "Share MP4"
                                    case .collage: return "Share"
                                    }
                                }()
                                Button {
                                    NSWorkspace.shared.activateFileViewerSelecting([shareAssetURL])
                                } label: {
                                    Label(revealLabel, systemImage: "folder")
                                }
                                .studioButton(p, variant: .primary, compact: true, fullWidth: true)

                                SharePickerButton(
                                    items: [shareAssetURL],
                                    label: shareLabel,
                                    palette: p
                                )
                                .help("Share via AirDrop, Messages, Mail, or Photos")
                            }

                            if let shareURL = sess.shareURL, !shareURL.isEmpty {
                                Button {
                                    showQR.toggle()
                                } label: {
                                    Label("Guest QR Code", systemImage: "qrcode")
                                }
                                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                .popover(isPresented: $showQR) {
                                    VStack(spacing: 10) {
                                        if let qr = CollageRenderer.qrCodeImage(for: shareURL, size: 200) {
                                            Image(nsImage: qr)
                                                .interpolation(.none)
                                                .resizable()
                                                .frame(width: 200, height: 200)
                                        }
                                        Text(shareURL)
                                            .font(.caption2.monospaced())
                                            .lineLimit(2)
                                    }
                                    .padding(16)
                                }
                            } else if state.isDriveConfigured {
                                Button {
                                    state.uploadSessionToDrive(sess)
                                } label: {
                                    Label(state.isUploadingToDrive ? "Uploading…" : "Upload to Drive", systemImage: "icloud.and.arrow.up")
                                }
                                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                .disabled(state.isUploadingToDrive)
                            }
                        }
                        .padding(14)
                        .frame(minWidth: 210, idealWidth: 290, maxWidth: 400)
                        .background(Color(studioHex: p.bgPanel))
                    }
                }

                Divider()
                HStack(spacing: 10) {
                    Text("\(state.sessions.count) sessions")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                    Spacer()
                    StudioGridZoomRocker(
                        value: $state.browserZoom,
                        range: 0.7...1.8,
                        palette: p,
                        onReset: { state.resetZoom() }
                    )
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                .background(Color(studioHex: p.bgPanel))
            }
        }
        .onChange(of: state.selectedSessionID) { _, _ in
            activeAssetTab = .collage
            playingMotionSessionID = nil
            extractedMotionURL = nil
        }
        .confirmationDialog(
            "Delete Session \(sessionPendingDelete.map { String($0.id.prefix(8)).uppercased() } ?? "")?",
            isPresented: Binding(
                get: { sessionPendingDelete != nil },
                set: { if !$0 { sessionPendingDelete = nil } }
            ),
            titleVisibility: .visible
        ) {
            Button("Delete Session", role: .destructive) {
                if let target = sessionPendingDelete {
                    state.deleteSession(target)
                    sessionPendingDelete = nil
                }
            }
            Button("Cancel", role: .cancel) {
                sessionPendingDelete = nil
            }
        } message: {
            Text("This permanently removes the captured photos, final collage, and animated GIF for this session from disk.")
        }
    }
}

// MARK: - Camera Workspace
struct CameraWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @State private var showUSBSetupChecklist: Bool = false

    var body: some View {
        let p = state.palette
        HSplitView {
            ZStack {
                Color(red: 0.07, green: 0.08, blue: 0.09)
                if let dryRun = state.dryRunPreviewImage {
                    Image(nsImage: dryRun)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                } else if let img = state.camera.previewImage {
                    Image(nsImage: img)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                } else {
                    ContentUnavailableView {
                        Label(
                            state.camera.status.available
                            ? "Camera Ready"
                            : (state.camera.status.connecting ? "Reconnecting Camera…" : "Camera Unavailable"),
                            systemImage: state.camera.status.connecting ? "cable.connector" : "camera.metering.unknown"
                        )
                        .foregroundStyle(.white)
                    } description: {
                        Text(state.camera.status.message)
                            .foregroundStyle(.white.opacity(0.7))
                    }
                    .frame(maxWidth: 440)
                }

                if state.dryRunPreviewImage != nil || state.isRunningDryRun || !state.dryRunMetadataText.isEmpty {
                    VStack {
                        HStack(spacing: 8) {
                            Text(state.isRunningDryRun ? "Capturing Dry Run…" : state.dryRunMetadataText)
                                .font(.caption.weight(.medium).monospacedDigit())
                                .foregroundStyle(.white)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 6)
                                .adaptiveGlassCapsule(
                                    interactive: false,
                                    clearOverMedia: true,
                                    fallbackColor: Color.black.opacity(0.76)
                                )
                            Spacer()
                            if !state.isRunningDryRun {
                                Button(state.dryRunPreviewImage != nil ? "Back to Live View" : "Dismiss") {
                                    state.clearDryRunPreview()
                                }
                                .studioButton(p, variant: .secondary, compact: true)
                            }
                        }
                        .padding(14)
                        Spacer()
                    }
                }
            }
            .frame(minWidth: 240, maxWidth: .infinity)

            Form {
                Section("Camera Connection") {
                    ForEach(CameraBackendMode.allCases) { mode in
                        let active = state.cameraBackend == mode
                        Button {
                            state.setCameraBackend(mode)
                        } label: {
                            HStack(alignment: .top, spacing: 10) {
                                Image(systemName: active ? "checkmark.circle.fill" : "circle")
                                    .symbolRenderingMode(.hierarchical)
                                    .foregroundStyle(active ? Color(studioHex: p.accent) : .secondary)
                                    .padding(.top, 2)
                                    .accessibilityHidden(true)

                                VStack(alignment: .leading, spacing: 3) {
                                    Text(mode.title)
                                        .font(.callout.weight(.semibold))
                                        .foregroundStyle(.primary)
                                    Text(mode.explanation)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                            .padding(.vertical, 4)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityElement(children: .combine)
                        .accessibilityAddTraits(active ? .isSelected : [])
                    }
                    if state.cameraBackend != .webcam {
                        DisclosureGroup("Sony / USB Camera Checklist", isExpanded: $showUSBSetupChecklist) {
                            VStack(alignment: .leading, spacing: 7) {
                                usbChecklistItem(
                                    title: "USB Connection",
                                    detail: "Set camera to PC Remote (turn off Mass Storage or Smartphone Control)."
                                )
                                usbChecklistItem(
                                    title: "Still Img. Save Dest.",
                                    detail: "In PC Remote Settings, set to PC+Camera (keeps SD backup) or PC Only."
                                )
                                usbChecklistItem(
                                    title: "Image Quality & Focus",
                                    detail: "Use JPEG (or RAW+JPEG with PC Save Img set to JPEG / RAW+JPEG) and ensure autofocus can lock."
                                )
                            }
                            .padding(.top, 4)
                        }
                        .font(.caption.weight(.medium))
                    }
                }

                Section("Device, Framing & Resolution") {
                    if state.cameraBackend == .webcam {
                        HStack(spacing: 6) {
                            Picker("Video Device", selection: Binding(
                                get: { state.camera.selectedVideoDeviceID },
                                set: { state.setSelectedCameraDeviceID($0) }
                            )) {
                                if state.camera.availableVideoDevices.isEmpty {
                                    Text("No Video Devices Found").tag("")
                                } else {
                                    ForEach(state.camera.availableVideoDevices) { dev in
                                        Text(dev.isExternal ? "\(dev.name) (External)" : dev.name)
                                            .tag(dev.id)
                                    }
                                }
                            }

                            Button {
                                state.refreshVideoDevices()
                            } label: {
                                Image(systemName: "arrow.clockwise")
                            }
                            .studioButton(p, variant: .subtle, compact: true)
                            .help("Rescan connected cameras and capture cards")
                            .accessibilityLabel("Refresh video devices")
                        }

                        Picker("Resolution Preset", selection: Binding(
                            get: { state.camera.resolutionPreset },
                            set: { state.setCameraResolutionPreset($0) }
                        )) {
                            ForEach(CameraResolutionPreset.allCases) { preset in
                                Text(preset.label).tag(preset)
                            }
                        }
                    } else {
                        LabeledContent("DSLR Resolution") {
                            Text("Camera Native Sensor")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }

                    VStack(alignment: .leading, spacing: 2) {
                        Toggle("Mirror Preview & Photos", isOn: Binding(
                            get: { state.camera.mirrorPhotos },
                            set: { state.setMirrorPhotos($0) }
                        ))
                        Text("Flips both live preview and saved photos so they always match.")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }

                    if state.isBeautyAllowedForActiveEvent {
                        VStack(alignment: .leading, spacing: 2) {
                            Toggle("Beauty Filter", isOn: Binding(
                                get: { state.camera.activeBeautyEnabled },
                                set: { state.setBeautyEnabled($0) }
                            ))
                            Text("Face-aware smoothing & glow (strength set in Events tab).")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                    }

                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text("Color Filter")
                            Spacer()
                            Text(state.camera.activeFilter.label)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        if state.isFiltersAllowedForActiveEvent {
                            LiveFilterSwatchGrid(
                                selected: state.camera.activeFilter,
                                sourceCG: state.camera.currentUnfilteredPreviewCGImage(),
                                beautyEnabled: state.camera.activeBeautyEnabled,
                                beautyStrength: state.activeBeautyStrength,
                                filterStrength: state.activeFilterStrength,
                                palette: p,
                                onSelect: { state.setPhotoFilter($0) }
                            )
                        } else {
                            HStack {
                                Text("Filters are disabled for this event.")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                                Spacer()
                                Button("Enable") {
                                    state.enableFiltersForActiveEvent()
                                }
                                .buttonStyle(.link)
                                .font(.caption2)
                            }
                        }
                    }

                    if let sensor = state.camera.detectedSensorSize {
                        LabeledContent("Detected Frame") {
                            Text("\(Int(sensor.width)) × \(Int(sensor.height)) px")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                    }
                }

                Section("Test & Diagnostics") {
                    Button {
                        state.runCameraDryRunTestShot()
                    } label: {
                        Label(
                            state.isRunningDryRun ? "Capturing Test Shot…" : "Test Shot (Dry Run)",
                            systemImage: "camera.shutter.button"
                        )
                        .frame(maxWidth: .infinity)
                    }
                    .studioButton(p, variant: .primary, compact: false, fullWidth: true)
                    .disabled(!state.camera.status.available || state.isRunningDryRun || state.isCapturingSequence)
                    .help("Fires one real capture to inspect framing and exposure without saving a session")

                    Button {
                        state.retryCameraConnection()
                    } label: {
                        Label("Retry Connection", systemImage: "arrow.triangle.2.circlepath")
                            .frame(maxWidth: .infinity)
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            .background(Color(studioHex: p.bgPanel))
            .frame(minWidth: 230, idealWidth: 330, maxWidth: 440)
        }
        .onAppear {
            state.refreshVideoDevices()
            showUSBSetupChecklist = !state.camera.status.available
        }
        .onChange(of: state.camera.status.available) { _, available in
            showUSBSetupChecklist = !available
        }
    }

    private func usbChecklistItem(title: String, detail: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.primary)
            Text(detail)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }
}

// MARK: - Reusable Visual UX Helpers

private struct AsyncTemplateCanvasThumb: View {
    let url: URL
    let revision: Int
    let maxPixelSize: CGFloat
    let isDark: Bool

    @State private var loaded: TemplateThumbnailInfo?

    var body: some View {
        let info = loaded ?? CollageRenderer.cachedTemplateThumbnail(at: url, maxPixelSize: maxPixelSize)
        Group {
            if let info {
                Image(decorative: info.cgImage, scale: 1.0)
                    .resizable()
                    .aspectRatio(contentMode: .fit)
                    .clipShape(RoundedRectangle(cornerRadius: 3, style: .continuous))
                    .shadow(color: .black.opacity(isDark ? 0.45 : 0.16), radius: 4, y: 2)
            } else {
                ProgressView()
                    .controlSize(.small)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task(id: "\(url.path):\(revision):\(Int(round(maxPixelSize)))") {
            let target = url
            let px = maxPixelSize
            let rendered = await Task.detached(priority: .utility) {
                CollageRenderer.templateThumbnail(at: target, maxPixelSize: px)
            }.value
            if !Task.isCancelled {
                loaded = rendered
            }
        }
    }
}

private struct CaptureFramePickerPopover: View {
    let templates: [(filename: String, url: URL, name: String)]
    let activeURL: URL?
    let revision: Int
    let palette: StudioPalette
    let onPick: (URL) -> Void
    let onOpenFramesTab: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("Select Frame")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                Button("Edit Frames…", action: onOpenFramesTab)
                    .buttonStyle(.link)
                    .font(.caption)
            }

            if templates.isEmpty {
                ContentUnavailableView(
                    "No Frames in This Event",
                    systemImage: "photo.on.rectangle.angled",
                    description: Text("Open the Frames tab to create or import a frame.")
                )
                .frame(height: 160)
            } else {
                ScrollView {
                    LazyVGrid(columns: [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)], spacing: 10) {
                        ForEach(templates, id: \.filename) { item in
                            let isActive = activeURL == item.url
                            let cached = CollageRenderer.cachedTemplateThumbnail(at: item.url, maxPixelSize: 240)
                            Button {
                                onPick(item.url)
                            } label: {
                                VStack(alignment: .leading, spacing: 6) {
                                    ZStack(alignment: .topLeading) {
                                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                                            .fill(Color(studioHex: palette.bgCanvas))
                                        AsyncTemplateCanvasThumb(
                                            url: item.url,
                                            revision: revision,
                                            maxPixelSize: 240,
                                            isDark: palette.isDark
                                        )
                                        .padding(8)
                                        if isActive {
                                            Image(systemName: "checkmark.circle.fill")
                                                .font(.caption)
                                                .foregroundStyle(Color(studioHex: palette.accent))
                                                .padding(6)
                                        }
                                    }
                                    .frame(height: 112)

                                    Text(item.name)
                                        .font(.caption.weight(isActive ? .semibold : .medium))
                                        .foregroundStyle(Color(studioHex: palette.text))
                                        .lineLimit(2)
                                        .multilineTextAlignment(.leading)

                                    if let cached {
                                        Text("\(cached.pageWidth)×\(cached.pageHeight) · \(cached.photoSlotCount)p")
                                            .font(.caption2.monospacedDigit())
                                            .foregroundStyle(.secondary)
                                    }
                                }
                                .padding(7)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .background(
                                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                                        .fill(Color(studioHex: isActive ? palette.selected : palette.bgRaised))
                                )
                                .overlay(
                                    RoundedRectangle(cornerRadius: 9, style: .continuous)
                                        .stroke(isActive ? Color(studioHex: palette.accent) : Color(studioHex: palette.border), lineWidth: isActive ? 1.5 : 1)
                                )
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }
                .frame(maxHeight: 360)
            }
        }
        .padding(14)
        .frame(width: 360)
        .background(Color(studioHex: palette.bgPanel))
    }
}

private struct SlotCropGuideOverlay: View {
    let aspectRatio: CGFloat

    private var ratioLabel: String {
        let presets: [(CGFloat, String)] = [
            (16.0 / 9.0, "16:9"),
            (3.0 / 2.0, "3:2"),
            (4.0 / 3.0, "4:3"),
            (1.0, "1:1"),
            (3.0 / 4.0, "3:4"),
            (2.0 / 3.0, "2:3"),
            (9.0 / 16.0, "9:16"),
        ]
        if let match = presets.first(where: { abs($0.0 - aspectRatio) < 0.04 }) {
            return "\(match.1) slot crop"
        }
        return String(format: "%.2f:1 slot crop", Double(aspectRatio))
    }

    var body: some View {
        GeometryReader { geo in
            let guide = LayoutDocument.cropGuideRect(aspectRatio: aspectRatio, in: geo.size)
            ZStack(alignment: .topTrailing) {
                Canvas { ctx, size in
                    var mask = Path()
                    mask.addRect(CGRect(origin: .zero, size: size))
                    mask.addRect(guide)
                    ctx.fill(mask, with: .color(Color.black.opacity(0.46)), style: FillStyle(eoFill: true))

                    // Subtle rule-of-thirds framing lines inside the visible slot crop.
                    var thirds = Path()
                    for i in 1...2 {
                        let gx = guide.minX + guide.width * CGFloat(i) / 3.0
                        thirds.move(to: CGPoint(x: gx, y: guide.minY))
                        thirds.addLine(to: CGPoint(x: gx, y: guide.maxY))
                        let gy = guide.minY + guide.height * CGFloat(i) / 3.0
                        thirds.move(to: CGPoint(x: guide.minX, y: gy))
                        thirds.addLine(to: CGPoint(x: guide.maxX, y: gy))
                    }
                    ctx.stroke(thirds, with: .color(Color.white.opacity(0.24)), lineWidth: 0.75)
                    ctx.stroke(Path(guide), with: .color(Color.white.opacity(0.85)), lineWidth: 1.25)
                }

                Text(ratioLabel)
                    .font(.caption2.weight(.semibold).monospacedDigit())
                    .foregroundStyle(.white)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(Color.black.opacity(0.62), in: Capsule())
                    .offset(x: -(geo.size.width - guide.maxX) - 8, y: guide.minY + 8)
            }
        }
        .allowsHitTesting(false)
    }
}

private struct LiveFilterSwatchGrid: View {
    let selected: PhotoFilterPreset
    let sourceCG: CGImage?
    var beautyEnabled: Bool = false
    var beautyStrength: Double = 0.55
    var filterStrength: Double = 1.0
    let palette: StudioPalette
    let onSelect: (PhotoFilterPreset) -> Void

    @State private var swatches: [PhotoFilterPreset: CGImage] = [:]

    private static let fallbackSampleCG: CGImage? = {
        let w = 160
        let h = 108
        guard let cs = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              ) else { return nil }
        // Warm studio portrait-tone backdrop + balanced highlights/shadows so every filter reads clearly.
        let colors = [
            CGColor(srgbRed: 0.20, green: 0.28, blue: 0.42, alpha: 1),
            CGColor(srgbRed: 0.85, green: 0.62, blue: 0.46, alpha: 1),
            CGColor(srgbRed: 0.94, green: 0.84, blue: 0.72, alpha: 1),
        ] as CFArray
        if let grad = CGGradient(colorsSpace: cs, colors: colors, locations: [0.0, 0.55, 1.0]) {
            ctx.drawLinearGradient(grad, start: CGPoint(x: 0, y: 0), end: CGPoint(x: CGFloat(w), y: CGFloat(h)), options: [])
        }
        ctx.setFillColor(CGColor(srgbRed: 0.76, green: 0.24, blue: 0.22, alpha: 1))
        ctx.fillEllipse(in: CGRect(x: 18, y: 20, width: 46, height: 46))
        ctx.setFillColor(CGColor(srgbRed: 0.22, green: 0.54, blue: 0.44, alpha: 1))
        ctx.fillEllipse(in: CGRect(x: 96, y: 42, width: 46, height: 46))
        ctx.setFillColor(CGColor(srgbRed: 0.96, green: 0.82, blue: 0.68, alpha: 1))
        ctx.fillEllipse(in: CGRect(x: 56, y: 28, width: 48, height: 48))
        return ctx.makeImage()
    }()

    var body: some View {
        let cols = [GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8)]
        LazyVGrid(columns: cols, spacing: 8) {
            ForEach(PhotoFilterPreset.allCases) { preset in
                let isSelected = selected == preset
                Button {
                    onSelect(preset)
                } label: {
                    VStack(spacing: 4) {
                        ZStack(alignment: .topTrailing) {
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(Color(studioHex: palette.bgCanvas))
                            if let cg = swatches[preset] {
                                Image(decorative: cg, scale: 1.0)
                                    .resizable()
                                    .aspectRatio(contentMode: .fill)
                                    .frame(height: 56)
                                    .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                            } else {
                                ProgressView()
                                    .controlSize(.mini)
                                    .frame(height: 56)
                            }
                            if isSelected {
                                Image(systemName: "checkmark.circle.fill")
                                    .font(.caption2)
                                    .foregroundStyle(.white, Color(studioHex: palette.accent))
                                    .padding(4)
                            }
                        }
                        .frame(height: 56)

                        Text(preset.label)
                            .font(.caption2.weight(isSelected ? .semibold : .regular))
                            .foregroundStyle(isSelected ? Color(studioHex: palette.accent) : Color(studioHex: palette.text))
                            .lineLimit(1)
                    }
                    .padding(4)
                    .background(
                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .fill(Color(studioHex: isSelected ? palette.selected : palette.bgRaised))
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .stroke(isSelected ? Color(studioHex: palette.accent) : Color(studioHex: palette.border), lineWidth: isSelected ? 1.5 : 1)
                    )
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(isSelected ? .isSelected : [])
            }
        }
        .task(id: "\(sourceCG != nil):\(beautyEnabled):\(Int(round(beautyStrength * 100))):\(Int(round(filterStrength * 100)))") {
            let input = sourceCG ?? Self.fallbackSampleCG
            guard let input else { return }
            let bOn = beautyEnabled
            let bStr = beautyStrength
            let fStr = filterStrength
            let generated = await Task.detached(priority: .userInitiated) {
                PhotoProcessor.generateFilterSwatches(
                    from: input,
                    maxPixelSize: 160,
                    beautyEnabled: bOn,
                    beautyStrength: bStr,
                    filterStrength: fStr
                )
            }.value
            if !Task.isCancelled {
                swatches = generated
            }
        }
    }
}

private struct SessionPacingTimelineView: View {
    let settings: EventSettings
    let shotCount: Int
    let palette: StudioPalette

    var body: some View {
        let shots = max(1, min(shotCount, 6))
        let totalSeconds = settings.estimatedSessionDurationSeconds(shotCount: shotCount)
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Session Pacing")
                    .font(.caption2.weight(.medium))
                    .foregroundStyle(.secondary)
                Spacer()
                Text("\(shotCount) \(shotCount == 1 ? "shot" : "shots") · ~\(totalSeconds)s total")
                    .font(.caption2.weight(.semibold).monospacedDigit())
                    .foregroundStyle(Color(studioHex: palette.text))
                    .contentTransition(.numericText())
            }

            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 4) {
                    ForEach(0..<shots, id: \.self) { idx in
                        if idx > 0 && settings.betweenShotDelay > 0 {
                            Text("+\(settings.betweenShotDelay)s")
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(.secondary)
                                .padding(.horizontal, 5)
                                .padding(.vertical, 3)
                                .background(Color(studioHex: palette.bgPanel), in: Capsule())
                        }
                        HStack(spacing: 4) {
                            Text("\(settings.countdown)s")
                                .font(.caption2.weight(.semibold).monospacedDigit())
                                .foregroundStyle(Color(studioHex: palette.accent))
                            Image(systemName: "camera.fill")
                                .font(.system(size: 9))
                                .foregroundStyle(.secondary)
                            Text("#\(idx + 1)")
                                .font(.caption2.monospacedDigit())
                                .foregroundStyle(Color(studioHex: palette.text))
                        }
                        .padding(.horizontal, 7)
                        .padding(.vertical, 4)
                        .background(Color(studioHex: palette.bgPanel), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .stroke(Color(studioHex: palette.border), lineWidth: 0.75)
                        )
                    }
                    if shotCount > shots {
                        Text("+\(shotCount - shots) more")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
            }
        }
        .padding(9)
        .background(Color(studioHex: palette.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(Color(studioHex: palette.border), lineWidth: 1)
        )
    }
}

private struct GIFSpeedPreviewBar: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Binding var frameDelay: Double
    let palette: StudioPalette

    @State private var activeBeat: Int = 0

    var body: some View {
        let selectedPreset = GIFSpeedPreset.nearest(to: frameDelay)
        VStack(alignment: .leading, spacing: 8) {
            Picker("GIF Flip Speed", selection: Binding(
                get: { selectedPreset },
                set: { frameDelay = $0.rawValue }
            )) {
                ForEach(GIFSpeedPreset.allCases) { preset in
                    Text(preset.label).tag(preset)
                }
            }
            .pickerStyle(.segmented)

            HStack(spacing: 8) {
                Text(reduceMotion ? "Tempo preview (reduced motion)" : "Live tempo preview")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                Spacer()
                HStack(spacing: 5) {
                    ForEach(0..<3, id: \.self) { idx in
                        let lit = !reduceMotion && activeBeat == idx
                        Text("\(idx + 1)")
                            .font(.caption2.weight(.semibold).monospacedDigit())
                            .foregroundStyle(lit ? .white : Color(studioHex: palette.text))
                            .frame(width: 24, height: 18)
                            .background(
                                RoundedRectangle(cornerRadius: 4, style: .continuous)
                                    .fill(lit ? Color(studioHex: palette.accent) : Color(studioHex: palette.bgPanel))
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 4, style: .continuous)
                                    .stroke(Color(studioHex: palette.border), lineWidth: 0.75)
                            )
                    }
                }
            }
        }
        .padding(9)
        .background(Color(studioHex: palette.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(Color(studioHex: palette.border), lineWidth: 1)
        )
        .task(id: "\(frameDelay):\(reduceMotion)") {
            guard !reduceMotion else { return }
            let ns = UInt64(max(0.2, frameDelay) * 1_000_000_000)
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: ns)
                guard !Task.isCancelled else { break }
                activeBeat = (activeBeat + 1) % 3
            }
        }
    }
}

private struct SharePickerButton: View {
    let items: [Any]
    let label: String
    let palette: StudioPalette

    @State private var anchorView: NSView?

    var body: some View {
        Button {
            guard let anchorView else { return }
            let picker = NSSharingServicePicker(items: items)
            picker.show(relativeTo: anchorView.bounds, of: anchorView, preferredEdge: .minY)
        } label: {
            Label(label, systemImage: "square.and.arrow.up")
        }
        .studioButton(palette, variant: .secondary, compact: true, fullWidth: true)
        .background(ShareAnchorRepresentable(anchorView: $anchorView))
    }
}

private struct ShareAnchorRepresentable: NSViewRepresentable {
    @Binding var anchorView: NSView?

    func makeNSView(context: Context) -> NSView {
        let view = NSView(frame: .zero)
        DispatchQueue.main.async {
            anchorView = view
        }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        if anchorView !== nsView {
            DispatchQueue.main.async {
                anchorView = nsView
            }
        }
    }
}

private struct LiveVideoModeSelector: View {
    @Binding var selection: LiveVideoMode
    let palette: StudioPalette

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text("Motion Photo (.jpg)")
                Spacer()
                Text(selection.label)
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.secondary)
            }

            HStack(spacing: 8) {
                ForEach(LiveVideoMode.allCases) { mode in
                    let active = selection == mode
                    Button {
                        selection = mode
                    } label: {
                        VStack(spacing: 6) {
                            modeGraphic(mode)
                                .frame(height: 34)
                            Text(mode.label)
                                .font(.caption2.weight(active ? .semibold : .medium))
                                .foregroundStyle(active ? Color(studioHex: palette.accent) : Color(studioHex: palette.text))
                                .lineLimit(1)
                        }
                        .padding(.vertical, 7)
                        .padding(.horizontal, 6)
                        .frame(maxWidth: .infinity)
                        .background(
                            RoundedRectangle(cornerRadius: 8, style: .continuous)
                                .fill(Color(studioHex: active ? palette.selected : palette.bgPanel))
                        )
                        .overlay(
                            RoundedRectangle(cornerRadius: 8, style: .continuous)
                                .stroke(active ? Color(studioHex: palette.accent) : Color(studioHex: palette.border), lineWidth: active ? 1.5 : 1)
                        )
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    .accessibilityAddTraits(active ? .isSelected : [])
                }
            }

            Text(selection.summary)
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .padding(9)
        .background(Color(studioHex: palette.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(Color(studioHex: palette.border), lineWidth: 1)
        )
    }

    @ViewBuilder
    private func modeGraphic(_ mode: LiveVideoMode) -> some View {
        switch mode {
        case .off:
            Image(systemName: "photo")
                .font(.title3)
                .foregroundStyle(.secondary)
        case .motionStrip:
            HStack(spacing: 4) {
                VStack(spacing: 2) {
                    ForEach(0..<3, id: \.self) { _ in
                        RoundedRectangle(cornerRadius: 1.5)
                            .fill(Color(studioHex: palette.accent).opacity(0.32))
                            .frame(width: 15, height: 6)
                    }
                }
                .padding(3)
                .background(Color(studioHex: palette.bgCanvas), in: RoundedRectangle(cornerRadius: 3))
                .overlay(RoundedRectangle(cornerRadius: 3).stroke(Color(studioHex: palette.borderStrong), lineWidth: 1))
                Image(systemName: "livephoto")
                    .font(.caption)
                    .foregroundStyle(Color(studioHex: palette.accent))
            }
        case .motionStripAndRaws:
            HStack(spacing: 4) {
                VStack(spacing: 1.5) {
                    RoundedRectangle(cornerRadius: 1).fill(Color(studioHex: palette.accent).opacity(0.4)).frame(width: 11, height: 5)
                    RoundedRectangle(cornerRadius: 1).fill(Color(studioHex: palette.accent).opacity(0.4)).frame(width: 11, height: 5)
                    RoundedRectangle(cornerRadius: 1).fill(Color(studioHex: palette.accent).opacity(0.4)).frame(width: 11, height: 5)
                }
                .padding(2)
                .background(Color(studioHex: palette.bgCanvas), in: RoundedRectangle(cornerRadius: 2.5))
                .overlay(RoundedRectangle(cornerRadius: 2.5).stroke(Color(studioHex: palette.borderStrong), lineWidth: 0.8))

                ZStack {
                    RoundedRectangle(cornerRadius: 3)
                        .fill(Color(studioHex: palette.accent).opacity(0.22))
                        .frame(width: 22, height: 18)
                        .overlay(RoundedRectangle(cornerRadius: 3).stroke(Color(studioHex: palette.accent), lineWidth: 0.8))
                    Image(systemName: "livephoto")
                        .font(.system(size: 9))
                        .foregroundStyle(Color(studioHex: palette.accent))
                }
            }
        }
    }
}

private struct LoopingVideoPlayerView: NSViewRepresentable {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let url: URL

    final class Coordinator {
        var currentURL: URL?
        var queuePlayer: AVQueuePlayer?
        var looper: AVPlayerLooper?
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .inline
        view.showsFullScreenToggleButton = false
        load(url: url, into: view, coordinator: context.coordinator)
        return view
    }

    func updateNSView(_ nsView: AVPlayerView, context: Context) {
        if context.coordinator.currentURL != url {
            load(url: url, into: nsView, coordinator: context.coordinator)
        }
    }

    static func dismantleNSView(_ nsView: AVPlayerView, coordinator: Coordinator) {
        coordinator.queuePlayer?.pause()
        coordinator.looper = nil
        coordinator.queuePlayer = nil
        coordinator.currentURL = nil
        nsView.player = nil
    }

    private func load(url: URL, into view: AVPlayerView, coordinator: Coordinator) {
        coordinator.queuePlayer?.pause()
        let item = AVPlayerItem(url: url)
        let queue = AVQueuePlayer(playerItem: item)
        queue.isMuted = true
        let looper = AVPlayerLooper(player: queue, templateItem: item)
        coordinator.currentURL = url
        coordinator.queuePlayer = queue
        coordinator.looper = looper
        view.player = queue
        if !reduceMotion {
            queue.play()
        }
    }
}
