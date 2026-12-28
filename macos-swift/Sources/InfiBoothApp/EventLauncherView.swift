import AppKit
import InfiBoothCore
import SwiftUI

struct EventLauncherView: View {
    @Environment(StudioAppState.self) private var state
    @State private var searchText: String = ""
    @State private var showCreateSheet: Bool = false
    @State private var pendingDeleteEvent: EventRecord?
    @State private var eventPreviews: [String: NSImage] = [:]
    @State private var lastTapInfo: (id: String, at: Date)?

    private var filteredEvents: [EventRecord] {
        let q = searchText.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !q.isEmpty else { return state.events }
        return state.events.filter {
            $0.name.lowercased().contains(q) || $0.branding.title.lowercased().contains(q)
        }
    }

    private var selectedEvent: EventRecord? {
        if let id = state.selectedEventID, let ev = filteredEvents.first(where: { $0.id == id }) {
            return ev
        }
        return filteredEvents.first
    }

    var body: some View {
        @Bindable var state = state
        let p = state.palette
        let tileMinWidth = round(170 * state.browserZoom)
        let previewHeight = round(165 * state.browserZoom)

        HSplitView {
            VStack(spacing: 0) {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 10) {
                        browserHeaderTitle
                        Spacer(minLength: 8)
                        browserHeaderControls(p)
                    }
                    VStack(alignment: .leading, spacing: 8) {
                        browserHeaderTitle
                        browserHeaderControls(p)
                    }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 10)
                .background(Color(studioHex: p.bgChrome))

                Divider()

                if filteredEvents.isEmpty {
                    ContentUnavailableView {
                        Label(searchText.isEmpty ? "No Events Yet" : "No Matching Events", systemImage: searchText.isEmpty ? "photo.stack" : "magnifyingglass")
                    } description: {
                        Text(searchText.isEmpty
                             ? "Create an event to organize its frames, guest branding, and photo sessions."
                             : "No events match \"\(searchText)\".")
                    } actions: {
                        if searchText.isEmpty {
                            Button {
                                showCreateSheet = true
                            } label: {
                                Label("New Event", systemImage: "plus")
                            }
                            .studioButton(p, variant: .primary, compact: false)
                        } else {
                            Button("Clear Search") {
                                searchText = ""
                            }
                            .studioButton(p, variant: .secondary, compact: false)
                        }
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(Color(studioHex: p.bgCanvas))
                } else {
                    ScrollView {
                        LazyVGrid(
                            columns: [GridItem(.adaptive(minimum: tileMinWidth), spacing: 18)],
                            spacing: 18
                        ) {
                            ForEach(filteredEvents) { ev in
                                eventPosterTile(ev, previewHeight: previewHeight, p: p)
                            }
                        }
                        .padding(20)
                    }
                    .background(Color(studioHex: p.bgCanvas))
                }

                Divider()

                HStack(spacing: 10) {
                    Text("\(filteredEvents.count) \(filteredEvents.count == 1 ? "event" : "events")  ·  Double-click an event to open")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)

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
            .frame(minWidth: 320, maxWidth: .infinity)

            inspectorPane(p)
                .frame(minWidth: 235, idealWidth: 295, maxWidth: 370)
        }
        .onAppear {
            if state.selectedEventID == nil {
                state.selectedEventID = state.events.first?.id
            }
        }
        .task(id: state.events.map(\.id)) {
            await loadPreviewsAsync()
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
    }

    private var browserHeaderTitle: some View {
        HStack(spacing: 8) {
            Text("Events")
                .font(.headline)
            Text("\(filteredEvents.count)")
                .font(.caption.monospacedDigit())
                .foregroundStyle(.secondary)
                .padding(.horizontal, 7)
                .padding(.vertical, 2)
                .background(Color.primary.opacity(0.06), in: Capsule())
        }
    }

    private func browserHeaderControls(_ p: StudioPalette) -> some View {
        HStack(spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                TextField("Search events", text: $searchText)
                    .textFieldStyle(.plain)
                    .frame(minWidth: 110, idealWidth: 165, maxWidth: 220)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 5)
            .background(Color(studioHex: p.bgPanel), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))

            Button {
                showCreateSheet = true
            } label: {
                Label("New Event", systemImage: "plus")
            }
            .studioButton(p, variant: .secondary, compact: true)
            .fixedSize()
        }
    }

    private func eventPosterTile(_ ev: EventRecord, previewHeight: CGFloat, p: StudioPalette) -> some View {
        let isSelected = selectedEvent?.id == ev.id
        let stats = state.eventStats[ev.id] ?? (frames: 0, sessions: 0)
        let frameCount = stats.frames
        let sessionCount = stats.sessions

        return Button {
            // Instant 0ms single-click selection; second click within 0.35s opens event without delaying single-clicks.
            let now = Date()
            if let last = lastTapInfo, last.id == ev.id, now.timeIntervalSince(last.at) <= 0.35 {
                lastTapInfo = nil
                state.requestSelectEvent(id: ev.id, openTab: .capture)
            } else {
                lastTapInfo = (ev.id, now)
                state.requestSelectEvent(id: ev.id)
            }
        } label: {
            VStack(alignment: .leading, spacing: 8) {
                ZStack {
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .fill(Color(studioHex: p.bgPanel))

                    if let thumb = eventPreviews[ev.id] {
                        Image(nsImage: thumb)
                            .resizable()
                            .aspectRatio(contentMode: .fit)
                            .padding(12)
                            .shadow(color: .black.opacity(p.isDark ? 0.45 : 0.14), radius: 8, y: 4)
                    } else {
                        VStack(spacing: 6) {
                            Image(systemName: "rectangle.portrait.on.rectangle.portrait")
                                .font(.title2)
                                .foregroundStyle(.tertiary)
                            Text(frameCount > 0 ? "Loading preview…" : "No frame yet")
                                .font(.caption2)
                                .foregroundStyle(.tertiary)
                        }
                    }
                }
                .frame(height: previewHeight)
                .overlay(
                    RoundedRectangle(cornerRadius: 10, style: .continuous)
                        .stroke(isSelected ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: isSelected ? 2 : 1)
                )

                VStack(alignment: .leading, spacing: 2) {
                    Text(ev.name)
                        .font(.callout.weight(isSelected ? .semibold : .medium))
                        .foregroundStyle(.primary)
                        .lineLimit(1)

                    Text("\(frameCount) \(frameCount == 1 ? "frame" : "frames") · \(sessionCount) \(sessionCount == 1 ? "session" : "sessions")")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
                .padding(.horizontal, 2)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            Button("Open Booth") { state.requestSelectEvent(id: ev.id, openTab: .capture) }
            Button("Edit Frames") { state.requestSelectEvent(id: ev.id, openTab: .frames) }
            Button("Modify Event") { state.requestSelectEvent(id: ev.id, openTab: .events) }
            Divider()
            Button("Duplicate Event") {
                if let copy = try? state.store.duplicateEvent(ev) {
                    state.reloadLibraryAsync()
                    state.requestSelectEvent(id: copy.id)
                }
            }
            Button("Delete Event", role: .destructive) {
                pendingDeleteEvent = ev
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }

    private func inspectorPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            if let ev = selectedEvent {
                let stats = state.eventStats[ev.id] ?? (frames: 0, sessions: 0)
                let frameCount = stats.frames
                let sessionCount = stats.sessions

                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        ZStack {
                            RoundedRectangle(cornerRadius: 10, style: .continuous)
                                .fill(Color(studioHex: p.bgCanvas))
                            if let thumb = eventPreviews[ev.id] {
                                Image(nsImage: thumb)
                                    .resizable()
                                    .aspectRatio(contentMode: .fit)
                                    .padding(14)
                                    .shadow(color: .black.opacity(p.isDark ? 0.5 : 0.16), radius: 12, y: 6)
                            } else {
                                VStack(spacing: 8) {
                                    Image(systemName: "photo.on.rectangle.angled")
                                        .font(.title)
                                        .foregroundStyle(.tertiary)
                                    Text("Add a frame in Frames to preview")
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                }
                            }
                        }
                        .frame(height: 220)

                        VStack(alignment: .leading, spacing: 4) {
                            Text(ev.name)
                                .font(.title3.weight(.semibold))
                            if !ev.branding.title.isEmpty && ev.branding.title != ev.name {
                                Text(ev.branding.title)
                                    .font(.callout)
                                    .foregroundStyle(.secondary)
                            }
                        }

                        Button {
                            state.enterEvent(ev, openTab: .capture)
                        } label: {
                            Label("Open Booth", systemImage: "camera.fill")
                        }
                        .studioButton(p, variant: .primary, compact: false, fullWidth: true)

                        HStack(spacing: 8) {
                            Button("Edit Frames") {
                                state.enterEvent(ev, openTab: .frames)
                            }
                            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)

                            Button("Modify Event") {
                                state.enterEvent(ev, openTab: .events)
                            }
                            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                        }

                        Divider()

                        VStack(alignment: .leading, spacing: 8) {
                            inspectorRow("Frames", value: "\(frameCount)")
                            inspectorRow("Sessions", value: "\(sessionCount)")
                            inspectorRow("Countdown", value: "\(ev.settings.countdown)s")
                            inspectorRow("Share QR", value: ev.settings.shareEnabled ? "Enabled" : "Off")
                            inspectorRow("Updated", value: String(ev.updatedAt.prefix(10)))
                        }

                        Divider()

                        HStack(spacing: 8) {
                            Button("Duplicate") {
                                if let copy = try? state.store.duplicateEvent(ev) {
                                    state.reloadLibraryAsync()
                                    state.selectedEventID = copy.id
                                }
                            }
                            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)

                            Button("Delete") {
                                pendingDeleteEvent = ev
                            }
                            .studioButton(p, variant: .destructive, compact: true, fullWidth: true)
                        }
                    }
                    .padding(16)
                }
            } else {
                ContentUnavailableView(
                    "No Event Selected",
                    systemImage: "sidebar.right",
                    description: Text("Select an event on the left to inspect its frames and settings.")
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .background(Color(studioHex: p.bgPanel))
    }

    private func inspectorRow(_ label: String, value: String) -> some View {
        HStack {
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
            Spacer()
            Text(value)
                .font(.caption.weight(.medium).monospacedDigit())
                .foregroundStyle(.primary)
        }
    }

    private func loadPreviewsAsync() async {
        let eventsCopy = state.events
        let storeCopy = state.store
        for ev in eventsCopy {
            if Task.isCancelled { return }
            let eventID = ev.id
            let cg = await Task.detached(priority: .utility) {
                guard let first = storeCopy.listTemplates(forEventID: eventID).first,
                      let doc = try? LayoutDocument.load(from: first.url) else {
                    return nil as CGImage?
                }
                return CollageRenderer.renderCGImage(document: doc, photoJPEGs: [], scale: 0.22)
            }.value
            if Task.isCancelled { return }
            if let cg {
                eventPreviews[eventID] = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
            }
        }
    }
}

