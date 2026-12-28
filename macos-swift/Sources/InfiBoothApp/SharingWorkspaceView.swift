import AppKit
import InfiBoothCore
import SwiftUI
import UniformTypeIdentifiers

struct SharingWorkspaceView: View {
    @Environment(StudioAppState.self) private var state

    enum QRTargetMode: String, CaseIterable, Identifiable {
        case latestSession = "Latest Photo"
        case eventFolder = "Event Album"
        var id: String { rawValue }
    }

    @State private var qrMode: QRTargetMode = .latestSession
    @State private var copiedNotice: Bool = false
    @State private var exportedNotice: String = ""
    @State private var showOAuthSheet: Bool = false
    @State private var showFolderBrowser: Bool = false

    /// H7 / UX-04: Latest Photo strictly displays the current guest's verified delivery URL and never falls back.
    private var activeShareURL: String? {
        switch qrMode {
        case .latestSession:
            return state.latestPhotoQRURL
        case .eventFolder:
            return state.resolvedDriveFolderURL
        }
    }

    var body: some View {
        @Bindable var state = state
        let p = state.palette
        HSplitView {
            Form {
                Section("Google Drive Account (Per-App)") {
                    if state.driveAccounts.isEmpty {
                        HStack(spacing: 8) {
                            Circle()
                                .fill(Color(studioHex: p.warning))
                                .frame(width: 8, height: 8)
                            Text("No Google account signed in yet.")
                                .font(.callout)
                                .foregroundStyle(.secondary)
                        }
                    } else {
                        ForEach(state.driveAccounts) { acc in
                            let isSelected = state.activeDriveAccount?.id == acc.id
                            HStack(spacing: 10) {
                                Button {
                                    state.selectedDriveAccountID = acc.id
                                } label: {
                                    HStack(spacing: 10) {
                                        Image(systemName: isSelected ? "checkmark.circle.fill" : "circle")
                                            .foregroundStyle(isSelected ? Color(studioHex: p.accent) : .secondary)
                                        VStack(alignment: .leading, spacing: 1) {
                                            Text(acc.displayName)
                                                .font(.callout.weight(isSelected ? .semibold : .regular))
                                                .foregroundStyle(Color(studioHex: p.text))
                                            Text(acc.email)
                                                .font(.caption)
                                                .foregroundStyle(.secondary)
                                        }
                                        Spacer()
                                    }
                                    .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .accessibilityAddTraits(isSelected ? .isSelected : [])
                                .accessibilityLabel("\(acc.displayName), \(acc.email)")

                                Button {
                                    state.signOutGoogleAccount(id: acc.id)
                                } label: {
                                    Image(systemName: "rectangle.portrait.and.arrow.right")
                                }
                                .studioButton(p, variant: .subtle, compact: true)
                                .help("Sign out \(acc.email)")
                            }
                            .padding(.vertical, 3)
                        }
                        if state.activeDriveAccount == nil {
                            Text("Auto-upload is paused. Select a Google account above to resume syncing.")
                                .font(.caption)
                                .foregroundStyle(Color(studioHex: p.warning))
                        }
                    }

                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 8) {
                            oauthActionButtons(p)
                        }
                        VStack(alignment: .leading, spacing: 6) {
                            oauthActionButtons(p)
                        }
                    }

                    if !state.driveOAuthClient.isValid {
                        Text("Click \"Add Google Account\" to configure Google OAuth credentials for this build.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }

                Section("Google Drive Destination Folder (Saved Per Event)") {
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Saved for \(state.activeEvent?.name ?? "this booth"). Paste a Drive folder URL / ID or browse your Drive.")
                            .font(.caption)
                            .foregroundStyle(.secondary)

                        TextField("https://drive.google.com/drive/folders/...", text: $state.driveFolderInput)
                            .labelsHidden()
                            .textFieldStyle(.plain)
                            .font(.callout.monospaced())
                            .padding(.horizontal, 10)
                            .padding(.vertical, 7)
                            .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))
                    }

                    HStack(spacing: 8) {
                        Button {
                            Task {
                                await state.requestCreateEventFolder(allowReuseExisting: false)
                            }
                        } label: {
                            Label("Create Event Folder", systemImage: "folder.badge.plus")
                        }
                        .studioButton(p, variant: .primary, compact: true)
                        .disabled(!state.isDriveConfigured || state.activeEvent == nil)

                        Button {
                            showFolderBrowser = true
                        } label: {
                            Label("Browse Folders", systemImage: "folder")
                        }
                        .studioButton(p, variant: .secondary, compact: true)
                        .disabled(!state.isDriveConfigured)

                        if let urlStr = state.resolvedDriveFolderURL, let url = URL(string: urlStr) {
                            Button {
                                NSWorkspace.shared.open(url)
                            } label: {
                                Label("Open", systemImage: "safari")
                            }
                            .studioButton(p, variant: .secondary, compact: true)

                            Button {
                                copyToClipboard(urlStr)
                            } label: {
                                Label(copiedNotice ? "Copied" : "Copy", systemImage: copiedNotice ? "checkmark" : "doc.on.doc")
                            }
                            .studioButton(p, variant: .secondary, compact: true)
                        }
                    }
                }

                Section("Watchlist Auto-Upload") {
                    Toggle("Watch & Auto-Upload New Exports", isOn: $state.driveAutoUpload)

                    Picker("Scan Schedule", selection: $state.watchIntervalSeconds) {
                        Text("On session finish only").tag(0)
                        Text("Every 5 seconds + on finish").tag(5)
                        Text("Every 10 seconds + on finish").tag(10)
                        Text("Every 30 seconds + on finish").tag(30)
                    }

                    Toggle("Also upload individual unframed photos (raw/)", isOn: $state.uploadOriginalsToRaw)

                    VStack(alignment: .leading, spacing: 6) {
                        Picker("Drive Folder Layout", selection: $state.driveFolderLayout) {
                            ForEach(DriveFolderLayout.allCases) { layout in
                                Text(layout.label).tag(layout)
                            }
                        }
                        Text(state.driveFolderLayout.summary)
                            .font(.caption2)
                            .foregroundStyle(.secondary)

                        VStack(alignment: .leading, spacing: 4) {
                            Text("Sample in Google Drive")
                                .font(.caption2.weight(.medium))
                                .foregroundStyle(.secondary)
                            Text(
                                state.driveFolderLayout.previewTree(
                                    eventName: state.activeEvent?.name ?? "My Event",
                                    includeRaw: state.uploadOriginalsToRaw,
                                    includeGIF: state.activeEvent?.settings.generateGIF ?? true,
                                    liveVideoMode: state.activeEvent?.settings.liveVideoMode ?? .off
                                )
                            )
                            .font(.caption2.monospaced())
                            .foregroundStyle(Color(studioHex: p.text))
                            .fixedSize(horizontal: false, vertical: true)
                            .textSelection(.enabled)
                        }
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                        .overlay(
                            RoundedRectangle(cornerRadius: 8, style: .continuous)
                                .stroke(Color(studioHex: p.border), lineWidth: 1)
                        )
                    }

                    Toggle("Public guest links (anyone with link can view)", isOn: $state.driveMakePublic)

                    if !state.legacyGlobalWatchFolderPath.isEmpty && state.customWatchFolderPath.isEmpty {
                        VStack(alignment: .leading, spacing: 6) {
                            Label("Legacy Watched Folder Paused", systemImage: "exclamationmark.triangle.fill")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(Color(studioHex: p.warning))
                            Text("Previous build watched \"\(state.legacyGlobalWatchFolderPath)\" globally. Assign it to this event or clear it to resume auto-upload.")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                            HStack(spacing: 8) {
                                Button("Use for This Event") {
                                    state.assignLegacyWatchFolderToActiveEvent()
                                }
                                .studioButton(p, variant: .secondary, compact: true)
                                .disabled(state.activeEvent == nil)

                                Button("Clear Legacy Folder") {
                                    state.clearLegacyWatchFolder()
                                }
                                .studioButton(p, variant: .subtle, compact: true)
                            }
                        }
                        .padding(10)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color(studioHex: p.warning).opacity(0.10), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    }

                    // UX-12: Unified effective delivery summary right next to sync settings.
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Effective Delivery Summary")
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.secondary)
                        let eventTitle = state.activeEvent?.name ?? "No event selected"
                        let sourceDesc = state.customWatchFolderPath.isEmpty
                            ? "Event sessions (\(eventTitle))"
                            : "Custom folder: \(state.customWatchFolderPath)"
                        let accountDesc = state.activeDriveAccount?.email ?? (state.isDriveConfigured ? "Legacy Drive token" : "Local-only (no Drive account)")
                        let destDesc = state.resolvedDriveFolderID.isEmpty ? "My Drive root" : "Folder \(state.resolvedDriveFolderID.prefix(12))…"
                        let originalsDesc = state.uploadOriginalsToRaw ? "Finals + camera originals (raw/)" : "Finals only"
                        let accessDesc: String = {
                            if let ev = state.activeEvent, !ev.settings.shareEnabled {
                                return "Guest QR off for this event"
                            }
                            return state.driveMakePublic ? "Public guest links (anyone with link)" : "Private links (Drive sign-in required)"
                        }()
                        Group {
                            Text("Event: \(eventTitle)")
                            Text("Source: \(sourceDesc)")
                            Text("Account: \(accountDesc)")
                            Text("Destination: \(destDesc)")
                            Text("Includes: \(originalsDesc)")
                            Text("Access: \(accessDesc)")
                        }
                        .font(.caption2.monospaced())
                        .foregroundStyle(Color(studioHex: p.text))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    }
                    .padding(10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))

                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Text("Watched Local Folder (Saved Per Event)")
                                .font(.caption.weight(.semibold))
                                .foregroundStyle(.secondary)
                            Spacer()
                            if !state.customWatchFolderPath.isEmpty {
                                Button("Reset to Event Sessions") {
                                    state.customWatchFolderPath = ""
                                }
                                .buttonStyle(.link)
                                .font(.caption2)
                            }
                        }
                        HStack(spacing: 8) {
                            Text(state.customWatchFolderPath.isEmpty
                                 ? "Active Event Sessions (\(state.activeEvent?.name ?? "None"))"
                                 : state.customWatchFolderPath)
                                .font(.caption.monospaced())
                                .foregroundStyle(.secondary)
                                .lineLimit(1)
                                .truncationMode(.middle)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 6)
                                .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 6, style: .continuous))

                            Button("Choose Folder…") {
                                pickCustomWatchFolder()
                            }
                            .studioButton(p, variant: .secondary, compact: true)
                        }
                    }

                    HStack(spacing: 10) {
                        Button {
                            Task { await state.runWatchlistScanOnce(isManual: true) }
                        } label: {
                            Label(
                                state.isUploadingToDrive ? "Syncing…" : "Scan & Sync Now",
                                systemImage: "arrow.triangle.2.circlepath"
                            )
                        }
                        .studioButton(p, variant: .primary, compact: true)
                        .disabled(state.isUploadingToDrive)

                        VStack(alignment: .leading, spacing: 1) {
                            Text("Uploaded: \(state.watchlistUploadedCount) · Pending: \(state.watchlistPendingCount)")
                                .font(.caption.weight(.medium).monospacedDigit())
                            if !state.driveUploadStatus.isEmpty {
                                Text(state.driveUploadStatus)
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                                    .lineLimit(2)
                            }
                        }
                    }

                    if !state.watchlistLogs.isEmpty {
                        VStack(alignment: .leading, spacing: 3) {
                            ForEach(state.watchlistLogs.prefix(5), id: \.self) { line in
                                Text(line)
                                    .font(.caption2.monospaced())
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }
                        }
                        .padding(8)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
                    }
                }

                Section("Guest QR Caption") {
                    TextField("Scan to download your photos", text: $state.qrCaption)
                        .labelsHidden()
                        .textFieldStyle(.plain)
                        .font(.callout)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
                        .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous).stroke(Color(studioHex: p.border), lineWidth: 1))
                }
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            .background(Color(studioHex: p.bgApp))
            .frame(minWidth: 320, maxWidth: .infinity)

            qrStationPane(p)
                .frame(minWidth: 260, idealWidth: 330, maxWidth: 430)
        }
        .sheet(isPresented: $showOAuthSheet) {
            DriveOAuthSetupSheet()
                .environment(state)
        }
        .sheet(isPresented: $showFolderBrowser) {
            DriveFolderBrowserSheet()
                .environment(state)
        }
        .alert(
            "Drive Folder Already Exists",
            isPresented: Binding(
                get: { state.pendingDriveFolderCollision != nil },
                set: { if !$0 { state.pendingDriveFolderCollision = nil } }
            ),
            presenting: state.pendingDriveFolderCollision
        ) { _ in
            Button("Create New Unique Folder") {
                Task { await state.confirmCreateUniqueEventFolder() }
            }
            Button("Reuse Existing Folder") {
                Task { await state.confirmReuseCollidingDriveFolder() }
            }
            Button("Cancel", role: .cancel) {
                state.pendingDriveFolderCollision = nil
            }
        } message: { collision in
            Text("A folder named \"\(collision.existingFolder.name)\" already exists inside InfiBooth on Google Drive. Create a separate folder for \"\(collision.eventName)\" to prevent mixing clients, or reuse it explicitly?")
        }
    }

    @ViewBuilder
    private func oauthActionButtons(_ p: StudioPalette) -> some View {
        Button {
            if state.driveOAuthClient.isValid {
                state.signInNewGoogleAccount()
            } else {
                showOAuthSheet = true
            }
        } label: {
            Label(
                state.isSigningInDrive ? "Waiting for Browser…" : "Add Google Account",
                systemImage: "person.badge.plus"
            )
        }
        .studioButton(p, variant: .primary, compact: true)
        .disabled(state.isSigningInDrive)
    }

    private func qrStationPane(_ p: StudioPalette) -> some View {
        VStack(spacing: 0) {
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
                    if let ev = state.activeEvent, !ev.settings.shareEnabled {
                        ContentUnavailableView {
                            Label("Guest QR Sharing Disabled", systemImage: "qrcode")
                        } description: {
                            Text("Guest QR sharing is turned off in Event Settings for \"\(ev.name)\".")
                        } actions: {
                            Button("Enable Guest Sharing") {
                                state.enableSharingForActiveEvent()
                            }
                            .studioButton(p, variant: .primary, compact: true)
                        }
                        .padding(.top, 36)
                    } else if let urlStr = activeShareURL, let qr = CollageRenderer.qrCodeImage(for: urlStr, size: 420) {
                        VStack(spacing: 12) {
                            Text(state.activeEvent?.branding.title.isEmpty == false
                                 ? state.activeEvent!.branding.title
                                 : (state.activeEvent?.name ?? state.studioName))
                                .font(.headline)
                                .multilineTextAlignment(.center)

                            Image(nsImage: qr)
                                .interpolation(.none)
                                .resizable()
                                .aspectRatio(1, contentMode: .fit)
                                .frame(maxWidth: 220, maxHeight: 220)
                                .padding(14)
                                .background(Color.white, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                                .shadow(color: .black.opacity(p.isDark ? 0.45 : 0.10), radius: 10, y: 4)

                            if qrMode == .eventFolder {
                                Text("Event Album: shows all photos from this event")
                                    .font(.caption2.weight(.semibold))
                                    .foregroundStyle(Color(studioHex: p.warning))
                                    .multilineTextAlignment(.center)
                            } else if let receipt = state.lastSavedReceipt {
                                Text("Current Guest · Code \(receipt.shortCode)")
                                    .font(.caption2.weight(.semibold).monospacedDigit())
                                    .foregroundStyle(Color(studioHex: p.success))
                            }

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
                    } else if qrMode == .latestSession {
                        ContentUnavailableView {
                            Label("Waiting for Current Guest Photo", systemImage: "qrcode")
                        } description: {
                            Text("The QR code appears here only after the current guest's finished strip uploads with verified access. It never falls back to another guest or the event album.")
                        }
                        .padding(.vertical, 36)
                    } else {
                        ContentUnavailableView {
                            Label("No Event Album Folder Yet", systemImage: "qrcode")
                        } description: {
                            Text("Sign in and pick or create a Google Drive folder for this event to generate an Event Album QR.")
                        }
                        .padding(.vertical, 36)
                    }
                }
                .padding(16)
            }
        }
        .background(Color(studioHex: p.bgPanel))
    }

    private func pickCustomWatchFolder() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let url = panel.url {
            state.customWatchFolderPath = url.path
        }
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
        let exportsDir = state.paths.exportsDir
        Task.detached(priority: .utility) {
            try? FileManager.default.createDirectory(at: exportsDir, withIntermediateDirectories: true)
            if (try? png.write(to: target, options: .atomic)) != nil {
                await MainActor.run {
                    exportedNotice = "Saved to PhotoExports/\(target.lastPathComponent)"
                    NSWorkspace.shared.activateFileViewerSelecting([target])
                }
            }
        }
    }
}

