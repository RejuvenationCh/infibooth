import AppKit
import InfiBoothCore
import SwiftUI

// MARK: - Events Workspace
struct EventsWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @State private var searchText: String = ""
    @State private var showCreateSheet: Bool = false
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
                        showCreateSheet = true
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
                        Label(searchText.isEmpty ? "No Events" : "No Matching Events", systemImage: searchText.isEmpty ? "calendar.badge.plus" : "magnifyingglass")
                    } description: {
                        Text(searchText.isEmpty ? "Create an event to organize strips, branding, countdowns, and sharing." : "No events match \"\(searchText)\".")
                    } actions: {
                        if !searchText.isEmpty {
                            Button("Clear Search") {
                                searchText = ""
                            }
                            .studioButton(p, variant: .secondary, compact: true)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    List(filteredEvents) { ev in
                        let sel = state.selectedEventID == ev.id
                        let isDirty = state.hasUnsavedEventEdits(for: ev.id)
                        Button {
                            state.requestSelectEvent(id: ev.id)
                        } label: {
                            HStack(spacing: 8) {
                                Circle()
                                    .fill(Color(studioHex: ev.branding.accentColor))
                                    .frame(width: 8, height: 8)
                                    .accessibilityHidden(true)
                                VStack(alignment: .leading, spacing: 2) {
                                    HStack(spacing: 5) {
                                        Text(ev.name)
                                            .font(.callout.weight(sel ? .semibold : .regular))
                                            .foregroundStyle(Color(studioHex: p.text))
                                            .lineLimit(1)
                                        if isDirty {
                                            Text("Edited")
                                                .font(.caption2.weight(.semibold))
                                                .foregroundStyle(Color(studioHex: p.warning))
                                        }
                                    }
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
                        }
                        .buttonStyle(.plain)
                        .contextMenu {
                            Button("Duplicate Event") {
                                if let copy = try? state.store.duplicateEvent(ev) {
                                    state.reloadLibraryAsync()
                                    state.requestSelectEvent(id: copy.id)
                                }
                            }
                            Divider()
                            Button("Delete Event", role: .destructive) {
                                pendingDeleteEvent = ev
                            }
                        }
                        .accessibilityElement(children: .combine)
                        .accessibilityAddTraits(sel ? .isSelected : [])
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
                        if state.hasUnsavedEventEdits(for: state.events[idx].id) {
                            Text("Edited")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(Color(studioHex: p.warning))
                                .padding(.horizontal, 6)
                                .padding(.vertical, 2)
                                .background(Color(studioHex: p.warning).opacity(0.14), in: Capsule())
                        } else if savedBannerVisible {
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
                                        state.requestSelectEvent(id: copy.id)
                                    }
                                }
                                .studioButton(p, variant: .secondary, compact: true)

                                Button("Delete") {
                                    pendingDeleteEvent = state.events[idx]
                                }
                                .studioButton(p, variant: .destructive, compact: true)

                                Button("Save & Open in Capture") {
                                    saveEventAsync(state.events[idx], openCaptureOnSuccess: true)
                                }
                                .studioButton(p, variant: .secondary, compact: true)

                                Button("Save") {
                                    saveEventAsync(state.events[idx])
                                }
                                .studioButton(p, variant: .primary, compact: true)
                            }

                            HStack(spacing: 6) {
                                Menu {
                                    Button("Save & Open in Capture") {
                                        saveEventAsync(state.events[idx], openCaptureOnSuccess: true)
                                    }
                                    Button("Duplicate Event") {
                                        if let copy = try? state.store.duplicateEvent(state.events[idx]) {
                                            state.reloadLibraryAsync()
                                            state.requestSelectEvent(id: copy.id)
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
                            TextField("Guest Ready Prompt (shown on Capture)", text: $state.events[idx].branding.subtitle)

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
                                if state.editor.document.captureCount < 2 {
                                    Text("Requires a frame with 2+ photo slots. Single-shot frames still save normal photos.")
                                        .font(.caption2)
                                        .foregroundStyle(Color(studioHex: p.warning))
                                }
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
        .sheet(isPresented: $showCreateSheet) {
            CreateEventSheet()
                .environment(state)
        }
        .alert("Move Event to Trash?", isPresented: Binding(
            get: { pendingDeleteEvent != nil },
            set: { if !$0 { pendingDeleteEvent = nil } }
        )) {
            Button("Cancel", role: .cancel) { pendingDeleteEvent = nil }
            Button("Move to Trash", role: .destructive) {
                if let ev = pendingDeleteEvent {
                    state.deleteEvent(ev)
                }
                pendingDeleteEvent = nil
            }
        } message: {
            if let ev = pendingDeleteEvent {
                if let stats = state.eventStats[ev.id] {
                    Text("Moves \"\(ev.name)\" to macOS Trash, including \(stats.sessions) saved session\(stats.sessions == 1 ? "" : "s") (originals, collages, GIFs, Motion Photos) and \(stats.frames) event frame\(stats.frames == 1 ? "" : "s"). If Trash is unavailable, nothing is deleted.")
                } else {
                    Text("Moves \"\(ev.name)\" to macOS Trash, including all saved sessions (count still loading), originals, collages, GIFs, Motion Photos, and event frames. If Trash is unavailable, nothing is deleted.")
                }
            }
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

    private func saveEventAsync(_ ev: EventRecord, openCaptureOnSuccess: Bool = false) {
        Task {
            let ok = await state.saveEventAsync(ev)
            if ok {
                if openCaptureOnSuccess {
                    state.activeTab = .capture
                } else {
                    savedBannerVisible = true
                    try? await Task.sleep(nanoseconds: 2_000_000_000)
                    savedBannerVisible = false
                }
            } else {
                savedBannerVisible = false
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
