import AppKit
import AVFoundation
import AVKit
import InfiBoothCore
import SwiftUI

// MARK: - Async Cached Session Thumbnail View
private struct AsyncSessionThumbnailView: View {
    let url: URL?
    let maxPixelSize: CGFloat
    var contentMode: ContentMode = .fill

    @State private var loadedCG: CGImage?

    private var taskKey: String {
        guard let url else { return "none:\(Int(round(maxPixelSize)))" }
        let mtime = SessionWatchlistScanner.fileModificationTime(at: url) ?? 0
        return "\(url.path):\(Int(round(mtime * 100))):\(Int(round(maxPixelSize)))"
    }

    var body: some View {
        let displayCG = loadedCG ?? url.flatMap { CollageRenderer.cachedThumbnailCGImage(at: $0, maxPixelSize: maxPixelSize) }
        Group {
            if let cg = displayCG {
                Image(decorative: cg, scale: 1.0)
                    .resizable()
                    .aspectRatio(contentMode: contentMode)
            } else {
                Image(systemName: "photo")
                    .foregroundStyle(.secondary)
                    .accessibilityHidden(true)
            }
        }
        .task(id: taskKey) {
            guard let url else {
                loadedCG = nil
                return
            }
            let maxPx = maxPixelSize
            let cg: CGImage? = await Task.detached(priority: .utility) {
                CollageRenderer.thumbnailCGImage(at: url, maxPixelSize: maxPx)
            }.value
            if !Task.isCancelled {
                loadedCG = cg
            }
        }
    }
}

// MARK: - Async Native Looping Animated GIF View (Off-Main Load, Reduce Motion Aware)
private struct AnimatedGIFView: View {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let url: URL

    @State private var loadedImage: NSImage?
    @State private var loadFailed: Bool = false

    var body: some View {
        Group {
            if let img = loadedImage {
                AnimatedGIFImageRepresentable(image: img, animates: !reduceMotion)
            } else if loadFailed {
                ContentUnavailableView(
                    "Unable to Load GIF",
                    systemImage: "exclamationmark.triangle",
                    description: Text("The animated GIF could not be read from disk.")
                )
            } else {
                ProgressView()
                    .controlSize(.small)
            }
        }
        .task(id: "\(url.path):\(Int(round((SessionWatchlistScanner.fileModificationTime(at: url) ?? 0) * 100)))") {
            loadedImage = nil
            loadFailed = false
            let targetURL = url
            let data: Data? = await Task.detached(priority: .utility) {
                try? Data(contentsOf: targetURL)
            }.value
            guard !Task.isCancelled else { return }
            if let data, let img = NSImage(data: data) {
                loadedImage = img
            } else {
                loadFailed = true
            }
        }
    }
}

private struct AnimatedGIFImageRepresentable: NSViewRepresentable {
    let image: NSImage
    let animates: Bool

    func makeNSView(context: Context) -> NSImageView {
        let iv = NSImageView()
        iv.animates = animates
        iv.imageScaling = .scaleProportionallyUpOrDown
        iv.imageAlignment = .alignCenter
        iv.setContentHuggingPriority(.defaultLow, for: .horizontal)
        iv.setContentHuggingPriority(.defaultLow, for: .vertical)
        iv.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        iv.setContentCompressionResistancePriority(.defaultLow, for: .vertical)
        iv.setAccessibilityLabel("Animated session GIF")
        return iv
    }

    func updateNSView(_ nsView: NSImageView, context: Context) {
        if nsView.image !== image {
            nsView.image = image
        }
        nsView.animates = animates
    }

    static func dismantleNSView(_ nsView: NSImageView, coordinator: ()) {
        nsView.animates = false
        nsView.image = nil
    }
}

enum SessionAssetTab: String, Identifiable {
    case collage = "Collage"
    case gif = "GIF"
    case liveStrip = "Live Strip"
    case liveReel = "Live Reel"

    var id: String { rawValue }
}

