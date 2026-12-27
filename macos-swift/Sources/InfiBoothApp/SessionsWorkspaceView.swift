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

private enum SessionAssetTab: String, Identifiable {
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
    @State private var playingMotionSessionID: String?
    @State private var extractedMotionURL: URL?
    @State private var motionExtractTask: Task<Void, Never>?
    @State private var motionExtractError: String?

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
                .studioMenuChrome(p)
                .frame(maxWidth: 230, alignment: .leading)

                Text(state.sessions.count < state.totalSessionsCount
                     ? "Showing \(state.sessions.count) of \(state.totalSessionsCount) sessions"
                     : "\(state.totalSessionsCount) sessions")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
                    .contentTransition(.numericText())

                Spacer()

                Button {
                    state.exportFilteredSessions()
                } label: {
                    Label(state.isExportingSessions ? "Exporting…" : "Export All…", systemImage: "square.and.arrow.up")
                }
                .studioButton(p, variant: .primary, compact: true)
                .disabled(state.sessions.isEmpty || state.isExportingSessions)
                .help("Export all collages and animated GIFs in this view into a client folder")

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

            if state.sessions.isEmpty {
                ContentUnavailableView(
                    "No Saved Sessions",
                    systemImage: "photo.on.rectangle.angled",
                    description: Text("Completed capture sessions for this event will appear here automatically.")
                )
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(studioHex: p.bgCanvas))
            } else {
                HSplitView {
                    ScrollView {
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: round(145 * state.browserZoom)), spacing: 12)], spacing: 12) {
                            ForEach(state.sessions) { sess in
                                let sel = state.selectedSessionID == sess.id
                                Button {
                                    state.selectedSessionID = sess.id
                                } label: {
                                    VStack(alignment: .leading, spacing: 6) {
                                        ZStack(alignment: .topLeading) {
                                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                                .fill(Color(studioHex: p.bgRaised))
                                            AsyncSessionThumbnailView(url: sess.previewImageURL, maxPixelSize: 360, contentMode: .fill)
                                                .frame(height: 124)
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
                                        .frame(height: 124)

                                        Text("Session \(sess.id.prefix(8).uppercased())")
                                            .font(.callout.weight(.semibold).monospacedDigit())
                                            .foregroundStyle(Color(studioHex: p.text))
                                        Text("\(sess.createdAt.prefix(10)) · \(sess.status.capitalized)")
                                            .font(.caption2.monospacedDigit())
                                            .foregroundStyle(.secondary)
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
                                    Text("Session \(sess.id.prefix(8).uppercased())")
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
                                                motionExtractTask?.cancel()
                                                motionExtractError = nil
                                                if isPlayingLive {
                                                    playingMotionSessionID = nil
                                                    extractedMotionURL = nil
                                                } else {
                                                    let sid = sess.id
                                                    let tempOut = MotionPhotoPacker.previewTempURL(forSessionID: "\(sid)-\(UUID().uuidString.prefix(6))")
                                                    motionExtractTask = Task {
                                                        let ok = await Task.detached(priority: .userInitiated) {
                                                            MotionPhotoPacker.extractEmbeddedMP4(at: sourceURL, to: tempOut)
                                                        }.value
                                                        if Task.isCancelled || state.selectedSessionID != sid {
                                                            try? FileManager.default.removeItem(at: tempOut)
                                                            return
                                                        }
                                                        if ok {
                                                            if let old = extractedMotionURL, old != tempOut {
                                                                try? FileManager.default.removeItem(at: old)
                                                            }
                                                            extractedMotionURL = tempOut
                                                            playingMotionSessionID = sid
                                                        } else {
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
                                let shareAssetURL: URL = {
                                    switch effectiveTab {
                                    case .gif: return sess.gifURL ?? sess.fullImageURL ?? sess.directory
                                    case .liveStrip: return sess.liveStripURL ?? sess.fullImageURL ?? sess.directory
                                    case .liveReel: return sess.liveReelURL ?? sess.fullImageURL ?? sess.directory
                                    case .collage: return sess.fullImageURL ?? sess.previewImageURL ?? sess.directory
                                    }
                                }()
                                let revealLabel: String = {
                                    switch effectiveTab {
                                    case .gif: return "Reveal GIF"
                                    case .liveStrip, .liveReel: return "Reveal MP4"
                                    case .collage: return "Show in Finder"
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
                                    NSWorkspace.shared.activateFileViewerSelecting([shareAssetURL])
                                } label: {
                                    Label(revealLabel, systemImage: "folder")
                                }
                                .studioButton(p, variant: .primary, compact: true, fullWidth: true)

                                SharePickerButton(
                                    items: [shareAssetURL],
                                    label: shareLabel,
                                    palette: p
                                )
                                .help("Share via AirDrop, Messages, Mail, or Photos")
                            }

                            if let shareURL = sess.shareURL, !shareURL.isEmpty {
                                Button {
                                    showQR.toggle()
                                } label: {
                                    Label("Guest QR Code", systemImage: "qrcode")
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
                                        Text(shareURL)
                                            .font(.caption2.monospaced())
                                            .lineLimit(2)
                                    }
                                    .padding(16)
                                }
                            } else if state.isDriveConfigured {
                                Button {
                                    state.uploadSessionToDrive(sess)
                                } label: {
                                    Label(state.isUploadingToDrive ? "Uploading…" : "Upload to Drive", systemImage: "icloud.and.arrow.up")
                                }
                                .studioButton(p, variant: .secondary, compact: true, fullWidth: true)
                                .disabled(state.isUploadingToDrive)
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
            motionExtractTask?.cancel()
            motionExtractTask = nil
            motionExtractError = nil
            activeAssetTab = .collage
            playingMotionSessionID = nil
            if let oldURL = extractedMotionURL {
                try? FileManager.default.removeItem(at: oldURL)
                extractedMotionURL = nil
            }
            if let oldID {
                MotionPhotoPacker.cleanupPreviewTempFiles(sessionID: oldID)
            }
        }
        .onDisappear {
            motionExtractTask?.cancel()
            motionExtractTask = nil
            motionExtractError = nil
            playingMotionSessionID = nil
            extractedMotionURL = nil
            MotionPhotoPacker.cleanupPreviewTempFiles()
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
