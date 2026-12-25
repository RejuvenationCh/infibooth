import AppKit
@preconcurrency import AVFoundation
import CoreImage
import Foundation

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

/// Native macOS camera controller: AVFoundation for webcams/capture cards + real gPhoto2 USB DSLR live preview & shutter capture.
@MainActor
public final class CameraEngine: NSObject, ObservableObject {
    @Published public var status: CameraStatusSnapshot
    @Published public var previewImage: NSImage?

    private var captureSession: AVCaptureSession?
    private var videoOutput: AVCaptureVideoDataOutput?
    private let videoQueue = DispatchQueue(label: "infibooth.camera.video")
    private var latestFrame: NSImage?

    private var gphotoBinaryPath: String?
    private var gphotoPreviewTask: Task<Void, Never>?
    private var isCapturingStill: Bool = false

    public override init() {
        self.status = CameraStatusSnapshot(
            available: false, connecting: false, model: "",
            backend: .auto,
            message: "No tethered USB camera detected. Connect a DSLR/mirrorless camera or switch to Webcam / Capture Card."
        )
        super.init()
    }

    public func connect(backend: CameraBackendMode) {
        stop()
        status = CameraStatusSnapshot(
            available: false, connecting: true, model: "",
            backend: backend, message: "Connecting..."
        )
        switch backend {
        case .webcam:
            startAVFoundation()
        case .auto, .gphoto2:
            // Respect the strict no-webcam-substitution rule when Auto or gPhoto2 is selected.
            Task { [weak self] in
                guard let self else { return }
                let (bin, detected) = await Task.detached(priority: .userInitiated) {
                    Self.releaseMacOSPTPLock()
                    let path = Self.findGPhoto2Binary()
                    let model = path.flatMap { Self.detectTetheredCameraCLI(binary: $0) }
                    return (path, model)
                }.value

                if let bin, let detected {
                    self.gphotoBinaryPath = bin
                    self.status = CameraStatusSnapshot(
                        available: true, connecting: false, model: detected,
                        backend: backend,
                        message: "USB DSLR connected via gPhoto2."
                    )
                    self.startGPhotoPreviewLoop(binary: bin)
                } else if bin == nil {
                    self.status = CameraStatusSnapshot(
                        available: false, connecting: false, model: "",
                        backend: backend,
                        message: "gphoto2 is not installed. Run `brew install gphoto2` in Terminal, or choose Webcam / Capture Card."
                    )
                } else {
                    self.status = CameraStatusSnapshot(
                        available: false, connecting: false, model: "",
                        backend: backend,
                        message: "No tethered DSLR/mirrorless camera detected over USB. Built-in webcam is not substituted automatically; choose Webcam / Capture Card if you want to use it."
                    )
                }
            }
        }
    }

    public func stop() {
        gphotoPreviewTask?.cancel()
        gphotoPreviewTask = nil
        gphotoBinaryPath = nil
        captureSession?.stopRunning()
        captureSession = nil
        videoOutput = nil
        previewImage = nil
    }

    /// Synchronous fallback capture (for AVFoundation / tests).
    public func captureStillJPEG() -> Data? {
        if let frame = latestFrame ?? previewImage {
            return CollageRenderer.jpegData(from: frame, quality: 0.94)
        }
        return nil
    }

    /// Asynchronous full-resolution still capture: triggers real USB DSLR shutter via `gphoto2 --capture-image-and-download`
    /// when tethered, or captures the live AVFoundation frame when using a webcam/capture card.
    public func captureStillJPEGAsync() async -> Data? {
        if status.backend == .webcam {
            return captureStillJPEG()
        }
        guard let bin = gphotoBinaryPath else {
            return captureStillJPEG()
        }

        // Pause live preview so gphoto2 has exclusive USB access for shutter + download
        isCapturingStill = true
        gphotoPreviewTask?.cancel()
        gphotoPreviewTask = nil
        // Brief settle so any in-flight preview process releases USB cleanly
        try? await Task.sleep(nanoseconds: 120_000_000)

        let capturedData: Data? = await Task.detached(priority: .userInitiated) {
            Self.captureGPhotoStill(binary: bin)
        }.value

        isCapturingStill = false
        if let data = capturedData, let img = NSImage(data: data) {
            latestFrame = img
            previewImage = img
        }
        if status.available, gphotoBinaryPath != nil {
            startGPhotoPreviewLoop(binary: bin)
        }
        return capturedData ?? captureStillJPEG()
    }