// MARK: - Sessions Workspace
struct SessionsWorkspaceView: View {
    @Environment(StudioAppState.self) private var state
    @State private var showQR: Bool = false
    @State private var activeAssetTab: SessionAssetTab = .collage
    @State private var sessionPendingDelete: SessionSummary?
    @State private var showMixedExportConfirm: Bool = false
    @State private var searchQuery: String = ""
    @State private var waitingUploadOnly: Bool = false
    @State private var fullStripThumbnails: Bool = true
    @State private var playingMotionSessionID: String?

    /// UX-20: Derives the 4-character receipt code matching Capture's saved confirmation.
    nonisolated static func receiptCode(for sessionID: String) -> String {
        String(sessionID.prefix(4)).uppercased()
    }

    /// UX-20: Formats an ISO-8601 session timestamp into local time + short date for quick operator lookup.
    nonisolated static func localTimeSummary(for isoString: String) -> String {
        let isoFrac = ISO8601DateFormatter()
        isoFrac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        let isoPlain = ISO8601DateFormatter()
        isoPlain.formatOptions = [.withInternetDateTime]
        guard let date = isoFrac.date(from: isoString) ?? isoPlain.date(from: isoString) else {
            return String(isoString.prefix(16))
        }
        let tf = DateFormatter()
        tf.locale = Locale.current
        tf.dateFormat = "HH:mm"
        let df = DateFormatter()
        df.locale = Locale.current
        df.dateStyle = .short
        df.timeStyle = .none
        return "\(tf.string(from: date)) · \(df.string(from: date))"
    }

    private var displayedSessions: [SessionSummary] {
        let q = searchQuery.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return state.sessions.filter { sess in
            if waitingUploadOnly {
                switch state.sessionDeliveryStatus(for: sess) {
                case .needsUpload, .permissionPending, .uploading:
                    break
                case .uploaded, .localOnly:
                    return false
                }
            }
            guard !q.isEmpty else { return true }
            let code = Self.receiptCode(for: sess.id).lowercased()
            let timeStr = Self.localTimeSummary(for: sess.createdAt).lowercased()
            return code.contains(q)
                || sess.id.lowercased().contains(q)
                || sess.eventName.lowercased().contains(q)
                || timeStr.contains(q)
        }
    }
    @State private var extractedMotionURL: URL?
    @State private var motionExtractInFlightKey: String?
    @State private var motionExtractTask: Task<Void, Never>?
    @State private var motionExtractError: String?

    private func stopAndCleanupMotionPreview() {
        motionExtractTask?.cancel()
        motionExtractTask = nil
        motionExtractInFlightKey = nil
        playingMotionSessionID = nil
        if let old = extractedMotionURL {
            extractedMotionURL = nil
            try? FileManager.default.removeItem(at: old)
        }
    }

    /// UX-11: Strictly resolves only the selected existing asset file (never substitutes another asset or a directory).
    nonisolated static func strictShareAssetURL(for session: SessionSummary, tab: SessionAssetTab) -> URL? {
        let candidate: URL?
        switch tab {
        case .gif: candidate = session.gifURL
        case .liveStrip: candidate = session.liveStripURL
        case .liveReel: candidate = session.liveReelURL
        case .collage: candidate = session.fullImageURL ?? session.previewImageURL
        }
        guard let url = candidate, FileManager.default.fileExists(atPath: url.path) else {
            return nil
        }
        return url
    }

    private var exportScopeLabel: String {
        if let filterID = state.sessionsEventFilterID,
           let name = state.events.first(where: { $0.id == filterID })?.name {
            return "Export \(name)…"
        }
        return "Export All Events…"
    }

    private var mixedExportEventNames: [String] {
        var seen = Set<String>()
        var names: [String] = []
        for s in state.sessions {
            if seen.insert(s.eventID).inserted {
                names.append(s.eventName)
            }
        }
        return names
    }

