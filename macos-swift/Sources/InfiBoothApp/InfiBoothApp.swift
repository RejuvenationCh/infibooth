import AppKit
import InfiBoothCore
import SwiftUI

@main
struct InfiBoothMainApp: App {
    @StateObject private var state = StudioAppState()

    var body: some Scene {
        WindowGroup {
            StudioRootView()
                .environmentObject(state)
                .frame(minWidth: 680, minHeight: 520)
                .tint(Color(studioHex: state.palette.accent))
                .dynamicTypeSize(state.effectiveDynamicTypeSize)
                .controlSize(state.effectiveControlSize)
                .preferredColorScheme(state.palette.isDark ? .dark : .light)
        }
        .windowStyle(.hiddenTitleBar)
        .commands {
            CommandGroup(replacing: .appSettings) {
                Button("Settings…") { state.activeTab = .settings }
                    .keyboardShortcut(",", modifiers: .command)
            }
            CommandGroup(replacing: .undoRedo) {
                Button("Undo") { _ = state.editor.undo() }
                    .keyboardShortcut("z", modifiers: .command)
                Button("Redo") { _ = state.editor.redo() }
                    .keyboardShortcut("z", modifiers: [.command, .shift])
            }
            CommandGroup(replacing: .saveItem) {
                Button("Save Layout") { state.saveCurrentTemplate(asCopy: false) }
                    .keyboardShortcut("s", modifiers: .command)
                Button("Save Layout Copy") { state.saveCurrentTemplate(asCopy: true) }
                    .keyboardShortcut("s", modifiers: [.command, .shift])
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
                Button("All Events") { state.returnToEventLauncher() }
                    .keyboardShortcut("e", modifiers: [.command, .shift])
                Divider()
                ForEach(Array(StudioTab.primaryTabs.enumerated()), id: \.element.id) { index, tab in
                    Button(tab.rawValue) {
                        state.hasEnteredEvent = true
                        state.activeTab = tab
                    }
                    .keyboardShortcut(KeyEquivalent(Character("\(index + 1)")), modifiers: .command)
                }
                Divider()
                Button("Duplicate Selected Layer") { state.editor.duplicateSelected() }
                    .keyboardShortcut("d", modifiers: .command)
                Button("Delete Selected Layer") { state.editor.deleteSelected() }
                    .keyboardShortcut(.delete, modifiers: [])
            }
        }
    }
}

struct StudioRootView: View {
    @EnvironmentObject var state: StudioAppState
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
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
    }

    // True-centered navbar: workspace tabs mathematically centered; comfortable Back pill on left;
    // Folder & Settings pinned to the far right edge.
    private func unifiedTopNavbar(_ p: StudioPalette) -> some View {
        ZStack {
            // Left + Right edge controls
            HStack(spacing: 8) {
                if state.hasEnteredEvent || state.activeTab == .settings {
                    Button {
                        state.returnToEventLauncher()
                        if state.activeTab == .settings {
                            state.activeTab = .capture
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

                // Rightmost cluster: Camera chip + Folder + Settings pinned to far right
                HStack(spacing: 6) {
                    if state.showCameraChipInToolbar {
                        Button {
                            state.hasEnteredEvent = true
                            switchTab(.camera)
                        } label: {
                            HStack(spacing: 6) {
                                Circle()
                                    .fill(Color(studioHex: state.camera.status.available ? p.success : p.error))
                                    .frame(width: 7, height: 7)
                                    .accessibilityHidden(true)
                                Text(state.camera.status.available ? state.camera.status.model : "Camera unavailable")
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
                            switchTab(.capture)
                        } else {
                            switchTab(.settings)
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

            // Dead-center workspace tabs
            if state.hasEnteredEvent {
                HStack(spacing: 2) {
                    ForEach(StudioTab.primaryTabs) { tab in
                        let active = state.activeTab == tab
                        Button {
                            switchTab(tab)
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

    private func switchTab(_ tab: StudioTab) {
        if reduceMotion {
            state.activeTab = tab
        } else {
            withAnimation(.snappy(duration: 0.16)) {
                state.activeTab = tab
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
