import AppKit
import InfiBoothCore
import SwiftUI

extension FrameEditorView {
    // MARK: - Frames & Layers Sidebar
    func layersPane(_ p: StudioPalette) -> some View {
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
}
