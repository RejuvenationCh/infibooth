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
        .windowToolbarStyle(.unified(showsTitle: false))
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
        .background(Color(studioHex: p.bgApp))
        .foregroundStyle(Color(studioHex: p.text))
        .navigationTitle(state.studioName.isEmpty ? "InfiBooth" : state.studioName)
        .toolbar {
            ToolbarItem(placement: .navigation) {
                HStack(spacing: 8) {
                    if state.hasEnteredEvent || state.activeTab == .settings {
                        Button {
                            state.returnToEventLauncher()
                            if state.activeTab == .settings {
                                state.activeTab = .capture
                            }
                        } label: {
                            HStack(spacing: 4) {
                                Image(systemName: "chevron.left")
                                    .font(.caption.weight(.semibold))
                                Text(state.activeEvent?.name ?? "All Events")
                                    .font(.subheadline.weight(.semibold))
                                    .lineLimit(1)
                            }
                        }
                        .help("Return to Event Launcher (⌘0)")
                    } else {
                        Text(state.studioName.isEmpty ? "InfiBooth" : state.studioName)
                            .font(.headline)
                        if state.showVersionInToolbar {
                            Text("v\(AppPaths.appVersion)")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }

            ToolbarItem(placement: .principal) {
                if state.hasEnteredEvent {
                    Picker("Workspace", selection: Binding(
                        get: { state.activeTab },
                        set: { tab in switchTab(tab) }
                    )) {
                        ForEach(StudioTab.primaryTabs) { tab in
                            Text(tab.rawValue).tag(tab)
                        }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    .fixedSize()
                }
            }

            ToolbarItemGroup(placement: .automatic) {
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
                                .font(.callout)
                                .lineLimit(1)
                        }
                    }
                    .help("Open Camera settings")
                    .accessibilityLabel(state.camera.status.available ? "Camera connected: \(state.camera.status.model)" : "Camera unavailable")
                }

                if state.showPhotosInToolbar {
                    Button {
                        state.openPhotosFolder()
                    } label: {
                        Label("Photos", systemImage: "folder")
                            .symbolRenderingMode(.hierarchical)
                    }
                    .help("Open PhotoExports folder in Finder")
                }

                // Dedicated Settings tab trigger on the rightmost area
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
                            .foregroundStyle(state.activeTab == .settings ? Color(studioHex: p.accent) : .primary)
                    } else {
                        Label("Settings", systemImage: state.activeTab == .settings ? "gearshape.fill" : "gearshape")
                            .labelStyle(.iconOnly)
                            .symbolRenderingMode(.hierarchical)
                            .foregroundStyle(state.activeTab == .settings ? Color(studioHex: p.accent) : .primary)
                    }
                }
                .help("Open Settings (⌘,)")
                .accessibilityLabel("Settings")
                .accessibilityAddTraits(state.activeTab == .settings ? .isSelected : [])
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
