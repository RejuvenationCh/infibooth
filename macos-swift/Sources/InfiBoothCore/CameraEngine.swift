import AppKit
@preconcurrency import AVFoundation
import CoreGraphics
import CoreImage
import Darwin
import Foundation
import ImageIO
import Observation

public enum CameraBackendMode: String, CaseIterable, Identifiable, Sendable {
    case auto = "auto"
    case gphoto2 = "gphoto2"
    case webcam = "opencv"

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .auto: return "Auto (Recommended)"
        case .gphoto2: return "gPhoto2 (DSLR / Mirrorless)"
        case .webcam: return "Webcam / Capture Card (AVFoundation)"
        }
    }

    public var explanation: String {
        switch self {
        case .auto:
            return "Automatically connects to any tethered DSLR/mirrorless camera over USB (gPhoto2). Never silently switches to the Mac webcam unless you choose Webcam explicitly."
        case .gphoto2:
            return "Direct USB tethering for Sony, Canon, Nikon, or Fujifilm cameras. Full-resolution sensor stills and real flash sync."
        case .webcam:
            return "Uses the built-in Mac camera, USB webcam, or HDMI capture card via native macOS AVFoundation."
        }
    }
}

public enum CameraResolutionPreset: String, CaseIterable, Identifiable, Sendable {
    case maxPhoto = "photo"
    case uhd4K = "4k"
    case hd1080p = "1080p"
    case hd720p = "720p"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .maxPhoto: return "Max Photo (Sensor Native)"
        case .uhd4K: return "4K UHD (3840 x 2160)"
        case .hd1080p: return "Full HD (1920 x 1080)"
        case .hd720p: return "HD (1280 x 720)"
        }
    }

    var avSessionPreset: AVCaptureSession.Preset {
        switch self {
        case .maxPhoto: return .photo
        case .uhd4K: return .hd4K3840x2160
        case .hd1080p: return .hd1920x1080
        case .hd720p: return .hd1280x720
        }
    }
}

public struct VideoDeviceInfo: Identifiable, Equatable, Sendable {
    public let id: String
    public let name: String
    public let isExternal: Bool

    public init(id: String, name: String, isExternal: Bool) {
        self.id = id
        self.name = name
        self.isExternal = isExternal
    }
}

public struct DryRunShotResult: Sendable {
    public let imageData: Data
    public let pixelWidth: Int
    public let pixelHeight: Int
    public let durationSeconds: Double

    public init(imageData: Data, pixelWidth: Int, pixelHeight: Int, durationSeconds: Double) {
        self.imageData = imageData
        self.pixelWidth = pixelWidth
        self.pixelHeight = pixelHeight
        self.durationSeconds = durationSeconds
    }
}

public struct GPhotoRuntime: Equatable, Sendable {
    public let executablePath: String
    public let environment: [String: String]

    public init(executablePath: String, environment: [String: String] = [:]) {
        self.executablePath = executablePath
        self.environment = environment
    }
}

public struct CameraStatusSnapshot: Equatable, Sendable {
    public var available: Bool
    public var connecting: Bool
    public var model: String
    public var backend: CameraBackendMode
    public var message: String

    public init(available: Bool = false, connecting: Bool = false, model: String = "",
                backend: CameraBackendMode = .auto, message: String = "") {
        self.available = available
        self.connecting = connecting
        self.model = model
        self.backend = backend
        self.message = message
    }
}

private final class PreviewGate: @unchecked Sendable {
    private let lock = NSLock()
    private var paused: Bool = false
    private var lastFrameTime: CFAbsoluteTime = 0
    private var lastMotionTime: CFAbsoluteTime = 0
    private var liveMotionEnabled: Bool = false
    private var isDecodingStreamFrame: Bool = false
    private var mirror: Bool = false
    private var beautyEnabled: Bool = false
    private var beautyStrength: Double = 0.55
    private var filter: PhotoFilterPreset = .none
    private var filterStrength: Double = 1.0
    private var generation: Int = 0
    private var activeConnectionID: UInt64 = 0
    private var latestRawCG: CGImage?
    private var latestRawTimestamp: CFAbsoluteTime = 0
    private var latestRawConnectionID: UInt64 = 0

    func setPaused(_ value: Bool) {
        lock.lock()
        paused = value
        lock.unlock()
    }

    func setLiveMotionEnabled(_ value: Bool) {
        lock.lock()
        liveMotionEnabled = value
        lock.unlock()
    }

    func isLiveMotionEnabled() -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return liveMotionEnabled
    }

    func shouldRecordMotionFrame(minInterval: CFAbsoluteTime = 1.0 / 16.0) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        guard liveMotionEnabled && !paused else { return false }
        let now = CFAbsoluteTimeGetCurrent()
        if now - lastMotionTime < minInterval { return false }
        lastMotionTime = now
        return true
    }

    func tryBeginStreamDecode(minInterval: CFAbsoluteTime = 1.0 / 24.0) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if paused || isDecodingStreamFrame { return false }
        let now = CFAbsoluteTimeGetCurrent()
        if now - lastFrameTime < minInterval { return false }
        lastFrameTime = now
        isDecodingStreamFrame = true
        return true
    }

    func endStreamDecode() {
        lock.lock()
        isDecodingStreamFrame = false
        lock.unlock()
    }

    func setGeneration(_ value: Int) {
        lock.lock()
        generation = value
        lock.unlock()
    }

    func currentGeneration() -> Int {
        lock.lock()
        defer { lock.unlock() }
        return generation
    }

    /// Bumps the active connection identity and clears any cached raw preview frame atomically (H1, H12).
    @discardableResult
    func advanceConnectionID() -> UInt64 {
        lock.lock()
        defer { lock.unlock() }
        activeConnectionID &+= 1
        latestRawCG = nil
        latestRawTimestamp = 0
        latestRawConnectionID = 0
        return activeConnectionID
    }

    func currentConnectionID() -> UInt64 {
        lock.lock()
        defer { lock.unlock() }
        return activeConnectionID
    }

    func isActiveConnection(_ id: UInt64) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        return id != 0 && id == activeConnectionID
    }

    /// Stores a decoded preview frame ONLY if its connection identity is still active.
    @discardableResult
    func setLatestRawCG(_ cg: CGImage?, connectionID: UInt64? = nil) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if let cid = connectionID, cid != activeConnectionID {
            return false
        }
        latestRawCG = cg
        latestRawTimestamp = cg != nil ? CFAbsoluteTimeGetCurrent() : 0
        latestRawConnectionID = cg != nil ? activeConnectionID : 0
        return true
    }

    func snapshotRawCGAndConfig() -> (
        cg: CGImage?,
        timestamp: CFAbsoluteTime,
        connectionID: UInt64,
        mirror: Bool,
        beautyEnabled: Bool,
        beautyStrength: Double,
        filter: PhotoFilterPreset,
        filterStrength: Double
    ) {
        lock.lock()
        defer { lock.unlock() }
        let validCG = (latestRawConnectionID == activeConnectionID) ? latestRawCG : nil
        let validTS = (latestRawConnectionID == activeConnectionID) ? latestRawTimestamp : 0
        return (validCG, validTS, activeConnectionID, mirror, beautyEnabled, beautyStrength, filter, filterStrength)
    }

    func setRenderConfig(
        mirror: Bool? = nil,
        beautyEnabled: Bool? = nil,
        beautyStrength: Double? = nil,
        filter: PhotoFilterPreset? = nil,
        filterStrength: Double? = nil
    ) {
        lock.lock()
        if let mirror { self.mirror = mirror }
        if let beautyEnabled { self.beautyEnabled = beautyEnabled }
        if let beautyStrength { self.beautyStrength = beautyStrength }
        if let filter { self.filter = filter }
        if let filterStrength { self.filterStrength = filterStrength }
        lock.unlock()
    }

    func renderConfig() -> (
        mirror: Bool,
        beautyEnabled: Bool,
        beautyStrength: Double,
        filter: PhotoFilterPreset,
        filterStrength: Double
    ) {
        lock.lock()
        defer { lock.unlock() }
        return (mirror, beautyEnabled, beautyStrength, filter, filterStrength)
    }

    func shouldEmitFrame(for connectionID: UInt64, minInterval: CFAbsoluteTime = 1.0 / 24.0) -> Bool {
        lock.lock()
        defer { lock.unlock() }
        if paused || connectionID == 0 || connectionID != activeConnectionID { return false }
        let now = CFAbsoluteTimeGetCurrent()
        if now - lastFrameTime < minInterval { return false }
        lastFrameTime = now
        return true
    }
}

