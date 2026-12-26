import AppKit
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
    @State private var keyMonitor: Any?
    /// `nil` targets all photos in inline review; otherwise targets a specific photo index.
    @State private var inlineFilterTargetSlot: Int? = nil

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
            Menu {
                ForEach(state.templates, id: \.filename) { t in
                    Button(t.name) { state.loadTemplate(url: t.url) }
                }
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
            }
            .menuStyle(.borderlessButton)
            .studioMenuChrome(p)
            .frame(maxWidth: 200, alignment: .leading)
            .disabled(state.isSavingPendingSession)
        }

        HStack(spacing: 6) {
            Text("Filter")
                .font(.caption)
                .foregroundStyle(.secondary)
            if state.isFiltersAllowedForActiveEvent {
                Menu {
                    ForEach(PhotoFilterPreset.allCases) { preset in
                        Button {
                            state.setPhotoFilter(preset)
                        } label: {
                            if state.camera.activeFilter == preset {
                                Label(preset.label, systemImage: "checkmark")
                            } else {
                                Text(preset.label)
                            }
                        }
                    }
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
                }
                .menuStyle(.borderlessButton)
                .studioMenuChrome(p)
                .frame(maxWidth: 145, alignment: .leading)
            } else {
                Button("Enable") {
                    state.enableFiltersForActiveEvent()
                }
                .studioButton(p, variant: .secondary, compact: true)
                .help("Photo filters are turned off for this event; click to enable")
            }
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
                        VStack(spacing: 18) {
                            Text("\(count)")
                                .font(.system(.largeTitle, design: .rounded, weight: .bold).monospacedDigit())
                                .scaleEffect(2.4)
                                .foregroundStyle(.white)
                                .contentTransition(.numericText())
                            Text("Press Esc to cancel")
                                .font(.caption)
                                .foregroundStyle(.white.opacity(0.75))
                        }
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
                        .lineLimit(2)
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

            if state.isReviewingPendingSession && state.isFiltersAllowedForActiveEvent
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
                                    if state.isReviewingPendingSession && state.isFiltersAllowedForActiveEvent {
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

        return VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        Text("Pick Filter")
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

                        VStack(alignment: .leading, spacing: 8) {
                            HStack {
                                Text(selectedTargetSlot.map { "2. Filter for Photo \($0 + 1)" } ?? "2. Filter for All Photos")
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
    @State private var templateThumbnails: [String: NSImage] = [:]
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
                                        VStack(alignment: .leading, spacing: 6) {
                                            ZStack {
                                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                                    .fill(Color(studioHex: p.bgCanvas))
                                                if let thumb = templateThumbnails[item.url.path] {
                                                    Image(nsImage: thumb)
                                                        .resizable()
                                                        .aspectRatio(contentMode: .fit)
                                                        .padding(6)
                                                } else {
                                                    Image(systemName: "photo.on.rectangle")
                                                        .foregroundStyle(.secondary)
                                                }
                                            }
                                            .frame(height: cardThumbHeight)

                                            Text(item.name)
                                                .font(.caption.weight(.semibold))
                                                .lineLimit(1)

                                            HStack(spacing: 5) {
                                                Button("Edit") {
                                                    state.loadTemplate(url: item.url)
                                                    state.activeTab = .frames
                                                }
                                                .studioButton(p, variant: .primary, compact: true, fullWidth: true)

                                                Button {
                                                    state.duplicateTemplate(url: item.url)
                                                } label: {
                                                    Image(systemName: "plus.square.on.square")
                                                }
                                                .studioButton(p, variant: .secondary, compact: true)
                                                .help("Duplicate frame")

                                                Button {
                                                    state.deleteTemplate(url: item.url)
                                                } label: {
                                                    Image(systemName: "trash")
                                                }
                                                .studioButton(p, variant: .destructive, compact: true)
                                                .help("Delete frame")
                                            }
                                        }
                                        .padding(8)
                                        .background(Color(studioHex: p.bgPanel), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 8, style: .continuous)
                                                .stroke(Color(studioHex: p.border), lineWidth: 1)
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
                            Toggle("Allow Photo Filters", isOn: Binding(
                                get: { state.events[idx].settings.filters },
                                set: { val in
                                    state.events[idx].settings.filters = val
                                    state.syncFilterWithActiveEvent()
                                }
                            ))
                            Toggle("Generate Animated GIF", isOn: $state.events[idx].settings.generateGIF)
                            Toggle("Enable Printing", isOn: $state.events[idx].settings.printEnabled)
                            if state.events[idx].settings.printEnabled {
                                Stepper(value: $state.events[idx].settings.printCopies, in: 1...6) {
                                    LabeledContent("Default Print Copies") {
                                        Text("\(state.events[idx].settings.printCopies)")
                                            .monospacedDigit()
                                    }
                                }
                            }
                            Toggle("Enable Guest Share QR", isOn: $state.events[idx].settings.shareEnabled)
                            Toggle("Include in Public Event Gallery", isOn: $state.events[idx].settings.publicGallery)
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
        .task(id: state.templates.map { $0.url.path }) {
            await loadTemplateThumbnailsAsync()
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

    private func loadTemplateThumbnailsAsync() async {
        let items = state.templates
        for item in items {
            if Task.isCancelled { return }
            let path = item.url.path
            if templateThumbnails[path] != nil { continue }
            let url = item.url
            let cg = await Task.detached(priority: .utility) {
                guard let doc = try? LayoutDocument.load(from: url) else { return nil as CGImage? }
                return CollageRenderer.renderCGImage(document: doc, photoJPEGs: [], scale: 0.16)
            }.value
            if Task.isCancelled { return }
            if let cg {
                templateThumbnails[path] = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
            }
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

// MARK: - Sessions Workspace
struct SessionsWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @State private var showQR: Bool = false
    @State private var showGIFPreview: Bool = false
    @State private var sessionPendingDelete: SessionSummary?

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
                                    ZStack {
                                        RoundedRectangle(cornerRadius: 6, style: .continuous)
                                            .fill(Color(studioHex: p.bgRaised))
                                        AsyncSessionThumbnailView(url: sess.previewImageURL, maxPixelSize: 360, contentMode: .fill)
                                            .frame(height: 124)
                                            .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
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
                        let hasGIF = sess.gifURL != nil
                        VStack(alignment: .leading, spacing: 12) {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text("Session \(sess.id.prefix(8).uppercased())")
                                        .font(.headline.monospacedDigit())
                                    Text("\(sess.eventName) · \(sess.captureCount) photos\(hasGIF ? " · GIF" : "")")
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

                            if hasGIF {
                                Picker("Preview Asset", selection: $showGIFPreview) {
                                    Text("Collage").tag(false)
                                    Text("Animated GIF").tag(true)
                                }
                                .pickerStyle(.segmented)
                                .labelsHidden()
                                .controlSize(.small)
                            }

                            ZStack {
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .fill(Color(studioHex: p.bgCanvas))
                                if showGIFPreview, let gifURL = sess.gifURL {
                                    AnimatedGIFView(url: gifURL)
                                        .padding(12)
                                } else {
                                    let previewTarget = sess.fullImageURL ?? sess.previewImageURL
                                    AsyncSessionThumbnailView(url: previewTarget, maxPixelSize: 960, contentMode: .fit)
                                        .padding(12)
                                }
                            }
                            .frame(maxWidth: .infinity, maxHeight: .infinity)

                            HStack(spacing: 8) {
                                Button {
                                    let revealURL = (showGIFPreview ? sess.gifURL : nil) ?? sess.fullImageURL ?? sess.previewImageURL ?? sess.directory
                                    NSWorkspace.shared.activateFileViewerSelecting([revealURL])
                                } label: {
                                    Label(showGIFPreview && hasGIF ? "Reveal GIF" : "Show in Finder", systemImage: "folder")
                                }
                                .studioButton(p, variant: .primary, compact: true, fullWidth: true)

                                if let shareURL = sess.shareURL, !shareURL.isEmpty {
                                    Button {
                                        showQR.toggle()
                                    } label: {
                                        Label("QR Code", systemImage: "qrcode")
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
                                        Label(state.isUploadingToDrive ? "Uploading…" : "Upload", systemImage: "icloud.and.arrow.up")
                                    }
                                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                    .disabled(state.isUploadingToDrive)
                                }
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
            showGIFPreview = false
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

                    Picker("Photo Filter", selection: Binding(
                        get: { state.camera.activeFilter },
                        set: { state.setPhotoFilter($0) }
                    )) {
                        ForEach(PhotoFilterPreset.allCases) { preset in
                            Text(preset.label).tag(preset)
                        }
                    }
                    .disabled(!state.isFiltersAllowedForActiveEvent)
                    if !state.isFiltersAllowedForActiveEvent {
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
        }
    }
}
