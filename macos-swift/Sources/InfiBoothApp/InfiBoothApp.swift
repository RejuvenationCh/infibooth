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
                .frame(minWidth: 1040, minHeight: 700)
                .tint(Color(studioHex: state.palette.accent))
                .preferredColorScheme(state.palette.isDark ? .dark : .light)
        }
        .windowToolbarStyle(.unified(showsTitle: false))
        .commands {
            CommandGroup(replacing: .undoRedo) {
                Button("Undo") { _ = state.editor.undo() }
                    .keyboardShortcut("z", modifiers: .command)
                    .disabled(state.editor.undoStack.isEmpty)
                Button("Redo") { _ = state.editor.redo() }
                    .keyboardShortcut("z", modifiers: [.command, .shift])
                    .disabled(state.editor.redoStack.isEmpty)
            }
            CommandGroup(replacing: .saveItem) {
                Button("Save Layout") { state.saveCurrentTemplate(asCopy: false) }
                    .keyboardShortcut("s", modifiers: .command)
                Button("Save Layout Copy") { state.saveCurrentTemplate(asCopy: true) }
                    .keyboardShortcut("s", modifiers: [.command, .shift])
            }
            CommandMenu("Workspace") {
                ForEach(Array(StudioTab.allCases.enumerated()), id: \.element.id) { index, tab in
                    Button(tab.rawValue) { state.activeTab = tab }
                        .keyboardShortcut(KeyEquivalent(Character("\(index + 1)")), modifiers: .command)
                }
                Divider()
                Button("Duplicate Selected Layer") { state.editor.duplicateSelected() }
                    .keyboardShortcut("d", modifiers: .command)
                    .disabled(state.editor.selectedIDs.isEmpty)
                Button("Delete Selected Layer") { state.editor.deleteSelected() }
                    .keyboardShortcut(.delete, modifiers: [])
                    .disabled(state.editor.selectedIDs.isEmpty)
            }
        }

        Settings {
            AppearanceSettingsForm()
                .environmentObject(state)
                .tint(Color(studioHex: state.palette.accent))
                .preferredColorScheme(state.palette.isDark ? .dark : .light)
                .frame(width: 440, height: 380)
        }
    }
}

struct StudioRootView: View {
    @EnvironmentObject var state: StudioAppState
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var showSettingsPopover = false

    var body: some View {
        let p = state.palette
        Group {
            switch state.activeTab {
            case .capture: CaptureWorkspaceView()
            case .frames: FrameEditorView()
            case .events: EventsWorkspaceView()
            case .sessions: SessionsWorkspaceView()
            case .camera: CameraWorkspaceView()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(studioHex: p.bgApp))
        .foregroundStyle(Color(studioHex: p.text))
        .navigationTitle("InfiBooth")
        .toolbar {
            ToolbarItem(placement: .navigation) {
                HStack(spacing: 6) {
                    Text("InfiBooth")
                        .font(.headline)
                    Text("v\(AppPaths.appVersion)")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }

            ToolbarItem(placement: .principal) {
                Picker("Workspace", selection: Binding(
                    get: { state.activeTab },
                    set: { tab in
                        if reduceMotion {
                            state.activeTab = tab
                        } else {
                            withAnimation(.snappy(duration: 0.18)) {
                                state.activeTab = tab
                            }
                        }
                    }
                )) {
                    ForEach(StudioTab.allCases) { tab in
                        Text(tab.rawValue).tag(tab)
                    }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(minWidth: 340, maxWidth: 440)
            }

            ToolbarItemGroup(placement: .automatic) {
                Button {
                    state.activeTab = .camera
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

                Button {
                    showSettingsPopover.toggle()
                } label: {
                    Label("Settings", systemImage: "gearshape")
                        .labelStyle(.iconOnly)
                        .symbolRenderingMode(.hierarchical)
                }
                .help("Appearance & Workspace Settings")
                .accessibilityLabel("Appearance and Workspace Settings")
                .popover(isPresented: $showSettingsPopover, arrowEdge: .bottom) {
                    AppearanceSettingsForm()
                        .environmentObject(state)
                        .frame(width: 340, height: 390)
                }

                Button {
                    state.openPhotosFolder()
                } label: {
                    Label("Photos", systemImage: "folder")
                        .symbolRenderingMode(.hierarchical)
                }
                .help("Open PhotoExports folder in Finder")
            }
        }
    }
}

struct AppearanceSettingsForm: View {
    @EnvironmentObject var state: StudioAppState
    @State private var hexInput: String = ""
    @ScaledMetric(relativeTo: .body) private var swatchSize: CGFloat = 22

    var body: some View {
        let p = state.palette
        Form {
            Section("Studio Palette") {
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 8) {
                    ForEach(StudioThemeID.allCases) { id in
                        let active = state.themeID == id
                        Button {
                            state.applyTheme(id, accent: "")
                            hexInput = ""
                        } label: {
                            HStack(spacing: 6) {
                                Image(systemName: active ? "checkmark.circle.fill" : "circle")
                                    .symbolRenderingMode(.hierarchical)
                                    .foregroundStyle(active ? Color(studioHex: p.accent) : .secondary)
                                    .accessibilityHidden(true)
                                Text(id.label)
                                    .font(.callout.weight(active ? .semibold : .regular))
                                    .lineLimit(1)
                                Spacer(minLength: 0)
                            }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 7)
                            .background(
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .fill(active ? Color(studioHex: p.selected) : Color(nsColor: .controlBackgroundColor))
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 8, style: .continuous)
                                    .stroke(active ? Color(studioHex: p.accent) : Color.primary.opacity(0.1), lineWidth: active ? 1.5 : 1)
                            )
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.vertical, 2)
            }

            Section("Focal Accent") {
                HStack(spacing: 10) {
                    ForEach(StudioPalette.accentSwatches, id: \.hex) { swatch in
                        let selected = state.palette.accent.caseInsensitiveCompare(swatch.hex) == .orderedSame
                        Button {
                            state.applyTheme(state.themeID, accent: swatch.hex)
                            hexInput = swatch.hex
                        } label: {
                            Circle()
                                .fill(Color(studioHex: swatch.hex))
                                .frame(width: swatchSize, height: swatchSize)
                                .overlay(
                                    Circle()
                                        .strokeBorder(selected ? Color.primary : Color.primary.opacity(0.18), lineWidth: selected ? 2 : 1)
                                )
                        }
                        .buttonStyle(.plain)
                        .help(swatch.name)
                        .accessibilityLabel("\(swatch.name) accent")
                    }
                }

                HStack {
                    TextField("Custom hex (#D9462F)", text: $hexInput)
                        .textFieldStyle(.roundedBorder)
                        .font(.callout.monospaced())
                    Button("Apply") {
                        state.applyTheme(state.themeID, accent: hexInput)
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.small)
                }
            }

            Section("Workspace Layout") {
                Picker("Panel Arrangement", selection: $state.panelsSwapped) {
                    Text("Default (Layers Left)").tag(false)
                    Text("Swapped (Inspector Left)").tag(true)
                }
                .pickerStyle(.segmented)
            }
        }
        .formStyle(.grouped)
        .onAppear { hexInput = state.customAccent }
    }
}
