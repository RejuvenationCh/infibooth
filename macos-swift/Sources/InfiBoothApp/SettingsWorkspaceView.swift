import AppKit
import InfiBoothCore
import SwiftUI

enum SettingsSection: String, CaseIterable, Identifiable {
    case appearance = "Appearance"
    case workspace = "Workspace & Canvas"
    case header = "Header & Identity"
    case storage = "Storage & Delivery"

    var id: String { rawValue }

    var symbol: String {
        switch self {
        case .appearance: return "paintpalette"
        case .workspace: return "square.grid.2x2"
        case .header: return "menubar.rectangle"
        case .storage: return "externaldrive"
        }
    }
}

struct SettingsWorkspaceView: View {
    @EnvironmentObject var state: StudioAppState
    @State private var selectedSection: SettingsSection = .appearance
    @State private var hexInput: String = ""
    @State private var pickerColor: Color = Color(studioHex: "#D9462F")
    @ScaledMetric(relativeTo: .body) private var swatchSize: CGFloat = 24

    var body: some View {
        let p = state.palette
        HSplitView {
            // Left settings category sidebar
            VStack(spacing: 0) {
                HStack {
                    Text("Settings")
                        .font(.subheadline.weight(.semibold))
                    Spacer()
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .background(Color(studioHex: p.bgChrome))
                Divider()

                List(SettingsSection.allCases) { section in
                    let active = selectedSection == section
                    HStack(spacing: 8) {
                        Image(systemName: section.symbol)
                            .symbolRenderingMode(.hierarchical)
                            .foregroundStyle(active ? Color(studioHex: p.accent) : .secondary)
                            .frame(width: 18)
                            .accessibilityHidden(true)
                        Text(section.rawValue)
                            .font(.callout.weight(active ? .semibold : .regular))
                        Spacer()
                    }
                    .padding(.vertical, 6)
                    .padding(.horizontal, 8)
                    .background(
                        RoundedRectangle(cornerRadius: 7, style: .continuous)
                            .fill(active ? Color(studioHex: p.selected) : .clear)
                    )
                    .contentShape(Rectangle())
                    .onTapGesture { selectedSection = section }
                    .accessibilityElement(children: .combine)
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
            }
            .frame(minWidth: 155, idealWidth: 195, maxWidth: 250)
            .background(Color(studioHex: p.bgPanel))

            // Right detail form
            Group {
                switch selectedSection {
                case .appearance: appearanceForm(p)
                case .workspace: workspaceForm(p)
                case .header: headerAndIdentityForm(p)
                case .storage: storageForm(p)
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            .background(Color(studioHex: p.bgApp))
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .onAppear {
            hexInput = state.customAccent
            pickerColor = Color(studioHex: state.palette.accent)
        }
    }

    // MARK: - 1. Appearance & Theme
    private func appearanceForm(_ p: StudioPalette) -> some View {
        Form {
            Section("Studio Palette (60 / 30 / 10)") {
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 10) {
                    ForEach(StudioThemeID.allCases) { id in
                        let pal = StudioPalette.palette(for: id)
                        let active = state.themeID == id
                        Button {
                            state.applyTheme(id, accent: "")
                            hexInput = ""
                            pickerColor = Color(studioHex: state.palette.accent)
                        } label: {
                            VStack(alignment: .leading, spacing: 8) {
                                // Mini 60/30/10 swatch strip
                                HStack(spacing: 3) {
                                    RoundedRectangle(cornerRadius: 4).fill(Color(studioHex: pal.bgCanvas))
                                    RoundedRectangle(cornerRadius: 4).fill(Color(studioHex: pal.bgPanel))
                                    RoundedRectangle(cornerRadius: 4).fill(Color(studioHex: pal.text)).frame(width: 24)
                                    RoundedRectangle(cornerRadius: 4).fill(Color(studioHex: pal.accent)).frame(width: 18)
                                }
                                .frame(height: 22)

                                HStack {
                                    Text(id.label)
                                        .font(.callout.weight(active ? .semibold : .medium))
                                        .foregroundStyle(.primary)
                                    Spacer()
                                    if active {
                                        Image(systemName: "checkmark.circle.fill")
                                            .foregroundStyle(Color(studioHex: p.accent))
                                    }
                                }
                            }
                            .padding(10)
                            .background(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .fill(active ? Color(studioHex: p.selected) : Color(studioHex: p.bgPanel))
                            )
                            .overlay(
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .stroke(active ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: active ? 1.5 : 1)
                            )
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.vertical, 4)
            }

            Section("Focal Accent") {
                HStack(spacing: 10) {
                    ForEach(StudioPalette.accentSwatches, id: \.hex) { swatch in
                        let selected = state.palette.accent.caseInsensitiveCompare(swatch.hex) == .orderedSame
                        Button {
                            state.applyTheme(state.themeID, accent: swatch.hex)
                            hexInput = swatch.hex
                            pickerColor = Color(studioHex: swatch.hex)
                        } label: {
                            Circle()
                                .fill(Color(studioHex: swatch.hex))
                                .frame(width: swatchSize, height: swatchSize)
                                .overlay(
                                    Circle().strokeBorder(selected ? Color.primary : Color.primary.opacity(0.2), lineWidth: selected ? 2 : 1)
                                )
                        }
                        .buttonStyle(.plain)
                        .help(swatch.name)
                        .accessibilityLabel("\(swatch.name) accent")
                    }

                    Spacer()

                    ColorPicker("Custom", selection: $pickerColor, supportsOpacity: false)
                        .labelsHidden()
                        .onChange(of: pickerColor) { _, newColor in
                            if let hex = newColor.toStudioHex() {
                                state.applyTheme(state.themeID, accent: hex)
                                hexInput = hex
                            }
                        }
                }

                HStack {
                    TextField("Hex code (#D9462F)", text: $hexInput)
                        .textFieldStyle(.roundedBorder)
                        .font(.callout.monospaced())
                    Button("Apply") {
                        state.applyTheme(state.themeID, accent: hexInput)
                        pickerColor = Color(studioHex: state.palette.accent)
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.small)

                    Button("Reset") {
                        state.applyTheme(state.themeID, accent: "")
                        hexInput = ""
                        pickerColor = Color(studioHex: state.palette.accent)
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                }
            }
        }
    }

    // MARK: - 2. Workspace & Canvas
    private func workspaceForm(_ p: StudioPalette) -> some View {
        Form {
            Section("UI Zoom & Scale") {
                HStack(spacing: 10) {
                    Text("Interface Scale")
                    Slider(value: $state.uiScale, in: 0.90...1.40, step: 0.05)
                    Text("\(Int(round(state.uiScale * 100)))%")
                        .font(.callout.weight(.semibold).monospacedDigit())
                        .frame(minWidth: 44, alignment: .trailing)
                        .contentTransition(.numericText())
                }

                HStack(spacing: 6) {
                    ForEach([0.90, 1.00, 1.15, 1.25, 1.40], id: \.self) { preset in
                        let active = abs(state.uiScale - preset) < 0.03
                        Button {
                            state.uiScale = preset
                        } label: {
                            Text("\(Int(round(preset * 100)))%").frame(maxWidth: .infinity)
                        }
                        .buttonStyle(.bordered)
                        .controlSize(.small)
                        .tint(active ? Color(studioHex: p.accent) : nil)
                    }
                }

                Text("Scales text, buttons, toolbars, and panels across the entire app.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Section("Panel Layout") {
                Picker("Panel Arrangement", selection: $state.panelsSwapped) {
                    Text("Layers Left / Inspector Right").tag(false)
                    Text("Inspector Left / Layers Right").tag(true)
                }
                .pickerStyle(.segmented)
            }

            Section("Frame Editor Canvas") {
                Picker("Drafting Mat Style", selection: $state.canvasBackdrop) {
                    ForEach(CanvasBackdropStyle.allCases) { style in
                        Text(style.label).tag(style)
                    }
                }
                .pickerStyle(.segmented)

                Toggle("Enable Smart Snap by default", isOn: $state.defaultSnap)
                Toggle("Show Center & Print-Safe Guides by default", isOn: $state.defaultGuides)
                Toggle("Show Live Magenta Measurements by default", isOn: $state.defaultMeasurements)
            }
        }
    }

    // MARK: - 3. Top Header & Identity
    private func headerAndIdentityForm(_ p: StudioPalette) -> some View {
        Form {
            Section("Studio Identity") {
                TextField("Studio Display Name", text: $state.studioName)
                Text("Shown in the top-left window header so your booth feels personal.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Section("Top Header Bar Items") {
                Toggle("Show App Version Badge (v\(AppPaths.appVersion))", isOn: $state.showVersionInToolbar)
                Toggle("Show Camera Status Chip", isOn: $state.showCameraChipInToolbar)
                Toggle("Show Photos Folder Shortcut", isOn: $state.showPhotosInToolbar)
                Toggle("Show \"Settings\" Label Next to Gear Icon", isOn: $state.showSettingsLabel)
            }
        }
    }

    // MARK: - 4. Storage & Delivery
    private func storageForm(_ p: StudioPalette) -> some View {
        Form {
            Section("Local Library Paths") {
                LabeledContent("Data Folder") {
                    Text(state.paths.dataRoot.path)
                        .font(.caption.monospaced())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) {
                        Button { state.openPhotosFolder() } label: {
                            Label("Open PhotoExports", systemImage: "folder")
                        }
                        .buttonStyle(.bordered)
                        Button { state.openTemplatesFolder() } label: {
                            Label("Open Strips & Templates", systemImage: "doc.on.doc")
                        }
                        .buttonStyle(.bordered)
                        Button { state.openDataRootFolder() } label: {
                            Label("Reveal Data Root", systemImage: "externaldrive")
                        }
                        .buttonStyle(.bordered)
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        Button { state.openPhotosFolder() } label: {
                            Label("Open PhotoExports", systemImage: "folder")
                        }
                        .buttonStyle(.bordered)
                        Button { state.openTemplatesFolder() } label: {
                            Label("Open Strips & Templates", systemImage: "doc.on.doc")
                        }
                        .buttonStyle(.bordered)
                        Button { state.openDataRootFolder() } label: {
                            Label("Reveal Data Root", systemImage: "externaldrive")
                        }
                        .buttonStyle(.bordered)
                    }
                }
            }

            Section("Google Drive Delivery") {
                let connected = FileManager.default.fileExists(atPath: state.paths.driveTokensFile.path)
                LabeledContent("Status") {
                    Text(connected ? "Connected" : "Not signed in")
                        .foregroundStyle(connected ? Color(studioHex: p.success) : .secondary)
                }
                Text("Sessions automatically save to your local event archive and can share QR links when Google Drive is linked.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }
}
