import AppKit
import InfiBoothCore
import SwiftUI

// MARK: - Capture Workspace
struct CaptureWorkspaceView: View {
    @EnvironmentObject var state: StudioAppState

    var body: some View {
        let p = state.palette
        VStack(spacing: 0) {
            // Inline context strip
            HStack(spacing: 12) {
                HStack(spacing: 6) {
                    Text("Event").font(.system(size: 11.5)).foregroundColor(Color(studioHex: p.text3))
                    Picker("", selection: $state.selectedEventID) {
                        ForEach(state.events) { ev in
                            Text(ev.name).tag(Optional(ev.id))
                        }
                    }
                    .labelsHidden()
                    .frame(maxWidth: 200)
                }

                HStack(spacing: 6) {
                    Text("Frame").font(.system(size: 11.5)).foregroundColor(Color(studioHex: p.text3))
                    Menu(state.editor.document.name) {
                        ForEach(state.templates, id: \.filename) { t in
                            Button(t.name) { state.loadTemplate(url: t.url) }
                        }
                    }
                    .menuStyle(.borderlessButton)
                }

                Toggle("Auto sequence", isOn: $state.captureModeAutomatic)
                    .toggleStyle(.switch)
                    .controlSize(.mini)
                    .font(.system(size: 11.5))

                Spacer()
                Text("Space: Capture  ·  R: Retake")
                    .font(.system(size: 10.5, design: .monospaced))
                    .foregroundColor(Color(studioHex: p.text3))
            }
            .padding(.horizontal, 14)
            .frame(height: 40)
            .background(Color(studioHex: p.bgChrome))
            Divider().overlay(Color(studioHex: p.border))

            HSplitView {
                if state.panelsSwapped {
                    sessionRail(p).frame(minWidth: 280, idealWidth: 320, maxWidth: 400)
                    monitorPane(p).frame(minWidth: 500)
                } else {
                    monitorPane(p).frame(minWidth: 500)
                    sessionRail(p).frame(minWidth: 280, idealWidth: 320, maxWidth: 400)
                }
            }
        }
    }

