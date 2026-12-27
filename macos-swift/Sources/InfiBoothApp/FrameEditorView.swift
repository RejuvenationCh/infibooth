import AppKit
import InfiBoothCore
import SwiftUI
import UniformTypeIdentifiers

// MARK: - Commit-on-Enter / Unfocus Input Controls
private struct CommittedNumberField: View {
    let targetID: String
    let label: String
    let value: Double
    let palette: StudioPalette
    var precision: Int = 0
    var readBack: (() -> Double)? = nil
    let onCommit: (Double) -> Void

    var body: some View {
        CommittedNumberFieldBody(
            label: label,
            value: value,
            palette: palette,
            precision: precision,
            readBack: readBack,
            onCommit: onCommit
        )
        .id("\(targetID)-\(label)")
    }
}

private struct CommittedNumberFieldBody: View {
    let label: String
    let value: Double
    let palette: StudioPalette
    var precision: Int = 0
    var readBack: (() -> Double)? = nil
    let onCommit: (Double) -> Void

    @State private var draft: String = ""
    @State private var baselineDraft: String = ""
    @State private var suppressNextBlurCommit: Bool = false
    @FocusState private var isFocused: Bool

    private func formatted(_ val: Double) -> String {
        if precision <= 0 {
            return String(Int(round(val)))
        }
        return String(format: "%.\(precision)f", val)
    }

    private func commit() {
        let cleaned = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard cleaned != baselineDraft else {
            draft = formatted(value)
            return
        }
        if let parsed = Double(cleaned) {
            onCommit(parsed)
            let settled = formatted(readBack?() ?? parsed)
            draft = settled
            baselineDraft = settled
        } else {
            let settled = formatted(value)
            draft = settled
            baselineDraft = settled
        }
    }

    var body: some View {
        HStack(spacing: 4) {
            Text(label)
                .font(.caption2.monospaced())
                .foregroundStyle(.secondary)
                .frame(width: 22, alignment: .leading)
            TextField(label, text: $draft)
                .labelsHidden()
                .textFieldStyle(.plain)
                .font(.caption.monospacedDigit())
                .focused($isFocused)
                .onSubmit {
                    suppressNextBlurCommit = true
                    commit()
                    isFocused = false
                }
                .onExitCommand {
                    suppressNextBlurCommit = true
                    let settled = formatted(value)
                    draft = settled
                    baselineDraft = settled
                    isFocused = false
                }
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 3.5)
        .background(Color(studioHex: palette.bgRaised), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .stroke(isFocused ? Color(studioHex: palette.accent) : Color.clear, lineWidth: 1)
        )
        .onAppear {
            let initial = formatted(value)
            draft = initial
            baselineDraft = initial
        }
        .onChange(of: value) { _, newValue in
            if !isFocused {
                let updated = formatted(newValue)
                draft = updated
                baselineDraft = updated
            }
        }
        .onChange(of: isFocused) { wasFocused, nowFocused in
            if wasFocused && !nowFocused {
                if suppressNextBlurCommit {
                    suppressNextBlurCommit = false
                } else {
                    commit()
                }
            } else if !wasFocused && nowFocused {
                let initial = formatted(value)
                draft = initial
                baselineDraft = initial
                suppressNextBlurCommit = false
            }
        }
    }
}

private struct CommittedTextField: View {
    let targetID: String
    let placeholder: String
    let text: String
    let palette: StudioPalette
    var readBack: (() -> String)? = nil
    let onCommit: (String) -> Void

    var body: some View {
        CommittedTextFieldBody(
            placeholder: placeholder,
            text: text,
            palette: palette,
            readBack: readBack,
            onCommit: onCommit
        )
        .id("\(targetID)-\(placeholder)")
    }
}

private struct CommittedTextFieldBody: View {
    let placeholder: String
    let text: String
    let palette: StudioPalette
    var readBack: (() -> String)? = nil
    let onCommit: (String) -> Void

    @State private var draft: String = ""
    @State private var baselineDraft: String = ""
    @State private var suppressNextBlurCommit: Bool = false
    @FocusState private var isFocused: Bool

    private func commit() {
        guard draft != baselineDraft else { return }
        onCommit(draft)
        let settled = readBack?() ?? draft
        draft = settled
        baselineDraft = settled
    }

    var body: some View {
        TextField(placeholder, text: $draft)
            .textFieldStyle(.plain)
            .font(.callout)
            .focused($isFocused)
            .onSubmit {
                suppressNextBlurCommit = true
                commit()
                isFocused = false
            }
            .onExitCommand {
                suppressNextBlurCommit = true
                draft = text
                baselineDraft = text
                isFocused = false
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .background(Color(studioHex: palette.bgRaised), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .stroke(isFocused ? Color(studioHex: palette.accent) : Color(studioHex: palette.border), lineWidth: 1)
            )
            .onAppear {
                draft = text
                baselineDraft = text
            }
            .onChange(of: text) { _, newValue in
                if !isFocused {
                    draft = newValue
                    baselineDraft = newValue
                }
            }
            .onChange(of: isFocused) { wasFocused, nowFocused in
                if wasFocused && !nowFocused {
                    if suppressNextBlurCommit {
                        suppressNextBlurCommit = false
                    } else {
                        commit()
                    }
                } else if !wasFocused && nowFocused {
                    draft = text
                    baselineDraft = text
                    suppressNextBlurCommit = false
                }
            }
    }
}

// MARK: - Equatable Tiled Drafting Mat (Eliminates 3,000+ Per-Render Canvas Draw Calls)
private struct DraftingMatView: View, Equatable {
    let style: CanvasBackdropStyle
    let bgHex: String
    let markHex: String
    let isDark: Bool

    @MainActor private static var tileCache: [String: NSImage] = [:]

    @MainActor
    private static func patternTile(style: CanvasBackdropStyle, markHex: String, isDark: Bool) -> NSImage {
        let key = "\(style.rawValue):\(markHex):\(isDark)"
        if let cached = tileCache[key] { return cached }
        let step = style == .crosshair ? 28 : 18
        let size = NSSize(width: step, height: step)
        let img = NSImage(size: size, flipped: false) { _ in
            let rgb = StudioPalette.rgbComponents(markHex)
            let alpha: CGFloat = isDark ? 0.09 : 0.12
            NSColor(srgbRed: rgb.r, green: rgb.g, blue: rgb.b, alpha: alpha).set()
            let mid = CGFloat(step) / 2.0
            if style == .crosshair {
                let h = NSBezierPath()
                h.lineWidth = 0.8
                h.move(to: NSPoint(x: mid - 2.5, y: mid))
                h.line(to: NSPoint(x: mid + 2.5, y: mid))
                h.stroke()
                let v = NSBezierPath()
                v.lineWidth = 0.8
                v.move(to: NSPoint(x: mid, y: mid - 2.5))
                v.line(to: NSPoint(x: mid, y: mid + 2.5))
                v.stroke()
            } else {
                NSBezierPath(ovalIn: NSRect(x: mid - 0.8, y: mid - 0.8, width: 1.6, height: 1.6)).fill()
            }
            return true
        }
        tileCache[key] = img
        return img
    }

    var body: some View {
        ZStack {
            Color(studioHex: bgHex)
            if style != .plain {
                Image(nsImage: Self.patternTile(style: style, markHex: markHex, isDark: isDark))
                    .resizable(resizingMode: .tile)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
        }
    }
}

// MARK: - Sample Studio Portrait Generator (For Live Overlay Alignment Verification)
@MainActor
private enum SamplePreviewPhoto {
    private static var cache: [Int: NSImage] = [:]

    static func image(forSlot slot: Int) -> NSImage {
        let key = slot % 4
        if let cached = cache[key] { return cached }
        let hues: [(NSColor, NSColor)] = [
            (NSColor(srgbRed: 0.28, green: 0.34, blue: 0.44, alpha: 1), NSColor(srgbRed: 0.56, green: 0.42, blue: 0.34, alpha: 1)),
            (NSColor(srgbRed: 0.34, green: 0.28, blue: 0.40, alpha: 1), NSColor(srgbRed: 0.62, green: 0.46, blue: 0.36, alpha: 1)),
            (NSColor(srgbRed: 0.22, green: 0.36, blue: 0.34, alpha: 1), NSColor(srgbRed: 0.52, green: 0.44, blue: 0.34, alpha: 1)),
            (NSColor(srgbRed: 0.38, green: 0.30, blue: 0.28, alpha: 1), NSColor(srgbRed: 0.64, green: 0.50, blue: 0.38, alpha: 1)),
        ]
        let (bg, warm) = hues[key]
        let size = NSSize(width: 600, height: 400)
        let img = NSImage(size: size, flipped: false) { rect in
            NSGradient(starting: bg, ending: warm)?.draw(in: rect, angle: -35)
            // Soft silhouette to verify face framing and crop pan/zoom
            NSColor(white: 1.0, alpha: 0.22).setFill()
            NSBezierPath(ovalIn: NSRect(x: 245, y: 195, width: 110, height: 120)).fill()
            NSBezierPath(ovalIn: NSRect(x: 175, y: 30, width: 250, height: 175)).fill()
            return true
        }
        cache[key] = img
        return img
    }
}

// MARK: - Frame Editor Workspace
struct FrameEditorView: View {
    @Environment(StudioAppState.self) private var state
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @ScaledMetric(relativeTo: .caption) private var baseToolSize: CGFloat = 26
    @ScaledMetric(relativeTo: .caption2) private var baseHandleSize: CGFloat = 6.5

    private enum LeftSidebarMode: String, CaseIterable, Identifiable {
        case frames = "Frames"
        case layers = "Layers"
        var id: String { rawValue }
    }

    @State private var sidebarMode: LeftSidebarMode = .frames
    @State private var showLeftSidebar: Bool = true
    @State private var showRightInspector: Bool = true
    @State private var showCustomFrameSheet: Bool = false
    @State private var pendingDeleteTemplate: (filename: String, url: URL, name: String)?
    @State private var pinchStartZoom: CGFloat?
    @State private var snapEnabled: Bool = true
    @State private var gridEnabled: Bool = false
    @State private var guidesEnabled: Bool = true
    @State private var measureEnabled: Bool = true
    @State private var overlayHidden: Bool = false
    @State private var samplePhotoPreview: Bool = false
    @State private var cropMode: Bool = false
    @State private var cutoutBleed: Double = 4.0
    @State private var isDropTargeted: Bool = false
    @State private var editorNotice: String = ""
    @State private var dragStartPos: CGPoint?
    @State private var cropDragStart: CGPoint?
    @State private var resizeStartRect: CGRect?
    @State private var toolTrigger: Int = 0
    @State private var defaultsLoaded: Bool = false
    @State private var keyMonitor: Any?

    private var densityScale: CGFloat { state.effectiveScaleFactor }
    private var toolButtonSize: CGFloat { round(baseToolSize * densityScale) }
    private var handleSize: CGFloat { round(baseHandleSize * densityScale) }

