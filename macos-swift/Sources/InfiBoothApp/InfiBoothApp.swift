import AppKit
import InfiBoothCore
import SwiftUI

@main
struct InfiBoothMainApp: App {
    @State private var state = StudioAppState()

    private var isEditingText: Bool {
        NSApp.keyWindow?.firstResponder is NSTextView
    }

    var body: some Scene {
        WindowGroup {
            StudioRootView()
                .environment(state)
                .frame(minWidth: 680, minHeight: 520)
                .tint(Color(studioHex: state.palette.accent))
                .dynamicTypeSize(state.effectiveDynamicTypeSize)
                .controlSize(state.effectiveControlSize)
                .preferredColorScheme(state.palette.isDark ? .dark : .light)
                .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in
                    state.flushPendingPreferences()
                }
        }
        .windowStyle(.hiddenTitleBar)
        .commands {
            CommandGroup(replacing: .appSettings) {
                Button("Settings…") {
                    state.requestGuardedNavigation { state.activeTab = .settings }
                }
                .keyboardShortcut(",", modifiers: .command)
            }
            CommandGroup(replacing: .undoRedo) {
                Button("Undo") {
                    if isEditingText {
                        NSApp.sendAction(Selector(("undo:")), to: nil, from: nil)
                    } else {
                        _ = state.editor.undo()
                    }
                }
                .keyboardShortcut("z", modifiers: .command)

                Button("Redo") {
                    if isEditingText {
                        NSApp.sendAction(Selector(("redo:")), to: nil, from: nil)
                    } else {
                        _ = state.editor.redo()
                    }
                }
                .keyboardShortcut("z", modifiers: [.command, .shift])
            }
            CommandGroup(replacing: .newItem) {
                Button("New Custom Frame…") {
                    if state.hasEnteredEvent {
                        state.activeTab = .frames
                        state.dispatchFrameCommand(.newCustomFrame)
                    }
                }
                .keyboardShortcut("n", modifiers: .command)
                .disabled(!state.hasEnteredEvent)
            }
            CommandGroup(replacing: .saveItem) {
                Button("Save Frame") {
                    state.commitAndSaveCurrentTemplate(asCopy: false)
                }
                .keyboardShortcut("s", modifiers: .command)
                .disabled(!state.hasEnteredEvent)

                Button("Save Frame Copy") {
                    state.commitAndSaveCurrentTemplate(asCopy: true)
                }
                .keyboardShortcut("s", modifiers: [.command, .shift])
                .disabled(!state.hasEnteredEvent)

                Button("Save & Use in Capture") {
                    state.commitAndSaveCurrentTemplate(asCopy: false, switchToCapture: true)
                }
                .keyboardShortcut("s", modifiers: [.command, .option])
                .disabled(!state.hasEnteredEvent)
            }
            CommandGroup(after: .pasteboard) {
                Divider()
                Button("Copy Selected Layers") {
                    if isEditingText {
                        NSApp.sendAction(#selector(NSText.copy(_:)), to: nil, from: nil)
                    } else if state.hasEnteredEvent && state.activeTab == .frames {
                        state.layerClipboard = state.editor.copySelectedLayers()
                    }
                }
                .keyboardShortcut("c", modifiers: [.command, .option])

                Button("Paste Layers") {
                    if state.hasEnteredEvent && state.activeTab == .frames {
                        state.editor.pasteLayers(state.layerClipboard)
                    }
                }
                .keyboardShortcut("v", modifiers: [.command, .option])

                Button("Select All Layers") {
                    if state.hasEnteredEvent && state.activeTab == .frames {
                        state.editor.selectAll()
                    }
                }
                .keyboardShortcut("a", modifiers: [.command, .shift])
            }
            CommandGroup(after: .toolbar) {
                Button("Zoom In") { state.zoomIn() }
                    .keyboardShortcut("=", modifiers: .command)
                Button("Zoom In (+)") { state.zoomIn() }
                    .keyboardShortcut("+", modifiers: .command)
                Button("Zoom Out") { state.zoomOut() }
                    .keyboardShortcut("-", modifiers: .command)
                Button("Actual Size / Fit") { state.resetZoom() }
                    .keyboardShortcut("0", modifiers: .command)
                Divider()
            }
            CommandMenu("Workspace") {
                Button("All Events") {
                    state.requestGuardedNavigation { state.returnToEventLauncher() }
                }
                .keyboardShortcut("e", modifiers: [.command, .shift])
                Divider()
                ForEach(Array(StudioTab.primaryTabs.enumerated()), id: \.element.id) { index, tab in
                    Button(tab.rawValue) {
                        state.requestGuardedNavigation {
                            state.hasEnteredEvent = true
                            state.activeTab = tab
                        }
                    }
                    .keyboardShortcut(KeyEquivalent(Character("\(index + 1)")), modifiers: .command)
                }
                Divider()
                Button("Duplicate Selected Layer") {
                    if !isEditingText && state.hasEnteredEvent && state.activeTab == .frames {
                        state.editor.duplicateSelected()
                    }
                }
                .keyboardShortcut("d", modifiers: .command)
                .disabled(!(state.hasEnteredEvent && state.activeTab == .frames))
                Button("Delete Selected Layer") {
                    if !isEditingText && state.hasEnteredEvent && state.activeTab == .frames {
                        state.editor.deleteSelected()
                    }
                }
                .keyboardShortcut(.delete, modifiers: .command)
                .disabled(!(state.hasEnteredEvent && state.activeTab == .frames))
            }
            CommandMenu("Frame") {
                let inFrames = state.hasEnteredEvent && state.activeTab == .frames
                Button("Import PNG Overlay or Background…") {
                    state.dispatchFrameCommand(.importArtwork)
                }
                .keyboardShortcut("i", modifiers: .command)
                .disabled(!inFrames)

                Button("Auto-Place Photo Slots from Overlay") {
                    state.dispatchFrameCommand(.autoPlaceFromOverlay)
                }
                .keyboardShortcut("p", modifiers: [.command, .shift])
                .disabled(!inFrames)

                Divider()

                Button("Bring Forward") {
                    if !isEditingText, let id = state.editor.selectedIDs.first {
                        state.editor.moveLayer(id: id, delta: 1)
                    }
                }
                .keyboardShortcut("]", modifiers: .command)
                .disabled(!inFrames || state.editor.selectedIDs.isEmpty)

                Button("Send Backward") {
                    if !isEditingText, let id = state.editor.selectedIDs.first {
                        state.editor.moveLayer(id: id, delta: -1)
                    }
                }
                .keyboardShortcut("[", modifiers: .command)
                .disabled(!inFrames || state.editor.selectedIDs.isEmpty)

                Button("Lock / Unlock Selected") {
                    if !isEditingText { state.editor.toggleLockSelected() }
                }
                .keyboardShortcut("l", modifiers: [.command, .shift])
                .disabled(!inFrames || state.editor.selectedIDs.isEmpty)

                Button("Show / Hide Selected") {
                    if !isEditingText { state.editor.toggleVisibilitySelected() }
                }
                .keyboardShortcut("h", modifiers: [.command, .shift])
                .disabled(!inFrames || state.editor.selectedIDs.isEmpty)

                Divider()

                Button("Toggle Center & Safe Guides") {
                    state.dispatchFrameCommand(.toggleGuides)
                }
                .keyboardShortcut(";", modifiers: .command)
                .disabled(!inFrames)

                Button("Toggle Smart Snap") {
                    state.dispatchFrameCommand(.toggleSnap)
                }
                .keyboardShortcut("'", modifiers: .command)
                .disabled(!inFrames)

                Button("Toggle Left Sidebar") {
                    state.dispatchFrameCommand(.toggleLeftSidebar)
                }
                .keyboardShortcut("\\", modifiers: .command)
                .disabled(!inFrames)

                Button("Toggle Right Inspector") {
                    state.dispatchFrameCommand(.toggleRightInspector)
                }
                .keyboardShortcut("\\", modifiers: [.command, .option])
                .disabled(!inFrames)
            }
        }
    }
}

