import AppKit
import InfiBoothCore
import SwiftUI

extension FrameEditorView {
    // MARK: - Live Properties & Strip Inspector (Commit on Enter / Unfocus)
    func propertiesPane(_ p: StudioPalette) -> some View {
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
                    guard v.isFinite else { return }
                    state.editor.beginUndoTransaction()
                    let current = state.editor.document.page
                    state.editor.document.page = LayoutPage(width: max(200, Int(round(v))), height: current.height, dpi: current.dpi)
                }
                CommittedNumberField(
                    targetID: docID,
                    label: "H",
                    value: Double(state.editor.document.page.height),
                    palette: p,
                    readBack: { Double(state.editor.document.page.height) }
                ) { v in
                    guard v.isFinite else { return }
                    state.editor.beginUndoTransaction()
                    let current = state.editor.document.page
                    state.editor.document.page = LayoutPage(width: current.width, height: max(200, Int(round(v))), dpi: current.dpi)
                }
                CommittedNumberField(
                    targetID: docID,
                    label: "DPI",
                    value: Double(state.editor.document.page.dpi),
                    palette: p,
                    readBack: { Double(state.editor.document.page.dpi) }
                ) { v in
                    guard v.isFinite else { return }
                    state.editor.beginUndoTransaction()
                    state.editor.document.page.dpi = max(72, min(1200, Int(round(v))))
                }
            }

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

    func runAutoPlacePhotoSlots(forOverlayLayer layer: LayoutLayer) {
        let unlockedPhotoCount = state.editor.document.layers.filter { $0.type == .photo && !$0.locked }.count
        // UX-15: Confirm before replacing customized unlocked photo slots (preserve locked slots and Undo).
        if unlockedPhotoCount > 0 && !state.editor.isUntouchedStarter {
            pendingAutoPlaceOverlay = layer
            return
        }
        executeAutoPlacePhotoSlots(forOverlayLayer: layer)
    }

    func executeAutoPlacePhotoSlots(forOverlayLayer layer: LayoutLayer) {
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
            // M8: Reject late Auto-Place results if the document or overlay artwork changed in flight.
            guard state.editor.document.id == expectedDocID,
                  state.editor.document.layers.first(where: { $0.id == layerID })?.asset == assetKey,
                  state.editor.document.assets[assetKey]?.data == dataURI else { return }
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
}