    var body: some View {
        let p = state.palette
        let layersIdeal = round(204 * densityScale)
        let propsIdeal = round(252 * densityScale)

        VStack(spacing: 0) {
            documentContextBar(p)
            Divider()

            HSplitView {
                if state.panelsSwapped {
                    if showRightInspector {
                        propertiesPane(p).frame(minWidth: 185, idealWidth: propsIdeal, maxWidth: 350)
                    }
                    canvasPane(p).frame(minWidth: 240, maxWidth: .infinity)
                    if showLeftSidebar {
                        layersPane(p).frame(minWidth: 150, idealWidth: layersIdeal, maxWidth: 280)
                    }
                } else {
                    if showLeftSidebar {
                        layersPane(p).frame(minWidth: 150, idealWidth: layersIdeal, maxWidth: 280)
                    }
                    canvasPane(p).frame(minWidth: 240, maxWidth: .infinity)
                    if showRightInspector {
                        propertiesPane(p).frame(minWidth: 185, idealWidth: propsIdeal, maxWidth: 350)
                    }
                }
            }
        }
        .sensoryFeedback(.selection, trigger: toolTrigger)
        .onAppear {
            if !defaultsLoaded {
                snapEnabled = state.defaultSnap
                guidesEnabled = state.defaultGuides
                measureEnabled = state.defaultMeasurements
                defaultsLoaded = true
            }
            installEditorKeyMonitor()
            if let cmd = state.pendingFrameCommand {
                state.pendingFrameCommand = nil
                handleFrameCommand(cmd)
            }
        }
        .onDisappear {
            removeEditorKeyMonitor()
        }
        .onChange(of: state.frameCommandSeq) { _, _ in
            guard let cmd = state.pendingFrameCommand else { return }
            state.pendingFrameCommand = nil
            handleFrameCommand(cmd)
        }
        .onChange(of: state.editorToastSeq) { _, _ in
            if !state.editorToastMessage.isEmpty {
                showNotice(state.editorToastMessage)
            }
        }
        .sheet(isPresented: $showCustomFrameSheet) {
            CustomFrameSheet(palette: p) { name, width, height, dpi in
                _ = state.createNewTemplate(name: name, width: width, height: height, dpi: dpi)
                sidebarMode = .layers
                showNotice("Created \(name) (\(width)×\(height) px)")
                toolTrigger += 1
            }
        }
        .alert("Delete Frame?", isPresented: Binding(
            get: { pendingDeleteTemplate != nil },
            set: { if !$0 { pendingDeleteTemplate = nil } }
        )) {
            Button("Cancel", role: .cancel) { pendingDeleteTemplate = nil }
            Button("Delete", role: .destructive) {
                if let item = pendingDeleteTemplate {
                    state.deleteTemplate(url: item.url)
                }
                pendingDeleteTemplate = nil
            }
        } message: {
            Text("This permanently deletes \"\(pendingDeleteTemplate?.name ?? "")\" from your templates folder.")
        }
    }

    // MARK: - Scoped Editor Keyboard Monitor (Nudge, Delete, Copy/Paste, Escape)
    private func installEditorKeyMonitor() {
        removeEditorKeyMonitor()
        let appState = state
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { event in
            guard appState.hasEnteredEvent, appState.activeTab == .frames else { return event }
            guard event.window == NSApp.mainWindow,
                  !(NSApp.keyWindow is NSPanel),
                  NSApp.keyWindow?.attachedSheet == nil,
                  !(NSApp.keyWindow?.firstResponder is NSTextView) else {
                return event
            }
            let flags = event.modifierFlags.intersection([.command, .option, .control, .shift])

            if flags == .command {
                if event.keyCode == 8 { // Cmd+C
                    appState.layerClipboard = appState.editor.copySelectedLayers()
                    return nil
                }
                if event.keyCode == 9 { // Cmd+V
                    appState.editor.pasteLayers(appState.layerClipboard)
                    return nil
                }
                if event.keyCode == 0 { // Cmd+A
                    appState.editor.selectAll()
                    return nil
                }
            }

            if flags.intersection([.command, .option, .control]).isEmpty {
                let step: Double = flags.contains(.shift) ? 10.0 : 1.0
                switch event.keyCode {
                case 123: // Left
                    if !appState.editor.selectedIDs.isEmpty {
                        appState.editor.nudgeSelected(dx: -step, dy: 0)
                        return nil
                    }
                case 124: // Right
                    if !appState.editor.selectedIDs.isEmpty {
                        appState.editor.nudgeSelected(dx: step, dy: 0)
                        return nil
                    }
                case 125: // Down
                    if !appState.editor.selectedIDs.isEmpty {
                        appState.editor.nudgeSelected(dx: 0, dy: step)
                        return nil
                    }
                case 126: // Up
                    if !appState.editor.selectedIDs.isEmpty {
                        appState.editor.nudgeSelected(dx: 0, dy: -step)
                        return nil
                    }
                case 51, 117: // Delete / Forward Delete
                    if !appState.editor.selectedIDs.isEmpty {
                        appState.editor.deleteSelected()
                        return nil
                    }
                case 53: // Escape
                    if cropMode {
                        cropMode = false
                        return nil
                    }
                    if !appState.editor.selectedIDs.isEmpty {
                        appState.editor.selectedIDs = []
                        return nil
                    }
                default:
                    // Single-key studio tools (only when no modifier keys are held)
                    if !flags.contains(.shift), let chars = event.charactersIgnoringModifiers?.lowercased() {
                        switch chars {
                        case "p":
                            _ = appState.editor.addPhotoLayer()
                            sidebarMode = .layers
                            toolTrigger += 1
                            return nil
                        case "t":
                            _ = appState.editor.addTextLayer()
                            sidebarMode = .layers
                            toolTrigger += 1
                            return nil
                        case "c":
                            cropMode.toggle()
                            toolTrigger += 1
                            return nil
                        case "s":
                            samplePhotoPreview.toggle()
                            toolTrigger += 1
                            return nil
                        case "o":
                            overlayHidden.toggle()
                            toolTrigger += 1
                            return nil
                        case "g":
                            gridEnabled.toggle()
                            toolTrigger += 1
                            return nil
                        default:
                            break
                        }
                    }
                }
            }
            return event
        }
    }

    private func handleFrameCommand(_ command: FrameEditorCommand) {
        switch command {
        case .newCustomFrame:
            state.requestGuardedNavigation {
                showCustomFrameSheet = true
            }
        case .importArtwork:
            importArtworkPanel()
        case .autoPlaceFromOverlay:
            if let overlay = state.editor.document.layers.last(where: { $0.type == .image }) {
                runAutoPlacePhotoSlots(forOverlayLayer: overlay)
            } else {
                showNotice("Import a PNG overlay first (⌘I)")
            }
        case .toggleSamplePreview:
            samplePhotoPreview.toggle()
            toolTrigger += 1
        case .toggleOverlayVisibility:
            overlayHidden.toggle()
            toolTrigger += 1
        case .toggleCropMode:
            cropMode.toggle()
            toolTrigger += 1
        case .togglePixelGrid:
            gridEnabled.toggle()
            toolTrigger += 1
        case .toggleGuides:
            guidesEnabled.toggle()
            toolTrigger += 1
        case .toggleSnap:
            snapEnabled.toggle()
            toolTrigger += 1
        case .toggleLeftSidebar:
            showLeftSidebar.toggle()
        case .toggleRightInspector:
            showRightInspector.toggle()
        }
    }

    private func removeEditorKeyMonitor() {
        if let monitor = keyMonitor {
            NSEvent.removeMonitor(monitor)
            keyMonitor = nil
        }
    }

    // MARK: - Responsive Document Context Bar
    private func documentContextBar(_ p: StudioPalette) -> some View {
        HStack(spacing: 6) {
            Button {
                showLeftSidebar.toggle()
            } label: {
                Image(systemName: "sidebar.left")
            }
            .studioButton(p, variant: .subtle, compact: true)
            .help("Toggle Frames & Layers Sidebar (⌘\\)")
            .accessibilityLabel("Toggle Left Sidebar")

            Menu {
                ForEach(state.templates, id: \.filename) { item in
                    Button(item.name) {
                        state.requestGuardedNavigation {
                            state.loadTemplate(url: item.url)
                        }
                    }
                }
                Divider()
                Button("New 2×6 Strip (600×1800)") {
                    state.requestGuardedNavigation {
                        _ = state.createNewTemplate(name: "Untitled 2x6 Strip", width: 600, height: 1800)
                    }
                }
                Button("New 4×6 Portrait (1200×1800)") {
                    state.requestGuardedNavigation {
                        _ = state.createNewTemplate(name: "Untitled 4x6 Portrait", width: 1200, height: 1800)
                    }
                }
                Button("New 4×6 Landscape (1800×1200)") {
                    state.requestGuardedNavigation {
                        _ = state.createNewTemplate(name: "Untitled 4x6 Landscape", width: 1800, height: 1200)
                    }
                }
                Button("New 4×4 Square (1200×1200)") {
                    state.requestGuardedNavigation {
                        _ = state.createNewTemplate(name: "Untitled 4x4 Square", width: 1200, height: 1200)
                    }
                }
                Button("New IG Story / 9:16 (1080×1920)") {
                    state.requestGuardedNavigation {
                        _ = state.createNewTemplate(name: "Untitled IG Story", width: 1080, height: 1920)
                    }
                }
                Divider()
                Button("+ Custom Size…") {
                    state.requestGuardedNavigation {
                        showCustomFrameSheet = true
                    }
                }
            } label: {
                Label(state.editor.document.name + (state.editor.isDirty ? " *" : ""), systemImage: "doc.richtext")
                    .font(.subheadline.weight(.semibold))
                    .symbolRenderingMode(.hierarchical)
                    .lineLimit(1)
            }
            .menuStyle(.borderlessButton)
            .frame(maxWidth: 220, alignment: .leading)

            Spacer(minLength: 4)

            ViewThatFits(in: .horizontal) {
                HStack(spacing: 6) {
                    Text("\(String(state.editor.document.page.dpi)) DPI")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color(studioHex: p.bgRaised), in: Capsule())

                    Button {
                        samplePhotoPreview.toggle()
                    } label: {
                        Label("Sample", systemImage: samplePhotoPreview ? "person.crop.rectangle.fill" : "person.crop.rectangle")
                    }
                    .studioButton(p, variant: samplePhotoPreview ? .primary : .secondary, compact: true)
                    .help("Preview sample photos behind overlay cutouts (S)")
                    .fixedSize()

                    Button {
                        overlayHidden.toggle()
                    } label: {
                        Label(overlayHidden ? "Hidden" : "Overlay", systemImage: overlayHidden ? "eye.slash" : "eye")
                    }
                    .studioButton(p, variant: overlayHidden ? .primary : .secondary, compact: true)
                    .help("Toggle overlay visibility (O)")
                    .fixedSize()

                    undoRedoControlGroup(p)

                    Divider().frame(height: 16)

                    Button("Save") { state.commitAndSaveCurrentTemplate(asCopy: false) }
                        .studioButton(p, variant: .secondary, compact: true)
                        .help("Save Frame (⌘S)")
                        .fixedSize()

                    Button("Save Copy") { state.commitAndSaveCurrentTemplate(asCopy: true) }
                        .studioButton(p, variant: .secondary, compact: true)
                        .help("Save Frame Copy (⇧⌘S)")
                        .fixedSize()

                    Button("Save & Use") {
                        state.commitAndSaveCurrentTemplate(asCopy: false, switchToCapture: true)
                    }
                    .studioButton(p, variant: .primary, compact: true)
                    .help("Save & Use in Capture (⌥⌘S)")
                    .fixedSize()
                }

                HStack(spacing: 5) {
                    undoRedoControlGroup(p)

                    Menu {
                        Button(samplePhotoPreview ? "Hide Sample Photos (S)" : "Preview Sample Photos (S)") { samplePhotoPreview.toggle() }
                        Button(overlayHidden ? "Show Overlay (O)" : "Hide Overlay (O)") { overlayHidden.toggle() }
                        Divider()
                        Button("Save Copy (⇧⌘S)") { state.commitAndSaveCurrentTemplate(asCopy: true) }
                        Button("Save & Use in Capture (⌥⌘S)") {
                            state.commitAndSaveCurrentTemplate(asCopy: false, switchToCapture: true)
                        }
                    } label: {
                        Image(systemName: "ellipsis")
                            .foregroundStyle(Color(studioHex: p.text))
                    }
                    .menuStyle(.borderlessButton)
                    .studioMenuChrome(p)
                    .fixedSize()

                    Button("Save") { state.commitAndSaveCurrentTemplate(asCopy: false) }
                        .studioButton(p, variant: .primary, compact: true)
                        .help("Save Frame (⌘S)")
                        .fixedSize()
                }
            }

            Button {
                showRightInspector.toggle()
            } label: {
                Image(systemName: "sidebar.right")
            }
            .studioButton(p, variant: .subtle, compact: true)
            .help("Toggle Properties Inspector (⌥⌘\\)")
            .accessibilityLabel("Toggle Right Inspector")
        }
        .padding(.horizontal, 10)
        .padding(.vertical, 6)
        .background(Color(studioHex: p.bgChrome))
    }

