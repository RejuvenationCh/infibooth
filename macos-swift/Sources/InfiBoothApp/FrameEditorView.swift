import AppKit
import InfiBoothCore
import SwiftUI
import UniformTypeIdentifiers

// MARK: - Frame Editor Workspace
struct FrameEditorView: View {
    @Environment(StudioAppState.self) var state
    @Environment(\.accessibilityReduceMotion) var reduceMotion

    @ScaledMetric(relativeTo: .caption) var baseToolSize: CGFloat = 26
    @ScaledMetric(relativeTo: .caption2) var baseHandleSize: CGFloat = 6.5

    enum LeftSidebarMode: String, CaseIterable, Identifiable {
        case frames = "Frames"
        case layers = "Layers"
        var id: String { rawValue }
    }

    @State var sidebarMode: LeftSidebarMode = .frames
    @State var showLeftSidebar: Bool = true
    @State var showRightInspector: Bool = true
    @State var showCustomFrameSheet: Bool = false
    @State var pendingDeleteTemplate: (filename: String, url: URL, name: String)?
    @State var pendingAutoPlaceOverlay: LayoutLayer?
    @State var decodedOverlayAssets: [String: CGImage] = [:]
    @State var didAutoCollapseCompactSidebar: Bool = false
    @State var pinchStartZoom: CGFloat?
    @State var snapEnabled: Bool = true
    @State var gridEnabled: Bool = false
    @State var guidesEnabled: Bool = true
    @State var measureEnabled: Bool = true
    @State var overlayHidden: Bool = false
    @State var samplePhotoPreview: Bool = false
    @State var cropMode: Bool = false
    @State var cutoutBleed: Double = 4.0
    @State var isDropTargeted: Bool = false
    @State var editorNotice: String = ""
    @State var dragStartPos: CGPoint?
    @State var cropDragStart: CGPoint?
    @State var resizeStartRect: CGRect?
    @State var toolTrigger: Int = 0
    @State var defaultsLoaded: Bool = false
    @State var keyMonitor: Any?

    var densityScale: CGFloat { state.effectiveScaleFactor }
    var toolButtonSize: CGFloat { round(baseToolSize * densityScale) }
    var handleSize: CGFloat { round(baseHandleSize * densityScale) }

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
        .alert(
            "Replace Unlocked Photo Slots?",
            isPresented: Binding(
                get: { pendingAutoPlaceOverlay != nil },
                set: { if !$0 { pendingAutoPlaceOverlay = nil } }
            ),
            presenting: pendingAutoPlaceOverlay
        ) { overlay in
            Button("Replace Unlocked Slots", role: .destructive) {
                let target = overlay
                pendingAutoPlaceOverlay = nil
                executeAutoPlacePhotoSlots(forOverlayLayer: target)
            }
            Button("Cancel", role: .cancel) {
                pendingAutoPlaceOverlay = nil
            }
        } message: { _ in
            let unlocked = state.editor.document.layers.filter { $0.type == .photo && !$0.locked }.count
            let locked = state.editor.document.layers.filter { $0.type == .photo && $0.locked }.count
            Text("Auto-Place will replace \(unlocked) unlocked photo slot\(unlocked == 1 ? "" : "s") behind the overlay\(locked > 0 ? " while keeping \(locked) locked slot\(locked == 1 ? "" : "s")" : ""). You can press ⌘Z to undo.")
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

                    let saveBlocked = state.isLoadingActiveTemplate || (state.selectedEventID != nil && !state.isTemplateReadyForActiveEvent)
                    Button("Save") { state.commitAndSaveCurrentTemplate(asCopy: false) }
                        .studioButton(p, variant: .secondary, compact: true)
                        .disabled(saveBlocked)
                        .help("Save Frame (⌘S)")
                        .fixedSize()

                    Button("Save Copy") { state.commitAndSaveCurrentTemplate(asCopy: true) }
                        .studioButton(p, variant: .secondary, compact: true)
                        .disabled(saveBlocked)
                        .help("Save Frame Copy (⇧⌘S)")
                        .fixedSize()

                    Button("Save & Use") {
                        state.commitAndSaveCurrentTemplate(asCopy: false, switchToCapture: true)
                    }
                    .studioButton(p, variant: .primary, compact: true)
                    .disabled(saveBlocked)
                    .help("Save & Use in Capture (⌥⌘S)")
                    .fixedSize()
                }

                HStack(spacing: 5) {
                    let saveBlocked = state.isLoadingActiveTemplate || (state.selectedEventID != nil && !state.isTemplateReadyForActiveEvent)
                    undoRedoControlGroup(p)

                    Menu {
                        Button(samplePhotoPreview ? "Hide Sample Photos (S)" : "Preview Sample Photos (S)") { samplePhotoPreview.toggle() }
                        Button(overlayHidden ? "Show Overlay (O)" : "Hide Overlay (O)") { overlayHidden.toggle() }
                        Divider()
                        Button("Save Copy (⇧⌘S)") { state.commitAndSaveCurrentTemplate(asCopy: true) }
                            .disabled(saveBlocked)
                        Button("Save & Use in Capture (⌥⌘S)") {
                            state.commitAndSaveCurrentTemplate(asCopy: false, switchToCapture: true)
                        }
                        .disabled(saveBlocked)
                    } label: {
                        Image(systemName: "ellipsis")
                            .foregroundStyle(Color(studioHex: p.text))
                    }
                    .menuStyle(.borderlessButton)
                    .studioMenuChrome(p)
                    .fixedSize()

                    Button("Save") { state.commitAndSaveCurrentTemplate(asCopy: false) }
                        .studioButton(p, variant: .primary, compact: true)
                        .disabled(saveBlocked)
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

    // MARK: - Helpers
    func showNotice(_ message: String) {
        editorNotice = message
        Task {
            try? await Task.sleep(nanoseconds: 4_500_000_000)
            if editorNotice == message {
                editorNotice = ""
            }
        }
    }

    func setZoom(_ target: CGFloat) {
        if reduceMotion {
            state.canvasZoom = target
        } else {
            withAnimation(.snappy(duration: 0.16)) {
                state.canvasZoom = target
            }
        }
    }

    func toggleVisibility(_ id: String) {
        if let idx = state.editor.document.layers.firstIndex(where: { $0.id == id }) {
            state.editor.beginUndoTransaction()
            state.editor.document.layers[idx].visible.toggle()
        }
    }

    func toggleLock(_ id: String) {
        if let idx = state.editor.document.layers.firstIndex(where: { $0.id == id }) {
            state.editor.beginUndoTransaction()
            state.editor.document.layers[idx].locked.toggle()
        }
    }

    func layerSymbol(_ type: LayoutLayerType) -> String {
        switch type {
        case .photo: return "photo"
        case .text: return "textformat"
        case .image: return "square.on.square"
        }
    }

    func layerDotColor(_ type: LayoutLayerType, p: StudioPalette) -> Color {
        switch type {
        case .photo: return Color(studioHex: p.accent)
        case .text: return Color(studioHex: p.success)
        case .image: return Color(studioHex: p.text3)
        }
    }

    func importArtworkURL(_ url: URL) {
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

    func importArtworkPanel() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg]
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let url = panel.url {
            importArtworkURL(url)
        }
    }

    func replaceArtworkPanel(forLayerID id: String) {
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

    func handleCanvasDrop(_ providers: [NSItemProvider]) -> Bool {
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