    var body: some View {
        @Bindable var state = state
        let p = state.palette
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                Text("Event")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Menu {
                    Button("All Events") {
                        state.sessionsDisplayLimit = 200
                        state.sessionsEventFilterID = nil
                        state.refreshSessions()
                    }
                    Divider()
                    ForEach(state.events) { ev in
                        Button(ev.name) {
                            state.sessionsDisplayLimit = 200
                            state.sessionsEventFilterID = ev.id
                            state.refreshSessions()
                        }
                    }
                } label: {
                    let currentLabel = state.events.first(where: { $0.id == state.sessionsEventFilterID })?.name ?? "All Events"
                    HStack(spacing: 6) {
                        Text(currentLabel)
                            .font(.callout.weight(.medium))
                            .foregroundStyle(Color(studioHex: p.text))
                            .lineLimit(1)
                        Image(systemName: "chevron.up.chevron.down")
                            .font(.caption2.weight(.semibold))
                            .foregroundStyle(.secondary)
                    }
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .studioMenuChrome(p)
                .frame(maxWidth: 230, alignment: .leading)

                Text(state.sessions.count < state.totalSessionsCount
                     ? "Showing \(displayedSessions.count) of \(state.totalSessionsCount)"
                     : "\(displayedSessions.count) sessions")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .contentTransition(.numericText())

                HStack(spacing: 5) {
                    Image(systemName: "magnifyingglass")
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                    TextField("Code or time…", text: $searchQuery)
                        .textFieldStyle(.plain)
                        .font(.caption)
                        .frame(minWidth: 80, maxWidth: 140)
                    if !searchQuery.isEmpty {
                        Button {
                            searchQuery = ""
                        } label: {
                            Image(systemName: "xmark.circle.fill")
                                .font(.caption2)
                                .foregroundStyle(.secondary)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("Clear search")
                    }
                }
                .padding(.horizontal, 7)
                .padding(.vertical, 4)
                .background(Color(studioHex: p.bgRaised), in: RoundedRectangle(cornerRadius: 6, style: .continuous))

                Toggle("Waiting Upload", isOn: $waitingUploadOnly)
                    .toggleStyle(.checkbox)
                    .controlSize(.small)
                    .font(.caption)

                Button {
                    fullStripThumbnails.toggle()
                } label: {
                    Image(systemName: fullStripThumbnails ? "rectangle.portrait" : "square.grid.2x2")
                }
                .studioButton(p, variant: .subtle, compact: true)
                .help(fullStripThumbnails ? "Showing full uncropped strip (click to crop squares)" : "Showing cropped square cards (click to show full strips)")
                .accessibilityLabel(fullStripThumbnails ? "Full strip thumbnails" : "Cropped thumbnails")

                Spacer()

                Button {
                    if state.sessionsEventFilterID == nil && mixedExportEventNames.count > 1 {
                        showMixedExportConfirm = true
                    } else {
                        state.exportFilteredSessions()
                    }
                } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "square.and.arrow.up")
                        Text(state.isExportingSessions ? "Exporting…" : exportScopeLabel)
                            .lineLimit(1)
                            .truncationMode(.tail)
                    }
                    .frame(maxWidth: 190)
                }
                .studioButton(p, variant: .primary, compact: true)
                .disabled(state.sessions.isEmpty || state.isExportingSessions)
                .help("Export committed collages and animated GIFs in this view into a client folder")

