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

/// Native macOS camera controller: AVFoundation for webcams/capture cards + honest USB tether detection.
@MainActor
public final class CameraEngine: NSObject, ObservableObject {
    @Published public var status: CameraStatusSnapshot
    @Published public var previewImage: NSImage?

    private var captureSession: AVCaptureSession?
    private var videoOutput: AVCaptureVideoDataOutput?
    private let videoQueue = DispatchQueue(label: "infibooth.camera.video")
    private let ciContext = CIContext()
    private var latestFrame: NSImage?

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
            if let detected = detectTetheredCameraCLI() {
                status = CameraStatusSnapshot(
                    available: true, connecting: false, model: detected,
                    backend: backend,
                    message: "Tethered camera ready over USB."
                )
            } else {
                status = CameraStatusSnapshot(
                    available: false, connecting: false, model: "",
                    backend: backend,
                    message: "No tethered DSLR/mirrorless camera detected over USB. Built-in webcam is not substituted automatically; choose Webcam / Capture Card if you want to use it."
                )
            }
        }
    }

    public func stop() {
        captureSession?.stopRunning()
        captureSession = nil
        videoOutput = nil
        previewImage = nil
    }

    public func captureStillJPEG() -> Data? {
        if let frame = latestFrame ?? previewImage {
            return CollageRenderer.jpegData(from: frame, quality: 0.94)
        }
        return nil
    }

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

    private func detectTetheredCameraCLI() -> String? {
        let candidates = ["/opt/homebrew/bin/gphoto2", "/usr/local/bin/gphoto2"]
        guard let bin = candidates.first(where: { FileManager.default.isExecutableFile(atPath: $0) }) else {
            return nil
        }
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: bin)
        proc.arguments = ["--auto-detect"]
        let pipe = Pipe()
        proc.standardOutput = pipe
        proc.standardError = Pipe()
        do {
            try proc.run()
            proc.waitUntilExit()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            let out = String(data: data, encoding: .utf8) ?? ""
            for line in out.components(separatedBy: .newlines).dropFirst(2) {
                let trimmed = line.trimmingCharacters(in: .whitespaces)
                if !trimmed.isEmpty, let range = trimmed.range(of: "usb:") {
                    return String(trimmed[..<range.lowerBound]).trimmingCharacters(in: .whitespaces)
                }
            }
        } catch {
            return nil
        }
        return nil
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