// MARK: - OAuth Client Setup Sheet
private struct DriveOAuthSetupSheet: View {
    @Environment(StudioAppState.self) private var state
    @Environment(\.dismiss) private var dismiss
    @State private var clientID: String = ""
    @State private var clientSecret: String = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("Import Google Cloud JSON") {
                    Button {
                        let panel = NSOpenPanel()
                        panel.allowedContentTypes = [.json]
                        if panel.runModal() == .OK, let url = panel.url {
                            state.importDriveOAuthClientJSON(url: url)
                            clientID = state.driveOAuthClient.clientID
                            clientSecret = state.driveOAuthClient.clientSecret
                        }
                    } label: {
                        Label("Import client_secret.json…", systemImage: "doc.badge.plus")
                    }
                    Text("Download a Desktop App OAuth client JSON from Google Cloud Console (with Google Drive API enabled) and import it here.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }

                Section("Or Enter Manually") {
                    TextField("Client ID", text: $clientID)
                        .font(.callout.monospaced())
                    SecureField("Client Secret", text: $clientSecret)
                        .font(.callout.monospaced())
                }
            }
            .formStyle(.grouped)
            .navigationTitle("Google OAuth Setup")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save & Sign In") {
                        state.saveDriveOAuthClient(clientID: clientID, clientSecret: clientSecret)
                        dismiss()
                        if state.driveOAuthClient.isValid {
                            state.signInNewGoogleAccount()
                        }
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(clientID.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
        .frame(minWidth: 460, minHeight: 340)
        .onAppear {
            clientID = state.driveOAuthClient.clientID
            clientSecret = state.driveOAuthClient.clientSecret
        }
    }
}

// MARK: - Interactive Google Drive Folder Browser Sheet
private struct DriveFolderBrowserSheet: View {
    @Environment(StudioAppState.self) private var state
    @Environment(\.dismiss) private var dismiss

