import AppKit
import InfiBoothCore
import SwiftUI
import UniformTypeIdentifiers

struct FrameEditorView: View {
    @EnvironmentObject var state: StudioAppState
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @ScaledMetric(relativeTo: .caption) private var toolButtonSize: CGFloat = 26
    @ScaledMetric(relativeTo: .caption2) private var handleSize: CGFloat = 6.5

    @State private var zoom: CGFloat = 1.0
    @State private var snapEnabled: Bool = true
    @State private var gridEnabled: Bool = false
    @State private var guidesEnabled: Bool = true
    @State private var measureEnabled: Bool = true
    @State private var overlayHidden: Bool = false
    @State private var cropMode: Bool = false
    @State private var dragStartPos: CGPoint?
    @State private var resizeStartRect: CGRect?
    @State private var toolTrigger: Int = 0

    var body: some View {
        let p = state.palette
        VStack(spacing: 0) {
            documentContextBar(p)
            Divider()

            HSplitView {
                if state.panelsSwapped {
                    propertiesPane(p).frame(minWidth: 215, idealWidth: 238, maxWidth: 300)
                    canvasPane(p).frame(minWidth: 460)
                    layersPane(p).frame(minWidth: 180, idealWidth: 202, maxWidth: 260)
                } else {
                    layersPane(p).frame(minWidth: 180, idealWidth: 202, maxWidth: 260)
                    canvasPane(p).frame(minWidth: 460)
                    propertiesPane(p).frame(minWidth: 215, idealWidth: 238, maxWidth: 300)
                }
            }
        }
        .sensoryFeedback(.selection, trigger: toolTrigger)
    }

    // MARK: - Document Context Bar
    private func documentContextBar(_ p: StudioPalette) -> some View {
        HStack(spacing: 10) {
            Menu {
                ForEach(state.templates, id: \.filename) { item in
                    Button(item.name) { state.loadTemplate(url: item.url) }
                }
                Divider()
                Button("New 2×6 Strip (600×1800)") {
                    state.editor = LayoutEditorEngine(document: LayoutDocument(name: "Untitled Strip", page: LayoutPage(width: 600, height: 1800)))
                    _ = state.editor.addPhotoLayer()
                    state.activeTemplateURL = nil
                }
                Button("New 4×6 Portrait (1200×1800)") {
                    state.editor = LayoutEditorEngine(document: LayoutDocument(name: "Untitled 4x6", page: LayoutPage(width: 1200, height: 1800)))
                    _ = state.editor.addPhotoLayer()
                    state.activeTemplateURL = nil
                }
            } label: {
                Label(state.editor.document.name + (state.editor.isDirty ? " *" : ""), systemImage: "doc.richtext")
                    .font(.subheadline.weight(.semibold))
                    .symbolRenderingMode(.hierarchical)
            }
            .menuStyle(.borderlessButton)
            .fixedSize()

            Text("\(state.editor.document.page.dpi) DPI")
                .font(.caption.monospacedDigit())
                .foregroundStyle(.secondary)
                .padding(.horizontal, 7)
                .padding(.vertical, 3)
                .background(Color(studioHex: p.bgRaised), in: Capsule())

            Spacer()

            Toggle(isOn: $overlayHidden) {
                Label(overlayHidden ? "Overlay Hidden" : "Overlay", systemImage: overlayHidden ? "eye.slash" : "eye")
            }
            .toggleStyle(.button)
            .controlSize(.small)
            .help("Hide or show full-bleed foreground artwork")

            ControlGroup {
                Button {
                    _ = state.editor.undo()
                    toolTrigger += 1
                } label: {
                    Label("Undo", systemImage: "arrow.uturn.backward")
                        .labelStyle(.iconOnly)
                }
                .disabled(state.editor.undoStack.isEmpty)
                .help("Undo (⌘Z)")

                Button {
                    _ = state.editor.redo()
                    toolTrigger += 1
                } label: {
                    Label("Redo", systemImage: "arrow.uturn.forward")
                        .labelStyle(.iconOnly)
                }
                .disabled(state.editor.redoStack.isEmpty)
                .help("Redo (⇧⌘Z)")
            }
            .controlSize(.small)

            Divider().frame(height: 14)

            Button("Save") { state.saveCurrentTemplate(asCopy: false) }
                .buttonStyle(.bordered)
                .controlSize(.small)

            Button("Save Copy") { state.saveCurrentTemplate(asCopy: true) }
                .buttonStyle(.bordered)
                .controlSize(.small)

            Button("Save & Use") {
                state.saveCurrentTemplate(asCopy: false)
                state.activeTab = .capture
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.small)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 4)
        .background(Color(studioHex: p.bgChrome))
    }

