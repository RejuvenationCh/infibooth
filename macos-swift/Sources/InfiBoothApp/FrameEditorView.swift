import AppKit
import InfiBoothCore
import SwiftUI
import UniformTypeIdentifiers

struct FrameEditorView: View {
    @EnvironmentObject var state: StudioAppState

    @State private var zoom: CGFloat = 1.0
    @State private var snapEnabled: Bool = true
    @State private var gridEnabled: Bool = false
    @State private var guidesEnabled: Bool = true
    @State private var measureEnabled: Bool = true
    @State private var overlayHidden: Bool = false
    @State private var cropMode: Bool = false
    @State private var dragStartPos: CGPoint?

    var body: some View {
        let p = state.palette
        VStack(spacing: 0) {
            // Document context bar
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
                    HStack(spacing: 5) {
                        Text(state.editor.document.name + (state.editor.isDirty ? " *" : ""))
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundColor(Color(studioHex: p.text))
                        Image(systemName: "chevron.down")
                            .font(.system(size: 10, weight: .semibold))
                            .foregroundColor(Color(studioHex: p.text3))
                    }
                }
                .menuStyle(.borderlessButton)

                Text("\(state.editor.document.page.dpi) DPI")
                    .font(.system(size: 10.5, design: .monospaced))
                    .foregroundColor(Color(studioHex: p.text2))
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(RoundedRectangle(cornerRadius: 5).fill(Color(studioHex: p.bgRaised)))

                Spacer()

                Button {
                    overlayHidden.toggle()
                } label: {
                    Label(overlayHidden ? "Overlay Hidden" : "Overlay", systemImage: overlayHidden ? "eye.slash" : "eye")
                        .font(.system(size: 12, weight: overlayHidden ? .semibold : .regular))
                        .foregroundColor(Color(studioHex: overlayHidden ? p.text : p.text2))
                        .padding(.horizontal, 8)
                        .padding(.vertical, 5)
                        .background(RoundedRectangle(cornerRadius: 6).fill(overlayHidden ? Color(studioHex: p.bgRaised) : .clear))
                }
                .buttonStyle(.plain)

                Button { _ = state.editor.undo() } label: {
                    Image(systemName: "arrow.uturn.backward")
                }
                .buttonStyle(.plain)
                .foregroundColor(Color(studioHex: state.editor.undoStack.isEmpty ? p.text3 : p.text))
                .disabled(state.editor.undoStack.isEmpty)
                .help("Undo (⌘Z)")

                Button { _ = state.editor.redo() } label: {
                    Image(systemName: "arrow.uturn.forward")
                }
                .buttonStyle(.plain)
                .foregroundColor(Color(studioHex: state.editor.redoStack.isEmpty ? p.text3 : p.text))
                .disabled(state.editor.redoStack.isEmpty)
                .help("Redo (⇧⌘Z)")

                Divider().frame(height: 16)

                Button("Save") { state.saveCurrentTemplate(asCopy: false) }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .medium))
                    .padding(.horizontal, 10).padding(.vertical, 5)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgPanel)).overlay(RoundedRectangle(cornerRadius: 6).stroke(Color(studioHex: p.border))))

                Button("Save copy") { state.saveCurrentTemplate(asCopy: true) }
                    .buttonStyle(.plain)
                    .font(.system(size: 12, weight: .medium))
                    .padding(.horizontal, 10).padding(.vertical, 5)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgPanel)).overlay(RoundedRectangle(cornerRadius: 6).stroke(Color(studioHex: p.border))))

                Button("Save & use") {
                    state.saveCurrentTemplate(asCopy: false)
                    state.activeTab = .capture
                }
                .buttonStyle(.plain)
                .font(.system(size: 12, weight: .semibold))
                .foregroundColor(Color(studioHex: p.accentForegroundHex))
                .padding(.horizontal, 12).padding(.vertical, 5)
                .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.accent)))
            }
            .padding(.horizontal, 14)
            .frame(height: 40)
            .background(Color(studioHex: p.bgChrome))

            Divider().overlay(Color(studioHex: p.border))

            // Main Workbench: Side Tool Rail + Resizable HSplitView (Layers | Canvas | Properties)
            HStack(spacing: 0) {
                sideToolRail(p)
                Divider().overlay(Color(studioHex: p.border))

                HSplitView {
                    if state.panelsSwapped {
                        propertiesPane(p).frame(minWidth: 250, idealWidth: 280, maxWidth: 360)
                        canvasPane(p).frame(minWidth: 420)
                        layersPane(p).frame(minWidth: 210, idealWidth: 240, maxWidth: 320)
                    } else {
                        layersPane(p).frame(minWidth: 210, idealWidth: 240, maxWidth: 320)
                        canvasPane(p).frame(minWidth: 420)
                        propertiesPane(p).frame(minWidth: 250, idealWidth: 280, maxWidth: 360)
                    }
                }
            }
        }
    }

    private func sideToolRail(_ p: StudioPalette) -> some View {
        VStack(spacing: 6) {
            toolButton("photo.badge.plus", help: "Add Photo Slot", active: false, p: p) {
                _ = state.editor.addPhotoLayer()
            }
            toolButton("square.on.square", help: "Import Artwork / Overlay", active: false, p: p) {
                importArtworkPanel()
            }
            toolButton("textformat", help: "Add Text Layer", active: false, p: p) {
                _ = state.editor.addTextLayer()
            }
            Divider().frame(width: 22).padding(.vertical, 4)
            toolButton("crop", help: "Toggle Crop Mode", active: cropMode, p: p) {
                cropMode.toggle()
            }
            Spacer()
        }
        .padding(.vertical, 10)
        .frame(width: 44)
        .background(Color(studioHex: p.bgPanel))
    }

    private func toolButton(_ symbol: String, help: String, active: Bool, p: StudioPalette, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 14, weight: .medium))
                .foregroundColor(Color(studioHex: active ? p.text : p.text2))
                .frame(width: 32, height: 32)
                .background(RoundedRectangle(cornerRadius: 7).fill(active ? Color(studioHex: p.bgRaised) : .clear))
        }
        .buttonStyle(.plain)
        .help(help)
    }

    private func layersPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            HStack {
                Text("Layers")
                    .font(.system(size: 12, weight: .semibold))
                Spacer()
                Text("\(state.editor.document.layers.count) layers")
                    .font(.system(size: 11, design: .monospaced))
                    .foregroundColor(Color(studioHex: p.text3))
            }
            .padding(.horizontal, 12)
            .frame(height: 32)
            .background(Color(studioHex: p.bgChrome))
            Divider().overlay(Color(studioHex: p.border))

            List {
                ForEach(state.editor.document.layers.reversed()) { layer in
                    let isSel = state.editor.selectedIDs.contains(layer.id)
                    HStack(spacing: 8) {
                        RoundedRectangle(cornerRadius: 2)
                            .fill(layerDotColor(layer.type, p: p))
                            .frame(width: 8, height: 8)
                        Text(layer.name)
                            .font(.system(size: 12, weight: isSel ? .semibold : .regular))
                            .foregroundColor(Color(studioHex: isSel ? p.text : p.text2))
                            .lineLimit(1)
                        Spacer()
                        Button {
                            if let idx = state.editor.document.layers.firstIndex(where: { $0.id == layer.id }) {
                                state.editor.document.layers[idx].visible.toggle()
                            }
                        } label: {
                            Image(systemName: layer.visible ? "eye" : "eye.slash")
                                .font(.system(size: 11))
                                .foregroundColor(Color(studioHex: layer.visible ? p.text3 : p.error))
                        }
                        .buttonStyle(.plain)
                        Button {
                            if let idx = state.editor.document.layers.firstIndex(where: { $0.id == layer.id }) {
                                state.editor.document.layers[idx].locked.toggle()
                            }
                        } label: {
                            Image(systemName: layer.locked ? "lock.fill" : "lock.open")
                                .font(.system(size: 11))
                                .foregroundColor(Color(studioHex: layer.locked ? p.accent : p.text3))
                        }
                        .buttonStyle(.plain)
                    }
                    .padding(.vertical, 4)
                    .padding(.horizontal, 6)
                    .background(RoundedRectangle(cornerRadius: 6).fill(isSel ? Color(studioHex: p.selected) : .clear))
                    .contentShape(Rectangle())
                    .onTapGesture {
                        state.editor.selectedIDs = [layer.id]
                    }
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
                    .listRowInsets(EdgeInsets(top: 2, leading: 6, bottom: 2, trailing: 6))
                }
            }
            .listStyle(.plain)
            .scrollContentBackground(.hidden)

            Divider().overlay(Color(studioHex: p.border))
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Button("Front") {
                        if let id = state.editor.selectedIDs.first { state.editor.moveLayer(id: id, delta: 1) }
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11.5, weight: .medium))
                    .frame(maxWidth: .infinity).padding(.vertical, 5)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))

                    Button("Back") {
                        if let id = state.editor.selectedIDs.first { state.editor.moveLayer(id: id, delta: -1) }
                    }
                    .buttonStyle(.plain)
                    .font(.system(size: 11.5, weight: .medium))
                    .frame(maxWidth: .infinity).padding(.vertical, 5)
                    .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))

                    Button { state.editor.duplicateSelected() } label: {
                        Image(systemName: "plus.square.on.square")
                            .frame(width: 28, height: 24)
                            .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
                    }
                    .buttonStyle(.plain).help("Duplicate Layer")

                    Button { state.editor.deleteSelected() } label: {
                        Image(systemName: "trash")
                            .foregroundColor(Color(studioHex: p.error))
                            .frame(width: 28, height: 24)
                            .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
                    }
                    .buttonStyle(.plain).help("Delete Layer")
                }

                VStack(alignment: .leading, spacing: 2) {
                    Text("Document")
                        .font(.system(size: 11.5, weight: .semibold))
                    Text("\(state.editor.document.page.width) × \(state.editor.document.page.height) px · \(state.editor.document.placementCount) placements")
                        .font(.system(size: 10.5, design: .monospaced))
                        .foregroundColor(Color(studioHex: p.text3))
                }
            }
            .padding(10)
            .background(Color(studioHex: p.bgChrome))
        }
        .background(Color(studioHex: p.bgPanel))
    }

    private func canvasPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            GeometryReader { geo in
                let doc = state.editor.document
                let pad: CGFloat = 72
                let fitScale = min(
                    max(0.05, (geo.size.width - pad) / CGFloat(doc.page.width)),
                    max(0.05, (geo.size.height - pad - 44) / CGFloat(doc.page.height))
                )
                let scale = fitScale * zoom
                let artW = CGFloat(doc.page.width) * scale
                let artH = CGFloat(doc.page.height) * scale

                ZStack {
                    // Tactile studio drafting mat with subtle dot grid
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

                    // Artboard
                    ZStack(alignment: .topLeading) {
                        Rectangle()
                            .fill(Color(red: 0.98, green: 0.98, blue: 0.97))
                            .shadow(color: .black.opacity(p.isDark ? 0.55 : 0.18), radius: 22, y: 10)

                        // Render layers live
                        ForEach(doc.layers) { layer in
                            if layer.visible && !(overlayHidden && layer.type == .image && layer.x == 0 && layer.y == 0) {
                                layerCanvasView(layer, doc: doc, scale: scale, p: p)
                            }
                        }

                        // Pixel grid overlay
                        if gridEnabled {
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
                        }

                        // Center & 5% print-safe guides
                        if guidesEnabled {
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
                        }

                        // Photoshop-style live magenta Smart Measurements
                        if measureEnabled, state.editor.selectedIDs.count == 1,
                           let sel = doc.layers.first(where: { $0.id == state.editor.selectedIDs[0] }) {
                            smartMeasurementsOverlay(layer: sel, doc: doc, scale: scale)
                        }
                    }
                    .frame(width: artW, height: artH)
                    .offset(y: -16)

                    // Compact icon-driven Apple Liquid Glass floating bottom dock
                    VStack {
                        Spacer()
                        HStack(spacing: 4) {
                            toolButton("scope", help: "Smart Snap", active: snapEnabled, p: p) { snapEnabled.toggle() }
                            toolButton("grid", help: "Pixel Grid", active: gridEnabled, p: p) { gridEnabled.toggle() }
                            toolButton("viewfinder", help: "Center & Print-Safe Guides", active: guidesEnabled, p: p) { guidesEnabled.toggle() }
                            toolButton("ruler", help: "Live Magenta Measurements", active: measureEnabled, p: p) { measureEnabled.toggle() }
                            Divider().frame(height: 18).padding(.horizontal, 2)
                            toolButton("minus.magnifyingglass", help: "Zoom Out", active: false, p: p) { zoom = max(0.35, zoom - 0.15) }
                            toolButton("plus.magnifyingglass", help: "Zoom In", active: false, p: p) { zoom = min(3.0, zoom + 0.15) }
                            Button("Fit") { zoom = 1.0 }
                                .buttonStyle(.plain)
                                .font(.system(size: 11.5, weight: .semibold))
                                .foregroundColor(Color(studioHex: p.text2))
                                .padding(.horizontal, 8)
                                .frame(height: 28)
                                .help("Reset Zoom to Fit")
                        }
                        .padding(.horizontal, 8)
                        .padding(.vertical, 5)
                        .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12))
                        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.white.opacity(p.isDark ? 0.15 : 0.75), lineWidth: 1))
                        .shadow(color: .black.opacity(0.16), radius: 14, y: 6)
                        .padding(.bottom, 14)
                    }
                }
                .contentShape(Rectangle())
                .onTapGesture { state.editor.selectedIDs = [] }
            }

            // Single bottom status strip
            Divider().overlay(Color(studioHex: p.border))
            HStack {
                Text("\(state.editor.document.name)  ·  \(state.editor.document.page.width)×\(state.editor.document.page.height) px  ·  \(Int(round(zoom * 100)))%")
                Spacer()
                Text("\(state.editor.document.placementCount) placements  ·  \(state.editor.document.captureCount) photos")
            }
            .font(.system(size: 10.5, design: .monospaced))
            .foregroundColor(Color(studioHex: p.text3))
            .padding(.horizontal, 12)
            .frame(height: 24)
            .background(Color(studioHex: p.bgPanel))
        }
    }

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
                                .foregroundColor(Color(white: 0.42))
                            Text("Slot \((layer.source ?? 0) + 1)")
                                .font(.system(size: 10, weight: .medium, design: .monospaced))
                                .foregroundColor(Color(white: 0.35))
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
                    .foregroundColor(Color(studioHex: layer.color ?? "#181B21"))
                    .multilineTextAlignment(layer.align == "left" ? .leading : (layer.align == "right" ? .trailing : .center))
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(width: w, height: h)
        .clipped()
        .opacity(layer.opacity)
        .overlay(
            Rectangle()
                .stroke(isSel ? Color(studioHex: p.accent) : Color.clear, lineWidth: 1.5)
        )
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
                .font(.system(size: 9.5, weight: .semibold, design: .monospaced))
                .foregroundColor(.white)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(RoundedRectangle(cornerRadius: 3).fill(magenta))
                .position(x: lx + lw / 2, y: ly + lh + 13)
        }
        .allowsHitTesting(false)
    }

    private func propertiesPane(_ p: StudioPalette) -> some View {
        let selectedLayer = state.editor.selectedIDs.first.flatMap { id in
            state.editor.document.layers.first(where: { $0.id == id })
        }

        return VStack(spacing: 0) {
            HStack {
                Text("Properties")
                    .font(.system(size: 12, weight: .semibold))
                Spacer()
                if let layer = selectedLayer {
                    Text(layer.name)
                        .font(.system(size: 11, design: .monospaced))
                        .foregroundColor(Color(studioHex: p.text3))
                        .lineLimit(1)
                }
            }
            .padding(.horizontal, 12)
            .frame(height: 32)
            .background(Color(studioHex: p.bgChrome))
            Divider().overlay(Color(studioHex: p.border))

            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    if let layer = selectedLayer {
                        VStack(alignment: .leading, spacing: 8) {
                            Text("Position & Size")
                                .font(.system(size: 11.5, weight: .semibold))
                                .foregroundColor(Color(studioHex: p.text2))
                            LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 6) {
                                liveNumberField("X", value: layer.x, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.x = v } }
                                liveNumberField("Y", value: layer.y, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.y = v } }
                                liveNumberField("W", value: layer.width, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.width = max(16, v) } }
                                liveNumberField("H", value: layer.height, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.height = max(16, v) } }
                                liveNumberField("∠", value: layer.rotation, p: p) { v in state.editor.updateLayer(id: layer.id) { $0.rotation = v } }
                            }
                            HStack(spacing: 8) {
                                Text("Opacity")
                                    .font(.system(size: 11.5))
                                    .foregroundColor(Color(studioHex: p.text2))
                                Slider(value: Binding(
                                    get: { layer.opacity },
                                    set: { v in state.editor.updateLayer(id: layer.id, recordUndo: false) { $0.opacity = v } }
                                ), in: 0...1)
                                .tint(Color(studioHex: p.accent))
                                Text("\(Int(round(layer.opacity * 100)))%")
                                    .font(.system(size: 11, design: .monospaced))
                                    .frame(width: 34, alignment: .trailing)
                            }
                        }

                        if layer.type == .text {
                            Divider()
                            VStack(alignment: .leading, spacing: 8) {
                                Text("Text")
                                    .font(.system(size: 11.5, weight: .semibold))
                                    .foregroundColor(Color(studioHex: p.text2))
                                TextField("Text content", text: Binding(
                                    get: { layer.text ?? "" },
                                    set: { val in state.editor.updateLayer(id: layer.id, recordUndo: false) { $0.text = val; $0.name = val.isEmpty ? "Text" : val } }
                                ))
                                .textFieldStyle(.plain)
                                .padding(7)
                                .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
                                liveNumberField("Size", value: layer.fontSize ?? 36, p: p) { v in
                                    state.editor.updateLayer(id: layer.id) { $0.fontSize = max(8, v) }
                                }
                            }
                        }
                    } else {
                        Text("Select a layer on the canvas or in Layers to edit its position, size, rotation, artwork, or text.")
                            .font(.system(size: 12))
                            .foregroundColor(Color(studioHex: p.text3))
                    }

                    Divider()

                    VStack(alignment: .leading, spacing: 8) {
                        Text("Align & Space")
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundColor(Color(studioHex: p.text2))
                        Text("Align selected layer to canvas:")
                            .font(.system(size: 11))
                            .foregroundColor(Color(studioHex: p.text3))
                        HStack(spacing: 5) {
                            alignBtn("Left", .left, p)
                            alignBtn("Center", .center, p)
                            alignBtn("Right", .right, p)
                        }
                        HStack(spacing: 5) {
                            alignBtn("Top", .top, p)
                            alignBtn("Middle", .middle, p)
                            alignBtn("Bottom", .bottom, p)
                        }
                        Text("Even spacing (select 3+ layers):")
                            .font(.system(size: 11))
                            .foregroundColor(Color(studioHex: p.text3))
                            .padding(.top, 2)
                        HStack(spacing: 5) {
                            Button("Space across") { state.editor.distributeSelected(.horizontal) }
                                .buttonStyle(.plain)
                                .font(.system(size: 11.5, weight: .medium))
                                .frame(maxWidth: .infinity).padding(.vertical, 6)
                                .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
                            Button("Space down") { state.editor.distributeSelected(.vertical) }
                                .buttonStyle(.plain)
                                .font(.system(size: 11.5, weight: .medium))
                                .frame(maxWidth: .infinity).padding(.vertical, 6)
                                .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
                        }
                    }
                }
                .padding(14)
            }
        }
        .background(Color(studioHex: p.bgPanel))
    }

    private func alignBtn(_ title: String, _ edge: AlignEdge, _ p: StudioPalette) -> some View {
        Button(title) { state.editor.alignSelected(edge) }
            .buttonStyle(.plain)
            .font(.system(size: 11.5, weight: .medium))
            .frame(maxWidth: .infinity).padding(.vertical, 6)
            .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
    }

    private func liveNumberField(_ label: String, value: Double, p: StudioPalette, onChange: @escaping (Double) -> Void) -> some View {
        HStack(spacing: 6) {
            Text(label)
                .font(.system(size: 10.5, design: .monospaced))
                .foregroundColor(Color(studioHex: p.text3))
                .frame(width: 22, alignment: .leading)
            TextField("", value: Binding(get: { Int(round(value)) }, set: { onChange(Double($0)) }), format: .number)
                .textFieldStyle(.plain)
                .font(.system(size: 12, design: .monospaced))
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: 6).fill(Color(studioHex: p.bgRaised)))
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
        }
    }
}
