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
    @State private var showMoreCaptureOptionsPopover: Bool = false

    private var proofKey: String {
        "\(state.editor.document.id):\(state.editor.document.layers.count):\(state.capturedPhotos.count):\(state.activeTemplateURL?.lastPathComponent ?? "")"
    }

    var body: some View {
        @Bindable var state = state
        let p = state.palette
        VStack(spacing: 0) {
            // UX-08: Adaptive Capture context bar: full inline controls on wide screens,
            // collapsing secondary controls cleanly into More ▾ before labels wrap or truncate.
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 12) {
                    captureFramePickerControl(p)
                    captureSecondaryControlsInline(p)
                    Spacer(minLength: 8)
                    Text(state.isReviewingPendingSession
                         ? "Enter: Save & Finish  ·  Click Photo: Review"
                         : "Space: Capture  ·  R: Retake  ·  Esc: Cancel")
                        .font(.caption2.monospaced())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                HStack(spacing: 10) {
                    captureFramePickerControl(p)
                    captureSecondaryControlsInline(p)
                    Spacer(minLength: 0)
                }
                HStack(spacing: 8) {
                    captureFramePickerControl(p)
                    captureCompactModeAndMoreControls(p)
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
    private func captureFramePickerControl(_ p: StudioPalette) -> some View {
        HStack(spacing: 6) {
            Text("Frame")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize()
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
            .frame(minWidth: 110, maxWidth: 210, alignment: .leading)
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
    }

    @ViewBuilder
    private func captureSecondaryControlsInline(_ p: StudioPalette) -> some View {
        @Bindable var state = state
        HStack(spacing: 6) {
            Text("Filter")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize()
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
                .fixedSize()
                .help("Preview and pick a photo filter")
                .popover(isPresented: $showFilterPickerPopover, arrowEdge: .bottom) {
                    VStack(alignment: .leading, spacing: 10) {
                        Text("Photo Filter")
                            .font(.subheadline.weight(.semibold))
                        LiveFilterSwatchGrid(
                            selected: state.camera.activeFilter,
                            sourceCG: state.camera.currentUnfilteredPreviewCGImage(),
                            sourceRevision: state.camera.previewFrameRevision,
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
                .fixedSize()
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
            .fixedSize()
            .help("Toggle face-aware skin smoothing and glow (strength set per event)")
        }

        Toggle("Mirror", isOn: Binding(
            get: { state.camera.mirrorPhotos },
            set: { state.setMirrorPhotos($0) }
        ))
        .toggleStyle(.switch)
        .controlSize(.small)
        .fixedSize()
        .help("Mirrors both live preview and saved photos identically")

        Toggle("Auto", isOn: $state.captureModeAutomatic)
            .toggleStyle(.switch)
            .controlSize(.small)
            .fixedSize()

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
        .help(state.countdownAudioEnabled ? "Mute Booth Sounds" : "Enable Booth Sounds")
        .accessibilityLabel(state.countdownAudioEnabled ? "Booth Sounds enabled" : "Booth Sounds muted")
    }

    @ViewBuilder
    private func captureCompactModeAndMoreControls(_ p: StudioPalette) -> some View {
        @Bindable var state = state
        Toggle("Auto", isOn: $state.captureModeAutomatic)
            .toggleStyle(.switch)
            .controlSize(.small)
            .fixedSize()

        Button {
            showMoreCaptureOptionsPopover.toggle()
        } label: {
            Label("More", systemImage: "slider.horizontal.3")
        }
        .studioButton(p, variant: .secondary, compact: true)
        .fixedSize()
        .help("Filter, Beauty, Mirror, Crop Guide, and Booth Sounds")
        .popover(isPresented: $showMoreCaptureOptionsPopover, arrowEdge: .bottom) {
            VStack(alignment: .leading, spacing: 12) {
                Text("Booth Options")
                    .font(.subheadline.weight(.semibold))

                if state.isFiltersAllowedForActiveEvent {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Color Filter")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)
                        LiveFilterSwatchGrid(
                            selected: state.camera.activeFilter,
                            sourceCG: state.camera.currentUnfilteredPreviewCGImage(),
                            sourceRevision: state.camera.previewFrameRevision,
                            beautyEnabled: state.camera.activeBeautyEnabled,
                            beautyStrength: state.activeBeautyStrength,
                            filterStrength: state.activeFilterStrength,
                            palette: p,
                            onSelect: { preset in
                                state.setPhotoFilter(preset)
                            }
                        )
                    }
                } else {
                    HStack {
                        Text("Color filters off for this event")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Spacer()
                        Button("Enable") { state.enableFiltersForActiveEvent() }
                            .buttonStyle(.link)
                            .font(.caption)
                    }
                }

                Divider()

                if state.isBeautyAllowedForActiveEvent {
                    Toggle("Beauty Filter", isOn: Binding(
                        get: { state.camera.activeBeautyEnabled },
                        set: { state.setBeautyEnabled($0) }
                    ))
                    .toggleStyle(.switch)
                }

                Toggle("Mirror Preview & Photos", isOn: Binding(
                    get: { state.camera.mirrorPhotos },
                    set: { state.setMirrorPhotos($0) }
                ))
                .toggleStyle(.switch)

                Toggle("Frame Slot Crop Guide", isOn: $state.showCaptureCropGuide)
                    .toggleStyle(.switch)

                Toggle("Booth Sounds", isOn: $state.countdownAudioEnabled)
                    .toggleStyle(.switch)
            }
            .padding(14)
            .frame(width: 320)
            .background(Color(studioHex: p.bgPanel))
        }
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
                        // UX-22: Use studio primary button with guaranteed WCAG contrast against dark preview backdrop.
                        Button("Open Camera Setup") {
                            state.openWorkspaceTab(.camera)
                        }
                        .studioButton(p, variant: .primary, compact: false)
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
                    let totalShots = max(1, state.editor.document.captureCount)
                    let shotNum = state.activeCaptureShotNumber ?? min(totalShots, state.capturedPhotos.count + 1)
                    let isRetaking = state.selectedRetakeSlotIndex != nil
                    ZStack {
                        Color.black.opacity(0.45)
                        VStack(spacing: 12) {
                            // UX-16: Show exact shot number directly beside the countdown digit.
                            Text(isRetaking ? "Retaking Photo \(shotNum) of \(totalShots)" : "Photo \(shotNum) of \(totalShots)")
                                .font(.headline.weight(.semibold).monospacedDigit())
                                .foregroundStyle(.white)
                                .padding(.horizontal, 14)
                                .padding(.vertical, 6)
                                .adaptiveGlassCapsule(
                                    interactive: false,
                                    clearOverMedia: true,
                                    fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
                                )

                            // True vector font size avoids bitmap blur from scaleEffect on large Retina digits.
                            Text("\(count)")
                                .font(.system(size: countdownFontSize, weight: .bold, design: .rounded).monospacedDigit())
                                .foregroundStyle(.white)
                                .shadow(color: .black.opacity(0.35), radius: 12, y: 4)
                                .contentTransition(.numericText())

                            Button {
                                state.cancelActiveCountdown()
                            } label: {
                                Label("Cancel (Esc)", systemImage: "xmark.circle")
                            }
                            .studioButton(p, variant: .secondary, compact: true)
                        }
                    }
                } else if state.isWaitingForShutter {
                    let totalShots = max(1, state.editor.document.captureCount)
                    let shotNum = state.activeCaptureShotNumber ?? min(totalShots, state.capturedPhotos.count + 1)
                    VStack {
                        Spacer()
                        HStack(spacing: 8) {
                            ProgressView()
                                .controlSize(.small)
                                .tint(.white)
                            Text("Hold still · Photo \(shotNum) of \(totalShots)")
                                .font(.callout.weight(.semibold).monospacedDigit())
                                .foregroundStyle(.white)
                        }
                        .padding(.horizontal, 16)
                        .padding(.vertical, 9)
                        .adaptiveGlassCapsule(
                            interactive: false,
                            clearOverMedia: true,
                            fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
                        )
                        .padding(.bottom, 22)
                    }
                } else if let ev = state.activeEvent,
                          !ev.branding.subtitle.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
                          !state.isCapturingSequence,
                          !state.isReviewingPendingSession,
                          state.camera.previewImage != nil {
                    // UX-23: Display the event's Guest Ready Prompt cleanly when ready for the next guest.
                    VStack {
                        Spacer()
                        VStack(spacing: 2) {
                            if !ev.branding.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                                Text(ev.branding.title)
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(.white)
                            }
                            Text(ev.branding.subtitle)
                                .font(.callout.weight(.medium))
                                .foregroundStyle(.white.opacity(0.92))
                        }
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 16)
                        .padding(.vertical, 8)
                        .adaptiveGlassRoundedRect(
                            cornerRadius: 10,
                            interactive: false,
                            clearOverMedia: true,
                            fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
                        )
                        .padding(.bottom, 16)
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
                    if state.isReviewingPendingSession && state.canSavePendingCapturesNow {
                        Button("Retry Save") {
                            state.savePendingSession()
                        }
                        .studioButton(p, variant: .primary, compact: true)
                        .disabled(state.isSavingPendingSession)
                    }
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

            if let receipt = state.lastSavedReceipt, !state.isReviewingPendingSession, !state.isCapturingSequence {
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 6) {
                        Image(systemName: "checkmark.circle.fill")
                            .foregroundStyle(Color(studioHex: p.success))
                        Text("Saved on this Mac · \(receipt.shortCode)")
                            .font(.caption.weight(.semibold).monospacedDigit())
                            .foregroundStyle(Color(studioHex: p.text))
                        Spacer()
                    }
                    Text(state.driveAutoUpload ? (state.isUploadingToDrive ? "Uploading to Drive…" : "Queued for Drive") : "Local only")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                    Button {
                        state.startNextGuest()
                    } label: {
                        Label("Next Guest", systemImage: "person.badge.plus")
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    .disabled(state.isSavingPendingSession)
                }
                .padding(9)
                .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))
            }

            if state.activeEvent == nil {
                VStack(spacing: 8) {
                    Text("No Event Selected")
                        .font(.callout.weight(.semibold))
                    Text("Choose or create an event before capturing guest photos.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                    Button("Choose or Create Event") {
                        state.returnToEventLauncher()
                    }
                    .studioButton(p, variant: .primary, compact: false, fullWidth: true)
                }
                .padding(10)
                .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            } else if case .failed(let loadErr) = state.templateLoadState {
                VStack(alignment: .leading, spacing: 8) {
                    Text(loadErr)
                        .font(.caption)
                        .foregroundStyle(Color(studioHex: p.error))
                        .fixedSize(horizontal: false, vertical: true)
                    HStack(spacing: 6) {
                        Button("Retry") { state.retryLoadActiveTemplate() }
                            .studioButton(p, variant: .primary, compact: true, fullWidth: true)
                        Button("Choose Frame") { showFramePickerPopover = true }
                            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    }
                }
                .padding(10)
                .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            } else if state.isReviewingPendingSession && targetedSlot == nil {
                Button {
                    state.savePendingSession()
                } label: {
                    Label(
                        state.isSavingPendingSession
                            ? "Saving…"
                            : (state.pendingReviewError != nil ? "Retry Save" : "Save & Finish"),
                        systemImage: "checkmark.circle.fill"
                    )
                }
                .studioButton(p, variant: .primary, compact: false, fullWidth: true)
                .disabled(state.isSavingPendingSession || state.isCapturingSequence || !state.isTemplateReadyForActiveEvent)

                if state.isReviewEnabledForActiveEvent && state.filterReviewStyle != .inline {
                    Button {
                        state.showVisitorReviewSheet = true
                    } label: {
                        Label("Open Review Sheet", systemImage: "rectangle.expand.vertical")
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    .disabled(state.isSavingPendingSession || state.isCapturingSequence)
                }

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
                let totalShots = max(1, state.editor.document.captureCount)
                let nextShotNum = min(totalShots, state.capturedPhotos.count + 1)
                let readyLabel: String = {
                    if state.isCapturingSequence {
                        return "Capturing…"
                    }
                    if state.isSavingPendingSession {
                        return "Saving…"
                    }
                    if state.isLoadingActiveTemplate {
                        return "Loading Frame…"
                    }
                    if let slot = targetedSlot {
                        return "Retake Photo \(slot + 1)"
                    }
                    if state.captureModeAutomatic {
                        return totalShots == 1 ? "Start 1 Photo" : "Start \(totalShots) Photos"
                    }
                    return "Take Photo \(nextShotNum) of \(totalShots)"
                }()

                Button {
                    state.startCaptureSequence()
                } label: {
                    Label(
                        readyLabel,
                        systemImage: targetedSlot != nil ? "arrow.counterclockwise.circle.fill" : "camera.shutter.button.fill"
                    )
                }
                .studioButton(p, variant: .primary, compact: false, fullWidth: true)
                .disabled(!state.isCameraAvailableForBooth || state.isCapturingSequence || state.isRunningDryRun || state.isSavingPendingSession || state.isPhysicalShutterInFlight || !state.isTemplateReadyForActiveEvent)

                if state.isCapturingSequence {
                    Button {
                        state.cancelActiveCountdown()
                    } label: {
                        Label("Cancel Countdown", systemImage: "xmark.circle")
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                } else if targetedSlot != nil {
                    Button {
                        state.selectedRetakeSlotIndex = nil
                    } label: {
                        Label("Cancel Retake Selection", systemImage: "xmark")
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                } else {
                    Button {
                        state.retakeLastPhoto()
                    } label: {
                        Label("Retake Last Photo", systemImage: "arrow.counterclockwise")
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    .disabled(!state.isCameraAvailableForBooth || state.capturedPhotos.isEmpty || state.isCapturingSequence || state.isSavingPendingSession || state.isPhysicalShutterInFlight)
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
                .disabled(state.capturedPhotos.isEmpty || state.isCapturingSequence || state.isSavingPendingSession)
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

        let beautyState = state.beautySelectionState(forSlot: inlineFilterTargetSlot)

        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        Text(state.isFiltersAllowedForActiveEvent ? "Review" : "Beauty")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .fixedSize()

                        Button("All") {
                            inlineFilterTargetSlot = nil
                        }
                        .studioButton(p, variant: inlineFilterTargetSlot == nil ? .primary : .secondary, compact: true)
                        .fixedSize()
                        .accessibilityAddTraits(inlineFilterTargetSlot == nil ? .isSelected : [])

                        ForEach(0..<state.capturedPhotos.count, id: \.self) { idx in
                            let isSelected = inlineFilterTargetSlot == idx
                            Button("Photo \(idx + 1)") {
                                inlineFilterTargetSlot = idx
                            }
                            .studioButton(p, variant: isSelected ? .primary : .secondary, compact: true)
                            .fixedSize()
                            .accessibilityAddTraits(isSelected ? .isSelected : [])
                        }
                    }
                }

                if state.isBeautyAllowedForActiveEvent {
                    switch beautyState {
                    case .mixed(let onCount, let total):
                        Menu {
                            Button("Apply Beauty to All (\(total))") {
                                state.setBeauty(true, forCapturedSlot: nil)
                            }
                            Button("Remove Beauty from All") {
                                state.setBeauty(false, forCapturedSlot: nil)
                            }
                        } label: {
                            Text("Beauty \(onCount)/\(total)")
                                .font(.caption.weight(.semibold).monospacedDigit())
                                .foregroundStyle(Color(studioHex: p.text))
                        }
                        .menuStyle(.borderlessButton)
                        .studioMenuChrome(p)
                        .fixedSize()
                    case .allOn, .allOff:
                        let isOn = (beautyState == .allOn)
                        Button {
                            state.setBeauty(!isOn, forCapturedSlot: inlineFilterTargetSlot)
                        } label: {
                            Label(isOn ? "Beauty On" : "Beauty Off", systemImage: isOn ? "face.smiling.inverse" : "face.smiling")
                        }
                        .studioButton(p, variant: isOn ? .primary : .secondary, compact: true)
                        .disabled(state.isSavingPendingSession)
                        .fixedSize()
                    }
                }

                if let slot = inlineFilterTargetSlot, slot < state.capturedPhotos.count {
                    Button {
                        state.retakeSlotFromReview(slot)
                    } label: {
                        Label("Retake #\(slot + 1)", systemImage: "arrow.counterclockwise")
                    }
                    .studioButton(p, variant: .secondary, compact: true)
                    .disabled(!state.isCameraAvailableForBooth || state.isSavingPendingSession || state.isCapturingSequence)
                    .fixedSize()
                }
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

// MARK: - Distraction-Free Visitor Photo Review Sheet (UX-09, UX-17)
struct VisitorFilterReviewSheet: View {
    @Environment(StudioAppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @ScaledMetric(relativeTo: .body) private var swatchHeight: CGFloat = 68

    private enum ReviewFocusTarget: Hashable {
        case allPhotos
        case slot(Int)
        case preset(PhotoFilterPreset)
    }

    /// `nil` = Apply edits to all photos; `0..<count` = Apply edits to that single photo.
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

    private var hasNonOriginalFilter: Bool {
        state.capturedPhotoFilters.contains { $0 != .none }
    }

    private var reviewSubtitle: String {
        switch (state.isFiltersAllowedForActiveEvent, state.isBeautyAllowedForActiveEvent) {
        case (true, true):
            return "Check each photo, adjust Beauty or Color look, retake if needed, then save."
        case (true, false):
            return "Check each photo, pick a Color look, retake if needed, then save."
        case (false, true):
            return "Check each photo, adjust Beauty, retake if needed, then save."
        case (false, false):
            return "Review your captured photos, retake any shot if needed, then save."
        }
    }

    var body: some View {
        let p = state.palette
        let swatches = state.filterSwatchesBySlot[previewSourceSlot] ?? [:]
        let beautyState = state.beautySelectionState(forSlot: selectedTargetSlot)

        VStack(spacing: 0) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Review your photos")
                        .font(.title3.weight(.semibold))
                    Text(reviewSubtitle)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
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
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
            .background(Color(studioHex: p.bgChrome))

            Divider()

            HStack(spacing: 0) {
                // Left: Large Live Strip Proof
                VStack(spacing: 8) {
                    ZStack {
                        RoundedRectangle(cornerRadius: 12, style: .continuous)
                            .fill(Color(studioHex: p.bgCanvas))
                        if let proof = state.lastProofImage ?? state.proofImage {
                            Image(nsImage: proof)
                                .resizable()
                                .aspectRatio(contentMode: .fit)
                                .padding(12)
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
                .padding(12)
                .frame(minWidth: 180, maxWidth: .infinity)
                .background(Color(studioHex: p.bgApp))

                Divider()

                // Right: Pinned wrapping target selector + Retake above scrollable optional looks (UX-09, UX-17).
                VStack(spacing: 0) {
                    VStack(alignment: .leading, spacing: 8) {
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

                        // Wrapping grid keeps All + Photo 1..3 reachable at 560x420 even at 140% scale!
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 74), spacing: 6)], alignment: .leading, spacing: 6) {
                            let allSel = selectedTargetSlot == nil
                            let allFocused = focusedControl == .allPhotos
                            Button {
                                selectedTargetSlot = nil
                            } label: {
                                Text("All (\(state.capturedPhotos.count))")
                                    .font(.caption.weight(allSel ? .semibold : .medium).monospacedDigit())
                                    .frame(maxWidth: .infinity)
                                    .padding(.vertical, 6)
                                    .padding(.horizontal, 6)
                                    .foregroundStyle(Color(studioHex: allSel ? p.accentForegroundHex : p.text))
                                    .background(
                                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                                            .fill(Color(studioHex: allSel ? p.accent : p.bgRaised))
                                    )
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                                            .stroke((allSel || allFocused) ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: allFocused ? 2 : 1)
                                    )
                            }
                            .buttonStyle(.plain)
                            .focused($focusedControl, equals: .allPhotos)
                            .accessibilityAddTraits(allSel ? .isSelected : [])

                            ForEach(0..<state.capturedPhotos.count, id: \.self) { idx in
                                let isSelected = selectedTargetSlot == idx
                                let isFocused = focusedControl == .slot(idx)
                                Button {
                                    selectedTargetSlot = idx
                                } label: {
                                    Text("Photo \(idx + 1)")
                                        .font(.caption.weight(isSelected ? .semibold : .medium).monospacedDigit())
                                        .frame(maxWidth: .infinity)
                                        .padding(.vertical, 6)
                                        .padding(.horizontal, 6)
                                        .foregroundStyle(Color(studioHex: isSelected ? p.accentForegroundHex : p.text))
                                        .background(
                                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                                .fill(Color(studioHex: isSelected ? p.accent : p.bgRaised))
                                        )
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                                .stroke((isSelected || isFocused) ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: isFocused ? 2 : 1)
                                        )
                                }
                                .buttonStyle(.plain)
                                .focused($focusedControl, equals: .slot(idx))
                                .accessibilityAddTraits(isSelected ? .isSelected : [])
                            }
                        }

                        // Pinned target status + Retake action directly discoverable beside selector
                        HStack(spacing: 8) {
                            Text(selectedTargetSlot.map { "Editing Photo \($0 + 1)" } ?? "Editing All Photos")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.secondary)
                            Spacer()
                            if let slot = selectedTargetSlot, slot < state.capturedPhotos.count {
                                Button {
                                    state.retakeSlotFromReview(slot)
                                } label: {
                                    Label("Retake Photo \(slot + 1)", systemImage: "arrow.counterclockwise")
                                }
                                .studioButton(p, variant: .secondary, compact: true)
                                .disabled(!state.isCameraAvailableForBooth || state.isSavingPendingSession || state.isCapturingSequence)
                            }
                        }
                    }
                    .padding(12)
                    .background(Color(studioHex: p.bgPanel))

                    Divider()

                    // Scrollable optional looks (Beauty + Color swatches)
                    ScrollView(.vertical, showsIndicators: true) {
                        VStack(alignment: .leading, spacing: 12) {
                            if state.isBeautyAllowedForActiveEvent {
                                VStack(alignment: .leading, spacing: 8) {
                                    HStack(spacing: 10) {
                                        VStack(alignment: .leading, spacing: 2) {
                                            switch beautyState {
                                            case .mixed(let onCount, let total):
                                                Text("Beauty: \(onCount) of \(total) (Mixed)")
                                                    .font(.caption.weight(.semibold).monospacedDigit())
                                                    .foregroundStyle(Color(studioHex: p.warning))
                                            case .allOn:
                                                Text(selectedTargetSlot.map { "Beauty · Photo \($0 + 1) On" } ?? "Beauty · All Photos On")
                                                    .font(.caption.weight(.semibold))
                                            case .allOff:
                                                Text(selectedTargetSlot.map { "Beauty · Photo \($0 + 1) Off" } ?? "Beauty · Off")
                                                    .font(.caption.weight(.semibold))
                                            }
                                            Text("Smooth skin and glow before color look.")
                                                .font(.caption2)
                                                .foregroundStyle(.secondary)
                                        }
                                        Spacer()
                                        if case .mixed = beautyState {
                                            // Explicit bulk actions for partial Beauty state (UX-17)
                                        } else {
                                            Toggle("", isOn: Binding(
                                                get: { beautyState == .allOn },
                                                set: { state.setBeauty($0, forCapturedSlot: selectedTargetSlot) }
                                            ))
                                            .toggleStyle(.switch)
                                            .labelsHidden()
                                            .disabled(state.isSavingPendingSession)
                                        }
                                    }

                                    if case .mixed = beautyState {
                                        HStack(spacing: 6) {
                                            Button {
                                                state.setBeauty(true, forCapturedSlot: nil)
                                            } label: {
                                                Text("Apply to All")
                                                    .lineLimit(1)
                                            }
                                            .studioButton(p, variant: .primary, compact: true, fullWidth: true)
                                            .disabled(state.isSavingPendingSession)

                                            Button {
                                                state.setBeauty(false, forCapturedSlot: nil)
                                            } label: {
                                                Text("Clear All")
                                                    .lineLimit(1)
                                            }
                                            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                            .disabled(state.isSavingPendingSession)
                                        }
                                    }
                                }
                                .padding(10)
                                .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                                .overlay(
                                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                                        .stroke(beautyState != .allOff ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: beautyState != .allOff ? 1.5 : 1)
                                )
                            }

                            if state.isFiltersAllowedForActiveEvent {
                                VStack(alignment: .leading, spacing: 8) {
                                    HStack {
                                        Text(selectedTargetSlot.map { "Color Look · Photo \($0 + 1)" } ?? "Color Look · All Photos")
                                            .font(.caption.weight(.semibold))
                                            .foregroundStyle(.secondary)
                                        Spacer()
                                        if hasNonOriginalFilter {
                                            Button("Reset to Original") {
                                                state.setFilter(.none, forCapturedSlot: nil)
                                            }
                                            .buttonStyle(.link)
                                            .font(.caption2)
                                            .disabled(state.isSavingPendingSession)
                                        }
                                    }

                                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 84), spacing: 8)], spacing: 8) {
                                        ForEach(PhotoFilterPreset.allCases) { preset in
                                            let isSelected = activePreset == preset
                                            let isFocused = focusedControl == .preset(preset)
                                            Button {
                                                state.setFilter(preset, forCapturedSlot: selectedTargetSlot)
                                            } label: {
                                                VStack(spacing: 4) {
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
                                                        .clipShape(RoundedRectangle(cornerRadius: 7, style: .continuous))
                                                        .overlay(
                                                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                                                .stroke(
                                                                    (isSelected || isFocused) ? Color(studioHex: p.accent) : Color(studioHex: p.border),
                                                                    lineWidth: (isSelected || isFocused) ? 2 : 1
                                                                )
                                                        )

                                                        if isSelected {
                                                            Image(systemName: "checkmark.circle.fill")
                                                                .font(.caption)
                                                                .foregroundStyle(.white, Color(studioHex: p.accent))
                                                                .padding(4)
                                                        }
                                                    }

                                                    Text(preset.label)
                                                        .font(.caption2.weight(isSelected ? .semibold : .medium))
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
                        }
                        .padding(12)
                    }
                }
                .frame(minWidth: 290, idealWidth: 420, maxWidth: 460)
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
            .padding(.horizontal, 16)
            .padding(.vertical, 10)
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