    // MARK: - Layers Sidebar
    private func layersPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            HStack {
                Text("Layers")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                Text("\(state.editor.document.layers.count)")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .contentTransition(.numericText())
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 5)
            .background(Color(studioHex: p.bgChrome))
            Divider()

            if state.editor.document.layers.isEmpty {
                ContentUnavailableView {
                    Label("No Layers", systemImage: "square.stack.3d.up")
                } description: {
                    Text("Use the canvas tool rail to add a photo slot, artwork, or text.")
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
                    ForEach(state.editor.document.layers.reversed()) { layer in
                        layerRow(layer, p: p)
                    }
                }
                .listStyle(.plain)
                .scrollContentBackground(.hidden)
            }

            Divider()

            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Button("Front") {
                        if let id = state.editor.selectedIDs.first { state.editor.moveLayer(id: id, delta: 1) }
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .frame(maxWidth: .infinity)
                    .disabled(state.editor.selectedIDs.isEmpty)

                    Button("Back") {
                        if let id = state.editor.selectedIDs.first { state.editor.moveLayer(id: id, delta: -1) }
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .frame(maxWidth: .infinity)
                    .disabled(state.editor.selectedIDs.isEmpty)

                    Button {
                        state.editor.duplicateSelected()
                        toolTrigger += 1
                    } label: {
                        Image(systemName: "plus.square.on.square")
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .disabled(state.editor.selectedIDs.isEmpty)
                    .help("Duplicate Layer (⌘D)")
                    .accessibilityLabel("Duplicate layer")

                    Button(role: .destructive) {
                        state.editor.deleteSelected()
                        toolTrigger += 1
                    } label: {
                        Image(systemName: "trash")
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .disabled(state.editor.selectedIDs.isEmpty)
                    .help("Delete Layer")
                    .accessibilityLabel("Delete layer")
                }

                VStack(alignment: .leading, spacing: 2) {
                    Text("Document")
                        .font(.caption.weight(.semibold))
                    Text("\(state.editor.document.page.width) × \(state.editor.document.page.height) px · \(state.editor.document.placementCount) placements")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                }
            }
            .padding(10)
            .background(Color(studioHex: p.bgChrome))
        }
        .background(Color(studioHex: p.bgPanel))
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
            state.editor.selectedIDs = [layer.id]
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
                let pad: CGFloat = 96
                let fitScale = min(
                    max(0.05, (geo.size.width - pad - 44) / CGFloat(doc.page.width)),
                    max(0.05, (geo.size.height - pad - 48) / CGFloat(doc.page.height))
                )
                let scale = fitScale * zoom
                let artW = CGFloat(doc.page.width) * scale
                let artH = CGFloat(doc.page.height) * scale

                ZStack {
                    // Tactile drafting mat with subtle dot grid
                    Color(studioHex: p.bgCanvas)
                    Canvas { ctx, size in
                        let step: CGFloat = 18
                        let dotColor = Color(studioHex: p.text, opacity: p.isDark ? 0.08 : 0.11)
                        var x: CGFloat = step / 2
                        while x < size.width {
                            var y: CGFloat = step / 2
                            while y < size.height {
                                ctx.fill(Path(ellipseIn: CGRect(x: x - 0.8, y: y - 0.8, width: 1.6, height: 1.6)), with: .color(dotColor))
                                y += step
                            }
                            x += step
                        }
                    }
                    .accessibilityHidden(true)

                    // Artboard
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
                    .offset(x: 16, y: -14)

                    // Floating Photoshop/Figma Liquid Glass Tool Rail (Leading Edge)
                    HStack {
                        floatingToolRail(p)
                            .padding(.leading, 14)
                        Spacer()
                    }

                    // Floating Figma Liquid Glass Bottom Dock
                    VStack {
                        Spacer()
                        floatingBottomDock(p)
                            .padding(.bottom, 14)
                    }
                }
                .contentShape(Rectangle())
                .onTapGesture { state.editor.selectedIDs = [] }
            }