/// Immutable per-connection AVFoundation delegate so queued frames from a prior session/device are rejected immediately (H1).
private final class BoundAVSampleBufferDelegate: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate, @unchecked Sendable {
    let connectionID: UInt64
    private let handler: @Sendable (UInt64, CMSampleBuffer) -> Void

    init(connectionID: UInt64, handler: @escaping @Sendable (UInt64, CMSampleBuffer) -> Void) {
        self.connectionID = connectionID
        self.handler = handler
        super.init()
    }

    func captureOutput(
        _ output: AVCaptureOutput,
        didOutput sampleBuffer: CMSampleBuffer,
        from connection: AVCaptureConnection
    ) {
        handler(connectionID, sampleBuffer)
    }
}

/// Manages a single persistent `gphoto2 --quiet --capture-movie --stdout` MJPEG stream over USB.
private final class GPhotoMovieStreamSession: @unchecked Sendable {
    private let lock = NSLock()
    private var proc: Process?
    private var outPipe: Pipe?
    private var errPipe: Pipe?
    private var splitter = MJPEGStreamSplitter()
    private let exitSem = DispatchSemaphore(value: 0)
    private var startedAt: CFAbsoluteTime = 0
    private var lastFrameAt: CFAbsoluteTime = 0
    private var frameCount: Int = 0
    private var terminated: Bool = false
    private var stopRequested: Bool = false

    func start(
        runtime: GPhotoRuntime,
        onFrame: @escaping @Sendable (Data) -> Void
    ) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: runtime.executablePath)
        p.arguments = ["--quiet", "--capture-movie", "--stdout"]
        if !runtime.environment.isEmpty {
            var merged = ProcessInfo.processInfo.environment
            for (k, v) in runtime.environment {
                merged[k] = v
            }
            p.environment = merged
        }
        let out = Pipe()
        let err = Pipe()
        p.standardOutput = out
        p.standardError = err

        lock.lock()
        self.proc = p
        self.outPipe = out
        self.errPipe = err
        self.splitter.reset()
        self.startedAt = CFAbsoluteTimeGetCurrent()
        self.lastFrameAt = 0
        self.frameCount = 0
        self.terminated = false
        self.stopRequested = false
        lock.unlock()

        out.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let chunk = handle.availableData
            guard let self else {
                if chunk.isEmpty { handle.readabilityHandler = nil }
                return
            }
            if chunk.isEmpty {
                handle.readabilityHandler = nil
                return
            }
            self.lock.lock()
            let stopped = self.stopRequested
            let frames = stopped ? [] : self.splitter.append(chunk)
            if !frames.isEmpty {
                self.lastFrameAt = CFAbsoluteTimeGetCurrent()
                self.frameCount += frames.count
            }
            self.lock.unlock()
            for frame in frames {
                onFrame(frame)
            }
        }
        err.fileHandleForReading.readabilityHandler = { handle in
            if handle.availableData.isEmpty {
                handle.readabilityHandler = nil
            }
        }
        p.terminationHandler = { [weak self] _ in
            guard let self else { return }
            self.lock.lock()
            self.terminated = true
            let op = self.outPipe
            let ep = self.errPipe
            self.lock.unlock()
            op?.fileHandleForReading.readabilityHandler = nil
            ep?.fileHandleForReading.readabilityHandler = nil
            self.exitSem.signal()
        }

        do {
            try p.run()
            return true
        } catch {
            out.fileHandleForReading.readabilityHandler = nil
            err.fileHandleForReading.readabilityHandler = nil
            lock.lock()
            self.terminated = true
            self.proc = nil
            lock.unlock()
            return false
        }
    }

    func stats() -> (running: Bool, frameCount: Int, elapsedSinceStart: Double, elapsedSinceLastFrame: Double) {
        let now = CFAbsoluteTimeGetCurrent()
        lock.lock()
        let running = !terminated
        let count = frameCount
        let sinceStart = startedAt > 0 ? max(0, now - startedAt) : 0
        let sinceLast = lastFrameAt > 0 ? max(0, now - lastFrameAt) : sinceStart
        lock.unlock()
        return (running, count, sinceStart, sinceLast)
    }

    /// Stops `gphoto2 --capture-movie` gracefully via SIGINT so libgphoto2 cleanly releases USB.
    func stopGracefully(timeoutSeconds: Double = 1.2) {
        lock.lock()
        stopRequested = true
        let p = proc
        let op = outPipe
        let ep = errPipe
        let alreadyDone = terminated
        lock.unlock()

        op?.fileHandleForReading.readabilityHandler = nil
        ep?.fileHandleForReading.readabilityHandler = nil

        guard let p, !alreadyDone else { return }
        if p.isRunning {
            kill(p.processIdentifier, SIGINT)
            if exitSem.wait(timeout: .now() + max(0.15, timeoutSeconds)) == .timedOut {
                p.terminate()
                if exitSem.wait(timeout: .now() + 0.25) == .timedOut {
                    kill(p.processIdentifier, SIGKILL)
                    _ = exitSem.wait(timeout: .now() + 0.2)
                }
            }
        }
    }
}

private final class LockedData: @unchecked Sendable {
    private let lock = NSLock()
    private var storage = Data()

    func append(_ chunk: Data) {
        guard !chunk.isEmpty else { return }
        lock.lock()
        storage.append(chunk)
        lock.unlock()
    }

    func snapshot() -> Data {
        lock.lock()
        defer { lock.unlock() }
        return storage
    }
}

/// Native macOS camera controller: AVFoundation for webcams/capture cards + real gPhoto2 USB DSLR live preview & shutter capture.
@MainActor
@Observable
public final class CameraEngine: NSObject {
    public var status: CameraStatusSnapshot
    public var previewImage: NSImage?
    public var resolutionPreset: CameraResolutionPreset = .maxPhoto
    public var availableVideoDevices: [VideoDeviceInfo] = []
    public var selectedVideoDeviceID: String = ""
    public var mirrorPhotos: Bool = false
    public var activeBeautyEnabled: Bool = false
    public var beautyStrength: Double = 0.55
    public var activeFilter: PhotoFilterPreset = .none
    public var filterStrength: Double = 1.0
    public var isPreviewPaused: Bool = false
    public var detectedSensorSize: CGSize?
    /// Monotonic token incremented when a new camera connection delivers frames so live swatches refresh cleanly (M3).
    public var previewFrameRevision: UInt64 = 0
    /// Immutable identity of the current camera connection; bumped on connect, stop, disconnect, or interruption (H1, H12).
    public var activeConnectionID: UInt64 { previewGate.currentConnectionID() }

    @ObservationIgnored private var captureSession: AVCaptureSession?
    @ObservationIgnored private var videoOutput: AVCaptureVideoDataOutput?
    @ObservationIgnored private var boundSampleDelegate: BoundAVSampleBufferDelegate?
    @ObservationIgnored private var avSessionObservers: [NSObjectProtocol] = []
    @ObservationIgnored private let videoQueue = DispatchQueue(label: "infibooth.camera.video")
    @ObservationIgnored private nonisolated static let processQueue = DispatchQueue(label: "infibooth.camera.process", qos: .userInitiated)
    @ObservationIgnored private nonisolated static let streamDecodeQueue = DispatchQueue(label: "infibooth.camera.streamDecode", qos: .userInitiated)
    @ObservationIgnored private let previewGate = PreviewGate()
    @ObservationIgnored private let previewFaceCache = BeautyFaceCache(detectEveryFrames: 6, maxAgeSeconds: 0.35)
    @ObservationIgnored private let liveRingBuffer = LiveMotionRingBuffer(maxFrames: 64)

    @ObservationIgnored private var libGPhotoConfig: GPhotoLibraryConfig?
    @ObservationIgnored private var libGPhotoSession: LibGPhotoSession?
    @ObservationIgnored private var gphotoRuntime: GPhotoRuntime?
    @ObservationIgnored private var gphotoMovieStream: GPhotoMovieStreamSession?
    @ObservationIgnored private var gphotoPreferMovieStream: Bool = true
    @ObservationIgnored private var gphotoPreviewTask: Task<Void, Never>?
    @ObservationIgnored private var gphotoReconnectTask: Task<Void, Never>?
    @ObservationIgnored private var connectGeneration: Int = 0
    @ObservationIgnored private var stillCaptureGeneration: UInt64 = 0
    @ObservationIgnored private var isCapturingStill: Bool = false

