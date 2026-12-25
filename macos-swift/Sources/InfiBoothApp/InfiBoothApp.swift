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
                .frame(minWidth: 1024, minHeight: 700)
                .preferredColorScheme(state.palette.isDark ? .dark : .light)
        }
        .windowStyle(.hiddenTitleBar)
        .commands {
            CommandGroup(replacing: .undoRedo) {
                Button("Undo") { _ = state.editor.undo() }
                    .keyboardShortcut("z", modifiers: .command)
                Button("Redo") { _ = state.editor.redo() }
                    .keyboardShortcut("z", modifiers: [.command, .shift])
            }
            CommandGroup(replacing: .saveItem) {
                Button("Save Layout") { state.saveCurrentTemplate(asCopy: false) }
                    .keyboardShortcut("s", modifiers: .command)
            }
        }
    }
}

struct StudioRootView: View {
    @EnvironmentObject var state: StudioAppState
    @State private var showSettings = false

    var body: some View {
        let p = state.palette
        VStack(spacing: 0) {
            HeaderBarView(showSettings: $showSettings)
            Divider().overlay(Color(studioHex: p.border))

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
        }
        .background(Color(studioHex: p.bgApp))
        .foregroundColor(Color(studioHex: p.text))
    }
}

struct HeaderBarView: View {
    @EnvironmentObject var state: StudioAppState
    @Binding var showSettings: Bool

    var body: some View {
        let p = state.palette
        HStack(spacing: 12) {
            // Space for macOS traffic lights
            Spacer().frame(width: 64)

            Text("InfiBooth")
                .font(.system(size: 14, weight: .bold))
                .foregroundColor(Color(studioHex: p.text))

            // Segmented navigation tray
            HStack(spacing: 2) {
                ForEach(StudioTab.allCases) { tab in
                    let active = state.activeTab == tab
                    Button {
                        withAnimation(.easeOut(duration: 0.14)) {
                            state.activeTab = tab
                        }
                    } label: {
                        Text(tab.rawValue)
                            .font(.system(size: 12, weight: active ? .semibold : .medium))
                            .foregroundColor(Color(studioHex: active ? p.text : p.text2))
                            .padding(.horizontal, 12)
                            .padding(.vertical, 5)
                            .background(
                                RoundedRectangle(cornerRadius: 6)
                                    .fill(active ? Color(studioHex: p.bgPanel) : .clear)
                                    .shadow(color: active ? .black.opacity(0.06) : .clear, radius: 1, y: 1)
                            )
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(3)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color(studioHex: p.bgRaised)))

            Spacer()

            // Camera status chip
            Button {
                state.activeTab = .camera
            } label: {
                HStack(spacing: 6) {
                    Circle()
                        .fill(Color(studioHex: state.camera.status.available ? p.success : p.error))
                        .frame(width: 7, height: 7)
                    Text(state.camera.status.available ? state.camera.status.model : "Camera unavailable")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundColor(Color(studioHex: state.camera.status.available ? p.text : p.error))
                        .lineLimit(1)
                }
                .padding(.horizontal, 10)
                .padding(.vertical, 5)
                .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.bgRaised)))
            }
            .buttonStyle(.plain)
            .help("Open Camera settings")

            Text("v\(AppPaths.appVersion)")
                .font(.system(size: 10.5, design: .monospaced))
                .foregroundColor(Color(studioHex: p.text3))

            // Settings gear icon button with native macOS Liquid Glass popover
            Button {
                showSettings.toggle()
            } label: {
                Image(systemName: "gearshape")
                    .font(.system(size: 13.5, weight: .medium))
                    .foregroundColor(Color(studioHex: p.text))
                    .frame(width: 30, height: 28)
                    .background(RoundedRectangle(cornerRadius: 7).fill(Color(studioHex: p.bgRaised)))
            }
            .buttonStyle(.plain)
            .help("Appearance & Workspace Settings")
            .popover(isPresented: $showSettings, arrowEdge: .bottom) {
                SettingsPopoverView()
                    .environmentObject(state)
            }