    private func undoRedoControlGroup(_ p: StudioPalette) -> some View {
        HStack(spacing: 3) {
            Button {
                _ = state.editor.undo()
                toolTrigger += 1
            } label: {
                Image(systemName: "arrow.uturn.backward")
            }
            .studioButton(p, variant: .secondary, compact: true)
            .disabled(state.editor.undoStack.isEmpty)
            .help("Undo (⌘Z)")
            .accessibilityLabel("Undo")

            Button {
                _ = state.editor.redo()
                toolTrigger += 1
            } label: {
                Image(systemName: "arrow.uturn.forward")
            }
            .studioButton(p, variant: .secondary, compact: true)
            .disabled(state.editor.redoStack.isEmpty)
            .help("Redo (⇧⌘Z)")
            .accessibilityLabel("Redo")
        }
        .fixedSize()
    }

    // MARK: - Frames & Layers Sidebar
    private func layersPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            HStack(spacing: 3) {
                ForEach(LeftSidebarMode.allCases) { mode in
                    let active = sidebarMode == mode
                    Button {
                        sidebarMode = mode
                    } label: {
                        Text(mode.rawValue)
                            .font(.caption.weight(active ? .semibold : .medium))
                            .foregroundStyle(Color(studioHex: active ? p.text : p.text2))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 5)
                            .background(
                                RoundedRectangle(cornerRadius: 6, style: .continuous)
                                    .fill(active ? Color(studioHex: p.bgPanel) : .clear)
                            )
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(3)
            .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .background(Color(studioHex: p.bgChrome))
            Divider()

            if sidebarMode == .frames {
                framesLibraryContent(p)
            } else {
                layersListContent(p)
            }
        }
        .background(Color(studioHex: p.bgPanel))
    }