    public override init() {
        self.status = CameraStatusSnapshot(
            available: false, connecting: false, model: "",
            backend: .auto,
            message: "No tethered USB camera detected. Connect a DSLR/mirrorless camera or switch to Webcam / Capture Card."
        )
        super.init()
    }

    public func setPreviewActive(_ active: Bool) {
        let paused = !active
        guard paused != isPreviewPaused else { return }
        isPreviewPaused = paused
        previewGate.setPaused(paused)
    }

    public func setMirrorPhotos(_ enabled: Bool) {
        guard enabled != mirrorPhotos else { return }
        mirrorPhotos = enabled
        previewFaceCache.reset()
        previewGate.setRenderConfig(mirror: enabled)
    }

    public func setActiveFilter(_ filter: PhotoFilterPreset) {
        guard filter != activeFilter else { return }
        activeFilter = filter
        previewGate.setRenderConfig(filter: filter)
    }

    public func setActiveBeautyEnabled(_ enabled: Bool) {
        guard enabled != activeBeautyEnabled else { return }
        activeBeautyEnabled = enabled
        if !enabled {
            previewFaceCache.reset()
        }
        previewGate.setRenderConfig(beautyEnabled: enabled)
    }

    public func setBeautyStrength(_ strength: Double) {
        let clamped = max(0.15, min(1.0, strength))
        guard abs(clamped - beautyStrength) > 0.001 else { return }
        beautyStrength = clamped
        previewGate.setRenderConfig(beautyStrength: clamped)
    }

    public func setFilterStrength(_ strength: Double) {
        let clamped = max(0.2, min(1.0, strength))
        guard abs(clamped - filterStrength) > 0.001 else { return }
        filterStrength = clamped
        previewGate.setRenderConfig(filterStrength: clamped)
    }

    /// Returns the most recent unfiltered camera preview frame for live filter swatch generation.
    public func currentUnfilteredPreviewCGImage() -> CGImage? {
        previewGate.snapshotRawCGAndConfig().cg
    }

    /// Enables or disables the rolling pre-shutter live-view ring buffer (zero idle RAM when off).
    public func setLiveMotionCaptureEnabled(_ enabled: Bool) {
        previewGate.setLiveMotionEnabled(enabled)
        if !enabled {
            liveRingBuffer.reset()
        }
    }

    public func snapshotLiveBurst(windowSeconds: Double = 2.0) -> [LiveMotionFrame] {
        liveRingBuffer.snapshot(windowSeconds: windowSeconds)
    }

    public func clearLiveBurst() {
        liveRingBuffer.reset()
    }

    public nonisolated static func resolveVideoDeviceID(preferredID: String, available: [VideoDeviceInfo]) -> String? {
        guard !available.isEmpty else { return nil }
        if !preferredID.isEmpty, available.contains(where: { $0.id == preferredID }) {
            return preferredID
        }
        return available.first?.id
    }

    @discardableResult
    public func refreshVideoDevices() -> [VideoDeviceInfo] {
        let discovery = AVCaptureDevice.DiscoverySession(
            deviceTypes: [.builtInWideAngleCamera, .external, .continuityCamera],
            mediaType: .video,
            position: .unspecified
        )
        let list = discovery.devices.map { dev in
            VideoDeviceInfo(
                id: dev.uniqueID,
                name: dev.localizedName,
                isExternal: dev.deviceType != .builtInWideAngleCamera
            )
        }
        availableVideoDevices = list
        return list
    }

    public func setSelectedVideoDeviceID(_ id: String) {
        guard id != selectedVideoDeviceID else { return }
        selectedVideoDeviceID = id
        if status.backend == .webcam {
            connect(backend: .webcam)
        }
    }

    public func setResolutionPreset(_ preset: CameraResolutionPreset) {
        guard preset != resolutionPreset else { return }
        resolutionPreset = preset
        if status.backend == .webcam, let session = captureSession {
            let avPreset = preset.avSessionPreset
            videoQueue.async {
                session.beginConfiguration()
                if session.canSetSessionPreset(avPreset) {
                    session.sessionPreset = avPreset
                } else if session.canSetSessionPreset(.high) {
                    session.sessionPreset = .high
                }
                session.commitConfiguration()
            }
        }
    }

    /// Rejects stale cached webcam/capture-card frames after unplug or session interruption (H1).
    public nonisolated static func isPreviewFrameFresh(
        timestamp: CFAbsoluteTime,
        now: CFAbsoluteTime = CFAbsoluteTimeGetCurrent(),
        maxAge: CFAbsoluteTime = 3.0
    ) -> Bool {
        timestamp > 0 && (now - timestamp) <= max(0.2, maxAge)
    }

    /// Probes persistent libgphoto2 first; releases macOS PTPCamera only when USB claim (`-53`) blocks a present camera (H15).
    private nonisolated static func openLibGPhotoProbingFirst(
        libConfig: GPhotoLibraryConfig?,
        runtime: GPhotoRuntime?
    ) -> (session: LibGPhotoSession?, model: String?) {
        if let libConfig {
            let session = LibGPhotoSession()
            let first = session.openWithResult(config: libConfig)
            if let model = first.model {
                return (session, model)
            }
            session.close()
            if LibGPhotoSession.isUSBClaimError(first.errorCode) {
                releaseMacOSPTPLock()
                let retrySession = LibGPhotoSession()
                let retry = retrySession.openWithResult(config: libConfig)
                if let model = retry.model {
                    return (retrySession, model)
                }
                retrySession.close()
            }
        }
        if let runtime, let detected = detectTetheredCameraCLI(runtime: runtime) {
            // Camera is physically attached over USB: retry persistent libgphoto2 once after releasing PTPCamera.
            if let libConfig {
                releaseMacOSPTPLock()
                let retrySession = LibGPhotoSession()
                if let model = retrySession.open(config: libConfig) {
                    return (retrySession, model)
                }
                retrySession.close()
            }
            return (nil, detected)
        }
        return (nil, nil)
    }

    public func connect(backend: CameraBackendMode) {
        stop()
        connectGeneration += 1
        let gen = connectGeneration
        let connID = previewGate.advanceConnectionID()
        previewGate.setGeneration(gen)
        status = CameraStatusSnapshot(
            available: false, connecting: true, model: "",
            backend: backend, message: "Connecting..."
        )
        switch backend {
        case .webcam:
            startAVFoundation(connectionID: connID)
        case .auto, .gphoto2:
            // Respect the strict no-webcam-substitution rule when Auto or gPhoto2 is selected.
            Task { [weak self] in
                let result: (libConfig: GPhotoLibraryConfig?, session: LibGPhotoSession?, runtime: GPhotoRuntime?, model: String?) = await Self.runOnProcessQueue {
                    let libCfg = LibGPhotoSession.resolveLibrary()
                    let resolved = Self.resolveGPhotoRuntime()
                    let opened = Self.openLibGPhotoProbingFirst(libConfig: libCfg, runtime: resolved)
                    return (libCfg, opened.session, resolved, opened.model)
                }
                guard let self, self.connectGeneration == gen, self.activeConnectionID == connID else {
                    if let staleSession = result.session {
                        Self.processQueue.async { staleSession.close() }
                    }
                    return
                }

                self.libGPhotoConfig = result.libConfig
                if let session = result.session, let detected = result.model {
                    self.libGPhotoSession = session
                    self.gphotoRuntime = result.runtime
                    self.status = CameraStatusSnapshot(
                        available: true, connecting: false, model: detected,
                        backend: backend,
                        message: "USB DSLR connected via persistent libgphoto2."
                    )
                    self.startLibGPhotoPreviewLoop(session: session, generation: gen, connectionID: connID)
                } else if let runtime = result.runtime, let detected = result.model {
                    self.gphotoRuntime = runtime
                    self.status = CameraStatusSnapshot(
                        available: true, connecting: false, model: detected,
                        backend: backend,
                        message: "USB DSLR connected via gPhoto2."
                    )
                    self.startGPhotoPreviewLoop(runtime: runtime, generation: gen, connectionID: connID)
                } else if result.libConfig == nil && result.runtime == nil {
                    self.status = CameraStatusSnapshot(
                        available: false, connecting: false, model: "",
                        backend: backend,
                        message: "gPhoto2 is not bundled in this build or installed on this Mac. Run `bash setup.sh` in the InfiBooth folder, or choose Webcam / Capture Card."
                    )
                } else {
                    self.status = CameraStatusSnapshot(
                        available: false, connecting: false, model: "",
                        backend: backend,
                        message: "No tethered DSLR/mirrorless camera detected over USB. Watching for camera connection, or choose Webcam / Capture Card."
                    )
                    self.startGPhotoReconnectLoop(libConfig: result.libConfig, runtime: result.runtime, backend: backend, generation: gen)
                }
            }
        }
    }