            Button {
                state.openPhotosFolder()
            } label: {
                Label("Photos", systemImage: "folder")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundColor(Color(studioHex: p.text2))
                    .padding(.horizontal, 8)
                    .padding(.vertical, 5)
            }
            .buttonStyle(.plain)
            .help("Open PhotoExports folder in Finder")
        }
        .padding(.horizontal, 14)
        .frame(height: 46)
        .background(Color(studioHex: p.bgPanel))
    }
}

struct SettingsPopoverView: View {
    @EnvironmentObject var state: StudioAppState
    @State private var hexInput: String = ""

    var body: some View {
        let p = state.palette
        VStack(alignment: .leading, spacing: 14) {
            Text("Appearance & Workspace")
                .font(.system(size: 13.5, weight: .semibold))
                .foregroundColor(Color(studioHex: p.text))

            VStack(alignment: .leading, spacing: 6) {
                Text("Palette")
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundColor(Color(studioHex: p.text2))
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 6) {
                    ForEach(StudioThemeID.allCases) { id in
                        let active = state.themeID == id
                        Button {
                            state.applyTheme(id, accent: "")
                            hexInput = ""
                        } label: {
                            Text(id.label)
                                .font(.system(size: 12, weight: active ? .semibold : .regular))
                                .foregroundColor(Color(studioHex: active ? p.text : p.text2))
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 7)
                                .background(
                                    RoundedRectangle(cornerRadius: 7)
                                        .fill(Color(studioHex: active ? p.selected : p.bgRaised))
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 7)
                                                .stroke(Color(studioHex: active ? p.accent : p.border), lineWidth: active ? 1.5 : 1)
                                        )
                                )
                        }
                        .buttonStyle(.plain)
                    }
                }
            }

            VStack(alignment: .leading, spacing: 8) {
                Text("Focal Accent")
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundColor(Color(studioHex: p.text2))
                HStack(spacing: 10) {
                    ForEach(StudioPalette.accentSwatches, id: \.hex) { swatch in
                        let selected = state.palette.accent.caseInsensitiveCompare(swatch.hex) == .orderedSame
                        Button {
                            state.applyTheme(state.themeID, accent: swatch.hex)
                            hexInput = swatch.hex
                        } label: {
                            Circle()
                                .fill(Color(studioHex: swatch.hex))
                                .frame(width: 22, height: 22)
                                .overlay(
                                    Circle().stroke(Color(studioHex: selected ? p.text : p.borderStrong), lineWidth: selected ? 2 : 1)
                                )
                        }
                        .buttonStyle(.plain)
                        .help(swatch.name)
                    }
                }
                HStack(spacing: 6) {
                    TextField("#D9462F", text: $hexInput)
                        .textFieldStyle(.plain)
                        .font(.system(size: 12, design: .monospaced))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 5)
                        .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
                    Button("Apply") {
                        state.applyTheme(state.themeID, accent: hexInput)
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .semibold))
                    .foregroundColor(Color(studioHex: p.accentForegroundHex))
                    .padding(.horizontal, 10)
                    .padding(.vertical, 5)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.accent)))
                }
            }

            Divider()

            VStack(alignment: .leading, spacing: 6) {
                Text("Workspace Layout")
                    .font(.system(size: 11.5, weight: .semibold))
                    .foregroundColor(Color(studioHex: p.text2))
                HStack(spacing: 8) {
                    Button {
                        state.panelsSwapped = false
                    } label: {
                        Text("Default")
                            .font(.system(size: 12, weight: !state.panelsSwapped ? .semibold : .regular))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 6)
                            .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: !state.panelsSwapped ? p.selected : p.bgRaised)))
                    }
                    .buttonStyle(.plain)

                    Button {
                        state.panelsSwapped = true
                    } label: {
                        Text("Swapped")
                            .font(.system(size: 12, weight: state.panelsSwapped ? .semibold : .regular))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 6)
                            .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: state.panelsSwapped ? p.selected : p.bgRaised)))
                    }
                    .buttonStyle(.plain)
                }
            }
        }
        .padding(16)
        .frame(width: 300)
        .background(.ultraThinMaterial)
        .onAppear { hexInput = state.customAccent }
    }
}