    private func framesLibraryContent(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            VStack(spacing: 6) {
                if let evName = state.activeEvent?.name {
                    HStack {
                        Text(evName)
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                        Spacer()
                        Text("\(state.templates.count)")
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }

                Menu {
                    Button("2×6 Photo Strip (600×1800)") {
                        state.requestGuardedNavigation {
                            _ = state.createNewTemplate(name: "Untitled 2x6 Strip", width: 600, height: 1800)
                        }
                    }
                    Button("4×6 Portrait (1200×1800)") {
                        state.requestGuardedNavigation {
                            _ = state.createNewTemplate(name: "Untitled 4x6 Portrait", width: 1200, height: 1800)
                        }
                    }
                    Button("4×6 Landscape (1800×1200)") {
                        state.requestGuardedNavigation {
                            _ = state.createNewTemplate(name: "Untitled 4x6 Landscape", width: 1800, height: 1200)
                        }
                    }
                    Button("4×4 Square (1200×1200)") {
                        state.requestGuardedNavigation {
                            _ = state.createNewTemplate(name: "Untitled 4x4 Square", width: 1200, height: 1200)
                        }
                    }
                    Button("IG Story / 9:16 (1080×1920)") {
                        state.requestGuardedNavigation {
                            _ = state.createNewTemplate(name: "Untitled IG Story", width: 1080, height: 1920)
                        }
                    }
                    Divider()
                    Button("+ Custom Size…") {
                        state.requestGuardedNavigation {
                            showCustomFrameSheet = true
                        }
                    }
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "plus")
                            .font(.caption.weight(.semibold))
                        Text("Create New Frame")
                            .font(.callout.weight(.medium))
                        Spacer()
                        Image(systemName: "chevron.down")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(.secondary)
                    }
                    .foregroundStyle(Color(studioHex: p.text))
                }
                .menuStyle(.borderlessButton)
                .studioMenuChrome(p)

                if !state.sharedTemplates.isEmpty {
                    Menu {
                        ForEach(state.sharedTemplates, id: \.filename) { shared in
                            Button(shared.name) {
                                state.requestGuardedNavigation {
                                    state.importSharedTemplate(url: shared.url)
                                }
                            }
                        }
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: "square.and.arrow.down")
                                .font(.caption.weight(.medium))
                            Text("Import Shared Frame")
                                .font(.callout.weight(.medium))
                            Spacer()
                            Image(systemName: "chevron.down")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.secondary)
                        }
                        .foregroundStyle(Color(studioHex: p.text))
                    }
                    .menuStyle(.borderlessButton)
                    .studioMenuChrome(p)
                }
            }
            .padding(8)

            Divider()

            if state.templates.isEmpty {
                ContentUnavailableView {
                    Label("No Event Frames", systemImage: "photo.on.rectangle.angled")
                } description: {
                    Text("Frames here belong only to \(state.activeEvent?.name ?? "this event"). Create one or import a shared frame above.")
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVStack(spacing: 10) {
                        ForEach(state.templates, id: \.filename) { item in
                            let isActive = state.activeTemplateURL == item.url
                            FrameCanvasPickerCard(
                                name: item.name,
                                url: item.url,
                                isActive: isActive,
                                revision: state.templateThumbnailRevision,
                                palette: p,
                                onSelect: {
                                    state.requestGuardedNavigation {
                                        state.loadTemplate(url: item.url)
                                    }
                                },
                                onOpenLayers: {
                                    state.requestGuardedNavigation {
                                        state.loadTemplate(url: item.url)
                                        sidebarMode = .layers
                                    }
                                },
                                onDuplicate: {
                                    state.requestGuardedNavigation {
                                        state.duplicateTemplate(url: item.url)
                                    }
                                },
                                onDelete: {
                                    pendingDeleteTemplate = item
                                }
                            )
                        }
                    }
                    .padding(8)
                }
                .scrollContentBackground(.hidden)
            }
        }
    }

    private func layersListContent(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            if state.editor.document.layers.isEmpty {
                ContentUnavailableView {
                    Label("No Layers", systemImage: "square.stack.3d.up")
                } description: {
                    Text("Drop a PNG overlay onto the canvas or use the tool rail to add photo slots, artwork, or text.")
                } actions: {
                    Button("Add Photo Slot") {
                        _ = state.editor.addPhotoLayer()
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.small)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                List {
                    let reversedLayers = Array(state.editor.document.layers.reversed())
                    ForEach(reversedLayers) { layer in
                        layerRow(layer, p: p)
                    }
                    .onMove { indices, destination in
                        guard let srcReversed = indices.first, srcReversed < reversedLayers.count else { return }
                        let count = reversedLayers.count
                        let movedID = reversedLayers[srcReversed].id
                        let targetReversed = destination > srcReversed ? destination - 1 : destination
                        let docTarget = max(0, min(count - 1, count - 1 - targetReversed))
                        state.editor.reorderLayer(id: movedID, toIndex: docTarget)
                    }
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
            }

            Divider()

            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 5) {
                    Button("Front") {
                        if let id = state.editor.selectedIDs.first { state.editor.moveLayer(id: id, delta: 1) }
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    .disabled(state.editor.selectedIDs.isEmpty)
                    .help("Bring Forward (⌘])")

                    Button("Back") {
                        if let id = state.editor.selectedIDs.first { state.editor.moveLayer(id: id, delta: -1) }
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    .disabled(state.editor.selectedIDs.isEmpty)
                    .help("Send Backward (⌘[)")

                    Button {
                        state.editor.duplicateSelected()
                        toolTrigger += 1
                    } label: {
                        Image(systemName: "plus.square.on.square")
                    }
                    .studioButton(p, variant: .secondary, compact: true)
                    .disabled(state.editor.selectedIDs.isEmpty)
                    .help("Duplicate Layer (⌘D)")
                    .accessibilityLabel("Duplicate layer")

                    Button {
                        state.editor.deleteSelected()
                        toolTrigger += 1
                    } label: {
                        Image(systemName: "trash")
                    }
                    .studioButton(p, variant: .destructive, compact: true)
                    .disabled(state.editor.selectedIDs.isEmpty)
                    .help("Delete Layer (⌫)")
                    .accessibilityLabel("Delete layer")
                }

                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text("Strip / Document")
                            .font(.caption.weight(.semibold))
                        Spacer()
                        if !state.editor.selectedIDs.isEmpty {
                            Button("Edit Strip") {
                                state.editor.selectedIDs = []
                            }
                            .buttonStyle(.link)
                            .font(.caption2)
                        }
                    }
                    Text("\(String(state.editor.document.page.width)) × \(String(state.editor.document.page.height)) px · \(state.editor.document.placementCount) placements")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }
            .padding(10)
            .background(Color(studioHex: p.bgChrome))
        }
    }

    private func layerRow(_ layer: LayoutLayer, p: StudioPalette) -> some View {
        let isSel = state.editor.selectedIDs.contains(layer.id)
        return HStack(spacing: 8) {
            Image(systemName: layerSymbol(layer.type))
                .font(.caption)
                .symbolRenderingMode(.hierarchical)
                .foregroundStyle(layerDotColor(layer.type, p: p))
                .accessibilityHidden(true)

            Text(layer.name)
                .font(.callout.weight(isSel ? .semibold : .regular))
                .foregroundStyle(isSel ? Color(studioHex: p.text) : Color(studioHex: p.text2))
                .lineLimit(1)

            Spacer()

            Button {
                toggleVisibility(layer.id)
            } label: {
                Image(systemName: layer.visible ? "eye" : "eye.slash")
                    .font(.caption)
                    .foregroundStyle(layer.visible ? Color(studioHex: p.text3) : Color(studioHex: p.error))
            }
            .buttonStyle(.plain)
            .help(layer.visible ? "Hide layer" : "Show layer")
            .accessibilityLabel(layer.visible ? "Hide \(layer.name)" : "Show \(layer.name)")

            Button {
                toggleLock(layer.id)
            } label: {
                Image(systemName: layer.locked ? "lock.fill" : "lock.open")
                    .font(.caption)
                    .foregroundStyle(layer.locked ? Color(studioHex: p.accent) : Color(studioHex: p.text3))
            }
            .buttonStyle(.plain)
            .help(layer.locked ? "Unlock layer" : "Lock layer")
            .accessibilityLabel(layer.locked ? "Unlock \(layer.name)" : "Lock \(layer.name)")
        }
        .padding(.vertical, 3)
        .padding(.horizontal, 6)
        .background(
            RoundedRectangle(cornerRadius: 6, style: .continuous)
                .fill(isSel ? Color(studioHex: p.selected) : .clear)
        )
        .contentShape(Rectangle())
        .onTapGesture {
            let additive = NSEvent.modifierFlags.contains(.command) || NSEvent.modifierFlags.contains(.shift)
            state.editor.toggleSelection(id: layer.id, additive: additive)
        }
        .accessibilityElement(children: .combine)
        .accessibilityAction(named: layer.visible ? "Hide Layer" : "Show Layer") {
            toggleVisibility(layer.id)
        }
        .accessibilityAction(named: layer.locked ? "Unlock Layer" : "Lock Layer") {
            toggleLock(layer.id)
        }
        .listRowBackground(Color.clear)
        .listRowSeparator(.hidden)
        .listRowInsets(EdgeInsets(top: 2, leading: 6, bottom: 2, trailing: 6))
    }

    // MARK: - Studio Canvas + Floating Liquid Glass Chrome
    private func canvasPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            GeometryReader { geo in
                let doc = state.editor.document
                let railClearance: CGFloat = toolButtonSize + 24
                let dockClearance: CGFloat = toolButtonSize + 28
                let availW = max(160, geo.size.width - railClearance - 24)
                let availH = max(160, geo.size.height - dockClearance - 14)
                let fitScale = min(
                    max(0.05, availW / CGFloat(doc.page.width)),
                    max(0.05, availH / CGFloat(doc.page.height))
                )
                let scale = fitScale * state.canvasZoom
                let artW = CGFloat(doc.page.width) * scale
                let artH = CGFloat(doc.page.height) * scale

                ZStack {
                    DraftingMatView(
                        style: state.canvasBackdrop,
                        bgHex: p.bgCanvas,
                        markHex: p.text,
                        isDark: p.isDark
                    )
                    .equatable()

                    ScrollView([.horizontal, .vertical], showsIndicators: true) {
                        ZStack {
                            ZStack(alignment: .topLeading) {
                                Rectangle()
                                    .fill(Color(red: 0.98, green: 0.98, blue: 0.97))
                                    .shadow(color: .black.opacity(p.isDark ? 0.55 : 0.18), radius: 22, y: 10)

                                ForEach(doc.layers) { layer in
                                    if layer.visible && !(overlayHidden && layer.type == .image && layer.x == 0 && layer.y == 0) {
                                        layerCanvasView(layer, doc: doc, scale: scale, p: p)
                                    }
                                }

                                if gridEnabled {
                                    pixelGridOverlay(scale: scale)
                                }

                                if guidesEnabled {
                                    centerAndSafeGuidesOverlay()
                                }

                                if measureEnabled, state.editor.selectedIDs.count == 1,
                                   let sel = doc.layers.first(where: { $0.id == state.editor.selectedIDs[0] }) {
                                    smartMeasurementsOverlay(layer: sel, doc: doc, scale: scale)
                                }
                            }
                            .frame(width: artW, height: artH)
                        }
                        .frame(
                            width: max(geo.size.width, artW + railClearance + 80),
                            height: max(geo.size.height, artH + dockClearance + 80)
                        )
                        .contentShape(Rectangle())
                        .onTapGesture { state.editor.selectedIDs = [] }
                    }

                    HStack {
                        floatingToolRail(p)
                            .padding(.leading, 12)
                        Spacer()
                    }

                    VStack {
                        Spacer()
                        floatingBottomDock(p)
                            .padding(.bottom, 12)
                    }

                    if isDropTargeted {
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .stroke(Color(studioHex: p.accent), style: StrokeStyle(lineWidth: 2, dash: [6, 4]))
                            .padding(10)
                            .allowsHitTesting(false)
                    }
                }
                .contentShape(Rectangle())
                .onTapGesture { state.editor.selectedIDs = [] }
                .onDrop(of: [.fileURL], isTargeted: $isDropTargeted) { providers in
                    handleCanvasDrop(providers)
                }
                .gesture(
                    MagnifyGesture()
                        .onChanged { value in
                            if pinchStartZoom == nil { pinchStartZoom = state.canvasZoom }
                            let base = pinchStartZoom ?? 1.0
                            state.canvasZoom = min(3.0, max(0.35, base * value.magnification))
                        }
                        .onEnded { _ in pinchStartZoom = nil }
                )
            }

            Divider()
            HStack(spacing: 10) {
                Text("\(state.editor.document.name)  ·  \(String(state.editor.document.page.width))×\(String(state.editor.document.page.height))  ·  \(Int(round(state.canvasZoom * 100)))%")
                    .contentTransition(.numericText())
                    .lineLimit(1)
                if !editorNotice.isEmpty {
                    Text("·  \(editorNotice)")
                        .foregroundStyle(Color(studioHex: p.accent))
                        .lineLimit(1)
                }
                Spacer()
                Text(cropMode ? "Crop Mode: drag photo to pan (Esc to exit)" : "\(state.editor.document.placementCount) placements  ·  \(state.editor.document.captureCount) photos")
                    .lineLimit(1)
            }
            .font(.caption2.monospacedDigit())
            .foregroundStyle(.secondary)
            .padding(.horizontal, 12)
            .padding(.vertical, 5)
            .background(Color(studioHex: p.bgPanel))
        }
    }

    private func floatingToolRail(_ p: StudioPalette) -> some View {
        AdaptiveGlassContainer(spacing: 6) {
            VStack(spacing: 2) {
                glassToolButton("photo.badge.plus", label: "Add Photo Slot (P)", active: false, p: p) {
                    _ = state.editor.addPhotoLayer()
                    sidebarMode = .layers
                    toolTrigger += 1
                }
                glassToolButton("square.on.square", label: "Import PNG Overlay or Background (⌘I)", active: false, p: p) {
                    importArtworkPanel()
                }
                glassToolButton("rectangle.3.group", label: "Auto-Place Photo Slots Behind Overlay (⇧⌘P)", active: false, p: p) {
                    if let overlay = state.editor.document.layers.last(where: { $0.type == .image }) {
                        runAutoPlacePhotoSlots(forOverlayLayer: overlay)
                    } else {
                        importArtworkPanel()
                    }
                }
                glassToolButton("textformat", label: "Add Text Layer (T)", active: false, p: p) {
                    _ = state.editor.addTextLayer()
                    sidebarMode = .layers
                    toolTrigger += 1
                }
                Divider().frame(width: 16).padding(.vertical, 2)
                glassToolButton("crop", label: "Crop & Pan Photo Inside Slot (C)", active: cropMode, p: p) {
                    cropMode.toggle()
                    toolTrigger += 1
                }
            }
            .padding(4)
            .adaptiveGlassRoundedRect(cornerRadius: 10, interactive: true, fallbackColor: Color(studioHex: p.bgPanel))
        }
    }

    private func floatingBottomDock(_ p: StudioPalette) -> some View {
        @Bindable var state = state
        return AdaptiveGlassContainer(spacing: 6) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 2) {
                    dockAidButtons(p)
                    Divider().frame(height: 14).padding(.horizontal, 3)
                    glassToolButton("minus.magnifyingglass", label: "Zoom Out (⌘-)", active: false, p: p) {
                        setZoom(max(0.35, state.canvasZoom - 0.15))
                    }
                    Slider(value: $state.canvasZoom, in: 0.35...3.0)
                        .controlSize(.mini)
                        .frame(width: 78)
                    glassToolButton("plus.magnifyingglass", label: "Zoom In (⌘+)", active: false, p: p) {
                        setZoom(min(3.0, state.canvasZoom + 0.15))
                    }
                    Text("\(Int(round(state.canvasZoom * 100)))%")
                        .font(.caption2.weight(.medium).monospacedDigit())
                        .foregroundStyle(.secondary)
                        .frame(minWidth: 34)
                        .contentTransition(.numericText())
                    Button("Fit") { setZoom(1.0) }
                        .buttonStyle(.plain)
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(.primary)
                        .padding(.horizontal, 6)
                        .frame(height: toolButtonSize)
                        .help("Reset Zoom to Fit")
                }
                HStack(spacing: 2) {
                    dockAidButtons(p)
                    Divider().frame(height: 14).padding(.horizontal, 2)
                    Button("Fit") { setZoom(1.0) }
                        .buttonStyle(.plain)
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(.primary)
                        .padding(.horizontal, 5)
                        .frame(height: toolButtonSize)
                }
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 3)
            .adaptiveGlassCapsule(interactive: true, fallbackColor: Color(studioHex: p.bgPanel))
        }
    }

    @ViewBuilder
    private func dockAidButtons(_ p: StudioPalette) -> some View {
        glassToolButton("scope", label: "Smart Snap (⌘')", active: snapEnabled, p: p) {
            snapEnabled.toggle()
            toolTrigger += 1
        }
        glassToolButton("grid", label: "Pixel Grid (G)", active: gridEnabled, p: p) {
            gridEnabled.toggle()
            toolTrigger += 1
        }
        glassToolButton("viewfinder", label: "Center & Print-Safe Guides (⌘;)", active: guidesEnabled, p: p) {
            guidesEnabled.toggle()
            toolTrigger += 1
        }
        glassToolButton("ruler", label: "Live Measurements", active: measureEnabled, p: p) {
            measureEnabled.toggle()
            toolTrigger += 1
        }
    }

    private func glassToolButton(
        _ symbol: String,
        label: String,
        active: Bool,
        p: StudioPalette,
        action: @escaping () -> Void
    ) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.caption.weight(.medium))
                .symbolRenderingMode(.hierarchical)
                .foregroundStyle(active ? Color(studioHex: p.accent) : .primary)
                .frame(width: toolButtonSize, height: toolButtonSize)
                .background(
                    RoundedRectangle(cornerRadius: 6, style: .continuous)
                        .fill(active ? Color(studioHex: p.accent).opacity(0.16) : .clear)
                )
        }
        .buttonStyle(.plain)
        .help(label)
        .accessibilityLabel(label)
        .accessibilityAddTraits(active ? .isSelected : [])
    }

    // MARK: - Canvas Layers & Interactive Handles
    @ViewBuilder
    private func layerCanvasView(_ layer: LayoutLayer, doc: LayoutDocument, scale: CGFloat, p: StudioPalette) -> some View {
        let isSel = state.editor.selectedIDs.contains(layer.id)
        let w = CGFloat(layer.width) * scale
        let h = CGFloat(layer.height) * scale
        let x = CGFloat(layer.x) * scale
        let y = CGFloat(layer.y) * scale

        ZStack {
            switch layer.type {
            case .photo:
                let srcIndex = layer.source ?? 0
                let previewImg: NSImage? = {
                    if srcIndex < state.capturedPhotos.count { return state.capturedPhotos[srcIndex] }
                    if samplePhotoPreview { return SamplePreviewPhoto.image(forSlot: srcIndex) }
                    return nil
                }()
                if let previewImg {
                    let crop = layer.crop ?? LayoutCrop()
                    let imgW = max(1, previewImg.size.width)
                    let imgH = max(1, previewImg.size.height)
                    let zoom = CGFloat(max(1.0, crop.zoom))
                    let baseScale = max(w / imgW, h / imgH) * zoom
                    let drawW = imgW * baseScale
                    let drawH = imgH * baseScale
                    let clampedX = min(1.0, max(0.0, CGFloat(crop.x)))
                    let clampedY = min(1.0, max(0.0, CGFloat(crop.y)))
                    let dx = -(drawW - w) * clampedX
                    let dy = -(drawH - h) * clampedY
                    ZStack(alignment: .topLeading) {
                        Image(nsImage: previewImg)
                            .resizable()
                            .frame(width: drawW, height: drawH)
                            .offset(x: dx, y: dy)
                    }
                    .frame(width: w, height: h, alignment: .topLeading)
                    .clipped()
                } else {
                    RoundedRectangle(cornerRadius: 2)
                        .fill(Color(white: 0.88))
                        .overlay(
                            VStack(spacing: 4) {
                                Image(systemName: "person.2.fill")
                                    .font(.system(size: max(12, min(w, h) * 0.22)))
                                    .foregroundStyle(Color(white: 0.42))
                                    .accessibilityHidden(true)
                                Text("Slot \(srcIndex + 1)")
                                    .font(.caption2.weight(.medium).monospacedDigit())
                                    .foregroundStyle(Color(white: 0.35))
                            }
                        )
                }
            case .image:
                if let key = layer.asset, let asset = doc.assets[key], let nsImg = CollageRenderer.decodeDataURI(asset.data) {
                    Image(nsImage: nsImg)
                        .resizable()
                        .aspectRatio(contentMode: (layer.fit ?? "contain") == "cover" ? .fill : .fit)
                } else {
                    Color.gray.opacity(0.25)
                }
            case .text:
                Text(layer.text ?? "Text")
                    .font(.system(size: max(8, CGFloat(layer.fontSize ?? 36) * scale), weight: layer.bold == true ? .bold : .regular))
                    .italic(layer.italic == true)
                    .foregroundStyle(Color(studioHex: layer.color ?? "#181B21"))
                    .multilineTextAlignment(layer.align == "left" ? .leading : (layer.align == "right" ? .trailing : .center))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(width: w, height: h)
        .clipped()
        .opacity(layer.opacity)
        .overlay(
            Rectangle()
                .stroke(
                    isSel ? (cropMode && layer.type == .photo ? Color(studioHex: p.success) : Color(studioHex: p.accent)) : .clear,
                    style: cropMode && layer.type == .photo ? StrokeStyle(lineWidth: 2, dash: [5, 3]) : StrokeStyle(lineWidth: 1.5)
                )
        )
        .overlay {
            if isSel && !layer.locked && !cropMode {
                cornerHandlesOverlay(layer: layer, width: w, height: h, scale: scale, p: p)
            }
        }
        .rotationEffect(.degrees(layer.rotation))
        .offset(x: x, y: y)
        .onTapGesture {
            let additive = NSEvent.modifierFlags.contains(.command) || NSEvent.modifierFlags.contains(.shift)
            state.editor.toggleSelection(id: layer.id, additive: additive)
        }
        .gesture(
            DragGesture()
                .onChanged { value in
                    guard !layer.locked else { return }
                    if cropMode && layer.type == .photo {
                        if cropDragStart == nil {
                            state.editor.beginUndoTransaction()
                            let cur = layer.crop ?? LayoutCrop()
                            cropDragStart = CGPoint(x: cur.x, y: cur.y)
                            state.editor.selectedIDs = [layer.id]
                        }
                        guard let start = cropDragStart else { return }
                        let dx = -Double(value.translation.width / max(1, w))
                        let dy = -Double(value.translation.height / max(1, h))
                        state.editor.setPhotoCrop(
                            id: layer.id,
                            x: start.x + dx,
                            y: start.y + dy,
                            recordUndo: false
                        )
                        return
                    }

                    if dragStartPos == nil {
                        state.editor.beginUndoTransaction()
                        dragStartPos = CGPoint(x: layer.x, y: layer.y)
                        if !state.editor.selectedIDs.contains(layer.id) {
                            state.editor.selectedIDs = [layer.id]
                        }
                    }
                    let start = dragStartPos!
                    var nx = start.x + Double(value.translation.width / scale)
                    var ny = start.y + Double(value.translation.height / scale)
                    if snapEnabled {
                        let cx = (Double(doc.page.width) - layer.width) / 2.0
                        let cy = (Double(doc.page.height) - layer.height) / 2.0
                        if abs(nx - cx) < 12 { nx = cx }
                        if abs(ny - cy) < 12 { ny = cy }
                        if abs(nx) < 12 { nx = 0 }
                        if abs(ny) < 12 { ny = 0 }
                    }
                    if gridEnabled {
                        nx = (nx / 20.0).rounded() * 20.0
                        ny = (ny / 20.0).rounded() * 20.0
                    }
                    state.editor.updateLayer(id: layer.id, recordUndo: false) {
                        $0.x = nx
                        $0.y = ny
                    }
                }
                .onEnded { _ in
                    dragStartPos = nil
                    cropDragStart = nil
                }
        )
    }

    private func cornerHandlesOverlay(layer: LayoutLayer, width: CGFloat, height: CGFloat, scale: CGFloat, p: StudioPalette) -> some View {
        ZStack {
            resizeHandle(layer: layer, corner: .topLeft, pos: CGPoint(x: 0, y: 0), scale: scale, p: p)
            resizeHandle(layer: layer, corner: .topRight, pos: CGPoint(x: width, y: 0), scale: scale, p: p)
            resizeHandle(layer: layer, corner: .bottomLeft, pos: CGPoint(x: 0, y: height), scale: scale, p: p)
            resizeHandle(layer: layer, corner: .bottomRight, pos: CGPoint(x: width, y: height), scale: scale, p: p)
        }
    }

    private enum ResizeCorner { case topLeft, topRight, bottomLeft, bottomRight }

    private func resizeHandle(
        layer: LayoutLayer,
        corner: ResizeCorner,
        pos: CGPoint,
        scale: CGFloat,
        p: StudioPalette
    ) -> some View {
        Rectangle()
            .fill(Color.white)
            .frame(width: handleSize, height: handleSize)
            .overlay(Rectangle().stroke(Color(studioHex: p.accent), lineWidth: 1.5))
            .position(pos)
            .gesture(
                DragGesture()
                    .onChanged { value in
                        if resizeStartRect == nil {
                            state.editor.beginUndoTransaction()
                            resizeStartRect = CGRect(x: layer.x, y: layer.y, width: layer.width, height: layer.height)
                        }
                        guard let start = resizeStartRect else { return }
                        let dx = Double(value.translation.width / scale)
                        let dy = Double(value.translation.height / scale)
                        let startX = Double(start.origin.x)
                        let startY = Double(start.origin.y)
                        let startW = max(24.0, Double(start.size.width))
                        let startH = max(24.0, Double(start.size.height))
                        let ratio = startW / startH
                        let keepAspect = (layer.lockAspectRatio == true) || NSEvent.modifierFlags.contains(.shift)
                        let minW = keepAspect ? max(24.0, (24.0 * ratio).rounded(.up)) : 24.0
                        let minH = keepAspect ? max(24.0, (24.0 / ratio).rounded(.up)) : 24.0

                        var nx = startX
                        var ny = startY
                        var nw = startW
                        var nh = startH

                        let rawW: Double
                        let rawH: Double
                        switch corner {
                        case .topLeft:
                            rawW = startW - dx
                            rawH = startH - dy
                        case .topRight:
                            rawW = startW + dx
                            rawH = startH - dy
                        case .bottomLeft:
                            rawW = startW - dx
                            rawH = startH + dy
                        case .bottomRight:
                            rawW = startW + dx
                            rawH = startH + dy
                        }

                        if keepAspect {
                            if (abs(dx) / startW) >= (abs(dy) / startH) {
                                nw = max(minW, rawW)
                                nh = max(minH, (nw / ratio).rounded())
                            } else {
                                nh = max(minH, rawH)
                                nw = max(minW, (nh * ratio).rounded())
                            }
                        } else {
                            nw = max(24.0, rawW)
                            nh = max(24.0, rawH)
                        }

                        switch corner {
                        case .topLeft:
                            nx = startX + (startW - nw)
                            ny = startY + (startH - nh)
                        case .topRight:
                            ny = startY + (startH - nh)
                        case .bottomLeft:
                            nx = startX + (startW - nw)
                        case .bottomRight:
                            break
                        }

                        state.editor.updateLayer(id: layer.id, recordUndo: false) {
                            $0.x = nx.rounded()
                            $0.y = ny.rounded()
                            $0.width = nw.rounded()
                            $0.height = nh.rounded()
                        }
                    }
                    .onEnded { _ in
                        resizeStartRect = nil
                    }
            )
    }

    private func pixelGridOverlay(scale: CGFloat) -> some View {
        Canvas { ctx, size in
            let step = max(12, 40 * scale)
            var x = step
            while x < size.width {
                var path = Path()
                path.move(to: CGPoint(x: x, y: 0))
                path.addLine(to: CGPoint(x: x, y: size.height))
                ctx.stroke(path, with: .color(.black.opacity(0.12)), lineWidth: 0.75)
                x += step
            }
            var y = step
            while y < size.height {
                var path = Path()
                path.move(to: CGPoint(x: 0, y: y))
                path.addLine(to: CGPoint(x: size.width, y: y))
                ctx.stroke(path, with: .color(.black.opacity(0.12)), lineWidth: 0.75)
                y += step
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    private func centerAndSafeGuidesOverlay() -> some View {
        Canvas { ctx, size in
            var cx = Path()
            cx.move(to: CGPoint(x: size.width / 2, y: 0))
            cx.addLine(to: CGPoint(x: size.width / 2, y: size.height))
            var cy = Path()
            cy.move(to: CGPoint(x: 0, y: size.height / 2))
            cy.addLine(to: CGPoint(x: size.width, y: size.height / 2))
            ctx.stroke(cx, with: .color(Color.blue.opacity(0.35)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))
            ctx.stroke(cy, with: .color(Color.blue.opacity(0.35)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))
            let safe = CGRect(x: size.width * 0.05, y: size.height * 0.05, width: size.width * 0.9, height: size.height * 0.9)
            ctx.stroke(Path(safe), with: .color(Color.green.opacity(0.4)), style: StrokeStyle(lineWidth: 1, dash: [4, 4]))
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    private func smartMeasurementsOverlay(layer: LayoutLayer, doc: LayoutDocument, scale: CGFloat) -> some View {
        let magenta = Color(red: 0.95, green: 0.16, blue: 0.56)
        let lx = CGFloat(layer.x) * scale
        let ly = CGFloat(layer.y) * scale
        let lw = CGFloat(layer.width) * scale
        let lh = CGFloat(layer.height) * scale
        let artW = CGFloat(doc.page.width) * scale
        let artH = CGFloat(doc.page.height) * scale

        return ZStack(alignment: .topLeading) {
            Canvas { ctx, _ in
                var p1 = Path(); p1.move(to: CGPoint(x: 0, y: ly + lh / 2)); p1.addLine(to: CGPoint(x: lx, y: ly + lh / 2))
                var p2 = Path(); p2.move(to: CGPoint(x: lx + lw, y: ly + lh / 2)); p2.addLine(to: CGPoint(x: artW, y: ly + lh / 2))
                var p3 = Path(); p3.move(to: CGPoint(x: lx + lw / 2, y: 0)); p3.addLine(to: CGPoint(x: lx + lw / 2, y: ly))
                var p4 = Path(); p4.move(to: CGPoint(x: lx + lw / 2, y: ly + lh)); p4.addLine(to: CGPoint(x: lx + lw / 2, y: artH))
                for path in [p1, p2, p3, p4] {
                    ctx.stroke(path, with: .color(magenta), lineWidth: 1)
                }
            }
            Text("\(String(Int(round(layer.width)))) × \(String(Int(round(layer.height))))")
                .font(.caption2.weight(.semibold).monospacedDigit())
                .foregroundStyle(.white)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(magenta, in: RoundedRectangle(cornerRadius: 4, style: .continuous))
                .position(x: lx + lw / 2, y: ly + lh + 14)
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    // MARK: - Live Properties & Strip Inspector (Commit on Enter / Unfocus)
    private func propertiesPane(_ p: StudioPalette) -> some View {
        let selectedLayer = state.editor.selectedIDs.first.flatMap { id in
            state.editor.document.layers.first(where: { $0.id == id })
        }

        return VStack(spacing: 0) {
            HStack {
                Text(selectedLayer == nil ? "Strip Setup" : "Properties")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                if state.editor.selectedIDs.count > 1 {
                    Text("\(state.editor.selectedIDs.count) selected")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                } else if let layer = selectedLayer {
                    Text(layer.name)
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(Color(studioHex: p.bgChrome))
            Divider()

            ScrollView {
                VStack(alignment: .leading, spacing: 11) {
                    if let layer = selectedLayer {
                        layerPropertiesSection(layer, p: p)
                    } else {
                        stripDocumentSection(p)
                    }

                    Divider()

                    VStack(alignment: .leading, spacing: 6) {
                        Text("Align & Space")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)
                        Text(state.editor.selectedIDs.count > 1
                             ? "Align \(state.editor.selectedIDs.count) layers to selection:"
                             : "Align layer to canvas (⌘-click to multi-select):")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                        HStack(spacing: 5) {
                            alignBtn("Left", .left)
                            alignBtn("Center", .center)
                            alignBtn("Right", .right)
                        }
                        HStack(spacing: 5) {
                            alignBtn("Top", .top)
                            alignBtn("Middle", .middle)
                            alignBtn("Bottom", .bottom)
                        }
                        Text("Even spacing (⌘-click 3+ layers):")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                            .padding(.top, 2)
                        HStack(spacing: 5) {
                            Button("Space Across") {
                                state.editor.distributeSelected(.horizontal)
                                toolTrigger += 1
                            }
                            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                            .disabled(state.editor.selectedIDs.count < 3)

                            Button("Space Down") {
                                state.editor.distributeSelected(.vertical)
                                toolTrigger += 1
                            }
                            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                            .disabled(state.editor.selectedIDs.count < 3)
                        }
                    }
                }
                .padding(10)
            }
        }
        .background(Color(studioHex: p.bgPanel))
    }

    @ViewBuilder
    private func layerPropertiesSection(_ layer: LayoutLayer, p: StudioPalette) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text("Layer Name")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            CommittedTextField(
                targetID: layer.id,
                placeholder: "Layer name",
                text: layer.name,
                palette: p,
                readBack: { state.editor.document.layers.first(where: { $0.id == layer.id })?.name ?? layer.name }
            ) { newName in
                state.editor.renameLayer(id: layer.id, name: newName)
            }
        }

        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Position & Size")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                Spacer()
                Text("Enter to apply")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
            }

            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 5) {
                CommittedNumberField(
                    targetID: layer.id,
                    label: "X",
                    value: layer.x,
                    palette: p,
                    readBack: { state.editor.document.layers.first(where: { $0.id == layer.id })?.x ?? layer.x }
                ) { v in
                    state.editor.updateLayer(id: layer.id) { $0.x = v }
                }
                CommittedNumberField(
                    targetID: layer.id,
                    label: "Y",
                    value: layer.y,
                    palette: p,
                    readBack: { state.editor.document.layers.first(where: { $0.id == layer.id })?.y ?? layer.y }
                ) { v in
                    state.editor.updateLayer(id: layer.id) { $0.y = v }
                }
                CommittedNumberField(
                    targetID: layer.id,
                    label: "W",
                    value: layer.width,
                    palette: p,
                    readBack: { state.editor.document.layers.first(where: { $0.id == layer.id })?.width ?? layer.width }
                ) { v in
                    state.editor.resizeLayer(id: layer.id, newWidth: v, newHeight: nil)
                }
                CommittedNumberField(
                    targetID: layer.id,
                    label: "H",
                    value: layer.height,
                    palette: p,
                    readBack: { state.editor.document.layers.first(where: { $0.id == layer.id })?.height ?? layer.height }
                ) { v in
                    state.editor.resizeLayer(id: layer.id, newWidth: nil, newHeight: v)
                }
                CommittedNumberField(
                    targetID: layer.id,
                    label: "∠",
                    value: layer.rotation,
                    palette: p,
                    readBack: { state.editor.document.layers.first(where: { $0.id == layer.id })?.rotation ?? layer.rotation }
                ) { v in
                    state.editor.updateLayer(id: layer.id) { $0.rotation = v }
                }
            }

            Toggle("Lock Aspect Ratio", isOn: Binding(
                get: { layer.lockAspectRatio == true },
                set: { val in
                    state.editor.updateLayer(id: layer.id) { $0.lockAspectRatio = val }
                }
            ))
            .font(.caption)
            .controlSize(.small)

            HStack(spacing: 6) {
                Text("Opacity")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                Slider(value: Binding(
                    get: { layer.opacity },
                    set: { v in state.editor.updateLayer(id: layer.id, recordUndo: false) { $0.opacity = v } }
                ), in: 0...1, onEditingChanged: { editing in
                    if editing { state.editor.beginUndoTransaction() }
                })
                .controlSize(.small)
                Text("\(Int(round(layer.opacity * 100)))%")
                    .font(.caption2.monospacedDigit())
                    .frame(minWidth: 30, alignment: .trailing)
                    .contentTransition(.numericText())
            }
        }

        if layer.type == .photo {
            Divider()
            photoLayerPropertiesSection(layer, p: p)
        }

        if layer.type == .image {
            Divider()
            imageLayerPropertiesSection(layer, p: p)
        }

        if layer.type == .text {
            Divider()
            VStack(alignment: .leading, spacing: 6) {
                Text("Text Styling")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                CommittedTextField(
                    targetID: layer.id,
                    placeholder: "Text content",
                    text: layer.text ?? "",
                    palette: p,
                    readBack: { state.editor.document.layers.first(where: { $0.id == layer.id })?.text ?? "" }
                ) { val in
                    state.editor.updateLayer(id: layer.id) {
                        $0.text = val
                        $0.name = val.isEmpty ? "Text" : val
                    }
                }

                HStack(spacing: 6) {
                    CommittedNumberField(
                        targetID: layer.id,
                        label: "Pt",
                        value: layer.fontSize ?? 36,
                        palette: p,
                        readBack: { state.editor.document.layers.first(where: { $0.id == layer.id })?.fontSize ?? 36 }
                    ) { v in
                        state.editor.updateLayer(id: layer.id) { $0.fontSize = max(8, v) }
                    }
                    ColorPicker("", selection: Binding(
                        get: { Color(studioHex: layer.color ?? "#181B21") },
                        set: { col in
                            if let hex = col.toStudioHex() {
                                state.editor.updateLayer(id: layer.id) { $0.color = hex }
                            }
                        }
                    ), supportsOpacity: false)
                    .labelsHidden()
                }

                HStack(spacing: 5) {
                    Toggle("B", isOn: Binding(
                        get: { layer.bold ?? false },
                        set: { val in state.editor.updateLayer(id: layer.id) { $0.bold = val } }
                    ))
                    .toggleStyle(.button)
                    .controlSize(.mini)
                    .font(.caption.bold())

                    Toggle("I", isOn: Binding(
                        get: { layer.italic ?? false },
                        set: { val in state.editor.updateLayer(id: layer.id) { $0.italic = val } }
                    ))
                    .toggleStyle(.button)
                    .controlSize(.mini)
                    .font(.caption.italic())

                    Picker("", selection: Binding(
                        get: { layer.align ?? "center" },
                        set: { val in state.editor.updateLayer(id: layer.id) { $0.align = val } }
                    )) {
                        Image(systemName: "text.alignleft").tag("left")
                        Image(systemName: "text.aligncenter").tag("center")
                        Image(systemName: "text.alignright").tag("right")
                    }
                    .pickerStyle(.segmented)
                    .controlSize(.mini)
                }
            }
        }
    }

    @ViewBuilder
    private func photoLayerPropertiesSection(_ layer: LayoutLayer, p: StudioPalette) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Text("Camera Photo Slot")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)

            Picker("Photo Source", selection: Binding(
                get: { layer.source ?? 0 },
                set: { src in state.editor.updateLayer(id: layer.id) { $0.source = src; $0.name = "Photo \(src + 1)" } }
            )) {
                ForEach(0..<8, id: \.self) { idx in
                    Text("Photo \(idx + 1)").tag(idx)
                }
            }
            .controlSize(.small)

            Menu {
                ForEach(PhotoAspectPreset.allCases) { preset in
                    Button(preset.label) {
                        state.editor.applyAspectPreset(preset, to: layer.id, lockAspect: true)
                        showNotice("Applied \(preset.label) ratio (locked)")
                        toolTrigger += 1
                    }
                }
                if let sensor = state.camera.detectedSensorSize, sensor.width > 0, sensor.height > 0 {
                    Divider()
                    Button("Match Live Camera (\(Int(sensor.width))×\(Int(sensor.height)))") {
                        state.editor.applySensorAspect(width: sensor.width, height: sensor.height, to: layer.id, lockAspect: true)
                        showNotice("Matched live camera aspect ratio")
                        toolTrigger += 1
                    }
                }
                Divider()
                ForEach(PhotoAspectPreset.pixelSizePresets, id: \.label) { px in
                    Button(px.label) {
                        state.editor.updateLayer(id: layer.id) {
                            $0.width = px.width
                            $0.height = px.height
                            $0.lockAspectRatio = true
                        }
                        showNotice("Set slot to \(Int(px.width))×\(Int(px.height))")
                        toolTrigger += 1
                    }
                }
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "aspectratio")
                        .font(.caption)
                    Text("Resolution / Ratio Preset")
                        .font(.caption.weight(.medium))
                    Spacer()
                    Image(systemName: "chevron.down")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                }
                .foregroundStyle(Color(studioHex: p.text))
            }
            .menuStyle(.borderlessButton)
            .studioMenuChrome(p)

            let crop = layer.crop ?? LayoutCrop()
            VStack(alignment: .leading, spacing: 5) {
                HStack {
                    Text("Crop & Framing")
                        .font(.caption2.weight(.semibold))
                        .foregroundStyle(.secondary)
                    Spacer()
                    Button("Reset Crop") {
                        state.editor.resetPhotoCrop(id: layer.id)
                    }
                    .buttonStyle(.link)
                    .font(.caption2)
                }

                HStack(spacing: 6) {
                    Text("Zoom")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                    Slider(value: Binding(
                        get: { crop.zoom },
                        set: { z in state.editor.setPhotoCrop(id: layer.id, zoom: z, recordUndo: false) }
                    ), in: 1.0...4.0, onEditingChanged: { editing in
                        if editing { state.editor.beginUndoTransaction() }
                    })
                    .controlSize(.small)
                    Text(String(format: "%.1f×", crop.zoom))
                        .font(.caption2.monospacedDigit())
                        .frame(minWidth: 30, alignment: .trailing)
                }

                HStack(spacing: 5) {
                    CommittedNumberField(
                        targetID: layer.id,
                        label: "CX",
                        value: crop.x * 100.0,
                        palette: p,
                        readBack: { (state.editor.document.layers.first(where: { $0.id == layer.id })?.crop?.x ?? 0.5) * 100.0 }
                    ) { pct in
                        state.editor.setPhotoCrop(id: layer.id, x: pct / 100.0)
                    }
                    CommittedNumberField(
                        targetID: layer.id,
                        label: "CY",
                        value: crop.y * 100.0,
                        palette: p,
                        readBack: { (state.editor.document.layers.first(where: { $0.id == layer.id })?.crop?.y ?? 0.5) * 100.0 }
                    ) { pct in
                        state.editor.setPhotoCrop(id: layer.id, y: pct / 100.0)
                    }
                }
            }

            HStack(spacing: 5) {
                Button("Match All Slots") {
                    state.editor.matchAllPhotoSlotsToSelected()
                    showNotice("Matched all photo slots to \(Int(layer.width))×\(Int(layer.height))")
                    toolTrigger += 1
                }
                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                .disabled(state.editor.document.placementCount < 2)

                Button("Auto-Number") {
                    state.editor.autoNumberPhotoSources()
                    showNotice("Numbered photo slots 1..\(state.editor.document.placementCount)")
                    toolTrigger += 1
                }
                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                .disabled(state.editor.document.placementCount < 1)
            }
        }
    }

    @ViewBuilder
    private func imageLayerPropertiesSection(_ layer: LayoutLayer, p: StudioPalette) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Text("Overlay & Artwork")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)

            Button {
                runAutoPlacePhotoSlots(forOverlayLayer: layer)
            } label: {
                Label("Auto-Place Photo Slots", systemImage: "rectangle.3.group")
            }
            .studioButton(p, variant: .primary, compact: true, fullWidth: true)
            .help("Detect transparent openings in this PNG overlay and place photo slots behind it")

            HStack(spacing: 6) {
                Text("Cutout Bleed")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                Spacer()
                Picker("", selection: $cutoutBleed) {
                    Text("0 px").tag(0.0)
                    Text("2 px").tag(2.0)
                    Text("4 px").tag(4.0)
                    Text("8 px").tag(8.0)
                }
                .pickerStyle(.segmented)
                .controlSize(.mini)
                .frame(maxWidth: 150)
            }

            if state.editor.document.placementCount >= 4 && state.editor.document.placementCount % 2 == 0 {
                Button("Pair Left/Right Columns (2×6)") {
                    state.editor.pairDuplicateStripSources()
                    showNotice("Paired duplicate strip columns")
                    toolTrigger += 1
                }
                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
            }

            Picker("Image Fit", selection: Binding(
                get: { layer.fit ?? "contain" },
                set: { val in state.editor.updateLayer(id: layer.id) { $0.fit = val } }
            )) {
                Text("Contain").tag("contain")
                Text("Cover").tag("cover")
            }
            .pickerStyle(.segmented)
            .controlSize(.small)

            Button {
                replaceArtworkPanel(forLayerID: layer.id)
            } label: {
                Label("Replace Artwork…", systemImage: "arrow.triangle.2.circlepath")
            }
            .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
        }
    }

    private func stripDocumentSection(_ p: StudioPalette) -> some View {
        let docID = state.editor.document.id
        return VStack(alignment: .leading, spacing: 8) {
            Text("Strip Name")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            CommittedTextField(
                targetID: docID,
                placeholder: "Strip name",
                text: state.editor.document.name,
                palette: p,
                readBack: { state.editor.document.name }
            ) { val in
                let trimmed = val.trimmingCharacters(in: .whitespacesAndNewlines)
                guard !trimmed.isEmpty else { return }
                state.editor.document.name = trimmed
                state.editor.isDirty = true
            }

            Text("Paper Size Presets")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
                .padding(.top, 2)

            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 5) {
                paperPresetBtn("2×6 Strip", w: 600, h: 1800)
                paperPresetBtn("4×6 Portrait", w: 1200, h: 1800)
                paperPresetBtn("4×6 Wide", w: 1800, h: 1200)
                paperPresetBtn("4×4 Square", w: 1200, h: 1200)
                paperPresetBtn("IG Story (9:16)", w: 1080, h: 1920)
                Button("+ Custom…") {
                    state.requestGuardedNavigation {
                        showCustomFrameSheet = true
                    }
                }
                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
            }

            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 5) {
                CommittedNumberField(
                    targetID: docID,
                    label: "W",
                    value: Double(state.editor.document.page.width),
                    palette: p,
                    readBack: { Double(state.editor.document.page.width) }
                ) { v in
                    state.editor.beginUndoTransaction()
                    state.editor.document.page.width = max(200, Int(round(v)))
                }
                CommittedNumberField(
                    targetID: docID,
                    label: "H",
                    value: Double(state.editor.document.page.height),
                    palette: p,
                    readBack: { Double(state.editor.document.page.height) }
                ) { v in
                    state.editor.beginUndoTransaction()
                    state.editor.document.page.height = max(200, Int(round(v)))
                }
                CommittedNumberField(
                    targetID: docID,
                    label: "DPI",
                    value: Double(state.editor.document.page.dpi),
                    palette: p,
                    readBack: { Double(state.editor.document.page.dpi) }
                ) { v in
                    state.editor.beginUndoTransaction()
                    state.editor.document.page.dpi = max(72, Int(round(v)))
                }
            }

            Toggle("Duplicate Horizontal on Print", isOn: Binding(
                get: { state.editor.document.printOptions.duplicateHorizontal },
                set: { val in
                    state.editor.beginUndoTransaction()
                    state.editor.document.printOptions.duplicateHorizontal = val
                }
            ))
            .font(.caption)
            .controlSize(.small)

            Toggle("Duplicate Vertical on Print", isOn: Binding(
                get: { state.editor.document.printOptions.duplicateVertical },
                set: { val in
                    state.editor.beginUndoTransaction()
                    state.editor.document.printOptions.duplicateVertical = val
                }
            ))
            .font(.caption)
            .controlSize(.small)

            if let overlayLayer = state.editor.document.layers.last(where: { $0.type == .image }) {
                Divider()
                VStack(alignment: .leading, spacing: 7) {
                    Text("Overlay Photo Slots")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)

                    Button {
                        runAutoPlacePhotoSlots(forOverlayLayer: overlayLayer)
                    } label: {
                        Label("Auto-Place Photo Slots", systemImage: "rectangle.3.group")
                    }
                    .studioButton(p, variant: .primary, compact: true, fullWidth: true)
                    .help("Detect transparent openings in \(overlayLayer.name) and place photo slots behind it")

                    HStack(spacing: 6) {
                        Text("Cutout Bleed")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                        Spacer()
                        Picker("", selection: $cutoutBleed) {
                            Text("0 px").tag(0.0)
                            Text("2 px").tag(2.0)
                            Text("4 px").tag(4.0)
                            Text("8 px").tag(8.0)
                        }
                        .pickerStyle(.segmented)
                        .controlSize(.mini)
                        .frame(maxWidth: 150)
                    }

                    if state.editor.document.placementCount >= 4 && state.editor.document.placementCount % 2 == 0 {
                        Button("Pair Left/Right Columns (2×6)") {
                            state.editor.pairDuplicateStripSources()
                            showNotice("Paired duplicate strip columns")
                            toolTrigger += 1
                        }
                        .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                    }
                }
            }
        }
    }

    private func runAutoPlacePhotoSlots(forOverlayLayer layer: LayoutLayer) {
        guard let assetKey = layer.asset,
              let dataURI = state.editor.document.assets[assetKey]?.data else {
            showNotice("No image asset attached to \(layer.name)")
            return
        }
        let expectedDocID = state.editor.document.id
        let layerID = layer.id
        let bleed = cutoutBleed
        Task {
            let analysis = await Task.detached(priority: .userInitiated) {
                LayoutEditorEngine.analyzeOverlayAssetDataURI(dataURI, bleedPixels: bleed)
            }.value
            guard state.editor.document.id == expectedDocID else { return }
            let placed = analysis.map {
                state.editor.applyAutoPlacedCutouts($0, forOverlayLayerID: layerID, replaceExisting: true)
            } ?? 0
            if placed > 0 {
                showNotice("Placed \(placed) photo slot\(placed == 1 ? "" : "s") behind overlay (⌘Z to undo)")
                sidebarMode = .layers
            } else {
                showNotice("No transparent photo cutouts found in this image")
            }
            toolTrigger += 1
        }
    }

    private func paperPresetBtn(_ title: String, w: Int, h: Int) -> some View {
        let p = state.palette
        let active = state.editor.document.page.width == w && state.editor.document.page.height == h
        return Button(title) {
            state.editor.beginUndoTransaction()
            state.editor.document.page.width = w
            state.editor.document.page.height = h
            toolTrigger += 1
        }
        .studioButton(p, variant: active ? .primary : .secondary, compact: true, fullWidth: true)
    }

    private func alignBtn(_ title: String, _ edge: AlignEdge) -> some View {
        Button(title) {
            state.editor.alignSelected(edge)
            toolTrigger += 1
        }
        .studioButton(state.palette, variant: .secondary, compact: true, fullWidth: true)
        .disabled(state.editor.selectedIDs.isEmpty)
    }

    // MARK: - Helpers
    private func showNotice(_ message: String) {
        editorNotice = message
        Task {
            try? await Task.sleep(nanoseconds: 4_500_000_000)
            if editorNotice == message {
                editorNotice = ""
            }
        }
    }

    private func setZoom(_ target: CGFloat) {
        if reduceMotion {
            state.canvasZoom = target
        } else {
            withAnimation(.snappy(duration: 0.16)) {
                state.canvasZoom = target
            }
        }
    }

    private func toggleVisibility(_ id: String) {
        if let idx = state.editor.document.layers.firstIndex(where: { $0.id == id }) {
            state.editor.beginUndoTransaction()
            state.editor.document.layers[idx].visible.toggle()
        }
    }

    private func toggleLock(_ id: String) {
        if let idx = state.editor.document.layers.firstIndex(where: { $0.id == id }) {
            state.editor.beginUndoTransaction()
            state.editor.document.layers[idx].locked.toggle()
        }
    }

    private func layerSymbol(_ type: LayoutLayerType) -> String {
        switch type {
        case .photo: return "photo"
        case .text: return "textformat"
        case .image: return "square.on.square"
        }
    }

    private func layerDotColor(_ type: LayoutLayerType, p: StudioPalette) -> Color {
        switch type {
        case .photo: return Color(studioHex: p.accent)
        case .text: return Color(studioHex: p.success)
        case .image: return Color(studioHex: p.text3)
        }
    }

    private func importArtworkURL(_ url: URL) {
        let bleed = cutoutBleed
        let filename = url.lastPathComponent
        let expectedDocID = state.editor.document.id
        Task {
            let prepared: LayoutEditorEngine.PreparedArtwork? = await Task.detached(priority: .userInitiated) {
                guard let data = try? Data(contentsOf: url) else { return nil }
                return LayoutEditorEngine.PreparedArtwork.prepare(
                    filename: filename,
                    imageData: data,
                    bleedPixels: bleed
                )
            }.value
            guard let prepared else {
                showNotice("Could not read \(filename)")
                return
            }
            guard state.editor.document.id == expectedDocID else { return }
            let outcome = state.editor.applyPreparedArtwork(prepared, autoPlaceWhenEmpty: true)
            sidebarMode = .layers
            toolTrigger += 1
            if outcome.autoAddedSlotCount > 0 {
                showNotice("Placed \(outcome.autoAddedSlotCount) photo slot\(outcome.autoAddedSlotCount == 1 ? "" : "s") behind overlay (⌘Z to undo)")
            } else if outcome.placement == "overlay" && outcome.detectedCutoutCount > 0 {
                showNotice("Added overlay (\(outcome.detectedCutoutCount) cutouts detected; click Auto-Place in Properties)")
            } else {
                showNotice("Added \(outcome.placement) \(filename)")
            }
        }
    }

    private func importArtworkPanel() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg]
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let url = panel.url {
            importArtworkURL(url)
        }
    }

    private func replaceArtworkPanel(forLayerID id: String) {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg]
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let url = panel.url {
            let filename = url.lastPathComponent
            let expectedDocID = state.editor.document.id
            Task {
                let prepared: LayoutEditorEngine.PreparedArtwork? = await Task.detached(priority: .userInitiated) {
                    guard let data = try? Data(contentsOf: url) else { return nil }
                    return LayoutEditorEngine.PreparedArtwork.prepare(filename: filename, imageData: data)
                }.value
                guard let prepared, state.editor.document.id == expectedDocID else { return }
                state.editor.applyPreparedArtworkReplacement(prepared, forLayerID: id)
                showNotice("Replaced artwork with \(filename)")
                toolTrigger += 1
            }
        }
    }

    private func handleCanvasDrop(_ providers: [NSItemProvider]) -> Bool {
        guard let provider = providers.first(where: { $0.hasItemConformingToTypeIdentifier(UTType.fileURL.identifier) }) else {
            return false
        }
        provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
            let resolvedURL: URL? = {
                if let data = item as? Data {
                    return URL(dataRepresentation: data, relativeTo: nil)
                }
                return item as? URL
            }()
            guard let url = resolvedURL else { return }
            let ext = url.pathExtension.lowercased()
            guard ext == "png" || ext == "jpg" || ext == "jpeg" else { return }
            Task { @MainActor in
                importArtworkURL(url)
            }
        }
        return true
    }
}

