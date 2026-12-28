import AppKit
import InfiBoothCore
import SwiftUI

// MARK: - Camera Workspace
struct CameraWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @State private var showUSBSetupChecklist: Bool = false

    var body: some View {
        let p = state.palette
        HSplitView {
            ZStack {
                Color(red: 0.07, green: 0.08, blue: 0.09)
                if let dryRun = state.dryRunPreviewImage {
                    Image(nsImage: dryRun)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                } else if let img = state.camera.previewImage {
                    Image(nsImage: img)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                } else {
                    ContentUnavailableView {
                        Label(
                            state.camera.status.available
                            ? "Camera Ready"
                            : (state.camera.status.connecting ? "Reconnecting Camera…" : "Camera Unavailable"),
                            systemImage: state.camera.status.connecting ? "cable.connector" : "camera.metering.unknown"
                        )
                        .foregroundStyle(.white)
                    } description: {
                        Text(state.camera.status.message)
                            .foregroundStyle(.white.opacity(0.75))
                    } actions: {
                        HStack(spacing: 10) {
                            Button {
                                state.retryCameraConnection()
                            } label: {
                                Label("Retry Connection", systemImage: "arrow.triangle.2.circlepath")
                            }
                            .studioButton(p, variant: .primary, compact: false)

                            if state.cameraBackend != .webcam {
                                Button("Use Webcam / Capture Card") {
                                    state.setCameraBackend(.webcam)
                                }
                                .studioButton(p, variant: .secondary, compact: false)
                            }
                        }
                    }
                    .frame(maxWidth: 460)
                }

                // UX-13: Surface Test Shot and Return to Capture right beside connected camera status.
                if state.camera.status.available && state.dryRunPreviewImage == nil && !state.isRunningDryRun && state.dryRunMetadataText.isEmpty {
                    VStack {
                        HStack(spacing: 8) {
                            HStack(spacing: 6) {
                                Circle()
                                    .fill(Color(studioHex: p.success))
                                    .frame(width: 7, height: 7)
                                Text(state.camera.status.model.isEmpty ? "Camera Ready" : state.camera.status.model)
                                    .font(.caption.weight(.semibold))
                                    .foregroundStyle(.white)
                                    .lineLimit(1)
                            }
                            .padding(.horizontal, 10)
                            .padding(.vertical, 5)
                            .adaptiveGlassCapsule(
                                interactive: false,
                                clearOverMedia: true,
                                fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
                            )
                            Spacer()
                            Button {
                                state.runCameraDryRunTestShot()
                            } label: {
                                Label("Test Shot", systemImage: "camera.shutter.button")
                            }
                            .studioButton(p, variant: .primary, compact: true)
                            .disabled(state.isCapturingSequence || state.isRunningDryRun)

                            Button {
                                state.openWorkspaceTab(.capture)
                            } label: {
                                Label("Return to Capture", systemImage: "camera.viewfinder")
                            }
                            .studioButton(p, variant: .secondary, compact: true)
                        }
                        .padding(14)
                        Spacer()
                    }
                }

                if state.dryRunPreviewImage != nil || state.isRunningDryRun || !state.dryRunMetadataText.isEmpty {
                    VStack {
                        HStack(spacing: 8) {
                            Text(state.isRunningDryRun ? "Capturing Dry Run…" : state.dryRunMetadataText)
                                .font(.caption.weight(.medium).monospacedDigit())
                                .foregroundStyle(.white)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 6)
                                .adaptiveGlassCapsule(
                                    interactive: false,
                                    clearOverMedia: true,
                                    fallbackColor: Color.black.opacity(0.76)
                                )
                            Spacer()
                            if !state.isRunningDryRun {
                                Button(state.dryRunPreviewImage != nil ? "Back to Live View" : "Dismiss") {
                                    state.clearDryRunPreview()
                                }
                                .studioButton(p, variant: .secondary, compact: true)
                            }
                        }
                        .padding(14)
                        Spacer()
                    }
                }
            }
            .frame(minWidth: 240, maxWidth: .infinity)

            Form {
                Section("Camera Connection") {
                    ForEach(CameraBackendMode.allCases) { mode in
                        let active = state.cameraBackend == mode
                        Button {
                            state.setCameraBackend(mode)
                        } label: {
                            HStack(alignment: .top, spacing: 10) {
                                Image(systemName: active ? "checkmark.circle.fill" : "circle")
                                    .symbolRenderingMode(.hierarchical)
                                    .foregroundStyle(active ? Color(studioHex: p.accent) : .secondary)
                                    .padding(.top, 2)
                                    .accessibilityHidden(true)

                                VStack(alignment: .leading, spacing: 3) {
                                    Text(mode.title)
                                        .font(.callout.weight(.semibold))
                                        .foregroundStyle(.primary)
                                    Text(mode.explanation)
                                        .font(.caption)
                                        .foregroundStyle(.secondary)
                                        .fixedSize(horizontal: false, vertical: true)
                                }
                            }
                            .padding(.vertical, 4)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .accessibilityElement(children: .combine)
                        .accessibilityAddTraits(active ? .isSelected : [])
                    }
                    if state.cameraBackend != .webcam {
                        DisclosureGroup("Sony / USB Camera Checklist", isExpanded: $showUSBSetupChecklist) {
                            VStack(alignment: .leading, spacing: 7) {
                                usbChecklistItem(
                                    title: "USB Connection",
                                    detail: "Set camera to PC Remote (turn off Mass Storage or Smartphone Control)."
                                )
                                usbChecklistItem(
                                    title: "Still Img. Save Dest.",
                                    detail: "In PC Remote Settings, set to PC+Camera (keeps SD backup) or PC Only."
                                )
                                usbChecklistItem(
                                    title: "Image Quality & Focus",
                                    detail: "Use JPEG (or RAW+JPEG with PC Save Img set to JPEG / RAW+JPEG) and ensure autofocus can lock."
                                )
                            }
                            .padding(.top, 4)
                        }
                        .font(.caption.weight(.medium))
                    }
                }

                Section("Device, Framing & Resolution") {
                    if state.cameraBackend == .webcam {
                        HStack(spacing: 6) {
                            Picker("Video Device", selection: Binding(
                                get: { state.camera.selectedVideoDeviceID },
                                set: { state.setSelectedCameraDeviceID($0) }
                            )) {
                                if state.camera.availableVideoDevices.isEmpty {
                                    Text("No Video Devices Found").tag("")
                                } else {
                                    ForEach(state.camera.availableVideoDevices) { dev in
                                        Text(dev.isExternal ? "\(dev.name) (External)" : dev.name)
                                            .tag(dev.id)
                                    }
                                }
                            }

                            Button {
                                state.refreshVideoDevices()
                            } label: {
                                Image(systemName: "arrow.clockwise")
                            }
                            .studioButton(p, variant: .subtle, compact: true)
                            .help("Rescan connected cameras and capture cards")
                            .accessibilityLabel("Refresh video devices")
                        }

                        Picker("Resolution Preset", selection: Binding(
                            get: { state.camera.resolutionPreset },
                            set: { state.setCameraResolutionPreset($0) }
                        )) {
                            ForEach(CameraResolutionPreset.allCases) { preset in
                                Text(preset.label).tag(preset)
                            }
                        }
                    } else {
                        LabeledContent("DSLR Resolution") {
                            Text("Camera Native Sensor")
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }

                    VStack(alignment: .leading, spacing: 2) {
                        Toggle("Mirror Preview & Photos", isOn: Binding(
                            get: { state.camera.mirrorPhotos },
                            set: { state.setMirrorPhotos($0) }
                        ))
                        Text("Flips both live preview and saved photos so they always match.")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }

                    if state.isBeautyAllowedForActiveEvent {
                        VStack(alignment: .leading, spacing: 2) {
                            Toggle("Beauty Filter", isOn: Binding(
                                get: { state.camera.activeBeautyEnabled },
                                set: { state.setBeautyEnabled($0) }
                            ))
                            Text("Face-aware smoothing & glow (strength set in Events tab).")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                    }

                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Text("Color Filter")
                            Spacer()
                            Text(state.camera.activeFilter.label)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                        if state.isFiltersAllowedForActiveEvent {
                            LiveFilterSwatchGrid(
                                selected: state.camera.activeFilter,
                                sourceCG: state.camera.currentUnfilteredPreviewCGImage(),
                                sourceRevision: state.camera.previewFrameRevision,
                                beautyEnabled: state.camera.activeBeautyEnabled,
                                beautyStrength: state.activeBeautyStrength,
                                filterStrength: state.activeFilterStrength,
                                palette: p,
                                onSelect: { state.setPhotoFilter($0) }
                            )
                        } else {
                            HStack {
                                Text("Filters are disabled for this event.")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                                Spacer()
                                Button("Enable") {
                                    state.enableFiltersForActiveEvent()
                                }
                                .buttonStyle(.link)
                                .font(.caption2)
                            }
                        }
                    }

                    if let sensor = state.camera.detectedSensorSize {
                        LabeledContent("Detected Frame") {
                            Text("\(Int(sensor.width)) × \(Int(sensor.height)) px")
                                .font(.caption.monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                    }
                }

                Section("Test & Diagnostics") {
                    Button {
                        state.runCameraDryRunTestShot()
                    } label: {
                        Label(
                            state.isRunningDryRun ? "Capturing Test Shot…" : "Test Shot (Dry Run)",
                            systemImage: "camera.shutter.button"
                        )
                        .frame(maxWidth: .infinity)
                    }
                    .studioButton(p, variant: .primary, compact: false, fullWidth: true)
                    .disabled(!state.camera.status.available || state.isRunningDryRun || state.isCapturingSequence)
                    .help("Fires one real capture to inspect framing and exposure without saving a session")

                    Button {
                        state.retryCameraConnection()
                    } label: {
                        Label("Retry Connection", systemImage: "arrow.triangle.2.circlepath")
                            .frame(maxWidth: .infinity)
                    }
                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            .background(Color(studioHex: p.bgPanel))
            .frame(minWidth: 230, idealWidth: 330, maxWidth: 440)
        }
        .onAppear {
            state.refreshVideoDevices()
            showUSBSetupChecklist = !state.camera.status.available
        }
        .onChange(of: state.camera.status.available) { _, available in
            showUSBSetupChecklist = !available
        }
    }

    private func usbChecklistItem(title: String, detail: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .font(.caption.weight(.semibold))
                .foregroundStyle(.primary)
            Text(detail)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }
}