    private func monitorPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            ZStack {
                Color(red: 0.07, green: 0.08, blue: 0.09)
                if let img = state.camera.previewImage {
                    Image(nsImage: img).resizable().aspectRatio(contentMode: .fit)
                } else {
                    VStack(spacing: 10) {
                        Image(systemName: "camera.aperture")
                            .font(.system(size: 38))
                            .foregroundColor(.white.opacity(0.28))
                        Text("Camera unavailable")
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundColor(.white.opacity(0.85))
                        Text(state.camera.status.message)
                            .font(.system(size: 12))
                            .foregroundColor(.white.opacity(0.55))
                            .multilineTextAlignment(.center)
                            .frame(maxWidth: 420)
                        Button("Open Camera Setup") { state.activeTab = .camera }
                            .buttonStyle(.plain)
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundColor(.white)
                            .padding(.horizontal, 12).padding(.vertical, 6)
                            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 7))
                    }
                }

                // Liquid Glass live telemetry pill
                VStack {
                    HStack {
                        HStack(spacing: 6) {
                            Circle()
                                .fill(Color(studioHex: state.camera.status.available ? p.success : p.error))
                                .frame(width: 7, height: 7)
                            Text(state.camera.status.available ? "LIVE · \(state.camera.status.model)" : "No signal")
                                .font(.system(size: 11.5, weight: .medium))
                                .foregroundColor(.white)
                        }
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 8))
                        Spacer()
                    }
                    .padding(12)
                    Spacer()
                }

                if let count = state.countdownValue {
                    ZStack {
                        Color.black.opacity(0.45)
                        Text("\(count)")
                            .font(.system(size: 86, weight: .bold, design: .rounded))
                            .foregroundColor(.white)
                    }
                }
            }

            // Filmstrip
            Divider().overlay(Color(studioHex: p.border))
            HStack(spacing: 10) {
                let total = max(1, state.editor.document.captureCount)
                ForEach(0..<total, id: \.self) { idx in
                    VStack(spacing: 4) {
                        if idx < state.capturedPhotos.count {
                            Image(nsImage: state.capturedPhotos[idx])
                                .resizable().aspectRatio(contentMode: .fill)
                                .frame(width: 96, height: 60).clipped()
                                .cornerRadius(5)
                        } else {
                            RoundedRectangle(cornerRadius: 5)
                                .fill(Color(studioHex: p.bgRaised))
                                .frame(width: 96, height: 60)
                                .overlay(Text(String(format: "%02d", idx + 1)).font(.system(size: 14, weight: .semibold, design: .monospaced)).foregroundColor(Color(studioHex: p.text3)))
                        }
                        Text("Photo \(idx + 1)")
                            .font(.system(size: 10.5))
                            .foregroundColor(Color(studioHex: p.text2))
                    }
                }
                Spacer()
            }
            .padding(.horizontal, 14)
            .frame(height: 102)
            .background(Color(studioHex: p.bgPanel))
        }
    }

    private func sessionRail(_ p: StudioPalette) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Current session").font(.system(size: 13.5, weight: .semibold))
                Spacer()
                Text("\(state.capturedPhotos.count) / \(max(1, state.editor.document.captureCount))")
                    .font(.system(size: 11.5, design: .monospaced))
                    .foregroundColor(Color(studioHex: p.text2))
            }

            ZStack {
                RoundedRectangle(cornerRadius: 8).fill(Color(studioHex: p.bgCanvas))
                if let proof = state.lastProofImage ?? CollageRenderer.render(document: state.editor.document, photos: state.capturedPhotos, scale: 0.3) {
                    Image(nsImage: proof)
                        .resizable().aspectRatio(contentMode: .fit)
                        .padding(12)
                        .shadow(color: .black.opacity(0.15), radius: 10, y: 4)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            Button {
                state.startCaptureSequence()
            } label: {
                Text(state.countdownValue != nil ? "Capturing..." : "Start sequence")
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundColor(Color(studioHex: p.accentForegroundHex))
                    .frame(maxWidth: .infinity)
                    .frame(height: 42)
                    .background(RoundedRectangle(cornerRadius: 8).fill(Color(studioHex: p.accent)))
            }
            .buttonStyle(.plain)
            .disabled(!state.camera.status.available || state.countdownValue != nil)
            .opacity(state.camera.status.available ? 1.0 : 0.48)

            Button {
                if !state.capturedPhotos.isEmpty { state.capturedPhotos.removeLast() }
            } label: {
                Text("Retake last photo")
                    .font(.system(size: 12.5, weight: .medium))
                    .foregroundColor(Color(studioHex: state.capturedPhotos.isEmpty ? p.text3 : p.text))
                    .frame(maxWidth: .infinity)
                    .frame(height: 34)
                    .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.bgRaised)))
            }
            .buttonStyle(.plain)
            .disabled(state.capturedPhotos.isEmpty)

            Button("Clear session") {
                state.capturedPhotos.removeAll()
                state.lastProofImage = nil
            }
            .buttonStyle(.plain)
            .font(.system(size: 12))
            .foregroundColor(Color(studioHex: p.text2))
            .frame(maxWidth: .infinity)
        }
        .padding(14)
        .background(Color(studioHex: p.bgPanel))
    }
}

// MARK: - Events Workspace
struct EventsWorkspaceView: View {
    @EnvironmentObject var state: StudioAppState
    @State private var newEventName: String = ""

