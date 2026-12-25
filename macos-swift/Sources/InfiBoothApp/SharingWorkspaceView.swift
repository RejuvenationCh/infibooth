import AppKit
import InfiBoothCore
import SwiftUI

struct SharingWorkspaceView: View {
    @EnvironmentObject var state: StudioAppState

    enum QRTargetMode: String, CaseIterable, Identifiable {
        case eventFolder = "Drive Folder"
        case latestSession = "Latest Photo"
        var id: String { rawValue }
    }

    @State private var qrMode: QRTargetMode = .eventFolder
    @State private var copiedNotice: Bool = false
    @State private var exportedNotice: String = ""

    private var activeShareURL: String? {
        switch qrMode {
        case .eventFolder:
            return state.resolvedDriveFolderURL
        case .latestSession:
            return state.lastUploadedShareURL
                ?? state.sessions.first(where: { !($0.shareURL ?? "").isEmpty })?.shareURL
                ?? state.resolvedDriveFolderURL
        }
    }

    var body: some View {
        let p = state.palette
        HSplitView {
            // Left: Google Drive & Delivery Configuration
            Form {
                Section("Google Drive Connection") {
                    let connected = state.drive.isConfigured
                    LabeledContent("Status") {
                        HStack(spacing: 6) {
                            Circle()
                                .fill(Color(studioHex: connected ? p.success : p.warning))
                                .frame(width: 8, height: 8)
                                .accessibilityHidden(true)
                            Text(connected ? "Connected" : "Not Signed In")
                                .font(.callout.weight(.semibold))
                                .foregroundStyle(Color(studioHex: connected ? p.success : p.warning))
                        }
                    }

                    LabeledContent("Token File") {
                        Text(state.paths.driveTokensFile.lastPathComponent)
                            .font(.caption.monospaced())
                            .foregroundStyle(.secondary)
                    }

                    HStack(spacing: 8) {
                        Button {
                            state.openDataRootFolder()
                        } label: {
                            Label("Reveal Credentials Folder", systemImage: "folder")
                        }
                        .studioButton(p, variant: .secondary, compact: true)
                    }

                    if !connected {
                        Text("To sign in, run `tools/gdrive_auth.py` once so `gdrive_tokens.json` is saved in the data folder. Even without signing in, you can paste any public Google Drive folder link below to display a live Guest QR.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                Section("Google Drive Folder Location") {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Paste a Google Drive folder URL or Folder ID")
                            .font(.caption)
                            .foregroundStyle(.secondary)

                        TextField("https://drive.google.com/drive/folders/...", text: $state.driveFolderInput)
                            .textFieldStyle(.plain)
                            .font(.callout.monospaced())
                            .padding(.horizontal, 10)
                            .padding(.vertical, 7)
                            .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))
                    }

                    if !state.resolvedDriveFolderID.isEmpty {
                        LabeledContent("Detected Folder ID") {
                            Text(state.resolvedDriveFolderID)
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                        }

                        HStack(spacing: 8) {
                            if let urlStr = state.resolvedDriveFolderURL, let url = URL(string: urlStr) {
                                Button {
                                    NSWorkspace.shared.open(url)
                                } label: {
                                    Label("Open in Browser", systemImage: "safari")
                                }
                                .studioButton(p, variant: .secondary, compact: true)

                                Button {
                                    copyToClipboard(urlStr)
                                } label: {
                                    Label(copiedNotice ? "Copied" : "Copy Link", systemImage: copiedNotice ? "checkmark" : "doc.on.doc")
                                }
                                .studioButton(p, variant: .secondary, compact: true)
                            }
                        }
                    }
                }

                Section("Upload & Guest QR Options") {
                    Toggle("Auto-upload completed sessions to Drive", isOn: $state.driveAutoUpload)
                    Toggle("Make uploaded photos public (anyone with link)", isOn: $state.driveMakePublic)

                    VStack(alignment: .leading, spacing: 6) {
                        Text("Guest QR Caption")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        TextField("Scan to download your photos", text: $state.qrCaption)
                            .textFieldStyle(.plain)
                            .font(.callout)
                            .padding(.horizontal, 10)
                            .padding(.vertical, 7)
                            .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))
                    }

                    HStack(spacing: 8) {
                        Button {
                            state.uploadLatestSessionToDrive()
                        } label: {
                            Label(
                                state.isUploadingToDrive ? "Uploading…" : "Upload Latest Session Now",
                                systemImage: "icloud.and.arrow.up"
                            )
                        }
                        .studioButton(p, variant: .primary, compact: true)
                        .disabled(state.isUploadingToDrive || !state.drive.isConfigured || state.sessions.isEmpty)

                        if !state.driveUploadStatus.isEmpty {
                            Text(state.driveUploadStatus)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                        }
                    }
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            .background(Color(studioHex: p.bgApp))
            .frame(minWidth: 320, maxWidth: .infinity)