                Button {
                    state.refreshSessions()
                } label: {
                    Label("Refresh", systemImage: "arrow.clockwise")
                }
                .studioButton(p, variant: .secondary, compact: true)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 7)
            .background(Color(studioHex: p.bgChrome))
            Divider()

            if displayedSessions.isEmpty {
                ContentUnavailableView {
                    Label(state.sessions.isEmpty ? "No Saved Sessions" : "No Matching Sessions", systemImage: state.sessions.isEmpty ? "photo.on.rectangle.angled" : "magnifyingglass")
                } description: {
                    Text(state.sessions.isEmpty
                         ? "Completed capture sessions for this event will appear here automatically."
                         : "No saved sessions match your current search or upload filter.")
                } actions: {
                    if !searchQuery.isEmpty || waitingUploadOnly {
                        Button("Clear Filters") {
                            searchQuery = ""
                            waitingUploadOnly = false
                        }
                        .studioButton(p, variant: .secondary, compact: true)
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(studioHex: p.bgCanvas))
            } else {
                HSplitView {
                    ScrollView {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: round(145 * state.browserZoom)), spacing: 12)], spacing: 12) {
                            ForEach(displayedSessions) { sess in
                                let sel = state.selectedSessionID == sess.id
                                let code = Self.receiptCode(for: sess.id)
                                let delivery = state.sessionDeliveryStatus(for: sess)
                                let statusColor: String = {
                                    switch delivery {
                                    case .uploaded: return p.success
                                    case .permissionPending: return p.warning
                                    case .needsUpload, .uploading: return p.accent
                                    case .localOnly: return p.text3
                                    }
                                }()
                                let statusLabel: String = {
                                    switch delivery {
                                    case .uploaded(_, let isPublic): return isPublic ? "Uploaded" : "Private"
                                    case .permissionPending: return "Link pending"
                                    case .needsUpload: return "Needs upload"
                                    case .uploading: return "Uploading…"
                                    case .localOnly: return "Local"
                                    }
                                }()
                                Button {
                                    state.selectedSessionID = sess.id
                                } label: {
                                    VStack(alignment: .leading, spacing: 6) {
                                        ZStack(alignment: .topLeading) {
                                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                                .fill(Color(studioHex: p.bgCanvas))
                                            AsyncSessionThumbnailView(
                                                url: sess.previewImageURL,
                                                maxPixelSize: 360,
                                                contentMode: fullStripThumbnails ? .fit : .fill
                                            )
                                            .frame(maxWidth: .infinity, maxHeight: 132)
                                            .padding(fullStripThumbnails ? 4 : 0)
                                            .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                                            if sess.hasMotionPhoto {
                                                HStack(spacing: 3) {
                                                    Image(systemName: "livephoto")
                                                        .font(.system(size: 9, weight: .semibold))
                                                    Text("LIVE")
                                                        .font(.system(size: 9, weight: .bold))
                                                }
                                                .foregroundStyle(.white)
                                                .padding(.horizontal, 6)
                                                .padding(.vertical, 2)
                                                .background(Color(red: 0.08, green: 0.08, blue: 0.09), in: Capsule())
                                                .padding(5)
                                            }
                                        }
                                        .frame(height: 132)

                                        HStack(spacing: 5) {
                                            Text(code)
                                                .font(.callout.weight(.semibold).monospacedDigit())
                                                .foregroundStyle(Color(studioHex: p.text))
                                            Spacer()
                                            HStack(spacing: 3) {
                                                Circle()
                                                    .fill(Color(studioHex: statusColor))
                                                    .frame(width: 6, height: 6)
                                                Text(statusLabel)
                                                    .font(.caption2)
                                                    .foregroundStyle(.secondary)
                                            }
                                        }
                                        Text(Self.localTimeSummary(for: sess.createdAt))
                                            .font(.caption2.monospacedDigit())
                                            .foregroundStyle(.secondary)
                                            .lineLimit(1)
                                        if state.sessionsEventFilterID == nil {
                                            Text(sess.eventName)
                                                .font(.caption2.weight(.medium))
                                                .foregroundStyle(.secondary)
                                                .lineLimit(1)
                                        }
                                    }
                                    .padding(8)
                                    .background(Color(studioHex: p.bgPanel), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                                    .overlay(
                                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                                            .stroke(sel ? Color(studioHex: p.accent) : Color(studioHex: p.border), lineWidth: sel ? 1.5 : 1)
                                    )
                                    .contentShape(Rectangle())
                                }
                                .buttonStyle(.plain)
                                .accessibilityElement(children: .combine)
                                .accessibilityAddTraits(sel ? .isSelected : [])
                            }
                        }
                        .padding(16)

                        if state.sessions.count < state.totalSessionsCount {
                            Button("Load More Sessions (\(state.totalSessionsCount - state.sessions.count) remaining)") {
                                state.loadMoreSessions()
                            }
                            .studioButton(p, variant: .secondary, compact: true)
                            .padding(.bottom, 16)
                        }
                    }
                    .background(Color(studioHex: p.bgCanvas))
                    .frame(minWidth: 240, maxWidth: .infinity)

                    if let sess = state.sessions.first(where: { $0.id == state.selectedSessionID }) {
                        let availableTabs: [SessionAssetTab] = {
                            var tabs: [SessionAssetTab] = [.collage]
                            if sess.gifURL != nil { tabs.append(.gif) }
                            if sess.liveStripURL != nil { tabs.append(.liveStrip) }
                            if sess.liveReelURL != nil { tabs.append(.liveReel) }
                            return tabs
                        }()
                        let effectiveTab = availableTabs.contains(activeAssetTab) ? activeAssetTab : .collage
                        let assetBadgeParts: [String] = {
                            var parts = ["\(sess.captureCount) photos"]
                            if sess.hasMotionPhoto { parts.append("Motion Photo") }
                            if sess.gifURL != nil { parts.append("GIF") }
                            if sess.liveStripURL != nil || sess.liveReelURL != nil { parts.append("MP4") }
                            return parts
                        }()
                        VStack(alignment: .leading, spacing: 12) {
                            HStack {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text("Code \(Self.receiptCode(for: sess.id)) · \(Self.localTimeSummary(for: sess.createdAt))")
                                        .font(.headline.monospacedDigit())
                                    Text("\(sess.eventName) · \(assetBadgeParts.joined(separator: " · "))")
                                        .font(.caption.monospacedDigit())
                                        .foregroundStyle(.secondary)
                                }
                                Spacer()
                                Button {
                                    sessionPendingDelete = sess
                                } label: {
                                    Image(systemName: "trash")
                                        .foregroundStyle(Color(studioHex: p.error))
                                }
                                .studioButton(p, variant: .subtle, compact: true)
                                .help("Delete this session from disk")
                                .accessibilityLabel("Delete session \(sess.id.prefix(8).uppercased())")
                            }

                            if availableTabs.count > 1 {
                                Picker("Preview Asset", selection: $activeAssetTab) {
                                    ForEach(availableTabs) { tab in
                                        Text(tab.rawValue).tag(tab)
                                    }
                                }
                                .pickerStyle(.segmented)
                                .labelsHidden()
                                .controlSize(.small)
                            }

                            ZStack {
                                RoundedRectangle(cornerRadius: 10, style: .continuous)
                                    .fill(Color(studioHex: p.bgCanvas))
                                switch effectiveTab {
                                case .collage:
                                    let previewTarget = sess.fullImageURL ?? sess.previewImageURL
                                    let isPlayingLive = playingMotionSessionID == sess.id && extractedMotionURL != nil
                                    ZStack(alignment: .topLeading) {
                                        if isPlayingLive, let motionURL = extractedMotionURL {
                                            LoopingVideoPlayerView(url: motionURL)
                                                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                                .padding(10)
                                        } else {
                                            AsyncSessionThumbnailView(url: previewTarget, maxPixelSize: 960, contentMode: .fit)
                                                .padding(12)
                                        }
                                        if sess.hasMotionPhoto, let sourceURL = sess.fullImageURL {
                                            Button {
                                                motionExtractError = nil
                                                if isPlayingLive {
                                                    // M2: Release temporary playback file immediately on STOP.
                                                    stopAndCleanupMotionPreview()
                                                } else {
                                                    let sid = sess.id
                                                    let mtime = Int(round((SessionWatchlistScanner.fileModificationTime(at: sourceURL) ?? 0) * 100))
                                                    let key = "\(sid):\(mtime)"
                                                    // M2: Coalesce overlapping LIVE extractions for the same session revision.
                                                    guard motionExtractInFlightKey != key else { return }
                                                    stopAndCleanupMotionPreview()
                                                    motionExtractInFlightKey = key
                                                    let tempOut = MotionPhotoPacker.previewTempURL(forSessionID: "\(sid)-\(UUID().uuidString.prefix(6))")
                                                    motionExtractTask = Task {
                                                        let ok = await Task.detached(priority: .userInitiated) {
                                                            MotionPhotoPacker.extractEmbeddedMP4(at: sourceURL, to: tempOut)
                                                        }.value
                                                        if Task.isCancelled || state.selectedSessionID != sid {
                                                            try? FileManager.default.removeItem(at: tempOut)
                                                            if motionExtractInFlightKey == key {
                                                                motionExtractInFlightKey = nil
                                                            }
                                                            return
                                                        }
                                                        if motionExtractInFlightKey == key {
                                                            motionExtractInFlightKey = nil
                                                        }
                                                        if ok {
                                                            if let old = extractedMotionURL, old != tempOut {
                                                                try? FileManager.default.removeItem(at: old)
                                                            }
                                                            extractedMotionURL = tempOut
                                                            playingMotionSessionID = sid
                                                        } else {
                                                            try? FileManager.default.removeItem(at: tempOut)
                                                            motionExtractError = "Could not extract embedded Motion Photo video."
                                                        }
                                                    }
                                                }
                                            } label: {
                                                HStack(spacing: 4) {
                                                    Image(systemName: isPlayingLive ? "stop.fill" : "livephoto")
                                                        .font(.caption2.weight(.semibold))
                                                    Text(isPlayingLive ? "STOP" : "LIVE")
                                                        .font(.caption2.weight(.bold))
                                                }
                                                .foregroundStyle(.white)
                                                .padding(.horizontal, 9)
                                                .padding(.vertical, 5)
                                                .adaptiveGlassCapsule(
                                                    interactive: true,
                                                    clearOverMedia: true,
                                                    fallbackColor: Color(red: 0.08, green: 0.08, blue: 0.09)
                                                )
                                            }
                                            .buttonStyle(.plain)
                                            .padding(14)
                                            .help(isPlayingLive ? "Return to still photo" : "Play embedded Motion Photo clip")
                                        }
                                        if let err = motionExtractError {
                                            VStack {
                                                Spacer()
                                                Text(err)
                                                    .font(.caption2)
                                                    .foregroundStyle(.white)
                                                    .padding(.horizontal, 10)
                                                    .padding(.vertical, 5)
                                                    .background(Color(studioHex: p.error), in: Capsule())
                                                    .padding(10)
                                            }
                                        }
                                    }
                                case .gif:
                                    if let gifURL = sess.gifURL {
                                        AnimatedGIFView(url: gifURL)
                                            .padding(12)
                                    }
                                case .liveStrip:
                                    if let stripURL = sess.liveStripURL {
                                        LoopingVideoPlayerView(url: stripURL)
                                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                            .padding(10)
                                    }
                                case .liveReel:
                                    if let reelURL = sess.liveReelURL {
                                        LoopingVideoPlayerView(url: reelURL)
                                            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                                            .padding(10)
                                    }
                                }
                            }
                            .frame(maxWidth: .infinity, maxHeight: .infinity)

                            HStack(spacing: 8) {
                                let strictAssetURL = Self.strictShareAssetURL(for: sess, tab: effectiveTab)
                                let revealTargetURL = strictAssetURL ?? sess.directory
                                let revealLabel: String = {
                                    switch effectiveTab {
                                    case .gif: return strictAssetURL != nil ? "Reveal GIF" : "Reveal Folder"
                                    case .liveStrip, .liveReel: return strictAssetURL != nil ? "Reveal MP4" : "Reveal Folder"
                                    case .collage: return strictAssetURL != nil ? "Show in Finder" : "Reveal Folder"
                                    }
                                }()
                                let shareLabel: String = {
                                    switch effectiveTab {
                                    case .gif: return "Share GIF"
                                    case .liveStrip, .liveReel: return "Share MP4"
                                    case .collage: return "Share"
                                    }
                                }()
                                Button {
                                    NSWorkspace.shared.activateFileViewerSelecting([revealTargetURL])
                                } label: {
                                    Label(revealLabel, systemImage: "folder")
                                }
                                .studioButton(p, variant: .primary, compact: true, fullWidth: true)

                                SharePickerButton(
                                    items: strictAssetURL.map { [$0] } ?? [],
                                    label: shareLabel,
                                    palette: p
                                )
                                .disabled(strictAssetURL == nil)
                                .help(strictAssetURL == nil
                                      ? "Selected asset file is missing on disk"
                                      : "Share selected file via AirDrop, Messages, Mail, or Photos")
                            }

                            let deliveryStatus = state.sessionDeliveryStatus(for: sess)
                            switch deliveryStatus {
                            case .uploaded(let shareURL, let isPublicVerified):
                                HStack(spacing: 8) {
                                    Button {
                                        showQR.toggle()
                                    } label: {
                                        Label(isPublicVerified ? "Guest QR Code" : "Private Drive Link", systemImage: "qrcode")
                                    }
                                    .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                    .popover(isPresented: $showQR) {
                                        VStack(spacing: 10) {
                                            if let qr = CollageRenderer.qrCodeImage(for: shareURL, size: 200) {
                                                Image(nsImage: qr)
                                                    .interpolation(.none)
                                                    .resizable()
                                                    .frame(width: 200, height: 200)
                                            }
                                            if !isPublicVerified {
                                                Text("Private link: requires Drive sign-in")
                                                    .font(.caption2.weight(.semibold))
                                                    .foregroundStyle(Color(studioHex: p.warning))
                                            }
                                            Text(shareURL)
                                                .font(.caption2.monospaced())
                                                .lineLimit(2)
                                        }
                                        .padding(16)
                                    }

                                    if state.isDriveConfigured {
                                        Button("Re-upload") {
                                            state.uploadSessionToDrive(sess, forceReupload: true)
                                        }
                                        .studioButton(p, variant: .subtle, compact: true)
                                        .disabled(state.isUploadingToDrive)
                                        .help("Upload a fresh copy of this session to Google Drive")
                                    }
                                }
                            case .permissionPending:
                                Button {
                                    state.uploadSessionToDrive(sess, forceReupload: false)
                                } label: {
                                    Label("Retry Public Link", systemImage: "link.badge.plus")
                                }
                                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                .disabled(state.isUploadingToDrive || !state.isDriveConfigured)
                                .help("File is on Drive; retry public guest link permission without re-uploading")
                            case .uploading:
                                Label("Uploading to Google Drive…", systemImage: "icloud.and.arrow.up")
                                    .font(.caption)
                                    .foregroundStyle(.secondary)
                            case .needsUpload:
                                Button {
                                    state.uploadSessionToDrive(sess, forceReupload: false)
                                } label: {
                                    Label(state.isUploadingToDrive ? "Uploading…" : "Upload to Drive", systemImage: "icloud.and.arrow.up")
                                }
                                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                .disabled(state.isUploadingToDrive)
                            case .localOnly:
                                Text("Saved on this Mac (local-only)")
                                    .font(.caption2)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .padding(14)
                        .frame(minWidth: 210, idealWidth: 290, maxWidth: 400)
                        .background(Color(studioHex: p.bgPanel))
                    }
                }

                Divider()
                HStack(spacing: 10) {
                    Text(state.sessions.count < state.totalSessionsCount
                         ? "Showing \(state.sessions.count) of \(state.totalSessionsCount) sessions"
                         : "\(state.totalSessionsCount) sessions")
                        .font(.caption2.monospacedDigit())
                        .foregroundStyle(.secondary)
                    if state.unreadableSessionsCount > 0 {
                        Text("· \(state.unreadableSessionsCount) unreadable skipped")
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(Color(studioHex: p.warning))
                    }
                    Spacer()
                    StudioGridZoomRocker(
                        value: $state.browserZoom,
                        range: 0.7...1.8,
                        palette: p,
                        onReset: { state.resetZoom() }
                    )
                }
                .padding(.horizontal, 14)
                .padding(.vertical, 6)
                .background(Color(studioHex: p.bgPanel))
            }
        }
        .onChange(of: state.selectedSessionID) { oldID, _ in
            stopAndCleanupMotionPreview()
            motionExtractError = nil
            activeAssetTab = .collage
            if let oldID {
                MotionPhotoPacker.cleanupPreviewTempFiles(sessionID: oldID)
            }
        }
        .onDisappear {
            stopAndCleanupMotionPreview()
            motionExtractError = nil
            MotionPhotoPacker.cleanupPreviewTempFiles()
        }
        .alert("Export Sessions From Multiple Events?", isPresented: $showMixedExportConfirm) {
            Button("Cancel", role: .cancel) {}
            Button("Export \(state.totalSessionsCount) Sessions") {
                state.exportFilteredSessions()
            }
        } message: {
            let names = mixedExportEventNames.prefix(4).joined(separator: ", ")
            let suffix = mixedExportEventNames.count > 4 ? " and \(mixedExportEventNames.count - 4) more" : ""
            Text("This exports \(state.totalSessionsCount) committed sessions across \(mixedExportEventNames.count) events (\(names)\(suffix)) into one folder. Filter to a single event first for a single-client handoff.")
        }
        .confirmationDialog(
            "Delete Session \(sessionPendingDelete.map { String($0.id.prefix(8)).uppercased() } ?? "")?",
            isPresented: Binding(
                get: { sessionPendingDelete != nil },
                set: { if !$0 { sessionPendingDelete = nil } }
            ),
            titleVisibility: .visible
        ) {
            Button("Delete Session", role: .destructive) {
                if let target = sessionPendingDelete {
                    state.deleteSession(target)
                    sessionPendingDelete = nil
                }
            }
            Button("Cancel", role: .cancel) {
                sessionPendingDelete = nil
            }
        } message: {
            Text("This permanently removes the captured photos, final collage, and animated GIF for this session from disk.")
        }
    }
}

