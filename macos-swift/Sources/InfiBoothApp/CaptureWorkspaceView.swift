import AppKit
import InfiBoothCore
import SwiftUI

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
                  !(NSApp.keyWindow?.firstResponder is NSTextView),
                  !event.isARepeat else {
                return event
            }
            let mods = event.modifierFlags.intersection([.command, .option, .control])
            guard mods.isEmpty else { return event }
            let controlHasFocus = NSApp.keyWindow?.firstResponder is NSControl

            switch event.keyCode {
            case 36, 76: // Return / Enter saves pending review session when sheet is not open and not retaking
                if !controlHasFocus && appState.isReviewingPendingSession && !appState.showVisitorReviewSheet
                    && appState.selectedRetakeSlotIndex == nil
                    && !appState.isCapturingSequence && !appState.isSavingPendingSession
                    && appState.isTemplateReadyForActiveEvent {
                    appState.savePendingSession()
                    return nil
                }
            case 49: // Space
                if !controlHasFocus && appState.camera.status.available && !appState.isCapturingSequence
                    && !appState.isRunningDryRun && !appState.isSavingPendingSession
                    && !appState.isPhysicalShutterInFlight && appState.isTemplateReadyForActiveEvent {
                    // Guard against accidentally wiping an unsaved review session on stray Space press.
                    if appState.isReviewingPendingSession && appState.selectedRetakeSlotIndex == nil {
                        return nil
                    }
                    appState.startCaptureSequence()
                    return nil
                }
            case 15: // R
                if !appState.capturedPhotos.isEmpty && !appState.isCapturingSequence
                    && !appState.isRunningDryRun && !appState.isSavingPendingSession
                    && !appState.isPhysicalShutterInFlight {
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
                    Button(ev.name) {
                        guard ev.id != state.selectedEventID else { return }
                        state.requestSessionProtectedAction(
                            title: "Switch Event?",
                            message: "You have \(state.capturedPhotos.count) unsaved photos in Capture. Switching to \"\(ev.name)\" will discard them."
                        ) {
                            state.selectedEventID = ev.id
                        }
                    }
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
            .disabled(state.isSavingPendingSession || state.isCapturingSequence)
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
            .disabled(state.isSavingPendingSession || state.isCapturingSequence)
            .help("Choose a frame visually for this event")
            .popover(isPresented: $showFramePickerPopover, arrowEdge: .bottom) {
                CaptureFramePickerPopover(
                    templates: state.templates,
                    activeURL: state.activeTemplateURL,
                    revision: state.templateThumbnailRevision,
                    palette: p,
                    onPick: { url in
                        showFramePickerPopover = false
                        guard url != state.activeTemplateURL else { return }
                        state.requestSessionProtectedAction(
                            title: "Change Frame?",
                            message: "You have \(state.capturedPhotos.count) unsaved photos. Switching frames may trim or clear them."
                        ) {
                            state.loadTemplate(url: url)
                        }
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
                            fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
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
                                    fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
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
                                    fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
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
                                    fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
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
                            : (isCaptured
                               ? (state.isReviewingPendingSession && !state.showVisitorReviewSheet
                                  ? "Photo \(idx + 1), captured. Activate to pick filters or use action to retake."
                                  : "Photo \(idx + 1), captured. Activate to retake.")
                               : "Photo \(idx + 1), empty slot")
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
                .disabled(state.isSavingPendingSession || state.isCapturingSequence || !state.isTemplateReadyForActiveEvent)

                Button {
                    state.showVisitorReviewSheet = true
                } label: {
                    Label("Open Review Sheet", systemImage: "rectangle.expand.vertical")
                }
                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                .disabled(state.isSavingPendingSession || state.isCapturingSequence)

                Button(role: .destructive) {
                    state.requestSessionProtectedAction(
                        title: "Discard Unsaved Session?",
                        message: "This discards the current guest's \(state.capturedPhotos.count) unsaved photos from memory."
                    ) {
                        state.discardPendingSession()
                    }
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
                            : (!state.isTemplateReadyForActiveEvent
                               ? "Loading Frame..."
                               : (targetedSlot.map { "Retake Photo \($0 + 1)" } ?? "Start Sequence")),
                        systemImage: targetedSlot != nil ? "arrow.counterclockwise.circle.fill" : "camera.shutter.button.fill"
                    )
                }
                .studioButton(p, variant: .primary, compact: false, fullWidth: true)
                .disabled(!state.camera.status.available || state.isCapturingSequence || state.isRunningDryRun || state.isSavingPendingSession || state.isPhysicalShutterInFlight || !state.isTemplateReadyForActiveEvent)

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
                    .disabled(state.capturedPhotos.isEmpty || state.isCapturingSequence || state.isSavingPendingSession || state.isPhysicalShutterInFlight)
                }

                Button(role: .destructive) {
                    if state.hasUnsavedPendingCaptures {
                        state.requestSessionProtectedAction(
                            title: "Clear Unsaved Session?",
                            message: "This clears the current guest's \(state.capturedPhotos.count) unsaved photos from memory."
                        ) {
                            state.clearCaptureSession()
                        }
                    } else {
                        state.clearCaptureSession()
                    }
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
    @State private var showDiscardConfirm: Bool = false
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
                .padding(14)
                .frame(minWidth: 210, maxWidth: .infinity)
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
                .frame(minWidth: 320, idealWidth: 420, maxWidth: 460)
                .background(Color(studioHex: p.bgPanel))
            }

            Divider()

            HStack(spacing: 10) {
                Button(role: .destructive) {
                    showDiscardConfirm = true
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
                .disabled(state.isSavingPendingSession || state.isCapturingSequence || !state.isTemplateReadyForActiveEvent)
            }
            .padding(.horizontal, 18)
            .padding(.vertical, 12)
            .background(Color(studioHex: p.bgChrome))
        }
        .frame(minWidth: 560, idealWidth: 840, minHeight: 420, idealHeight: 580)
        .background(Color(studioHex: p.bgPanel))
        .alert("Discard Unsaved Session?", isPresented: $showDiscardConfirm) {
            Button("Discard Photos", role: .destructive) {
                state.discardPendingSession()
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This removes the current guest's \(state.capturedPhotos.count) unsaved photos from memory.")
        }
        .onChange(of: state.capturedPhotos.count) { _, newCount in
            if let sel = selectedTargetSlot, sel >= newCount {
                selectedTargetSlot = nil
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