struct CreateEventSheet: View {
    @Environment(StudioAppState.self) private var state
    @Environment(\.dismiss) private var dismiss

    @State private var name: String = ""
    @State private var guestTitle: String = ""
    @State private var subtitle: String = ""
    @State private var accentColor: Color = Color(studioHex: "#D9462F")
    @State private var countdown: Int = 5
    @State private var starterPreset: EventStarterPreset = .strip2x6ThreeShot
    @State private var openDestination: StudioTab = .frames
    @State private var isCreating: Bool = false

    var body: some View {
        let p = state.palette
        let shots = starterPreset.shotCount
        let estSeconds = shots > 0 ? EventSettings(countdown: countdown).estimatedSessionDurationSeconds(shotCount: shots) : 0
        NavigationStack {
            Form {
                Section("Event Info") {
                    TextField("Event Name", text: $name)
                    TextField("Guest Display Title", text: $guestTitle)
                    TextField("Guest Prompt / Subtitle", text: $subtitle)
                    ColorPicker("Event Accent Color", selection: $accentColor, supportsOpacity: false)
                    Stepper("Countdown Timer: \(countdown) sec", value: $countdown, in: 1...15)
                }

                Section("Starting Frame & Readiness") {
                    Picker("Starter Frame", selection: $starterPreset) {
                        ForEach(EventStarterPreset.allCases) { preset in
                            Text(preset.rawValue).tag(preset)
                        }
                    }
                    Picker("Open Directly Into", selection: $openDestination) {
                        Text("Frame Editor").tag(StudioTab.frames)
                        Text("Capture Booth").tag(StudioTab.capture)
                        Text("Event Settings").tag(StudioTab.events)
                    }

                    VStack(alignment: .leading, spacing: 4) {
                        Text("Booth Readiness Preview")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)
                        Text(shots > 0
                             ? "\(shots) \(shots == 1 ? "shot" : "shots") · \(countdown)s countdown (~\(estSeconds)s per guest)"
                             : "Empty event · add or import a frame before capturing")
                            .font(.caption2.monospacedDigit())
                        Text(shots >= 2
                             ? "Animated GIF: ready (\(shots) shots)"
                             : "Animated GIF: requires 2+ photo shots")
                            .font(.caption2)
                            .foregroundStyle(shots >= 2 ? Color(studioHex: p.success) : Color(studioHex: p.warning))
                        Text(state.isDriveConfigured
                             ? "Guest QR & Drive: account ready (assign a Drive folder in Sharing)"
                             : "Guest QR & Drive: local-only mode until Google Drive is signed in")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    .padding(8)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                }
            }
            .formStyle(.grouped)
            .navigationTitle("New Event")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                        .disabled(isCreating)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(isCreating ? "Creating…" : "Create Event") {
                        isCreating = true
                        let hex = accentColor.toStudioHex() ?? state.palette.accent
                        Task {
                            let created = await state.createEventWithStarter(
                                name: name,
                                guestTitle: guestTitle,
                                subtitle: subtitle,
                                accentHex: hex,
                                countdown: countdown,
                                starterPreset: starterPreset,
                                openTab: openDestination
                            )
                            isCreating = false
                            if created != nil {
                                dismiss()
                            }
                        }
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(isCreating)
                }
            }
        }
        .frame(minWidth: 440, minHeight: 360)
        .onAppear {
            accentColor = Color(studioHex: state.palette.accent)
        }
    }
}