    var body: some View {
        let p = state.palette
        HSplitView {
            VStack(spacing: 0) {
                HStack {
                    Text("Your Events").font(.system(size: 12.5, weight: .semibold))
                    Spacer()
                    Button {
                        let ev = EventRecord(name: "New Event \(state.events.count + 1)")
                        try? state.store.saveEvent(ev)
                        state.reloadLibrary()
                        state.selectedEventID = ev.id
                    } label: {
                        Image(systemName: "plus")
                            .frame(width: 24, height: 24)
                            .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
                    }
                    .buttonStyle(.plain).help("Create New Event")
                }
                .padding(.horizontal, 12).frame(height: 38).background(Color(studioHex: p.bgChrome))
                Divider().overlay(Color(studioHex: p.border))

                List(state.events) { ev in
                    let sel = state.selectedEventID == ev.id
                    VStack(alignment: .leading, spacing: 2) {
                        Text(ev.name).font(.system(size: 12.5, weight: sel ? .semibold : .medium))
                        Text("Updated \(ev.updatedAt.prefix(10))").font(.system(size: 11)).foregroundColor(Color(studioHex: p.text3))
                    }
                    .padding(8)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(RoundedRectangle(cornerRadius: 7).fill(sel ? Color(studioHex: p.selected) : .clear))
                    .contentShape(Rectangle())
                    .onTapGesture { state.selectedEventID = ev.id }
                    .listRowBackground(Color.clear).listRowSeparator(.hidden)
                }
                .listStyle(.plain).scrollContentBackground(.hidden)
            }
            .frame(minWidth: 230, idealWidth: 260, maxWidth: 340)
            .background(Color(studioHex: p.bgPanel))

            if let idx = state.events.firstIndex(where: { $0.id == state.selectedEventID }) {
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        Text(state.events[idx].name)
                            .font(.system(size: 20, weight: .bold))
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Event name").font(.system(size: 12, weight: .semibold)).foregroundColor(Color(studioHex: p.text2))
                            TextField("Event name", text: $state.events[idx].name)
                                .textFieldStyle(.plain)
                                .padding(9)
                                .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.bgRaised)))
                        }
                        HStack(spacing: 12) {
                            Stepper("Countdown: \(state.events[idx].settings.countdown)s",
                                    value: $state.events[idx].settings.countdown, in: 1...15)
                            Toggle("Share QR enabled", isOn: $state.events[idx].settings.shareEnabled)
                        }
                        HStack(spacing: 10) {
                            Button("Save changes") {
                                try? state.store.saveEvent(state.events[idx])
                                state.statusMessage = "Saved event \(state.events[idx].name)"
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 12.5, weight: .semibold))
                            .foregroundColor(Color(studioHex: p.accentForegroundHex))
                            .padding(.horizontal, 14).padding(.vertical, 8)
                            .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.accent)))

                            Button("Open in Capture") { state.activeTab = .capture }
                                .buttonStyle(.plain)
                                .font(.system(size: 12.5, weight: .medium))
                                .padding(.horizontal, 14).padding(.vertical, 8)
                                .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.bgRaised)))
                        }
                    }
                    .padding(24)
                    .frame(maxWidth: 620, alignment: .leading)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
                .background(Color(studioHex: p.bgApp))
            } else {
                Text("Select or create an event.").foregroundColor(Color(studioHex: p.text3))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }
}

// MARK: - Sessions Workspace (Read-Only Archive)
struct SessionsWorkspaceView: View {
    @EnvironmentObject var state: StudioAppState
    @State private var showQR: Bool = false

    var body: some View {
        let p = state.palette
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Text("Event").font(.system(size: 12)).foregroundColor(Color(studioHex: p.text3))
                Picker("", selection: $state.sessionsEventFilterID) {
                    Text("All events").tag(Optional<String>.none)
                    ForEach(state.events) { ev in Text(ev.name).tag(Optional(ev.id)) }
                }
                .labelsHidden()
                .frame(maxWidth: 220)
                .onChange(of: state.sessionsEventFilterID) { _, _ in state.refreshSessions() }

                Text("\(state.sessions.count) sessions (read-only)")
                    .font(.system(size: 11.5))
                    .foregroundColor(Color(studioHex: p.text3))
                Spacer()
                Button { state.refreshSessions() } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                        .font(.system(size: 12))
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
                }
                .buttonStyle(.plain)
            }
            .padding(.horizontal, 14).frame(height: 40).background(Color(studioHex: p.bgChrome))
            Divider().overlay(Color(studioHex: p.border))

            HSplitView {
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 165), spacing: 12)], spacing: 12) {
                        ForEach(state.sessions) { sess in
                            let sel = state.selectedSessionID == sess.id
                            VStack(alignment: .leading, spacing: 6) {
                                ZStack {
                                    RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised))
                                    if let url = sess.previewImageURL, let img = NSImage(contentsOf: url) {
                                        Image(nsImage: img).resizable().aspectRatio(contentMode: .fill)
                                            .frame(height: 120).clipped().cornerRadius(6)
                                    } else {
                                        Image(systemName: "photo").foregroundColor(Color(studioHex: p.text3))
                                    }
                                }
                                .frame(height: 120)
                                Text("Session \(sess.id.prefix(8).uppercased())")
                                    .font(.system(size: 12, weight: .semibold))
                                Text("\(sess.createdAt.prefix(10)) · \(sess.status.capitalized)")
                                    .font(.system(size: 10.5)).foregroundColor(Color(studioHex: p.text3))
                            }
                            .padding(8)
                            .background(RoundedRectangle(cornerRadius: 8).fill(Color(studioHex: p.bgPanel)))
                            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color(studioHex: sel ? p.accent : p.border), lineWidth: sel ? 1.5 : 1))
                            .onTapGesture { state.selectedSessionID = sess.id }
                        }
                    }
                    .padding(16)
                }
                .background(Color(studioHex: p.bgCanvas))
                .frame(minWidth: 420)

                if let sess = state.sessions.first(where: { $0.id == state.selectedSessionID }) {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("Session \(sess.id.prefix(8).uppercased())")
                            .font(.system(size: 15, weight: .semibold))
                        Text("\(sess.eventName) · \(sess.captureCount) photos")
                            .font(.system(size: 11.5)).foregroundColor(Color(studioHex: p.text2))
                        ZStack {
                            RoundedRectangle(cornerRadius: 8).fill(Color(studioHex: p.bgCanvas))
                            if let url = sess.previewImageURL, let img = NSImage(contentsOf: url) {
                                Image(nsImage: img).resizable().aspectRatio(contentMode: .fit).padding(12)
                            }
                        }
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        HStack(spacing: 8) {
                            Button("Show in Finder") {
                                NSWorkspace.shared.activateFileViewerSelecting([sess.previewImageURL ?? sess.directory])
                            }
                            .buttonStyle(.plain)
                            .font(.system(size: 12, weight: .semibold))
                            .foregroundColor(Color(studioHex: p.accentForegroundHex))
                            .frame(maxWidth: .infinity).padding(.vertical, 8)
                            .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.accent)))

                            if let shareURL = sess.shareURL, !shareURL.isEmpty {
                                Button("Show QR") { showQR.toggle() }
                                    .buttonStyle(.plain)
                                    .font(.system(size: 12, weight: .medium))
                                    .frame(maxWidth: .infinity).padding(.vertical, 8)
                                    .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.bgRaised)))
                                    .popover(isPresented: $showQR) {
                                        VStack(spacing: 10) {
                                            if let qr = CollageRenderer.qrCodeImage(for: shareURL, size: 200) {
                                                Image(nsImage: qr).interpolation(.none).resizable().frame(width: 200, height: 200)
                                            }
                                            Text(shareURL).font(.system(size: 10.5, design: .monospaced)).lineLimit(2)
                                        }
                                        .padding(16)
                                    }
                            }
                        }
                    }
                    .padding(14)
                    .frame(minWidth: 280, idealWidth: 320, maxWidth: 400)
                    .background(Color(studioHex: p.bgPanel))
                }
            }
        }
    }
}

