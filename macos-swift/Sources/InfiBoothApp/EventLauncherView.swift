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

    var body: some View {
        let p = state.palette
        VStack(spacing: 0) {
            // Responsive Welcome & Action Header
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .center, spacing: 14) {
                    launcherTitleBlock
                    Spacer(minLength: 12)
                    launcherControlsBlock(p)
                }
                VStack(alignment: .leading, spacing: 10) {
                    launcherTitleBlock
                    launcherControlsBlock(p)
                }
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 14)
            .background(Color(studioHex: p.bgChrome))

            Divider()

            // Event Cards Grid
            if filteredEvents.isEmpty {
                ContentUnavailableView {
                    Label(searchText.isEmpty ? "No Events Yet" : "No Matching Events", systemImage: "sparkles.rectangle.stack")
                } description: {
                    Text(searchText.isEmpty
                         ? "Create your first event to set up its own custom frames, guest branding, and photo sessions."
                         : "Try a different search term or create a new event.")
                } actions: {
                    Button {
                        showCreateSheet = true
                    } label: {
                        Label("Create Your First Event", systemImage: "plus")
                    }
                    .buttonStyle(.borderedProminent)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 250), spacing: 14)], spacing: 14) {
                        ForEach(filteredEvents) { ev in
                            eventCard(ev, p: p)
                        }
                    }
                    .padding(20)
                }
            }
        }
        .background(Color(studioHex: p.bgApp))
        .onAppear { loadPreviews() }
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

    private var launcherTitleBlock: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text("Welcome to \(state.studioName.isEmpty ? "InfiBooth" : state.studioName)")
                .font(.title2.weight(.bold))
                .lineLimit(1)
            Text("Select an event to launch the booth, modify its settings, or create a new event.")
                .font(.callout)
                .foregroundStyle(.secondary)
        }
    }

    private func launcherControlsBlock(_ p: StudioPalette) -> some View {
        HStack(spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "magnifyingglass")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                TextField("Search events…", text: $searchText)
                    .textFieldStyle(.plain)
                    .frame(minWidth: 120, idealWidth: 170, maxWidth: 220)
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 6)
            .background(Color(studioHex: p.bgPanel), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))

            Button {
                showCreateSheet = true
            } label: {
                Label("New Event", systemImage: "plus")
            }
            .buttonStyle(.borderedProminent)
            .fixedSize()
        }
    }

    private func eventCard(_ ev: EventRecord, p: StudioPalette) -> some View {
        let frameCount = state.store.listTemplates(forEventID: ev.id).count
        let sessionCount = state.store.listSessions(eventID: ev.id, limit: 500).count

        return VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                // Mini strip preview or accent emblem
                ZStack {
                    RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .fill(Color(studioHex: p.bgCanvas))
                    if let thumb = eventPreviews[ev.id] {
                        Image(nsImage: thumb)
                            .resizable()
                            .aspectRatio(contentMode: .fit)
                            .padding(5)
                    } else {
                        Image(systemName: "photo.on.rectangle.angled")
                            .font(.title3)
                            .foregroundStyle(Color(studioHex: ev.branding.accentColor))
                            .accessibilityHidden(true)
                    }
                }
                .frame(width: 64, height: 84)

                VStack(alignment: .leading, spacing: 4) {
                    HStack(spacing: 6) {
                        Circle()
                            .fill(Color(studioHex: ev.branding.accentColor))
                            .frame(width: 8, height: 8)
                            .accessibilityHidden(true)
                        Text(ev.name)
                            .font(.headline)
                            .lineLimit(1)
                    }

                    if !ev.branding.title.isEmpty && ev.branding.title != ev.name {
                        Text(ev.branding.title)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    }

                    Text("\(frameCount) \(frameCount == 1 ? "frame" : "frames") · \(sessionCount) \(sessionCount == 1 ? "session" : "sessions")")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)

                    Text("Updated \(ev.updatedAt.prefix(10))")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.tertiary)
                }

                Spacer(minLength: 0)

                Menu {
                    Button("Modify Event") {
                        state.enterEvent(ev, openTab: .events)
                    }
                    Button("Edit Event Frames") {
                        state.enterEvent(ev, openTab: .frames)
                    }
                    Button("Duplicate Event") {
                        if let copy = try? state.store.duplicateEvent(ev) {
                            state.reloadLibrary()
                            state.selectedEventID = copy.id
                        }
                    }
                    Divider()
                    Button("Delete Event", role: .destructive) {
                        pendingDeleteEvent = ev
                    }
                } label: {
                    Image(systemName: "ellipsis.circle")
                        .font(.body)
                        .foregroundStyle(.secondary)
                }
                .menuStyle(.borderlessButton)
                .fixedSize()
                .accessibilityLabel("More actions for \(ev.name)")
            }

            Divider()

            HStack(spacing: 8) {
                Button {
                    state.enterEvent(ev, openTab: .capture)
                } label: {
                    Label("Open Booth", systemImage: "camera.fill")
                        .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.small)

                Button {
                    state.enterEvent(ev, openTab: .frames)
                } label: {
                    Text("Frames")
                }
                .buttonStyle(.bordered)
                .controlSize(.small)

                Button {
                    state.enterEvent(ev, openTab: .events)
                } label: {
                    Text("Modify")
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
            }
        }
        .padding(14)
        .background(Color(studioHex: p.bgPanel), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Color(studioHex: p.border), lineWidth: 1)
        )
    }

    private func loadPreviews() {
        for ev in state.events {
            if eventPreviews[ev.id] != nil { continue }
            if let first = state.store.listTemplates(forEventID: ev.id).first,
               let doc = try? LayoutDocument.load(from: first.url),
               let img = CollageRenderer.render(document: doc, photos: [], scale: 0.14) {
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
                    TextField("Event Name (e.g. Sarah & Mike Wedding)", text: $name)
                    TextField("Guest Display Title (optional)", text: $guestTitle)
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
                        Text("Frame Editor (Design Strip)").tag(StudioTab.frames)
                        Text("Capture Booth").tag(StudioTab.capture)
                        Text("Event Settings").tag(StudioTab.events)
                    }
                }
            }
            .formStyle(.grouped)
            .navigationTitle("Create New Event")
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
                                subtitle: "Tap to start your session",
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
        .frame(minWidth: 460, minHeight: 380)
        .onAppear {
            accentColor = Color(studioHex: state.palette.accent)
        }
    }
}
