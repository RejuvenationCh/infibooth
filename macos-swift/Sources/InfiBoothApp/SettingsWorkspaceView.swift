import AppKit
import InfiBoothCore
import SwiftUI
import UniformTypeIdentifiers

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
    @Environment(StudioAppState.self) private var state
    @State private var selectedSection: SettingsSection = .appearance
    @State private var hexInput: String = ""
    @State private var pickerColor: Color = Color(studioHex: "#D9462F")
    @ScaledMetric(relativeTo: .body) private var swatchSize: CGFloat = 24

    var body: some View {
        let p = state.palette
        HSplitView {
            VStack(spacing: 0) {
                HStack {
                    Text("Settings")
                        .font(.subheadline.weight(.semibold))
                    Spacer()
                    if state.hasEnteredEvent {
                        Button {
                            state.closeSettings()
                        } label: {
                            Label("Done", systemImage: "xmark")
                                .labelStyle(.titleOnly)
                        }
                        .studioButton(p, variant: .secondary, compact: true)
                        .help("Return to \(state.previousTabBeforeSettings.rawValue)")
                    }
                }
                .padding(.horizontal, 12)
                .padding(.vertical, 8)
                .background(Color(studioHex: p.bgChrome))
                Divider()

                List(SettingsSection.allCases) { section in
                    let active = selectedSection == section
                    Button {
                        selectedSection = section
                    } label: {
                        HStack(spacing: 8) {
                            Image(systemName: section.symbol)
                                .symbolRenderingMode(.hierarchical)
                                .foregroundStyle(active ? Color(studioHex: p.accent) : .secondary)
                                .frame(width: 18)
                                .accessibilityHidden(true)
                            Text(section.rawValue)
                                .font(.callout.weight(active ? .semibold : .regular))
                                .foregroundStyle(Color(studioHex: p.text))
                            Spacer()
                        }
                        .padding(.vertical, 6)
                        .padding(.horizontal, 8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(
                            RoundedRectangle(cornerRadius: 7, style: .continuous)
                                .fill(active ? Color(studioHex: p.selected) : .clear)
                        )
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .combine)
                    .accessibilityAddTraits(active ? .isSelected : [])
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
            }
            .frame(minWidth: 155, idealWidth: 195, maxWidth: 250)
            .background(Color(studioHex: p.bgPanel))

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
                        .accessibilityElement(children: .combine)
                        .accessibilityAddTraits(active ? .isSelected : [])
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
                        .accessibilityAddTraits(selected ? .isSelected : [])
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
                        .labelsHidden()
                        .textFieldStyle(.roundedBorder)
                        .font(.callout.monospaced())
                    Button("Apply") {
                        state.applyTheme(state.themeID, accent: hexInput)
                        pickerColor = Color(studioHex: state.palette.accent)
                    }
                    .studioButton(p, variant: .primary, compact: true)

                    Button("Reset") {
                        state.applyTheme(state.themeID, accent: "")
                        hexInput = ""
                        pickerColor = Color(studioHex: state.palette.accent)
                    }
                    .studioButton(p, variant: .secondary, compact: true)
                }

                // UX-22: Real accented button contrast preview using the computed WCAG foreground.
                let ratio = StudioPalette.contrastRatio(p.accentForegroundHex, p.accent)
                HStack(spacing: 10) {
                    Text("Start 3 Photos")
                        .font(.callout.weight(.semibold))
                        .foregroundStyle(Color(studioHex: p.accentForegroundHex))
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .background(Color(studioHex: p.accent), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                    Text("Button contrast \(String(format: "%.1f", ratio)):1 (WCAG AA)")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                    Spacer()
                }
                .padding(.top, 2)
            }
        }
    }

    private func workspaceForm(_ p: StudioPalette) -> some View {
        @Bindable var state = state
        return Form {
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
                        Button("\(Int(round(preset * 100)))%") {
                            state.uiScale = preset
                        }
                        .studioButton(p, variant: active ? .primary : .secondary, compact: true, fullWidth: true)
                    }
                }

                Text("Adjusts text size, controls, and panel density while preserving larger macOS system text settings.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }

            Section("Panel Layout") {
                HStack(spacing: 10) {
                    panelLayoutCard(
                        title: "Layers Left",
                        subtitle: "Inspector Right",
                        swapped: false,
                        palette: p
                    )
                    panelLayoutCard(
                        title: "Inspector Left",
                        subtitle: "Layers Right",
                        swapped: true,
                        palette: p
                    )
                }
                .padding(.vertical, 2)
            }

            Section("Capture, Booth Sounds & Review") {
                Toggle("Booth Sounds", isOn: $state.countdownAudioEnabled)
                Toggle("Screen Flash on Capture", isOn: $state.shutterFlashEnabled)

                if state.countdownAudioEnabled {
                    audioCueRow(
                        cue: .countdown,
                        enabled: $state.countdownSoundEnabled,
                        palette: p,
                        extraContent: {
                            VStack(alignment: .leading, spacing: 4) {
                                Picker("Countdown Timing", selection: $state.countdownAudioMode) {
                                    ForEach(CountdownAudioMode.allCases) { mode in
                                        Text(mode.label).tag(mode)
                                    }
                                }
                                .pickerStyle(.segmented)
                                .controlSize(.small)
                                Text(state.countdownAudioMode.summary)
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                            }
                        }
                    )

                    audioCueRow(cue: .shutter, enabled: $state.shutterSoundEnabled, palette: p)
                    audioCueRow(cue: .photoTaken, enabled: $state.photoTakenSoundEnabled, palette: p)
                    audioCueRow(cue: .skipped, enabled: $state.skippedSoundEnabled, palette: p)
                }

                VStack(alignment: .leading, spacing: 6) {
                    Text("Visitor Filter Picker")
                        .font(.callout)
                    HStack(spacing: 10) {
                        filterReviewCard(style: .sheet, palette: p)
                        filterReviewCard(style: .inline, palette: p)
                    }
                    Text("Shown after the last shot before saving whenever Color or Beauty Filters are enabled for the event.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                .padding(.vertical, 2)
            }

            Section("Frame Editor Canvas") {
                VStack(alignment: .leading, spacing: 6) {
                    Text("Drafting Mat Style")
                        .font(.callout)
                    HStack(spacing: 10) {
                        ForEach(CanvasBackdropStyle.allCases) { style in
                            backdropPreviewCard(style: style, palette: p)
                        }
                    }
                }
                .padding(.vertical, 2)

                Toggle("Enable Smart Snap by default", isOn: $state.defaultSnap)
                Toggle("Show Center & Safe-Margin Guides by default", isOn: $state.defaultGuides)
                Toggle("Show Live Magenta Measurements by default", isOn: $state.defaultMeasurements)
            }
        }
    }

    private func pickCustomAudio(for cue: StudioAudioCue) {
        let panel = NSOpenPanel()
        panel.title = "Choose \(cue.title) Audio"
        panel.allowedContentTypes = [.audio]
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        if panel.runModal() == .OK, let url = panel.url {
            state.importCustomAudio(from: url, for: cue)
        }
    }

    private func audioCueRow<Extra: View>(
        cue: StudioAudioCue,
        enabled: Binding<Bool>,
        palette p: StudioPalette,
        @ViewBuilder extraContent: () -> Extra = { EmptyView() }
    ) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Toggle(cue.title, isOn: enabled)
                    .font(.callout.weight(.medium))
                Spacer()
                Button {
                    state.previewAudioCue(cue)
                } label: {
                    Image(systemName: "play.fill")
                        .font(.caption2)
                }
                .studioButton(p, variant: .subtle, compact: true)
                .help("Test \(cue.title.lowercased()) audio")
                .accessibilityLabel("Test \(cue.title) audio")
            }

            if enabled.wrappedValue {
                HStack(spacing: 8) {
                    Text(state.customAudioDisplayName(for: cue))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Spacer()
                    Button("Choose Audio…") {
                        pickCustomAudio(for: cue)
                    }
                    .studioButton(p, variant: .secondary, compact: true)

                    if state.hasCustomAudio(for: cue) {
                        Button("Reset") {
                            state.clearCustomAudio(for: cue)
                        }
                        .studioButton(p, variant: .subtle, compact: true)
                    }
                }

                extraContent()
            }
        }
        .padding(9)
        .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 8, style: .continuous)
                .stroke(Color(studioHex: p.border), lineWidth: 0.75)
        )
    }

    private func panelLayoutCard(title: String, subtitle: String, swapped: Bool, palette p: StudioPalette) -> some View {
        let active = state.panelsSwapped == swapped
        return Button {
            state.panelsSwapped = swapped
        } label: {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 4) {
                    if swapped {
                        RoundedRectangle(cornerRadius: 3).fill(Color(studioHex: p.accent).opacity(0.32)).frame(width: 28)
                        RoundedRectangle(cornerRadius: 3).fill(Color(studioHex: p.bgCanvas))
                        RoundedRectangle(cornerRadius: 3).fill(Color(studioHex: p.borderStrong).opacity(0.55)).frame(width: 22)
                    } else {
                        RoundedRectangle(cornerRadius: 3).fill(Color(studioHex: p.borderStrong).opacity(0.55)).frame(width: 22)
                        RoundedRectangle(cornerRadius: 3).fill(Color(studioHex: p.bgCanvas))
                        RoundedRectangle(cornerRadius: 3).fill(Color(studioHex: p.accent).opacity(0.32)).frame(width: 28)
                    }
                }
                .frame(height: 36)
                .padding(5)
                .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 6, style: .continuous))

                HStack {
                    VStack(alignment: .leading, spacing: 1) {
                        Text(title)
                            .font(.caption.weight(active ? .semibold : .medium))
                            .foregroundStyle(.primary)
                        Text(subtitle)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    if active {
                        Image(systemName: "checkmark.circle.fill")
                            .font(.caption)
                            .foregroundStyle(Color(studioHex: p.accent))
                    }
                }
            }
            .padding(9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .fill(active ? Color(studioHex: p.selected) : Color(studioHex: p.bgPanel))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .stroke(active ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: active ? 1.5 : 1)
            )
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(active ? .isSelected : [])
    }

    private func filterReviewCard(style: FilterReviewStyle, palette p: StudioPalette) -> some View {
        let active = state.filterReviewStyle == style
        return Button {
            state.filterReviewStyle = style
        } label: {
            VStack(alignment: .leading, spacing: 8) {
                ZStack {
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .fill(Color(studioHex: p.bgCanvas))
                    if style == .sheet {
                        VStack(spacing: 4) {
                            HStack(spacing: 4) {
                                RoundedRectangle(cornerRadius: 2).fill(Color(studioHex: p.borderStrong).opacity(0.5)).frame(width: 20, height: 22)
                                VStack(spacing: 3) {
                                    RoundedRectangle(cornerRadius: 2).fill(Color(studioHex: p.accent).opacity(0.45)).frame(height: 8)
                                    RoundedRectangle(cornerRadius: 2).fill(Color(studioHex: p.borderStrong).opacity(0.4)).frame(height: 8)
                                }
                            }
                            .padding(5)
                        }
                        .frame(width: 82, height: 32)
                        .background(Color(studioHex: p.bgPanel), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
                        .shadow(color: .black.opacity(p.isDark ? 0.45 : 0.16), radius: 4, y: 2)
                    } else {
                        VStack(spacing: 4) {
                            RoundedRectangle(cornerRadius: 3).fill(Color(studioHex: p.bgRaised))
                            HStack(spacing: 3) {
                                ForEach(0..<4, id: \.self) { i in
                                    RoundedRectangle(cornerRadius: 2)
                                        .fill(i == 1 ? Color(studioHex: p.accent).opacity(0.65) : Color(studioHex: p.borderStrong).opacity(0.5))
                                }
                            }
                            .frame(height: 11)
                        }
                        .padding(5)
                    }
                }
                .frame(height: 44)

                HStack {
                    Text(style.label)
                        .font(.caption.weight(active ? .semibold : .medium))
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                    Spacer()
                    if active {
                        Image(systemName: "checkmark.circle.fill")
                            .font(.caption)
                            .foregroundStyle(Color(studioHex: p.accent))
                    }
                }
            }
            .padding(9)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .fill(active ? Color(studioHex: p.selected) : Color(studioHex: p.bgPanel))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .stroke(active ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: active ? 1.5 : 1)
            )
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(active ? .isSelected : [])
    }

    private func backdropPreviewCard(style: CanvasBackdropStyle, palette p: StudioPalette) -> some View {
        let active = state.canvasBackdrop == style
        return Button {
            state.canvasBackdrop = style
        } label: {
            VStack(alignment: .leading, spacing: 6) {
                Canvas { ctx, size in
                    ctx.fill(Path(CGRect(origin: .zero, size: size)), with: .color(Color(studioHex: p.bgCanvas)))
                    let dotColor = Color(studioHex: p.text2).opacity(p.isDark ? 0.35 : 0.30)
                    switch style {
                    case .dotGrid:
                        for x in stride(from: 8.0, to: size.width, by: 10.0) {
                            for y in stride(from: 8.0, to: size.height, by: 10.0) {
                                ctx.fill(Path(ellipseIn: CGRect(x: x - 1, y: y - 1, width: 2, height: 2)), with: .color(dotColor))
                            }
                        }
                    case .crosshair:
                        var path = Path()
                        for x in stride(from: 12.0, to: size.width, by: 16.0) {
                            for y in stride(from: 10.0, to: size.height, by: 14.0) {
                                path.move(to: CGPoint(x: x - 2.5, y: y))
                                path.addLine(to: CGPoint(x: x + 2.5, y: y))
                                path.move(to: CGPoint(x: x, y: y - 2.5))
                                path.addLine(to: CGPoint(x: x, y: y + 2.5))
                            }
                        }
                        ctx.stroke(path, with: .color(dotColor), lineWidth: 1)
                    case .plain:
                        break
                    }
                    let paperRect = CGRect(x: size.width * 0.34, y: size.height * 0.18, width: size.width * 0.32, height: size.height * 0.64)
                    ctx.fill(Path(roundedRect: paperRect, cornerRadius: 2), with: .color(Color.white.opacity(0.92)))
                }
                .frame(height: 38)
                .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 6, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 0.75))

                HStack(spacing: 4) {
                    Text(style.label)
                        .font(.caption.weight(active ? .semibold : .medium))
                        .foregroundStyle(.primary)
                        .lineLimit(1)
                    Spacer(minLength: 2)
                    if active {
                        Image(systemName: "checkmark.circle.fill")
                            .font(.caption2)
                            .foregroundStyle(Color(studioHex: p.accent))
                    }
                }
            }
            .padding(8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .fill(active ? Color(studioHex: p.selected) : Color(studioHex: p.bgPanel))
            )
            .overlay(
                RoundedRectangle(cornerRadius: 9, style: .continuous)
                    .stroke(active ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: active ? 1.5 : 1)
            )
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(active ? .isSelected : [])
    }

    private func headerAndIdentityForm(_ p: StudioPalette) -> some View {
        @Bindable var state = state
        return Form {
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
                let connected = state.isDriveConfigured
                let statusText: String = {
                    if !state.driveAccounts.isEmpty {
                        let count = state.driveAccounts.count
                        return "Connected (\(count) \(count == 1 ? "account" : "accounts"))"
                    }
                    return connected ? "Connected" : "Not signed in"
                }()
                LabeledContent("Status") {
                    Text(statusText)
                        .foregroundStyle(connected ? Color(studioHex: p.success) : .secondary)
                }
                Text("Sessions automatically save to your local event archive and can share QR links when Google Drive is linked.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }
}