// MARK: - Camera Workspace
struct CameraWorkspaceView: View {
    @EnvironmentObject var state: StudioAppState

    var body: some View {
        let p = state.palette
        HSplitView {
            ZStack {
                Color(red: 0.07, green: 0.08, blue: 0.09)
                if let img = state.camera.previewImage {
                    Image(nsImage: img).resizable().aspectRatio(contentMode: .fit)
                } else {
                    VStack(spacing: 8) {
                        Image(systemName: "camera.metering.unknown").font(.system(size: 36)).foregroundColor(.white.opacity(0.3))
                        Text(state.camera.status.available ? "Camera Ready" : "Camera Unavailable")
                            .font(.system(size: 15, weight: .semibold)).foregroundColor(.white)
                        Text(state.camera.status.message)
                            .font(.system(size: 12)).foregroundColor(.white.opacity(0.6))
                            .multilineTextAlignment(.center).frame(maxWidth: 400)
                    }
                }
            }
            .frame(minWidth: 420)

            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Text("Camera Connection").font(.system(size: 15, weight: .semibold))
                    ForEach(CameraBackendMode.allCases) { mode in
                        let active = state.cameraBackend == mode
                        Button {
                            state.setCameraBackend(mode)
                        } label: {
                            VStack(alignment: .leading, spacing: 4) {
                                Text(mode.title)
                                    .font(.system(size: 12.5, weight: .semibold))
                                    .foregroundColor(Color(studioHex: p.text))
                                Text(mode.explanation)
                                    .font(.system(size: 11.5))
                                    .foregroundColor(Color(studioHex: p.text2))
                                    .fixedSize(horizontal: false, vertical: true)
                            }
                            .padding(11)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(RoundedRectangle(cornerRadius: 8).fill(Color(studioHex: active ? p.selected : p.bgRaised)))
                            .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color(studioHex: active ? p.accent : p.border), lineWidth: active ? 1.5 : 1))
                        }
                        .buttonStyle(.plain)
                    }

                    Button("Retry Connection") {
                        state.camera.connect(backend: state.cameraBackend)
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 12.5, weight: .semibold))
                    .foregroundColor(Color(studioHex: p.accentForegroundHex))
                    .frame(maxWidth: .infinity).padding(.vertical, 9)
                    .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.accent)))
                }
                .padding(16)
            }
            .frame(minWidth: 300, idealWidth: 350, maxWidth: 420)
            .background(Color(studioHex: p.bgPanel))
        }
    }
}