    public func stop() {
        connectGeneration += 1
        previewGate.setGeneration(connectGeneration)
        _ = previewGate.advanceConnectionID()
        previewFaceCache.reset()
        liveRingBuffer.reset()
        gphotoPreviewTask?.cancel()
        gphotoPreviewTask = nil
        gphotoReconnectTask?.cancel()
        gphotoReconnectTask = nil
        if let activeLibSession = libGPhotoSession {
            libGPhotoSession = nil
            Self.processQueue.async {
                activeLibSession.close()
            }
        }
        libGPhotoConfig = nil
        if let activeStream = gphotoMovieStream {
            gphotoMovieStream = nil
            Self.processQueue.async {
                activeStream.stopGracefully(timeoutSeconds: 1.0)
            }
        }
        gphotoRuntime = nil
        gphotoPreferMovieStream = true
        if let session = captureSession {
            videoQueue.async {
                session.stopRunning()
            }
        }
        for obs in avSessionObservers {
            NotificationCenter.default.removeObserver(obs)
        }
        avSessionObservers.removeAll()
        captureSession = nil
        videoOutput = nil
        boundSampleDelegate = nil
        previewImage = nil
        detectedSensorSize = nil
    }

    /// Bounded synchronous shutdown called on app termination so an open USB handle closes before exit.
    public func shutdownForTermination(timeoutSeconds: TimeInterval = 1.2) {
        let activeLibSession = libGPhotoSession
        let activeStream = gphotoMovieStream
        let avSession = captureSession
        libGPhotoSession = nil
        gphotoMovieStream = nil
        captureSession = nil
        stop()

        let sem = DispatchSemaphore(value: 0)
        Self.processQueue.async {
            activeLibSession?.close()
            activeStream?.stopGracefully(timeoutSeconds: 0.6)
            sem.signal()
        }
        _ = sem.wait(timeout: .now() + max(0.2, timeoutSeconds))
        if let avSession {
            videoQueue.async {
                avSession.stopRunning()
            }
        }
    }

    /// Synchronous fallback capture (for AVFoundation / tests).
    public func captureStillJPEG(bakeFilter: Bool = true) -> Data? {
        let snap = previewGate.snapshotRawCGAndConfig()
        if let rawCG = snap.cg, Self.isPreviewFrameFresh(timestamp: snap.timestamp) {
            let effectiveBeauty = bakeFilter && snap.beautyEnabled
            let effectiveFilter: PhotoFilterPreset = bakeFilter ? snap.filter : .none
            guard let processed = PhotoProcessor.processChecked(
                cgImage: rawCG,
                mirror: snap.mirror,
                beautyEnabled: effectiveBeauty,
                beautyStrength: snap.beautyStrength,
                filter: effectiveFilter,
                filterStrength: snap.filterStrength
            ) else { return nil }
            return CollageRenderer.jpegData(from: processed, quality: 0.94)
        }
        return nil
    }

    /// Asynchronous full-resolution still capture: triggers real USB DSLR shutter via `gphoto2 --capture-image-and-download`
    /// when tethered, or encodes the live AVFoundation frame off-main when using a webcam/capture card.
    /// Pass `bakeFilter: false` to keep clean mirrored color for non-destructive post-capture per-photo beauty + filter review.
    public func captureStillJPEGAsync(bakeFilter: Bool = true) async -> Data? {
        guard !Task.isCancelled else { return nil }
        let startedConnID = activeConnectionID
        if status.backend == .webcam {
            guard status.available else { return nil }
            let snap = previewGate.snapshotRawCGAndConfig()
            guard let rawCG = snap.cg,
                  snap.connectionID == startedConnID,
                  Self.isPreviewFrameFresh(timestamp: snap.timestamp) else {
                return nil
            }
            let effectiveBeauty = bakeFilter && snap.beautyEnabled
            let effectiveFilter: PhotoFilterPreset = bakeFilter ? snap.filter : .none
            let data: Data? = await Self.runOnProcessQueue {
                guard let processed = PhotoProcessor.processChecked(
                    cgImage: rawCG,
                    mirror: snap.mirror,
                    beautyEnabled: effectiveBeauty,
                    beautyStrength: snap.beautyStrength,
                    filter: effectiveFilter,
                    filterStrength: snap.filterStrength
                ) else { return nil }
                return CollageRenderer.jpegData(from: processed, quality: 0.94)
            }
            guard !Task.isCancelled, activeConnectionID == startedConnID else { return nil }
            return data
        }
        // Strict no-webcam-substitution rule: never fall back to preview/webcam frames on non-webcam backends.
        if let session = libGPhotoSession {
            let gen = connectGeneration
            stillCaptureGeneration &+= 1
            let capGen = stillCaptureGeneration
            isCapturingStill = true

            let cfg = previewGate.renderConfig()
            let effectiveBeauty = bakeFilter && cfg.beautyEnabled
            let effectiveFilter: PhotoFilterPreset = bakeFilter ? cfg.filter : .none
            let captured: (data: Data?, previewCG: CGImage?, sensorSize: CGSize, errorCode: Int32) = await Self.runOnProcessQueue {
                let res = session.captureStillJPEG()
                guard let rawData = res.data else {
                    return (nil, nil, .zero, res.errorCode)
                }
                guard let processed = PhotoProcessor.processJPEGDataChecked(
                    rawData,
                    mirror: cfg.mirror,
                    beautyEnabled: effectiveBeauty,
                    beautyStrength: cfg.beautyStrength,
                    filter: effectiveFilter,
                    filterStrength: cfg.filterStrength,
                    quality: 0.94
                ) else {
                    return (nil, nil, .zero, -1)
                }
                let dims = PhotoProcessor.orientedPixelDimensions(of: processed)
                let basePreview = PhotoProcessor.decodeOrientedCGImage(from: processed, maxPixelSize: 1600)
                let previewCG = basePreview.map {
                    bakeFilter ? $0 : PhotoProcessor.process(
                        cgImage: $0,
                        mirror: false,
                        beautyEnabled: cfg.beautyEnabled,
                        beautyStrength: cfg.beautyStrength,
                        filter: cfg.filter,
                        filterStrength: cfg.filterStrength
                    )
                }
                let sensorSize = CGSize(
                    width: dims.width > 0 ? dims.width : (previewCG?.width ?? 0),
                    height: dims.height > 0 ? dims.height : (previewCG?.height ?? 0)
                )
                return (processed, previewCG, sensorSize, 0)
            }

            if stillCaptureGeneration == capGen {
                isCapturingStill = false
            }
            // H12: Never accept bytes from a stale or disconnected camera connection.
            guard !Task.isCancelled, connectGeneration == gen, activeConnectionID == startedConnID else { return nil }
            if let data = captured.data {
                if let cg = captured.previewCG {
                    previewImage = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
                }
                if captured.sensorSize.width > 0 && captured.sensorSize.height > 0 {
                    detectedSensorSize = captured.sensorSize
                }
                return data
            }
            if LibGPhotoSession.isDisconnectError(captured.errorCode) {
                let resetRuntime = gphotoRuntime
                let wasTimeout = (captured.errorCode == -10)
                transitionToGPhotoReconnect(generation: gen, resetUSB: wasTimeout ? resetRuntime : nil)
            }
            return nil
        }

        guard let runtime = gphotoRuntime else {
            return nil
        }
        let gen = connectGeneration
        stillCaptureGeneration &+= 1
        let capGen = stillCaptureGeneration

        // Stop and await any in-flight preview stream or subprocess before claiming USB for shutter capture.
        isCapturingStill = true
        let pendingPreview = gphotoPreviewTask
        gphotoPreviewTask = nil
        pendingPreview?.cancel()
        await stopActiveMovieStreamAsync()
        await pendingPreview?.value

        // H12: Recheck cancellation and active connection right before firing the physical CLI shutter.
        guard !Task.isCancelled, connectGeneration == gen, activeConnectionID == startedConnID else {
            if stillCaptureGeneration == capGen { isCapturingStill = false }
            return nil
        }

        let cfg = previewGate.renderConfig()
        let effectiveBeauty = bakeFilter && cfg.beautyEnabled
        let effectiveFilter: PhotoFilterPreset = bakeFilter ? cfg.filter : .none
        let captured: (Data, CGImage?, CGSize)? = await Self.runOnProcessQueue {
            guard let rawData = Self.captureGPhotoStill(runtime: runtime),
                  LibGPhotoSession.isValidCompleteJPEG(rawData),
                  let processed = PhotoProcessor.processJPEGDataChecked(
                    rawData,
                    mirror: cfg.mirror,
                    beautyEnabled: effectiveBeauty,
                    beautyStrength: cfg.beautyStrength,
                    filter: effectiveFilter,
                    filterStrength: cfg.filterStrength,
                    quality: 0.94
                  ) else { return nil }
            let dims = PhotoProcessor.orientedPixelDimensions(of: processed)
            let basePreview = PhotoProcessor.decodeOrientedCGImage(from: processed, maxPixelSize: 1600)
            let previewCG = basePreview.map {
                bakeFilter ? $0 : PhotoProcessor.process(
                    cgImage: $0,
                    mirror: false,
                    beautyEnabled: cfg.beautyEnabled,
                    beautyStrength: cfg.beautyStrength,
                    filter: cfg.filter,
                    filterStrength: cfg.filterStrength
                )
            }
            let sensorSize = CGSize(
                width: dims.width > 0 ? dims.width : (previewCG?.width ?? 0),
                height: dims.height > 0 ? dims.height : (previewCG?.height ?? 0)
            )
            return (processed, previewCG, sensorSize)
        }

        if stillCaptureGeneration == capGen {
            isCapturingStill = false
        }
        guard !Task.isCancelled, connectGeneration == gen, activeConnectionID == startedConnID else { return nil }
        if let (data, cg, sensorSize) = captured {
            if let cg {
                previewImage = NSImage(cgImage: cg, size: NSSize(width: cg.width, height: cg.height))
            }
            if sensorSize.width > 0 && sensorSize.height > 0 {
                detectedSensorSize = sensorSize
            }
            if status.available, gphotoRuntime != nil {
                startGPhotoPreviewLoop(runtime: runtime, generation: gen, connectionID: startedConnID)
            }
            return data
        }
        if status.available, gphotoRuntime != nil {
            startGPhotoPreviewLoop(runtime: runtime, generation: gen, connectionID: startedConnID)
        }
        // Honest failure: never silently substitute a stale low-res preview frame when DSLR shutter fails.
        return nil
    }