            Divider()
            HStack {
                Text("\(state.editor.document.name)  ·  \(state.editor.document.page.width)×\(state.editor.document.page.height) px  ·  \(Int(round(zoom * 100)))%")
                    .contentTransition(.numericText())
                Spacer()
                Text("\(state.editor.document.placementCount) placements  ·  \(state.editor.document.captureCount) photos")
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
                glassToolButton("photo.badge.plus", label: "Add Photo Slot", active: false, p: p) {
                    _ = state.editor.addPhotoLayer()
                    toolTrigger += 1
                }
                glassToolButton("square.on.square", label: "Import Artwork or Overlay", active: false, p: p) {
                    importArtworkPanel()
                }
                glassToolButton("textformat", label: "Add Text Layer", active: false, p: p) {
                    _ = state.editor.addTextLayer()
                    toolTrigger += 1
                }
                Divider().frame(width: 16).padding(.vertical, 2)
                glassToolButton("crop", label: "Toggle Crop Mode", active: cropMode, p: p) {
                    cropMode.toggle()
                    toolTrigger += 1
                }
            }
            .padding(4)
            .adaptiveGlassRoundedRect(cornerRadius: 10, interactive: true, fallbackColor: Color(studioHex: p.bgPanel))
        }
    }

    private func floatingBottomDock(_ p: StudioPalette) -> some View {
        AdaptiveGlassContainer(spacing: 6) {
            HStack(spacing: 2) {
                glassToolButton("scope", label: "Smart Snap", active: snapEnabled, p: p) {
                    snapEnabled.toggle()
                    toolTrigger += 1
                }
                glassToolButton("grid", label: "Pixel Grid", active: gridEnabled, p: p) {
                    gridEnabled.toggle()
                    toolTrigger += 1
                }
                glassToolButton("viewfinder", label: "Center & Print-Safe Guides", active: guidesEnabled, p: p) {
                    guidesEnabled.toggle()
                    toolTrigger += 1
                }
                glassToolButton("ruler", label: "Live Measurements", active: measureEnabled, p: p) {
                    measureEnabled.toggle()
                    toolTrigger += 1
                }

                Divider().frame(height: 14).padding(.horizontal, 3)

                glassToolButton("minus.magnifyingglass", label: "Zoom Out", active: false, p: p) {
                    setZoom(max(0.35, zoom - 0.15))
                }
                Text("\(Int(round(zoom * 100)))%")
                    .font(.caption2.weight(.medium).monospacedDigit())
                    .foregroundStyle(.secondary)
                    .frame(minWidth: 34)
                    .contentTransition(.numericText())
                glassToolButton("plus.magnifyingglass", label: "Zoom In", active: false, p: p) {
                    setZoom(min(3.0, zoom + 0.15))
                }
                Button("Fit") {
                    setZoom(1.0)
                }
                .buttonStyle(.plain)
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.primary)
                .padding(.horizontal, 6)
                .frame(height: toolButtonSize)
                .help("Reset Zoom to Fit")
            }
            .padding(.horizontal, 6)
            .padding(.vertical, 3)
            .adaptiveGlassCapsule(interactive: true, fallbackColor: Color(studioHex: p.bgPanel))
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
                RoundedRectangle(cornerRadius: 2)
                    .fill(Color(white: 0.88))
                    .overlay(
                        VStack(spacing: 4) {
                            Image(systemName: "person.2.fill")
                                .font(.system(size: max(12, min(w, h) * 0.22)))
                                .foregroundStyle(Color(white: 0.42))
                                .accessibilityHidden(true)
                            Text("Slot \((layer.source ?? 0) + 1)")
                                .font(.caption2.weight(.medium).monospacedDigit())
                                .foregroundStyle(Color(white: 0.35))
                        }
                    )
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
                .stroke(isSel ? Color(studioHex: p.accent) : .clear, lineWidth: 1.5)
        )
        .overlay {
            if isSel && !layer.locked {
                cornerHandlesOverlay(layer: layer, width: w, height: h, scale: scale, p: p)
            }
        }
        .rotationEffect(.degrees(layer.rotation))
        .offset(x: x, y: y)
        .onTapGesture {
            state.editor.selectedIDs = [layer.id]
        }
        .gesture(
            DragGesture()
                .onChanged { value in
                    guard !layer.locked else { return }
                    if dragStartPos == nil {
                        state.editor.beginUndoTransaction()
                        dragStartPos = CGPoint(x: layer.x, y: layer.y)
                        state.editor.selectedIDs = [layer.id]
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
                        var nx = Double(start.origin.x)
                        var ny = Double(start.origin.y)
                        var nw = Double(start.size.width)
                        var nh = Double(start.size.height)

                        switch corner {
                        case .topLeft:
                            nx += dx; nw -= dx
                            ny += dy; nh -= dy
                        case .topRight:
                            nw += dx
                            ny += dy; nh -= dy
                        case .bottomLeft:
                            nx += dx; nw -= dx
                            nh += dy
                        case .bottomRight:
                            nw += dx
                            nh += dy
                        }
                        if nw < 24 { nw = 24 }
                        if nh < 24 { nh = 24 }
                        state.editor.updateLayer(id: layer.id, recordUndo: false) {
                            $0.x = nx
                            $0.y = ny
                            $0.width = nw
                            $0.height = nh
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
            Text("\(Int(round(layer.width))) × \(Int(round(layer.height)))")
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

    // MARK: - Live Properties Inspector
    private func propertiesPane(_ p: StudioPalette) -> some View {
        let selectedLayer = state.editor.selectedIDs.first.flatMap { id in
            state.editor.document.layers.first(where: { $0.id == id })
        }

        return VStack(spacing: 0) {
            HStack {
                Text("Properties")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                if let layer = selectedLayer {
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
                        VStack(alignment: .leading, spacing: 6) {
                            Text("Position & Size")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.secondary)

                            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 5) {
                                liveNumberField("X", value: layer.x, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.x = v } }
                                liveNumberField("Y", value: layer.y, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.y = v } }
                                liveNumberField("W", value: layer.width, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.width = max(16, v) } }
                                liveNumberField("H", value: layer.height, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.height = max(16, v) } }
                                liveNumberField("∠", value: layer.rotation, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.rotation = v } }
                            }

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

                        if layer.type == .text {
                            Divider()
                            VStack(alignment: .leading, spacing: 8) {
                                Text("Text")
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(.secondary)
                                TextField("Text content", text: Binding(
                                    get: { layer.text ?? "" },
                                    set: { val in state.editor.updateLayer(id: layer.id, recordUndo: false) { $0.text = val; $0.name = val.isEmpty ? "Text" : val } }
                                ))
                                .textFieldStyle(.roundedBorder)
                                liveNumberField("Size", value: layer.fontSize ?? 36, p: p) { v in
                                    state.editor.updateLayer(id: layer.id) { $0.fontSize = max(8, v) }
                                }
                            }
                        }
                    } else {
                        ContentUnavailableView(
                            "No Layer Selected",
                            systemImage: "square.dashed",
                            description: Text("Click a layer on the canvas or in Layers to edit its position, size, rotation, or text.")
                        )
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 12)
                    }

                    Divider()

                    VStack(alignment: .leading, spacing: 8) {
                        Text("Align & Space")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)
                        Text("Align selected layer to canvas:")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                        HStack(spacing: 6) {
                            alignBtn("Left", .left)
                            alignBtn("Center", .center)
                            alignBtn("Right", .right)
                        }
                        HStack(spacing: 6) {
                            alignBtn("Top", .top)
                            alignBtn("Middle", .middle)
                            alignBtn("Bottom", .bottom)
                        }
                        Text("Even spacing (select 3+ layers):")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                            .padding(.top, 2)
                        HStack(spacing: 6) {
                            Button("Space Across") { state.editor.distributeSelected(.horizontal) }
                                .buttonStyle(.bordered)
                                .controlSize(.small)
                                .frame(maxWidth: .infinity)
                                .disabled(state.editor.selectedIDs.count < 3)
                            Button("Space Down") { state.editor.distributeSelected(.vertical) }
                                .buttonStyle(.bordered)
                                .controlSize(.small)
                                .frame(maxWidth: .infinity)
                                .disabled(state.editor.selectedIDs.count < 3)
                        }
                    }
                }
                    .padding(10)
            }
        }
        .background(Color(studioHex: p.bgPanel))
    }

    private func alignBtn(_ title: String, _ edge: AlignEdge) -> some View {
        Button(title) {
            state.editor.alignSelected(edge)
            toolTrigger += 1
        }
        .buttonStyle(.bordered)
        .controlSize(.mini)
        .frame(maxWidth: .infinity)
        .disabled(state.editor.selectedIDs.isEmpty)
    }

    private func liveNumberField(_ label: String, value: Double, p: StudioPalette, onChange: @escaping (Double) -> Void) -> some View {
        HStack(spacing: 4) {
            Text(label)
                .font(.caption2.monospaced())
                .foregroundStyle(.secondary)
                .frame(width: 16, alignment: .leading)
            TextField(label, value: Binding(get: { Int(round(value)) }, set: { onChange(Double($0)) }), format: .number)
                .labelsHidden()
                .textFieldStyle(.plain)
                .font(.caption.monospacedDigit())
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 3.5)
        .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
    }

    // MARK: - Helpers
    private func setZoom(_ target: CGFloat) {
        if reduceMotion {
            zoom = target
        } else {
            withAnimation(.snappy(duration: 0.16)) {
                zoom = target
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

    private func importArtworkPanel() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.png, .jpeg]
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let url = panel.url, let data = try? Data(contentsOf: url) {
            _ = state.editor.addArtworkLayer(filename: url.lastPathComponent, imageData: data)
            toolTrigger += 1
        }
    }
}
