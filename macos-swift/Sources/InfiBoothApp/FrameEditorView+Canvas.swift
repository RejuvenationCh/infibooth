import AppKit
import InfiBoothCore
import SwiftUI
import UniformTypeIdentifiers

extension FrameEditorView {
    // MARK: - Studio Canvas + Floating Liquid Glass Chrome
    func canvasPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            GeometryReader { geo in
                let doc = state.editor.document
                // UX-14: Reserve explicit insets for left floating rail, bottom floating dock, and selection handles
                // so Fit (100%) fits the entire artboard plus selection handles inside the unobstructed area.
                let leftInset: CGFloat = toolButtonSize + 36
                let rightInset: CGFloat = 24 + handleSize
                let topInset: CGFloat = 18 + handleSize
                let bottomInset: CGFloat = toolButtonSize + 44 + handleSize
                let availW = max(120, geo.size.width - leftInset - rightInset)
                let availH = max(120, geo.size.height - topInset - bottomInset)
                let fitScale = min(
                    max(0.05, availW / CGFloat(doc.page.width)),
                    max(0.05, availH / CGFloat(doc.page.height))
                )
                let scale = fitScale * state.canvasZoom
                let artW = CGFloat(doc.page.width) * scale
                let artH = CGFloat(doc.page.height) * scale
                let assetTaskKey = "\(doc.id):\(doc.assets.keys.sorted().map { "\($0)=\(doc.assets[$0]?.data.count ?? 0)" }.joined(separator: ","))"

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
                            width: max(availW, artW + 40),
                            height: max(availH, artH + 40)
                        )
                        .padding(.leading, leftInset)
                        .padding(.trailing, rightInset)
                        .padding(.top, topInset)
                        .padding(.bottom, bottomInset)
                        .contentShape(Rectangle())
                        .onTapGesture { state.editor.selectedIDs = [] }
                    }
                    .task(id: assetTaskKey) {
                        // M8: Decode all overlay assets off-main so drags and resizes read cached CGImages in O(1).
                        let assetsCopy = doc.assets
                        let decoded: [String: CGImage] = await Task.detached(priority: .userInitiated) {
                            var out: [String: CGImage] = [:]
                            for (k, asset) in assetsCopy {
                                if let cg = CollageRenderer.decodeDataURICGImage(asset.data) {
                                    out[k] = cg
                                }
                            }
                            return out
                        }.value
                        if !Task.isCancelled {
                            decodedOverlayAssets = decoded
                        }
                    }
                    .onAppear {
                        if !didAutoCollapseCompactSidebar && geo.size.width < 320 && showLeftSidebar && showRightInspector {
                            didAutoCollapseCompactSidebar = true
                            showLeftSidebar = false
                        }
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
        glassToolButton("viewfinder", label: "Center & Safe-Margin Guides (⌘;)", active: guidesEnabled, p: p) {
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
                let rawSource = max(0, layer.source ?? 0)
                let srcIndex = doc.captureIndex(forPhotoSource: rawSource) ?? rawSource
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
                if let key = layer.asset,
                   let cg = decodedOverlayAssets[key] ?? doc.assets[key].flatMap({ CollageRenderer.cachedDataURICGImage($0.data) }) {
                    Image(decorative: cg, scale: 1.0)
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
        ZStack {
            Rectangle()
                .fill(Color.white)
                .frame(width: handleSize, height: handleSize)
                .overlay(Rectangle().stroke(Color(studioHex: p.accent), lineWidth: 1.5))
        }
        .frame(width: max(18, handleSize + 8), height: max(18, handleSize + 8))
        .contentShape(Rectangle())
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
}