    /// Fires a single live shutter capture without creating a session on disk or uploading to Drive.
    public func captureDryRunTestShot() async -> DryRunShotResult? {
        guard status.available else { return nil }
        let start = CFAbsoluteTimeGetCurrent()
        guard let data = await captureStillJPEGAsync() else { return nil }
        let elapsed = max(0.0, CFAbsoluteTimeGetCurrent() - start)
        let dims = PhotoProcessor.orientedPixelDimensions(of: data)
        return DryRunShotResult(
            imageData: data,
            pixelWidth: dims.width,
            pixelHeight: dims.height,
            durationSeconds: elapsed
        )
    }

    /// Returns true once consecutive failed preview reads indicate the tethered USB camera unplugged or slept.
    public nonisolated static func shouldTransitionToReconnect(consecutiveFailures: Int, threshold: Int = 5) -> Bool {
        consecutiveFailures >= max(1, threshold)
    }

    private func stopActiveMovieStreamAsync() async {
        guard let stream = gphotoMovieStream else { return }
        gphotoMovieStream = nil
        await Self.runOnProcessQueue {
            stream.stopGracefully(timeoutSeconds: 1.2)
        }
    }

    // MARK: - Persistent In-Process libgphoto2 Live View Loop (Zero-Lag Shutter Handoff)
    private func startLibGPhotoPreviewLoop(session: LibGPhotoSession, generation: Int, connectionID: UInt64) {
        gphotoReconnectTask?.cancel()
        gphotoReconnectTask = nil
        gphotoPreviewTask?.cancel()
        gphotoPreviewTask = Task { [weak self] in
            var consecutiveFailures = 0
            var didBumpRevision = false
            while !Task.isCancelled {
                guard let self, self.connectGeneration == generation, self.activeConnectionID == connectionID else { break }
                if self.isCapturingStill || self.isPreviewPaused {
                    try? await Task.sleep(nanoseconds: 45_000_000)
                    continue
                }
                let gate = self.previewGate
                let faceCache = self.previewFaceCache
                let ring = self.liveRingBuffer
                let step: (data: Data?, errorCode: Int32) = await Self.runOnProcessQueue {
                    session.capturePreviewJPEG()
                }
                if Task.isCancelled || self.connectGeneration != generation || self.activeConnectionID != connectionID { break }

                if let jpegData = step.data {
                    consecutiveFailures = 0
                    if gate.isActiveConnection(connectionID) && gate.isLiveMotionEnabled() {
                        ring.append(frame: .jpeg(jpegData))
                    }
                    if gate.tryBeginStreamDecode(minInterval: 1.0 / 24.0) {
                        let deliverPreview: @MainActor @Sendable (CGImage) -> Void = { [weak self] processed in
                            guard let self,
                                  self.connectGeneration == generation,
                                  self.activeConnectionID == connectionID,
                                  !self.isCapturingStill,
                                  !self.isPreviewPaused else { return }
                            let size = NSSize(width: processed.width, height: processed.height)
                            self.previewImage = NSImage(cgImage: processed, size: size)
                            if self.detectedSensorSize == nil {
                                self.detectedSensorSize = size
                            }
                            if !didBumpRevision {
                                didBumpRevision = true
                                self.previewFrameRevision &+= 1
                            }
                        }
                        Self.streamDecodeQueue.async {
                            defer { gate.endStreamDecode() }
                            guard gate.isActiveConnection(connectionID),
                                  let rawCG = PhotoProcessor.decodeOrientedCGImage(from: jpegData, maxPixelSize: 1600),
                                  gate.setLatestRawCG(rawCG, connectionID: connectionID) else { return }
                            let cfg = gate.renderConfig()
                            let processed = PhotoProcessor.process(
                                cgImage: rawCG,
                                mirror: cfg.mirror,
                                beautyEnabled: cfg.beautyEnabled,
                                beautyStrength: cfg.beautyStrength,
                                filter: cfg.filter,
                                filterStrength: cfg.filterStrength,
                                faceCache: faceCache
                            )
                            Task { @MainActor in
                                deliverPreview(processed)
                            }
                        }
                    }
                } else {
                    if self.isCapturingStill || self.isPreviewPaused { continue }
                    consecutiveFailures += 1
                    let fatalDisconnect = LibGPhotoSession.isDisconnectError(step.errorCode)
                    if fatalDisconnect || Self.shouldTransitionToReconnect(consecutiveFailures: consecutiveFailures, threshold: 6) {
                        self.transitionToGPhotoReconnect(generation: generation)
                        break
                    }
                    try? await Task.sleep(nanoseconds: 120_000_000)
                }
            }
        }
    }

    private func transitionToGPhotoReconnect(generation: Int, resetUSB: GPhotoRuntime? = nil) {
        guard connectGeneration == generation, !isCapturingStill else { return }
        _ = previewGate.advanceConnectionID()
        let backend = status.backend
        let libCfg = libGPhotoConfig
        let cliRuntime = gphotoRuntime
        if let active = libGPhotoSession {
            libGPhotoSession = nil
            Self.processQueue.async {
                active.close()
                if let resetUSB {
                    Self.resetGPhotoUSB(runtime: resetUSB)
                }
            }
        }
        gphotoPreviewTask?.cancel()
        gphotoPreviewTask = nil
        gphotoRuntime = nil
        gphotoPreferMovieStream = true
        previewFaceCache.reset()
        liveRingBuffer.reset()
        previewImage = nil
        detectedSensorSize = nil
        status = CameraStatusSnapshot(
            available: false, connecting: true, model: "",
            backend: backend,
            message: "USB camera disconnected or asleep. Reconnecting automatically..."
        )
        startGPhotoReconnectLoop(libConfig: libCfg, runtime: cliRuntime, backend: backend, generation: generation)
    }