private struct CustomFrameSheet: View {
    @Environment(\.dismiss) private var dismiss
    let palette: StudioPalette
    let onCreate: (String, Int, Int, Int) -> Void

    @State private var name: String = "Custom Frame"
    @State private var widthText: String = "1080"
    @State private var heightText: String = "1920"
    @State private var dpiText: String = "300"

    private var parsedValues: (width: Int, height: Int, dpi: Int)? {
        guard let w = Int(widthText.trimmingCharacters(in: .whitespacesAndNewlines)),
              let h = Int(heightText.trimmingCharacters(in: .whitespacesAndNewlines)),
              let d = Int(dpiText.trimmingCharacters(in: .whitespacesAndNewlines)),
              w >= 200, h >= 200, w <= 12000, h <= 12000, d >= 72, d <= 1200 else {
            return nil
        }
        return (w, h, d)
    }

    private var cleanName: String {
        name.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var canCreate: Bool {
        !cleanName.isEmpty && parsedValues != nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("New Custom Frame")
                .font(.headline)

            Form {
                TextField("Frame Name", text: $name)
                HStack(spacing: 10) {
                    TextField("Width (px)", text: $widthText)
                        .font(.body.monospacedDigit())
                    Text("×")
                        .foregroundStyle(.secondary)
                    TextField("Height (px)", text: $heightText)
                        .font(.body.monospacedDigit())
                }
                TextField("DPI", text: $dpiText)
                    .font(.body.monospacedDigit())
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            .frame(height: 155)

            if !canCreate {
                Text("Enter a frame name, width and height between 200 and 12000 px, and DPI between 72 and 1200.")
                    .font(.caption)
                    .foregroundStyle(Color(studioHex: palette.error))
            }

            HStack {
                Spacer()
                Button("Cancel") {
                    dismiss()
                }
                .keyboardShortcut(.cancelAction)
                .studioButton(palette, variant: .secondary, compact: true)

                Button("Create Frame") {
                    guard let vals = parsedValues, !cleanName.isEmpty else { return }
                    onCreate(cleanName, vals.width, vals.height, vals.dpi)
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
                .studioButton(palette, variant: .primary, compact: true)
                .disabled(!canCreate)
            }
        }
        .padding(18)
        .frame(width: 380)
        .background(Color(studioHex: palette.bgPanel))
    }
}

private struct FrameCanvasPickerCard: View {
    let name: String
    let url: URL
    let isActive: Bool
    let revision: Int
    let palette: StudioPalette
    let onSelect: () -> Void
    let onOpenLayers: () -> Void
    let onDuplicate: () -> Void
    let onDelete: () -> Void

    @State private var loadedInfo: TemplateThumbnailInfo?
    @ScaledMetric(relativeTo: .body) private var previewHeight: CGFloat = 136

    var body: some View {
        let info = loadedInfo ?? CollageRenderer.cachedTemplateThumbnail(at: url, maxPixelSize: 280)
        VStack(alignment: .leading, spacing: 8) {
            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(Color(studioHex: palette.bgCanvas))

                if let info {
                    Image(decorative: info.cgImage, scale: 1.0)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .clipShape(RoundedRectangle(cornerRadius: 3, style: .continuous))
                        .shadow(color: .black.opacity(palette.isDark ? 0.48 : 0.18), radius: 5, y: 2)
                        .padding(10)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ProgressView()
                        .controlSize(.small)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }

                if isActive {
                    HStack(spacing: 4) {
                        Image(systemName: "checkmark.circle.fill")
                            .font(.caption2)
                        Text("Active")
                            .font(.caption2.weight(.semibold))
                    }
                    .foregroundStyle(.white)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(Color(studioHex: palette.accent), in: Capsule())
                    .padding(7)
                }
            }
            .frame(height: previewHeight)

            VStack(alignment: .leading, spacing: 4) {
                Text(name)
                    .font(.callout.weight(isActive ? .semibold : .medium))
                    .foregroundStyle(Color(studioHex: palette.text))
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)

                HStack(spacing: 6) {
                    if let info {
                        Text("\(info.pageWidth)×\(info.pageHeight) · \(info.photoSlotCount) \(info.photoSlotCount == 1 ? "photo" : "photos")")
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    } else {
                        Text("Loading preview…")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }

                    Spacer(minLength: 4)

                    Button(action: onDuplicate) {
                        Image(systemName: "plus.square.on.square")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .frame(width: 22, height: 22)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Duplicate \(name)")
                    .accessibilityLabel("Duplicate \(name)")

                    Button(action: onDelete) {
                        Image(systemName: "trash")
                            .font(.caption)
                            .foregroundStyle(Color(studioHex: palette.error))
                            .frame(width: 22, height: 22)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Delete \(name)")
                    .accessibilityLabel("Delete \(name)")
                }
            }
            .padding(.horizontal, 2)
        }
        .padding(8)
        .background(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(Color(studioHex: isActive ? palette.selected : palette.bgRaised))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(isActive ? Color(studioHex: palette.accent) : Color(studioHex: palette.border), lineWidth: isActive ? 1.5 : 1)
        )
        .contentShape(Rectangle())
        .onTapGesture {
            onSelect()
        }
        .contextMenu {
            Button("Edit Layers", action: onOpenLayers)
            Button("Duplicate Frame", action: onDuplicate)
            Divider()
            Button("Delete Frame", role: .destructive, action: onDelete)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(isActive ? "\(name), active frame" : name)
        .accessibilityAddTraits(isActive ? .isSelected : [])
        .accessibilityAction(named: "Edit Layers", onOpenLayers)
        .accessibilityAction(named: "Duplicate Frame", onDuplicate)
        .accessibilityAction(named: "Delete Frame", onDelete)
        .task(id: "\(url.path):\(revision)") {
            let target = url
            let rendered = await Task.detached(priority: .utility) {
                CollageRenderer.templateThumbnail(at: target, maxPixelSize: 280)
            }.value
            if !Task.isCancelled {
                loadedInfo = rendered
            }
        }
    }
}