struct StudioRootView: View {
    @Environment(StudioAppState.self) private var state

    var body: some View {
        @Bindable var state = state
        let p = state.palette
        VStack(spacing: 0) {
            unifiedTopNavbar(p)
            Divider()

            Group {
                if state.activeTab == .settings {
                    SettingsWorkspaceView()
                } else if !state.hasEnteredEvent {
                    EventLauncherView()
                } else {
                    switch state.activeTab {
                    case .capture: CaptureWorkspaceView()
                    case .frames: FrameEditorView()
                    case .events: EventsWorkspaceView()
                    case .sessions: SessionsWorkspaceView()
                    case .sharing: SharingWorkspaceView()
                    case .camera: CameraWorkspaceView()
                    case .settings: SettingsWorkspaceView()
                    }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .ignoresSafeArea(.all, edges: .top)
        .background(Color(studioHex: p.bgApp))
        .foregroundStyle(Color(studioHex: p.text))
        .alert("Unsaved Frame Changes", isPresented: $state.showUnsavedFrameAlert) {
            Button("Save & Continue") {
                state.confirmSaveAndContinueNavigation()
            }
            Button("Discard Changes", role: .destructive) {
                state.confirmDiscardAndContinueNavigation()
            }
            Button("Cancel", role: .cancel) {
                state.cancelPendingNavigation()
            }
        } message: {
            Text("Save changes to \"\(state.editor.document.name)\" before leaving the Frame Editor?")
        }
    }

    // True-centered navbar: workspace tabs mathematically centered; comfortable Back pill on left;
    // Folder & Settings pinned to the far right edge.
    private func unifiedTopNavbar(_ p: StudioPalette) -> some View {
        ZStack {
            HStack(spacing: 8) {
                if state.hasEnteredEvent || state.activeTab == .settings {
                    Button {
                        state.requestGuardedNavigation {
                            state.returnToEventLauncher()
                            if state.activeTab == .settings {
                                state.activeTab = .capture
                            }
                        }
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "chevron.left")
                                .font(.callout.weight(.semibold))
                            Text(state.activeEvent?.name ?? "All Events")
                                .font(.callout.weight(.semibold))
                                .lineLimit(1)
                        }
                        .frame(maxWidth: 220, alignment: .leading)
                    }
                    .studioButton(p, variant: .secondary, compact: true)
                    .help("Return to Event Launcher (⇧⌘E)")
                } else {
                    HStack(spacing: 6) {
                        Text(state.studioName.isEmpty ? "InfiBooth" : state.studioName)
                            .font(.headline)
                        if state.showVersionInToolbar {
                            Text("v\(AppPaths.appVersion)")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                    }
                    .allowsHitTesting(false)
                }

                Spacer(minLength: 12)

                HStack(spacing: 6) {
                    if state.showCameraChipInToolbar {
                        Button {
                            state.requestGuardedNavigation {
                                state.hasEnteredEvent = true
                                state.activeTab = .camera
                            }
                        } label: {
                            HStack(spacing: 6) {
                                Circle()
                                    .fill(Color(studioHex: state.camera.status.available ? p.success : (state.camera.status.connecting ? p.warning : p.error)))
                                    .frame(width: 7, height: 7)
                                    .accessibilityHidden(true)
                                Text(
                                    state.camera.status.available
                                    ? state.camera.status.model
                                    : (state.camera.status.connecting ? "Reconnecting…" : "Camera unavailable")
                                )
                                    .font(.caption.weight(.medium))
                                    .lineLimit(1)
                            }
                        }
                        .studioButton(p, variant: .subtle, compact: true)
                        .help("Open Camera settings")
                    }

                    if state.showPhotosInToolbar {
                        Button {
                            state.openPhotosFolder()
                        } label: {
                            Image(systemName: "folder")
                                .symbolRenderingMode(.hierarchical)
                        }
                        .studioButton(p, variant: .subtle, compact: true)
                        .help("Open PhotoExports folder in Finder")
                        .accessibilityLabel("Open PhotoExports folder")
                    }

                    Button {
                        if state.activeTab == .settings {
                            state.activeTab = .capture
                        } else {
                            state.requestGuardedNavigation {
                                state.activeTab = .settings
                            }
                        }
                    } label: {
                        if state.showSettingsLabel {
                            Label("Settings", systemImage: state.activeTab == .settings ? "gearshape.fill" : "gearshape")
                                .symbolRenderingMode(.hierarchical)
                        } else {
                            Image(systemName: state.activeTab == .settings ? "gearshape.fill" : "gearshape")
                                .symbolRenderingMode(.hierarchical)
                        }
                    }
                    .studioButton(p, variant: state.activeTab == .settings ? .primary : .subtle, compact: true)
                    .help("Open Settings (⌘,)")
                    .accessibilityLabel("Settings")
                }
            }
            .padding(.leading, 80)
            .padding(.trailing, 12)

            if state.hasEnteredEvent {
                HStack(spacing: 2) {
                    ForEach(StudioTab.primaryTabs) { tab in
                        let active = state.activeTab == tab
                        Button {
                            state.requestGuardedNavigation {
                                state.activeTab = tab
                            }
                        } label: {
                            Text(tab.rawValue)
                                .font(.callout.weight(active ? .semibold : .medium))
                                .foregroundStyle(Color(studioHex: active ? p.text : p.text2))
                                .padding(.horizontal, 11)
                                .padding(.vertical, 5)
                                .background(
                                    RoundedRectangle(cornerRadius: 7, style: .continuous)
                                        .fill(active ? Color(studioHex: p.bgPanel) : .clear)
                                        .shadow(color: active ? .black.opacity(0.06) : .clear, radius: 1, y: 1)
                                )
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(3)
                .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))
            }
        }
        .padding(.vertical, 4)
        .frame(minHeight: 38)
        .background {
            ZStack {
                Color(studioHex: p.bgPanel)
                WindowTitlebarGestureView()
            }
        }
    }
}

private struct WindowTitlebarGestureView: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        TitlebarHitView()
    }

    func updateNSView(_ nsView: NSView, context: Context) {}

    private final class TitlebarHitView: NSView {
        private var lastMouseDownEvent: NSEvent?

        override func mouseDown(with event: NSEvent) {
            lastMouseDownEvent = event
            guard let window else { return }
            if event.clickCount == 2 {
                let action = UserDefaults.standard.string(forKey: "AppleActionOnDoubleClick") ?? "Maximize"
                switch action {
                case "Minimize":
                    window.miniaturize(nil)
                case "None":
                    break
                default:
                    window.zoom(nil)
                }
            }
        }

        override func mouseDragged(with event: NSEvent) {
            window?.performDrag(with: lastMouseDownEvent ?? event)
        }
    }
}