    // MARK: - gPhoto2 Live Preview & Shutter Execution
    private func startGPhotoPreviewLoop(binary: String) {
        gphotoPreviewTask?.cancel()
        gphotoPreviewTask = Task { [weak self] in
            var consecutiveFailures = 0
            while !Task.isCancelled {
                guard let self else { break }
                if self.isCapturingStill {
                    try? await Task.sleep(nanoseconds: 100_000_000)
                    continue
                }
                let frameData = await Task.detached(priority: .utility) {
                    Self.captureGPhotoPreviewFrame(binary: binary)
                }.value
                if Task.isCancelled { break }
                if let data = frameData, let img = NSImage(data: data) {
                    consecutiveFailures = 0
                    self.latestFrame = img
                    self.previewImage = img
                    try? await Task.sleep(nanoseconds: 70_000_000) // ~14 fps smooth live view
                } else {
                    consecutiveFailures += 1
                    let backoff: UInt64 = consecutiveFailures > 5 ? 1_000_000_000 : 250_000_000
                    try? await Task.sleep(nanoseconds: backoff)
                }
            }
        }
    }

    private nonisolated static func findGPhoto2Binary() -> String? {
        let candidates = ["/opt/homebrew/bin/gphoto2", "/usr/local/bin/gphoto2", "/usr/bin/gphoto2"]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    /// Releases macOS's `PTPCamera` background daemon if it grabbed the tethered USB DSLR.
    private nonisolated static func releaseMacOSPTPLock() {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/pkill")
        proc.arguments = ["-9", "PTPCamera"]
        proc.standardOutput = Pipe()
        proc.standardError = Pipe()
        try? proc.run()
        proc.waitUntilExit()
    }

    public nonisolated static func parseAutoDetectOutput(_ output: String) -> String? {
        for line in output.components(separatedBy: .newlines).dropFirst(2) {
            let trimmed = line.trimmingCharacters(in: .whitespaces)
            if !trimmed.isEmpty, let range = trimmed.range(of: "usb:") {
                return String(trimmed[..<range.lowerBound]).trimmingCharacters(in: .whitespaces)
            }
        }
        return nil
    }

    private nonisolated static func detectTetheredCameraCLI(binary: String) -> String? {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: binary)
        proc.arguments = ["--auto-detect"]
        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = Pipe()
        do {
            try proc.run()
            proc.waitUntilExit()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            let out = String(data: data, encoding: .utf8) ?? ""
            return parseAutoDetectOutput(out)
        } catch {
            return nil
        }
    }

    private nonisolated static func captureGPhotoPreviewFrame(binary: String) -> Data? {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: binary)
        proc.arguments = ["--capture-preview", "--stdout"]
        let outPipe = Pipe()
        proc.standardOutput = outPipe
        proc.standardError = Pipe()
        do {
            try proc.run()
            let data = outPipe.fileHandleForReading.readDataToEndOfFile()
            proc.waitUntilExit()
            guard proc.terminationStatus == 0, data.count > 1024 else { return nil }
            return data
        } catch {
            return nil
        }
    }

    private nonisolated static func captureGPhotoStill(binary: String) -> Data? {
        let tempURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("infibooth-capture-\(UUID().uuidString).jpg")
        defer { try? FileManager.default.removeItem(at: tempURL) }

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: binary)
        proc.arguments = ["--capture-image-and-download", "--force-overwrite", "--filename", tempURL.path]
        proc.standardOutput = Pipe()
        proc.standardError = Pipe()
        do {
            try proc.run()
            proc.waitUntilExit()
            guard proc.terminationStatus == 0,
                  let data = try? Data(contentsOf: tempURL), !data.isEmpty else {
                return nil
            }
            return data
        } catch {
            return nil
        }
    }

    // MARK: - AVFoundation Webcam / Capture Card
    private func startAVFoundation() {
        let session = AVCaptureSession()
        session.sessionPreset = .high
        guard let device = AVCaptureDevice.default(for: .video),
              let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input) else {
            status = CameraStatusSnapshot(
                available: false, connecting: false, model: "",
                backend: .webcam,
                message: "No Mac webcam or capture card available. Check macOS Camera privacy permission."
            )
            return
        }
        session.addInput(input)
        let output = AVCaptureVideoDataOutput()
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.alwaysDiscardsLateVideoFrames = true
        output.setSampleBufferDelegate(self, queue: videoQueue)
        if session.canAddOutput(output) {
            session.addOutput(output)
        }
        self.captureSession = session
        self.videoOutput = output
        let modelName = device.localizedName
        videoQueue.async {
            session.startRunning()
        }
        status = CameraStatusSnapshot(
            available: true, connecting: false, model: modelName,
            backend: .webcam,
            message: "Live preview active via native AVFoundation."
        )
    }
}

extension CameraEngine: AVCaptureVideoDataOutputSampleBufferDelegate {
    nonisolated public func captureOutput(
        _ output: AVCaptureOutput,
        didOutput sampleBuffer: CMSampleBuffer,
        from connection: AVCaptureConnection
    ) {
        guard let pixelBuffer = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        let ciImage = CIImage(cvPixelBuffer: pixelBuffer)
        let rep = NSCIImageRep(ciImage: ciImage)
        let img = NSImage(size: rep.size)
        img.addRepresentation(rep)
        Task { @MainActor [weak self] in
            self?.latestFrame = img
            self?.previewImage = img
        }
    }
}