    // MARK: - gPhoto2 CLI Fallback Movie Stream, Preview & Auto-Reconnect
    private func startGPhotoPreviewLoop(runtime: GPhotoRuntime, generation: Int, connectionID: UInt64) {
        gphotoReconnectTask?.cancel()
        gphotoReconnectTask = nil
        gphotoPreviewTask?.cancel()
        gphotoPreviewTask = Task { [weak self] in
            var consecutiveFallbackFailures = 0
            var streamDrops = 0
            var didBumpRevision = false

            while !Task.isCancelled {
                guard let self, self.connectGeneration == generation, self.activeConnectionID == connectionID else { break }
                if self.isCapturingStill || self.isPreviewPaused {
                    await self.stopActiveMovieStreamAsync()
                    try? await Task.sleep(nanoseconds: 160_000_000)
                    continue
                }

                if self.gphotoPreferMovieStream {
                    let stream = GPhotoMovieStreamSession()
                    self.gphotoMovieStream = stream
                    let gate = self.previewGate
                    let faceCache = self.previewFaceCache
                    let ring = self.liveRingBuffer
                    let deliverPreview: @MainActor @Sendable (CGImage) -> Void = { [weak self] processed in
                        guard let self,
                              self.connectGeneration == generation,
                              self.activeConnectionID == connectionID,
                              !self.isCapturingStill,
                              !self.isPreviewPaused else { return }
                        let size = NSSize(width: processed.width, height: processed.height)
                        self.previewImage = NSImage(cgImage: processed, size: size)
                        if self.detectedSensorSize == nil {
                            self.detectedSensorSize = size
                        }
                        if !didBumpRevision {
                            didBumpRevision = true
                            self.previewFrameRevision &+= 1
                        }
                    }

                    let launched = await Self.runOnProcessQueue {
                        stream.start(runtime: runtime) { jpegData in
                            guard jpegData.count > 512, gate.isActiveConnection(connectionID) else { return }
                            if gate.isLiveMotionEnabled() {
                                ring.append(frame: .jpeg(jpegData))
                            }
                            guard gate.tryBeginStreamDecode(minInterval: 1.0 / 24.0) else { return }
                            Self.streamDecodeQueue.async {
                                defer { gate.endStreamDecode() }
                                guard gate.isActiveConnection(connectionID),
                                      let rawCG = PhotoProcessor.decodeOrientedCGImage(from: jpegData, maxPixelSize: 1600),
                                      gate.setLatestRawCG(rawCG, connectionID: connectionID) else { return }
                                let cfg = gate.renderConfig()
                                let processed = PhotoProcessor.process(
                                    cgImage: rawCG,
                                    mirror: cfg.mirror,
                                    beautyEnabled: cfg.beautyEnabled,
                                    beautyStrength: cfg.beautyStrength,
                                    filter: cfg.filter,
                                    filterStrength: cfg.filterStrength,
                                    faceCache: faceCache
                                )
                                Task { @MainActor in
                                    deliverPreview(processed)
                                }
                            }
                        }
                    }

                    if !launched {
                        self.gphotoMovieStream = nil
                        self.gphotoPreferMovieStream = false
                        continue
                    }

                    var shouldReconnect = false
                    while !Task.isCancelled {
                        try? await Task.sleep(nanoseconds: 200_000_000)
                        guard self.connectGeneration == generation, self.activeConnectionID == connectionID else { break }
                        if self.isCapturingStill || self.isPreviewPaused {
                            break
                        }
                        let st = stream.stats()
                        if st.frameCount > 0 {
                            streamDrops = 0
                        }
                        if !st.running {
                            if st.frameCount == 0 {
                                // Older camera may not support --capture-movie: fall back smoothly to single-frame preview.
                                self.gphotoPreferMovieStream = false
                            } else {
                                streamDrops += 1
                                if streamDrops >= 2 {
                                    shouldReconnect = true
                                }
                            }
                            break
                        }
                        if st.frameCount == 0 && st.elapsedSinceStart > 4.5 {
                            self.gphotoPreferMovieStream = false
                            break
                        }
                        if st.frameCount > 0 && st.elapsedSinceLastFrame > 3.5 {
                            shouldReconnect = true
                            break
                        }
                    }

                    await self.stopActiveMovieStreamAsync()
                    if Task.isCancelled || self.connectGeneration != generation || self.activeConnectionID != connectionID { break }

                    if shouldReconnect, !self.isCapturingStill, !self.isPreviewPaused {
                        _ = self.previewGate.advanceConnectionID()
                        let backend = self.status.backend
                        self.gphotoRuntime = nil
                        self.gphotoPreferMovieStream = true
                        self.previewFaceCache.reset()
                        self.liveRingBuffer.reset()
                        self.previewImage = nil
                        self.detectedSensorSize = nil
                        self.status = CameraStatusSnapshot(
                            available: false, connecting: true, model: "",
                            backend: backend,
                            message: "USB camera disconnected or asleep. Reconnecting automatically..."
                        )
                        self.startGPhotoReconnectLoop(libConfig: self.libGPhotoConfig, runtime: runtime, backend: backend, generation: generation)
                        break
                    }
                    continue
                }

                // Fallback path for older cameras that only support single-frame --capture-preview.
                let cfg = self.previewGate.renderConfig()
                let gate = self.previewGate
                let faceCache = self.previewFaceCache
                let ring = self.liveRingBuffer
                let decodedCG: CGImage? = await Self.runOnProcessQueue {
                    guard gate.isActiveConnection(connectionID),
                          let data = Self.captureGPhotoPreviewFrame(runtime: runtime),
                          gate.isActiveConnection(connectionID) else { return nil }
                    if gate.isLiveMotionEnabled() {
                        ring.append(frame: .jpeg(data))
                    }
                    guard let cg = PhotoProcessor.decodeOrientedCGImage(from: data, maxPixelSize: 1600),
                          gate.setLatestRawCG(cg, connectionID: connectionID) else { return nil }
                    return PhotoProcessor.process(
                        cgImage: cg,
                        mirror: cfg.mirror,
                        beautyEnabled: cfg.beautyEnabled,
                        beautyStrength: cfg.beautyStrength,
                        filter: cfg.filter,
                        filterStrength: cfg.filterStrength,
                        faceCache: faceCache
                    )
                }
                if Task.isCancelled || self.connectGeneration != generation || self.activeConnectionID != connectionID { break }
                if let cg = decodedCG {
                    consecutiveFallbackFailures = 0
                    let size = NSSize(width: cg.width, height: cg.height)
                    self.previewImage = NSImage(cgImage: cg, size: size)
                    if self.detectedSensorSize == nil {
                        self.detectedSensorSize = size
                    }
                    if !didBumpRevision {
                        didBumpRevision = true
                        self.previewFrameRevision &+= 1
                    }
                    try? await Task.sleep(nanoseconds: 60_000_000)
                } else {
                    consecutiveFallbackFailures += 1
                    if Self.shouldTransitionToReconnect(consecutiveFailures: consecutiveFallbackFailures),
                       !self.isCapturingStill, !self.isPreviewPaused {
                        _ = self.previewGate.advanceConnectionID()
                        let backend = self.status.backend
                        self.gphotoRuntime = nil
                        self.gphotoPreferMovieStream = true
                        self.previewFaceCache.reset()
                        self.liveRingBuffer.reset()
                        self.previewImage = nil
                        self.detectedSensorSize = nil
                        self.status = CameraStatusSnapshot(
                            available: false, connecting: true, model: "",
                            backend: backend,
                            message: "USB camera disconnected or asleep. Reconnecting automatically..."
                        )
                        self.startGPhotoReconnectLoop(libConfig: self.libGPhotoConfig, runtime: runtime, backend: backend, generation: generation)
                        break
                    }
                    try? await Task.sleep(nanoseconds: 250_000_000)
                }
            }
            await self?.stopActiveMovieStreamAsync()
        }
    }