            // Right: Live Guest QR Preview & Export Station
            qrStationPane(p)
                .frame(minWidth: 270, idealWidth: 340, maxWidth: 440)
        }
    }

    private func qrStationPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
            // Mode Switcher Header
            HStack(spacing: 3) {
                ForEach(QRTargetMode.allCases) { mode in
                    let active = qrMode == mode
                    Button {
                        qrMode = mode
                    } label: {
                        Text(mode.rawValue)
                            .font(.caption.weight(active ? .semibold : .medium))
                            .foregroundStyle(Color(studioHex: active ? p.text : p.text2))
                            .frame(maxWidth: .infinity)
                            .padding(.vertical, 6)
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
            .padding(10)
            .background(Color(studioHex: p.bgChrome))

            Divider()

            ScrollView {
                VStack(spacing: 16) {
                    if let urlStr = activeShareURL, let qr = CollageRenderer.qrCodeImage(for: urlStr, size: 420) {
                        VStack(spacing: 12) {
                            Text(state.activeEvent?.branding.title.isEmpty == false
                                 ? state.activeEvent!.branding.title
                                 : (state.activeEvent?.name ?? state.studioName))
                                .font(.headline)
                                .multilineTextAlignment(.center)

                            // High-contrast white quiet zone for reliable phone camera scanning
                            Image(nsImage: qr)
                                .interpolation(.none)
                                .resizable()
                                .aspectRatio(1, contentMode: .fit)
                                .frame(maxWidth: 220, maxHeight: 220)
                                .padding(14)
                                .background(Color.white, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                                .shadow(color: .black.opacity(p.isDark ? 0.45 : 0.10), radius: 10, y: 4)

                            Text(state.qrCaption.isEmpty ? "Scan to download your photos" : state.qrCaption)
                                .font(.callout.weight(.medium))
                                .foregroundStyle(.primary)
                                .multilineTextAlignment(.center)

                            Text(urlStr)
                                .font(.caption2.monospaced())
                                .foregroundStyle(.secondary)
                                .lineLimit(2)
                                .truncationMode(.middle)
                                .multilineTextAlignment(.center)
                        }
                        .padding(18)
                        .frame(maxWidth: .infinity)
                        .background(Color(studioHex: p.bgCanvas), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 12, style: .continuous)
                                .stroke(Color(studioHex: p.border), lineWidth: 1)
                        )

                        VStack(spacing: 8) {
                            Button {
                                saveQRAsPNG(qr)
                            } label: {
                                Label("Save Printable QR PNG", systemImage: "square.and.arrow.down")
                            }
                            .studioButton(p, variant: .primary, compact: false, fullWidth: true)

                            HStack(spacing: 8) {
                                Button {
                                    copyToClipboard(urlStr)
                                } label: {
                                    Label(copiedNotice ? "Copied" : "Copy Link", systemImage: copiedNotice ? "checkmark" : "doc.on.doc")
                                }
                                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)

                                if let url = URL(string: urlStr) {
                                    Button {
                                        NSWorkspace.shared.open(url)
                                    } label: {
                                        Label("Open", systemImage: "arrow.up.right.square")
                                    }
                                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                }
                            }

                            if !exportedNotice.isEmpty {
                                Text(exportedNotice)
                                    .font(.caption)
                                    .foregroundStyle(Color(studioHex: p.success))
                            }
                        }
                    } else {
                        ContentUnavailableView {
                            Label("No Drive Link Yet", systemImage: "qrcode")
                        } description: {
                            Text("Paste a Google Drive folder URL or Folder ID on the left to generate a live scannable QR code for guests.")
                        }
                        .padding(.vertical, 36)
                    }
                }
                .padding(16)
            }
        }
        .background(Color(studioHex: p.bgPanel))
    }

    private func copyToClipboard(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
        copiedNotice = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.8) {
            copiedNotice = false
        }
    }

    private func saveQRAsPNG(_ image: NSImage) {
        guard let tiff = image.tiffRepresentation,
              let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { return }
        let safeEvent = (state.activeEvent?.name ?? "InfiBooth").replacingOccurrences(of: "/", with: "-")
        let target = state.paths.exportsDir.appendingPathComponent("\(safeEvent)-Drive-QR.png")
        try? FileManager.default.createDirectory(at: state.paths.exportsDir, withIntermediateDirectories: true)
        if (try? png.write(to: target, options: .atomic)) != nil {
            exportedNotice = "Saved to PhotoExports/\(target.lastPathComponent)"
            NSWorkspace.shared.activateFileViewerSelecting([target])
        }
    }
}