    @State private var breadcrumb: [DriveFolderItem] = [DriveFolderItem(id: "root", name: "My Drive")]
    @State private var folders: [DriveFolderItem] = []
    @State private var isTruncated: Bool = false
    @State private var loading: Bool = false
    @State private var errorMsg: String = ""
    @State private var newFolderName: String = ""

    private var currentFolder: DriveFolderItem {
        breadcrumb.last ?? DriveFolderItem(id: "root", name: "My Drive")
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(Array(breadcrumb.enumerated()), id: \.element.id) { idx, item in
                            if idx > 0 {
                                Image(systemName: "chevron.right")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                            }
                            Button(item.name) {
                                breadcrumb = Array(breadcrumb.prefix(idx + 1))
                                loadCurrent()
                            }
                            .buttonStyle(.plain)
                            .font(.callout.weight(idx == breadcrumb.count - 1 ? .semibold : .regular))
                        }
                    }
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
                }
                Divider()

                if loading {
                    ProgressView("Loading folders…")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else if !errorMsg.isEmpty {
                    ContentUnavailableView("Could Not Load Folders", systemImage: "exclamationmark.triangle", description: Text(errorMsg))
                } else if folders.isEmpty {
                    ContentUnavailableView("No Subfolders Here", systemImage: "folder", description: Text("You can select this folder or create a new subfolder below."))
                } else {
                    VStack(spacing: 0) {
                        if isTruncated {
                            HStack(spacing: 6) {
                                Image(systemName: "info.circle")
                                Text("Showing the first \(folders.count) folders. More folders exist in Drive; paste a folder URL if yours is not listed.")
                                    .font(.caption2)
                            }
                            .foregroundStyle(.secondary)
                            .padding(.horizontal, 12)
                            .padding(.vertical, 6)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .background(Color.secondary.opacity(0.08))
                            Divider()
                        }
                        List(folders) { folder in
                            Button {
                                breadcrumb.append(folder)
                                loadCurrent()
                            } label: {
                                HStack(spacing: 8) {
                                    Image(systemName: "folder.fill")
                                        .foregroundStyle(.secondary)
                                    Text(folder.name)
                                        .foregroundStyle(.primary)
                                    Spacer()
                                    Image(systemName: "chevron.right")
                                        .font(.caption)
                                        .foregroundStyle(.tertiary)
                                }
                                .contentShape(Rectangle())
                            }
                            .buttonStyle(.plain)
                        }
                    }
                }

                Divider()

                HStack(spacing: 8) {
                    TextField("New folder name (e.g. \(state.activeEvent?.name ?? "Event"))", text: $newFolderName)
                        .textFieldStyle(.roundedBorder)
                    Button("Create Folder") {
                        createSubfolder()
                    }
                    .disabled(newFolderName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || loading)
                }
                .padding(12)
            }
            .navigationTitle("Choose Google Drive Folder")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Use \"\(currentFolder.name)\"") {
                        if currentFolder.id != "root" {
                            state.driveFolderInput = "https://drive.google.com/drive/folders/\(currentFolder.id)"
                        }
                        dismiss()
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(currentFolder.id == "root")
                }
            }
        }
        .frame(minWidth: 480, minHeight: 420)
        .onAppear { loadCurrent() }
    }

    private func loadCurrent() {
        loading = true
        errorMsg = ""
        isTruncated = false
        let parent = currentFolder.id
        let accID = state.activeDriveAccount?.id
        let transport = state.driveTransport
        Task {
            defer {
                if currentFolder.id == parent {
                    loading = false
                }
            }
            do {
                let page = try await transport.listFoldersPage(parentID: parent, accountID: accID)
                guard currentFolder.id == parent, state.activeDriveAccount?.id == accID else { return }
                folders = page.items
                isTruncated = page.isTruncated
            } catch {
                guard currentFolder.id == parent, state.activeDriveAccount?.id == accID else { return }
                errorMsg = error.localizedDescription
            }
        }
    }

    private func createSubfolder() {
        let name = newFolderName.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return }
        loading = true
        errorMsg = ""
        let parent = currentFolder.id
        let accID = state.activeDriveAccount?.id
        let transport = state.driveTransport
        Task {
            defer { loading = false }
            do {
                let created = try await transport.ensureSubfolder(named: name, inParentID: parent, accountID: accID)
                guard currentFolder.id == parent, state.activeDriveAccount?.id == accID else { return }
                newFolderName = ""
                breadcrumb.append(created)
                let page = try await transport.listFoldersPage(parentID: created.id, accountID: accID)
                // M14: Revalidate current folder and active account after the second async hop.
                guard currentFolder.id == created.id, state.activeDriveAccount?.id == accID else { return }
                folders = page.items
                isTruncated = page.isTruncated
            } catch {
                guard state.activeDriveAccount?.id == accID else { return }
                errorMsg = error.localizedDescription
            }
        }
    }
}
