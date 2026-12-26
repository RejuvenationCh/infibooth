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
    @ScaledMetric(relativeTo: .body) private var thumbWidth: CGFloat = 96
    @ScaledMetric(relativeTo: .body) private var thumbHeight: CGFloat = 60
    @State private var keyMonitor: Any?

    private var proofKey: String {
        "\(state.editor.document.id):\(state.editor.document.layers.count):\(state.capturedPhotos.count):\(state.activeTemplateURL?.lastPathComponent ?? "")"
    }

    var body: some View {
        let p = state.palette
        VStack(spacing: 0) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 14) {
                    captureContextControls
                    Spacer(minLength: 8)
                    Text("Space: Capture  ·  R: Retake  ·  Esc: Cancel")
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
        .onAppear {
            installCaptureKeyMonitor()
        }
        .onDisappear {
            removeCaptureKeyMonitor()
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
            case 49: // Space
                if appState.camera.status.available && !appState.isCapturingSequence {
                    appState.startCaptureSequence()
                    return nil
                }
            case 15: // R
                if !appState.capturedPhotos.isEmpty && !appState.isCapturingSequence {
                    appState.retakeLastPhoto()
                    return nil
                }
            case 53: // Escape
                if appState.isCapturingSequence || appState.countdownValue != nil {
                    appState.cancelActiveCountdown()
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
        }

        Toggle("Auto", isOn: $state.captureModeAutomatic)
            .toggleStyle(.switch)
            .controlSize(.small)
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
                        Label("Camera Unavailable", systemImage: "camera.aperture")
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
                                .fill(Color(studioHex: state.camera.status.available ? p.success : p.error))
                                .frame(width: 7, height: 7)
                                .accessibilityHidden(true)
                            Text(state.camera.status.available ? "LIVE · \(state.camera.status.model)" : "No signal")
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
            }

            Divider()

            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 10) {
                    let total = max(1, state.editor.document.captureCount)
                    ForEach(0..<total, id: \.self) { idx in
                        VStack(spacing: 4) {
                            if idx < state.capturedPhotos.count {
                                Image(nsImage: state.capturedPhotos[idx])
                                    .resizable()
                                    .aspectRatio(contentMode: .fill)
                                    .frame(width: thumbWidth, height: thumbHeight)
                                    .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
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
                            Text("Photo \(idx + 1)")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityLabel(idx < state.capturedPhotos.count ? "Photo \(idx + 1), captured" : "Photo \(idx + 1), empty slot")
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

            Button {
                state.startCaptureSequence()
            } label: {
                Label(
                    state.isCapturingSequence ? "Capturing..." : "Start Sequence",
                    systemImage: "camera.shutter.button.fill"
                )
            }
            .studioButton(p, variant: .primary, compact: false, fullWidth: true)
            .disabled(!state.camera.status.available || state.isCapturingSequence)

            Button {
                state.retakeLastPhoto()
            } label: {
                Label("Retake Last Photo", systemImage: "arrow.counterclockwise")
            }
            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
            .disabled(state.capturedPhotos.isEmpty || state.isCapturingSequence)

            Button(role: .destructive) {
                state.clearCaptureSession()
            } label: {
                Text("Clear Session")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderless)
            .controlSize(.small)
            .disabled(state.capturedPhotos.isEmpty && state.lastProofImage == nil && !state.isCapturingSequence)
        }
        .padding(14)
        .background(Color(studioHex: p.bgPanel))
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
                            Toggle("Allow Photo Filters", isOn: $state.events[idx].settings.filters)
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

// MARK: - Sessions Workspace (Read-Only Archive)
struct SessionsWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @State private var showQR: Bool = false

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

                Text("\(state.sessions.count) sessions (read-only)")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .contentTransition(.numericText())

                Spacer()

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
                        VStack(alignment: .leading, spacing: 12) {
                            Text("Session \(sess.id.prefix(8).uppercased())")
                                .font(.headline.monospacedDigit())
                            Text("\(sess.eventName) · \(sess.captureCount) photos")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)

                            ZStack {
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .fill(Color(studioHex: p.bgCanvas))
                                let previewTarget = sess.fullImageURL ?? sess.previewImageURL
                                AsyncSessionThumbnailView(url: previewTarget, maxPixelSize: 960, contentMode: .fit)
                                    .padding(12)
                            }
                            .frame(maxWidth: .infinity, maxHeight: .infinity)

                            HStack(spacing: 8) {
                                Button {
                                    NSWorkspace.shared.activateFileViewerSelecting([sess.previewImageURL ?? sess.directory])
                                } label: {
                                    Label("Show in Finder", systemImage: "folder")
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
                if let img = state.camera.previewImage {
                    Image(nsImage: img)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                } else {
                    ContentUnavailableView {
                        Label(
                            state.camera.status.available ? "Camera Ready" : "Camera Unavailable",
                            systemImage: "camera.metering.unknown"
                        )
                        .foregroundStyle(.white)
                    } description: {
                        Text(state.camera.status.message)
                            .foregroundStyle(.white.opacity(0.7))
                    }
                    .frame(maxWidth: 440)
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

                Section("Capture Resolution") {
                    if state.cameraBackend == .webcam {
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

                    if let sensor = state.camera.detectedSensorSize {
                        LabeledContent("Detected Frame") {
                            Text("\(Int(sensor.width)) × \(Int(sensor.height)) px")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                    }
                }

                Section {
                    Button {
                        state.camera.connect(backend: state.cameraBackend)
                    } label: {
                        Label("Retry Connection", systemImage: "arrow.triangle.2.circlepath")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            .background(Color(studioHex: p.bgPanel))
            .frame(minWidth: 230, idealWidth: 330, maxWidth: 440)
        }
    }
}