private struct SharePickerButton: View {
    let items: [Any]
    let label: String
    let palette: StudioPalette

    @State private var anchorView: NSView?

    var body: some View {
        Button {
            guard let anchorView else { return }
            let picker = NSSharingServicePicker(items: items)
            picker.show(relativeTo: anchorView.bounds, of: anchorView, preferredEdge: .minY)
        } label: {
            Label(label, systemImage: "square.and.arrow.up")
        }
        .studioButton(palette, variant: .secondary, compact: true, fullWidth: true)
        .background(ShareAnchorRepresentable(anchorView: $anchorView))
    }
}

private struct ShareAnchorRepresentable: NSViewRepresentable {
    @Binding var anchorView: NSView?

    func makeNSView(context: Context) -> NSView {
        let view = NSView(frame: .zero)
        DispatchQueue.main.async {
            anchorView = view
        }
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        if anchorView !== nsView {
            DispatchQueue.main.async {
                anchorView = nsView
            }
        }
    }
}

private struct LoopingVideoPlayerView: NSViewRepresentable {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let url: URL

    final class Coordinator {
        var currentURL: URL?
        var queuePlayer: AVQueuePlayer?
        var looper: AVPlayerLooper?
    }

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .inline
        view.showsFullScreenToggleButton = false
        load(url: url, into: view, coordinator: context.coordinator)
        return view
    }

    func updateNSView(_ nsView: AVPlayerView, context: Context) {
        if context.coordinator.currentURL != url {
            load(url: url, into: nsView, coordinator: context.coordinator)
        } else if reduceMotion {
            context.coordinator.queuePlayer?.pause()
        } else if context.coordinator.queuePlayer?.rate == 0 {
            context.coordinator.queuePlayer?.play()
        }
    }

    static func dismantleNSView(_ nsView: AVPlayerView, coordinator: Coordinator) {
        coordinator.queuePlayer?.pause()
        coordinator.looper = nil
        coordinator.queuePlayer = nil
        coordinator.currentURL = nil
        nsView.player = nil
    }

    private func load(url: URL, into view: AVPlayerView, coordinator: Coordinator) {
        coordinator.queuePlayer?.pause()
        let item = AVPlayerItem(url: url)
        let queue = AVQueuePlayer(playerItem: item)
        queue.isMuted = true
        let looper = AVPlayerLooper(player: queue, templateItem: item)
        coordinator.currentURL = url
        coordinator.queuePlayer = queue
        coordinator.looper = looper
        view.player = queue
        if !reduceMotion {
            queue.play()
        }
    }
}
