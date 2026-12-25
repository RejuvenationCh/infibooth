import AppKit
import InfiBoothCore
import SwiftUI

struct EventLauncherView: View {
    @EnvironmentObject var state: StudioAppState
    @State private var searchText: String = ""
    @State private var showCreateSheet: Bool = false
    @State private var pendingDeleteEvent: EventRecord?
    @State private var eventPreviews: [String: NSImage] = [:]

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
        let p = state.palette
        let tileMinWidth = round(170 * state.browserZoom)
        let previewHeight = round(165 * state.browserZoom)

        HSplitView {
            // Left / Main Event Browser (Poster Grid + Bottom Zoom Bar)
            VStack(spacing: 0) {
                // Quiet Studio Header Bar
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
                        Label(searchText.isEmpty ? "No Events Yet" : "No Matching Events", systemImage: "photo.stack")
                    } description: {
                        Text(searchText.isEmpty
                             ? "Create an event to organize its frames, guest branding, and photo sessions."
                             : "No events match \"\(searchText)\".")
                    } actions: {
                        Button {
                            showCreateSheet = true
                        } label: {
                            Label("New Event", systemImage: "plus")
                        }
                        .buttonStyle(.borderedProminent)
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

                // Native macOS Bottom Status + Zoom Slider (Finder / Photos style)
                HStack(spacing: 10) {
                    Text("\(filteredEvents.count) \(filteredEvents.count == 1 ? "event" : "events")  ·  Double-click an event to open")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)

                    Spacer()

                    HStack(spacing: 6) {
                        Button { state.zoomOut() } label: {
                            Image(systemName: "minus.magnifyingglass")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                        .help("Zoom Out (⌘-)")

                        Slider(value: $state.browserZoom, in: 0.7...1.8)
                            .controlSize(.mini)
                            .frame(width: 96)

                        Button { state.zoomIn() } label: {
                            Image(systemName: "plus.magnifyingglass")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                        .help("Zoom In (⌘+)")

                        Button("\(Int(round(state.browserZoom * 100)))%") {
                            state.resetZoom()
                        }
                        .buttonStyle(.plain)
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                        .frame(minWidth: 36, alignment: .trailing)
                        .help("Reset Zoom (⌘0)")
                    }
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                .background(Color(studioHex: p.bgPanel))
            }
            .frame(minWidth: 320, maxWidth: .infinity)

            // Right Selected Event Inspector (eliminates dead space & repeated CTAs)
            inspectorPane(p)
                .frame(minWidth: 235, idealWidth: 295, maxWidth: 370)
        }
        .onAppear {
            if state.selectedEventID == nil {
                state.selectedEventID = state.events.first?.id
            }
            loadPreviews()
        }
        .onChange(of: state.events.count) { _, _ in loadPreviews() }
        .sheet(isPresented: $showCreateSheet) {
            CreateEventSheet()
                .environmentObject(state)
        }
        .alert("Delete Event?", isPresented: Binding(
            get: { pendingDeleteEvent != nil },
            set: { if !$0 { pendingDeleteEvent = nil } }
        )) {
            Button("Cancel", role: .cancel) { pendingDeleteEvent = nil }
            Button("Delete", role: .destructive) {
                if let ev = pendingDeleteEvent {
                    try? state.store.deleteEvent(id: ev.id)
                    state.reloadLibrary()
                }
                pendingDeleteEvent = nil
            }
        } message: {
            Text("This permanently deletes \"\(pendingDeleteEvent?.name ?? "")\" and its event-specific frames.")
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
            .buttonStyle(.bordered)
            .controlSize(.small)
            .fixedSize()
        }
    }

    // Clean Poster Tile: visual preview + title + quiet metadata. No repeated CTAs or decorative dots.
    private func eventPosterTile(_ ev: EventRecord, previewHeight: CGFloat, p: StudioPalette) -> some View {
        let isSelected = selectedEvent?.id == ev.id
        let frameCount = state.store.listTemplates(forEventID: ev.id).count
        let sessionCount = state.store.listSessions(eventID: ev.id, limit: 500).count

        return VStack(alignment: .leading, spacing: 8) {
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
                        Text("No frame yet")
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
        .onTapGesture(count: 2) {
            state.enterEvent(ev, openTab: .capture)
        }
        .onTapGesture(count: 1) {
            state.selectedEventID = ev.id
        }
        .contextMenu {
            Button("Open Booth") { state.enterEvent(ev, openTab: .capture) }
            Button("Edit Frames") { state.enterEvent(ev, openTab: .frames) }
            Button("Modify Event") { state.enterEvent(ev, openTab: .events) }
            Divider()
            Button("Duplicate Event") {
                if let copy = try? state.store.duplicateEvent(ev) {
                    state.reloadLibrary()
                    state.selectedEventID = copy.id
                }
            }
            Button("Delete Event", role: .destructive) {
                pendingDeleteEvent = ev
            }
        }
        .accessibilityElement(children: .combine)
    }

    // Selected Event Detail Inspector (single deliberate accent CTA)
    private func inspectorPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            if let ev = selectedEvent {
                let frameCount = state.store.listTemplates(forEventID: ev.id).count
                let sessionCount = state.store.listSessions(eventID: ev.id, limit: 500).count

                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        // Large Strip Preview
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

                        // Primary CTA (the one deliberate focal accent on the screen)
                        Button {
                            state.enterEvent(ev, openTab: .capture)
                        } label: {
                            Label("Open Booth", systemImage: "camera.fill")
                                .frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.borderedProminent)
                        .controlSize(.large)

                        HStack(spacing: 8) {
                            Button {
                                state.enterEvent(ev, openTab: .frames)
                            } label: {
                                Text("Edit Frames").frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.bordered)

                            Button {
                                state.enterEvent(ev, openTab: .events)
                            } label: {
                                Text("Modify Event").frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.bordered)
                        }

                        Divider()

                        // Real Event Metadata
                        VStack(alignment: .leading, spacing: 8) {
                            inspectorRow("Frames", value: "\(frameCount)")
                            inspectorRow("Sessions", value: "\(sessionCount)")
                            inspectorRow("Countdown", value: "\(ev.settings.countdown)s")
                            inspectorRow("Share QR", value: ev.settings.shareEnabled ? "Enabled" : "Off")
                            inspectorRow("Updated", value: String(ev.updatedAt.prefix(10)))
                        }

                        Divider()

                        HStack(spacing: 8) {
                            Button {
                                if let copy = try? state.store.duplicateEvent(ev) {
                                    state.reloadLibrary()
                                    state.selectedEventID = copy.id
                                }
                            } label: {
                                Text("Duplicate").frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.bordered)
                            .controlSize(.small)

                            Button(role: .destructive) {
                                pendingDeleteEvent = ev
                            } label: {
                                Text("Delete").frame(maxWidth: .infinity)
                            }
                            .buttonStyle(.bordered)
                            .controlSize(.small)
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

    private func loadPreviews() {
        for ev in state.events {
            if let first = state.store.listTemplates(forEventID: ev.id).first,
               let doc = try? LayoutDocument.load(from: first.url),
               let img = CollageRenderer.render(document: doc, photos: [], scale: 0.22) {
                eventPreviews[ev.id] = img
            }
        }
    }
}

private struct CreateEventSheet: View {
    @EnvironmentObject var state: StudioAppState
    @Environment(\.dismiss) private var dismiss

    enum StarterPreset: String, CaseIterable, Identifiable {
        case strip2x6 = "2×6 Photo Strip (600×1800)"
        case portrait4x6 = "4×6 Portrait (1200×1800)"
        case landscape4x6 = "4×6 Landscape (1800×1200)"
        case blank = "Start Empty (Import Later)"
        var id: String { rawValue }
    }

    @State private var name: String = ""
    @State private var guestTitle: String = ""
    @State private var accentColor: Color = Color(studioHex: "#D9462F")
    @State private var countdown: Int = 5
    @State private var starterPreset: StarterPreset = .strip2x6
    @State private var openDestination: StudioTab = .frames

    var body: some View {
        NavigationStack {
            Form {
                Section("Event Info") {
                    TextField("Event Name", text: $name)
                    TextField("Guest Display Title", text: $guestTitle)
                    ColorPicker("Event Accent Color", selection: $accentColor, supportsOpacity: false)
                    Stepper("Countdown Timer: \(countdown) sec", value: $countdown, in: 1...15)
                }

                Section("Starting Frame for This Event") {
                    Picker("Starter Frame", selection: $starterPreset) {
                        ForEach(StarterPreset.allCases) { preset in
                            Text(preset.rawValue).tag(preset)
                        }
                    }
                    Picker("Open Directly Into", selection: $openDestination) {
                        Text("Frame Editor").tag(StudioTab.frames)
                        Text("Capture Booth").tag(StudioTab.capture)
                        Text("Event Settings").tag(StudioTab.events)
                    }
                }
            }
            .formStyle(.grouped)
            .navigationTitle("New Event")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Create Event") {
                        let finalName = name.trimmingCharacters(in: .whitespacesAndNewlines)
                        let eventName = finalName.isEmpty ? "New Event \(state.events.count + 1)" : finalName
                        let hex = accentColor.toStudioHex() ?? state.palette.accent
                        let ev = EventRecord(
                            name: eventName,
                            settings: EventSettings(countdown: countdown),
                            branding: EventBranding(
                                title: guestTitle.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? eventName : guestTitle,
                                subtitle: "",
                                accentColor: hex
                            )
                        )
                        try? state.store.saveEvent(ev)
                        state.reloadLibrary()
                        state.enterEvent(ev, openTab: openDestination)

                        switch starterPreset {
                        case .strip2x6:
                            _ = state.createNewTemplate(name: "\(eventName) 2x6 Strip", width: 600, height: 1800)
                        case .portrait4x6:
                            _ = state.createNewTemplate(name: "\(eventName) 4x6 Portrait", width: 1200, height: 1800)
                        case .landscape4x6:
                            _ = state.createNewTemplate(name: "\(eventName) 4x6 Landscape", width: 1800, height: 1200)
                        case .blank:
                            break
                        }
                        dismiss()
                    }
                    .buttonStyle(.borderedProminent)
                }
            }
        }
        .frame(minWidth: 440, minHeight: 360)
        .onAppear {
            accentColor = Color(studioHex: state.palette.accent)
        }
    }
}