    private func startGPhotoReconnectLoop(
        libConfig: GPhotoLibraryConfig?,
        runtime: GPhotoRuntime?,
        backend: CameraBackendMode,
        generation: Int
    ) {
        gphotoReconnectTask?.cancel()
        gphotoReconnectTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 3_500_000_000)
                guard let self, !Task.isCancelled,
                      self.connectGeneration == generation,
                      self.status.backend == backend else { break }
                if self.isCapturingStill { continue }
                let attempt: (session: LibGPhotoSession?, model: String?) = await Self.runOnProcessQueue {
                    Self.openLibGPhotoProbingFirst(libConfig: libConfig, runtime: runtime)
                }
                guard !Task.isCancelled, self.connectGeneration == generation else {
                    if let stale = attempt.session {
                        Self.processQueue.async { stale.close() }
                    }
                    break
                }
                if let session = attempt.session, let detected = attempt.model {
                    let newConnID = self.previewGate.advanceConnectionID()
                    self.libGPhotoSession = session
                    self.gphotoRuntime = runtime
                    self.status = CameraStatusSnapshot(
                        available: true, connecting: false, model: detected,
                        backend: backend,
                        message: "USB DSLR connected via persistent libgphoto2."
                    )
                    self.startLibGPhotoPreviewLoop(session: session, generation: generation, connectionID: newConnID)
                    break
                } else if let runtime, let detected = attempt.model {
                    let newConnID = self.previewGate.advanceConnectionID()
                    self.gphotoRuntime = runtime
                    self.status = CameraStatusSnapshot(
                        available: true, connecting: false, model: detected,
                        backend: backend,
                        message: "USB DSLR connected via gPhoto2."
                    )
                    self.startGPhotoPreviewLoop(runtime: runtime, generation: generation, connectionID: newConnID)
                    break
                }
            }
        }
    }

    /// Bridges blocking subprocess waits onto a dedicated GCD queue so Swift's cooperative pool never starves.
    private nonisolated static func runOnProcessQueue<T: Sendable>(_ work: @escaping @Sendable () -> T) async -> T {
        await withCheckedContinuation { continuation in
            processQueue.async {
                continuation.resume(returning: work())
            }
        }
    }

    private nonisolated static func decodeCGImage(from data: Data) -> CGImage? {
        guard let src = CGImageSourceCreateWithData(data as CFData, nil) else { return nil }
        let opts: [CFString: Any] = [kCGImageSourceShouldCacheImmediately: true]
        return CGImageSourceCreateImageAtIndex(src, 0, opts as CFDictionary)
    }

    /// Prefers the relocatable gphoto2 runtime bundled inside InfiBooth.app, falling back to system installs.
    public nonisolated static func resolveGPhotoRuntime(
        bundleResourceURL: URL? = Bundle.main.resourceURL,
        systemCandidates: [String] = ["/opt/homebrew/bin/gphoto2", "/usr/local/bin/gphoto2", "/usr/bin/gphoto2"]
    ) -> GPhotoRuntime? {
        let fm = FileManager.default
        if let resources = bundleResourceURL {
            let bundledRoot = resources.appendingPathComponent("gphoto2", isDirectory: true)
            let bundledBin = bundledRoot.appendingPathComponent("bin/gphoto2").path
            if fm.isExecutableFile(atPath: bundledBin) {
                var env: [String: String] = [:]
                let camlibsPath = bundledRoot.appendingPathComponent("camlibs").path
                var isDir: ObjCBool = false
                if fm.fileExists(atPath: camlibsPath, isDirectory: &isDir), isDir.boolValue {
                    env["CAMLIBS"] = camlibsPath
                }
                let iolibsPath = bundledRoot.appendingPathComponent("iolibs").path
                isDir = false
                if fm.fileExists(atPath: iolibsPath, isDirectory: &isDir), isDir.boolValue {
                    env["IOLIBS"] = iolibsPath
                }
                return GPhotoRuntime(executablePath: bundledBin, environment: env)
            }
        }
        if let systemPath = systemCandidates.first(where: { fm.isExecutableFile(atPath: $0) }) {
            return GPhotoRuntime(executablePath: systemPath)
        }
        return nil
    }

    /// Runs an external process with a strict timeout and EOF-synchronized pipe drains (no stdout truncation race).
    public nonisolated static func runProcessWithTimeout(
        executablePath: String,
        arguments: [String],
        timeoutSeconds: TimeInterval,
        environment: [String: String]? = nil
    ) -> (status: Int32, stdout: Data)? {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: executablePath)
        proc.arguments = arguments
        if let environment, !environment.isEmpty {
            var merged = ProcessInfo.processInfo.environment
            for (k, v) in environment {
                merged[k] = v
            }
            proc.environment = merged
        }
        let outPipe = Pipe()
        let errPipe = Pipe()
        proc.standardOutput = outPipe
        proc.standardError = errPipe

        let sem = DispatchSemaphore(value: 0)
        proc.terminationHandler = { _ in sem.signal() }

        do {
            try proc.run()
        } catch {
            return nil
        }

        let outBox = LockedData()
        let outHandle = outPipe.fileHandleForReading
        let errHandle = errPipe.fileHandleForReading
        let ioGroup = DispatchGroup()
        ioGroup.enter()
        DispatchQueue.global(qos: .userInitiated).async {
            defer { ioGroup.leave() }
            if let data = try? outHandle.readToEnd(), !data.isEmpty {
                outBox.append(data)
            }
        }
        ioGroup.enter()
        DispatchQueue.global(qos: .utility).async {
            defer { ioGroup.leave() }
            _ = try? errHandle.readToEnd()
        }

        let waitResult = sem.wait(timeout: .now() + max(0.05, timeoutSeconds))
        if waitResult == .timedOut {
            proc.terminate()
            if sem.wait(timeout: .now() + 0.15) == .timedOut {
                kill(proc.processIdentifier, SIGKILL)
                _ = sem.wait(timeout: .now() + 0.15)
            }
            return nil
        }

        guard ioGroup.wait(timeout: .now() + 2.0) == .success else {
            return nil
        }
        return (proc.terminationStatus, outBox.snapshot())
    }

    /// Releases macOS's `PTPCamera` background daemon if it grabbed the tethered USB DSLR.
    private nonisolated static func releaseMacOSPTPLock() {
        let res = runProcessWithTimeout(executablePath: "/usr/bin/pkill", arguments: ["-9", "PTPCamera"], timeoutSeconds: 2.0)
        if res?.status == 0 {
            // Allow macOS USB stack to finish releasing the PTP interface after killing PTPCamera.
            Thread.sleep(forTimeInterval: 0.25)
        }
    }

    public nonisolated static func parseAutoDetectOutput(_ output: String) -> String? {
        for rawLine in output.components(separatedBy: "\n") {
            let line = rawLine.components(separatedBy: "\r").last ?? rawLine
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if !trimmed.isEmpty, let range = trimmed.range(of: "usb:") {
                let model = String(trimmed[..<range.lowerBound]).trimmingCharacters(in: .whitespaces)
                if !model.isEmpty {
                    return model
                }
            }
        }
        return nil
    }

    private nonisolated static func detectTetheredCameraCLI(runtime: GPhotoRuntime) -> String? {
        guard let res = runProcessWithTimeout(
            executablePath: runtime.executablePath,
            arguments: ["--quiet", "--auto-detect"],
            timeoutSeconds: 6.0,
            environment: runtime.environment
        ),
              let out = String(data: res.stdout, encoding: .utf8) else {
            return nil
        }
        return parseAutoDetectOutput(out)
    }

    private nonisolated static func captureGPhotoPreviewFrame(runtime: GPhotoRuntime) -> Data? {
        guard let res = runProcessWithTimeout(
            executablePath: runtime.executablePath,
            arguments: ["--quiet", "--capture-preview", "--stdout"],
            timeoutSeconds: 4.0,
            environment: runtime.environment
        ),
              res.status == 0, res.stdout.count > 1024 else {
            return nil
        }
        return res.stdout
    }

    /// Plain-English troubleshooting hint shown only when a live shutter trigger actually fails.
    public nonisolated static func shutterFailureHint(for backend: CameraBackendMode) -> String {
        switch backend {
        case .webcam:
            return "Check camera connection and macOS Camera privacy permission."
        case .auto, .gphoto2:
            return "Check USB cable, lens autofocus lock, and camera PC Remote -> Still Img. Save Dest. (PC+Camera or PC Only)."
        }
    }

    private nonisolated static func resetGPhotoUSB(runtime: GPhotoRuntime) {
        _ = runProcessWithTimeout(
            executablePath: runtime.executablePath,
            arguments: ["--quiet", "--reset"],
            timeoutSeconds: 4.0,
            environment: runtime.environment
        )
    }

    public nonisolated static func cliStillCaptureArguments(filename: String) -> [String] {
        ["--quiet", "--keep", "--capture-image-and-download", "--force-overwrite", "--filename", filename]
    }

    private nonisolated static func captureGPhotoStill(runtime: GPhotoRuntime) -> Data? {
        let tempURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-capture-\(UUID().uuidString).jpg")
        defer { try? FileManager.default.removeItem(at: tempURL) }

        let res = runProcessWithTimeout(
            executablePath: runtime.executablePath,
            arguments: cliStillCaptureArguments(filename: tempURL.path),
            timeoutSeconds: 20.0,
            environment: runtime.environment
        )
        guard let res else {
            // Reset USB PTP pipe after a timed-out/killed shutter so Sony bodies don't stay wedged.
            resetGPhotoUSB(runtime: runtime)
            return nil
        }
        guard res.status == 0,
              let data = try? Data(contentsOf: tempURL), !data.isEmpty else {
            return nil
        }
        return data
    }

    // MARK: - AVFoundation Webcam / Capture Card
    private func startAVFoundation(connectionID: UInt64) {
        let auth = AVCaptureDevice.authorizationStatus(for: .video)
        if auth == .denied || auth == .restricted {
            _ = previewGate.advanceConnectionID()
            previewImage = nil
            status = CameraStatusSnapshot(
                available: false, connecting: false, model: "",
                backend: .webcam,
                message: "Camera permission denied. Enable InfiBooth in System Settings -> Privacy & Security -> Camera."
            )
            return
        }
        let discovered = refreshVideoDevices()
        let session = AVCaptureSession()
        let desiredPreset = resolutionPreset.avSessionPreset
        if session.canSetSessionPreset(desiredPreset) {
            session.sessionPreset = desiredPreset
        } else {
            session.sessionPreset = .high
        }
        let resolvedID = Self.resolveVideoDeviceID(preferredID: selectedVideoDeviceID, available: discovered)
        let device: AVCaptureDevice? = resolvedID.flatMap { AVCaptureDevice(uniqueID: $0) }
            ?? AVCaptureDevice.default(for: .video)
        guard let device,
              let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input) else {
            _ = previewGate.advanceConnectionID()
            previewImage = nil
            status = CameraStatusSnapshot(
                available: false, connecting: false, model: "",
                backend: .webcam,
                message: "No Mac webcam or capture card available. Check macOS Camera privacy permission."
            )
            return
        }
        if selectedVideoDeviceID != device.uniqueID {
            selectedVideoDeviceID = device.uniqueID
        }
        session.addInput(input)
        let output = AVCaptureVideoDataOutput()
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.alwaysDiscardsLateVideoFrames = true
        let gate = previewGate
        let faceCache = previewFaceCache
        let ring = liveRingBuffer
        let delegate = BoundAVSampleBufferDelegate(connectionID: connectionID) { [weak self] boundConnID, sampleBuffer in
            guard gate.shouldEmitFrame(for: boundConnID),
                  let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
            let ciImage = CIImage(cvPixelBuffer: pixelBuffer)
            let extent = ciImage.extent
            guard extent.width > 0, extent.height > 0,
                  let rawCG = PhotoProcessor.makeCGImage(from: ciImage, rect: extent) else { return }
            Self.processAndDeliverBoundPreviewFrame(
                engine: self,
                gate: gate,
                faceCache: faceCache,
                ring: ring,
                connectionID: boundConnID,
                rawCG: rawCG
            )
        }
        output.setSampleBufferDelegate(delegate, queue: videoQueue)
        guard session.canAddOutput(output) else {
            _ = previewGate.advanceConnectionID()
            previewImage = nil
            status = CameraStatusSnapshot(
                available: false, connecting: false, model: "",
                backend: .webcam,
                message: "Could not attach video output for \(device.localizedName)."
            )
            return
        }
        session.addOutput(output)
        self.captureSession = session
        self.videoOutput = output
        self.boundSampleDelegate = delegate
        let modelName = device.localizedName
        let deviceUID = device.uniqueID
        let gen = connectGeneration

        // H1: Bump connectionID and clear caches immediately if capture card unplugs or AVFoundation interrupts.
        let nc = NotificationCenter.default
        let disconnectObs = nc.addObserver(
            forName: AVCaptureDevice.wasDisconnectedNotification,
            object: nil,
            queue: .main
        ) { [weak self] note in
            let lostID = (note.object as? AVCaptureDevice)?.uniqueID
            Task { @MainActor [weak self] in
                guard let self, self.connectGeneration == gen, self.activeConnectionID == connectionID, self.status.backend == .webcam else { return }
                if lostID == nil || lostID == deviceUID {
                    _ = self.previewGate.advanceConnectionID()
                    self.liveRingBuffer.reset()
                    self.previewImage = nil
                    self.status = CameraStatusSnapshot(
                        available: false, connecting: false, model: "",
                        backend: .webcam,
                        message: "\(modelName) disconnected. Reconnect the device and click Retry Connection."
                    )
                }
            }
        }
        let interruptObs = nc.addObserver(
            forName: AVCaptureSession.wasInterruptedNotification,
            object: session,
            queue: .main
        ) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self, self.connectGeneration == gen, self.activeConnectionID == connectionID, self.status.backend == .webcam else { return }
                _ = self.previewGate.advanceConnectionID()
                self.liveRingBuffer.reset()
                self.previewImage = nil
                self.status = CameraStatusSnapshot(
                    available: false, connecting: false, model: modelName,
                    backend: .webcam,
                    message: "Video stream interrupted for \(modelName)."
                )
            }
        }
        avSessionObservers = [disconnectObs, interruptObs]

        videoQueue.async {
            session.startRunning()
        }
        status = CameraStatusSnapshot(
            available: false, connecting: true, model: modelName,
            backend: .webcam,
            message: "Starting video stream from \(modelName)..."
        )
    }

    private nonisolated static func processAndDeliverBoundPreviewFrame(
        engine: CameraEngine?,
        gate: PreviewGate,
        faceCache: BeautyFaceCache,
        ring: LiveMotionRingBuffer,
        connectionID: UInt64,
        rawCG: CGImage
    ) {
        guard gate.setLatestRawCG(rawCG, connectionID: connectionID) else { return }
        if gate.isActiveConnection(connectionID) && gate.shouldRecordMotionFrame(minInterval: 1.0 / 16.0) {
            let longest = max(rawCG.width, rawCG.height)
            let motionCG: CGImage = (longest > 720 ? CollageRenderer.downscaleCGImage(rawCG, scale: 720.0 / CGFloat(longest)) : nil) ?? rawCG
            if gate.isActiveConnection(connectionID) {
                ring.append(frame: .cgImage(motionCG))
            }
        }
        let cfg = gate.renderConfig()
        let cg = PhotoProcessor.process(
            cgImage: rawCG,
            mirror: cfg.mirror,
            beautyEnabled: cfg.beautyEnabled,
            beautyStrength: cfg.beautyStrength,
            filter: cfg.filter,
            filterStrength: cfg.filterStrength,
            faceCache: faceCache
        )
        let size = CGSize(width: cg.width, height: cg.height)
        Task { @MainActor [weak engine] in
            guard let engine,
                  engine.activeConnectionID == connectionID,
                  engine.status.backend == .webcam,
                  !engine.isPreviewPaused else { return }
            let wasAvailable = engine.status.available
            engine.previewImage = NSImage(cgImage: cg, size: size)
            if !wasAvailable {
                engine.status = CameraStatusSnapshot(
                    available: true, connecting: false, model: engine.status.model,
                    backend: .webcam,
                    message: "Live preview active via native AVFoundation."
                )
                engine.previewFrameRevision &+= 1
            }
            if engine.detectedSensorSize != size {
                engine.detectedSensorSize = size
            }
        }
    }

    // MARK: - Deterministic Connection Identity Test Seams (H1, H12)
    /// Begins a synthetic webcam connection ID for isolated automated testing without touching real hardware.
    @discardableResult
    public func beginSyntheticConnectionForTesting(backend: CameraBackendMode = .webcam, model: String = "Synthetic Camera") -> UInt64 {
        stop()
        connectGeneration += 1
        let connID = previewGate.advanceConnectionID()
        previewGate.setGeneration(connectGeneration)
        status = CameraStatusSnapshot(available: true, connecting: false, model: model, backend: backend, message: "Synthetic test connection.")
        return connID
    }

    /// Simulates an AVFoundation / USB callback arriving with an explicit bound connectionID; returns false if dropped as stale.
    @discardableResult
    public nonisolated func ingestBoundFrameForTesting(connectionID: UInt64, rawCG: CGImage) -> Bool {
        guard previewGate.isActiveConnection(connectionID) else { return false }
        guard previewGate.setLatestRawCG(rawCG, connectionID: connectionID) else { return false }
        if previewGate.isActiveConnection(connectionID) && previewGate.isLiveMotionEnabled() {
            liveRingBuffer.append(frame: .cgImage(rawCG))
        }
        return true
    }

    /// Simulates a sudden device unplug / session interruption without changing backend.
    public func simulateConnectionInterruptionForTesting() {
        _ = previewGate.advanceConnectionID()
        liveRingBuffer.reset()
        previewImage = nil
        status = CameraStatusSnapshot(available: false, connecting: false, model: "", backend: status.backend, message: "Simulated disconnect.")
    }
}
