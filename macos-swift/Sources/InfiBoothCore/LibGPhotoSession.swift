import Darwin
import Foundation

public struct GPhotoLibraryConfig: Equatable, Sendable {
    public let libraryPath: String
    public let camlibsPath: String?
    public let iolibsPath: String?

    public init(libraryPath: String, camlibsPath: String? = nil, iolibsPath: String? = nil) {
        self.libraryPath = libraryPath
        self.camlibsPath = camlibsPath
        self.iolibsPath = iolibsPath
    }
}

/// Persistent in-process `libgphoto2.6.dylib` camera session loaded via `dlopen`.
/// Keeps one USB PTP session open for ~26 FPS live view and ~1.3s full-res shutter capture without respawning `gphoto2`.
public final class LibGPhotoSession: @unchecked Sendable {
    private typealias GPContextNewFn = @convention(c) () -> UnsafeMutableRawPointer?
    private typealias GPContextUnrefFn = @convention(c) (UnsafeMutableRawPointer?) -> Void
    private typealias GPCameraNewFn = @convention(c) (UnsafeMutablePointer<UnsafeMutableRawPointer?>?) -> Int32
    private typealias GPCameraInitFn = @convention(c) (UnsafeMutableRawPointer?, UnsafeMutableRawPointer?) -> Int32
    private typealias GPCameraExitFn = @convention(c) (UnsafeMutableRawPointer?, UnsafeMutableRawPointer?) -> Int32
    private typealias GPCameraUnrefFn = @convention(c) (UnsafeMutableRawPointer?) -> Int32
    private typealias GPCameraGetSummaryFn = @convention(c) (UnsafeMutableRawPointer?, UnsafeMutableRawPointer?, UnsafeMutableRawPointer?) -> Int32
    private typealias GPCameraCapturePreviewFn = @convention(c) (UnsafeMutableRawPointer?, UnsafeMutableRawPointer?, UnsafeMutableRawPointer?) -> Int32
    private typealias GPCameraCaptureFn = @convention(c) (UnsafeMutableRawPointer?, Int32, UnsafeMutableRawPointer?, UnsafeMutableRawPointer?) -> Int32
    private typealias GPCameraWaitForEventFn = @convention(c) (UnsafeMutableRawPointer?, Int32, UnsafeMutablePointer<Int32>?, UnsafeMutablePointer<UnsafeMutableRawPointer?>?, UnsafeMutableRawPointer?) -> Int32
    private typealias GPCameraFileGetFn = @convention(c) (UnsafeMutableRawPointer?, UnsafePointer<CChar>?, UnsafePointer<CChar>?, Int32, UnsafeMutableRawPointer?, UnsafeMutableRawPointer?) -> Int32
    private typealias GPCameraFileDeleteFn = @convention(c) (UnsafeMutableRawPointer?, UnsafePointer<CChar>?, UnsafePointer<CChar>?, UnsafeMutableRawPointer?) -> Int32
    private typealias GPFileNewFn = @convention(c) (UnsafeMutablePointer<UnsafeMutableRawPointer?>?) -> Int32
    private typealias GPFileUnrefFn = @convention(c) (UnsafeMutableRawPointer?) -> Int32
    private typealias GPFileGetDataAndSizeFn = @convention(c) (UnsafeMutableRawPointer?, UnsafeMutablePointer<UnsafePointer<CChar>?>?, UnsafeMutablePointer<UInt>?) -> Int32

    private struct Symbols {
        let gp_context_new: GPContextNewFn
        let gp_context_unref: GPContextUnrefFn
        let gp_camera_new: GPCameraNewFn
        let gp_camera_init: GPCameraInitFn
        let gp_camera_exit: GPCameraExitFn
        let gp_camera_unref: GPCameraUnrefFn
        let gp_camera_get_summary: GPCameraGetSummaryFn
        let gp_camera_capture_preview: GPCameraCapturePreviewFn
        let gp_camera_capture: GPCameraCaptureFn
        let gp_camera_wait_for_event: GPCameraWaitForEventFn
        let gp_camera_file_get: GPCameraFileGetFn
        let gp_camera_file_delete: GPCameraFileDeleteFn
        let gp_file_new: GPFileNewFn
        let gp_file_unref: GPFileUnrefFn
        let gp_file_get_data_and_size: GPFileGetDataAndSizeFn
    }

    // Standard libgphoto2 C ABI constants from gphoto2-camera.h & gphoto2-file.h
    private static let gpCaptureImage: Int32 = 0
    private static let gpEventTimeout: Int32 = 1
    private static let gpFileTypeNormal: Int32 = 1
    private static let cameraFilePathBytes = 128 + 1024
    private static let cameraFilePathFolderOffset = 128
    private static let cameraTextBytes = 32 * 1024

    private let lock = NSLock()
    private var dylibHandle: UnsafeMutableRawPointer?
    private var sym: Symbols?
    private var context: UnsafeMutableRawPointer?
    private var camera: UnsafeMutableRawPointer?

    public init() {}

    deinit {
        close()
    }

    /// Prefers the relocatable `libgphoto2.6.dylib` bundled inside InfiBooth.app, falling back to system installs.
    public static func resolveLibrary(
        bundleResourceURL: URL? = Bundle.main.resourceURL,
        systemCandidates: [String] = [
            "/opt/homebrew/lib/libgphoto2.6.dylib",
            "/usr/local/lib/libgphoto2.6.dylib",
        ]
    ) -> GPhotoLibraryConfig? {
        let fm = FileManager.default
        if let resources = bundleResourceURL {
            let root = resources.appendingPathComponent("gphoto2", isDirectory: true)
            let libPath = root.appendingPathComponent("lib/libgphoto2.6.dylib").path
            if fm.fileExists(atPath: libPath) {
                let camlibs = root.appendingPathComponent("camlibs").path
                let iolibs = root.appendingPathComponent("iolibs").path
                var isDir: ObjCBool = false
                let validCam = fm.fileExists(atPath: camlibs, isDirectory: &isDir) && isDir.boolValue ? camlibs : nil
                isDir = false
                let validIO = fm.fileExists(atPath: iolibs, isDirectory: &isDir) && isDir.boolValue ? iolibs : nil
                return GPhotoLibraryConfig(libraryPath: libPath, camlibsPath: validCam, iolibsPath: validIO)
            }
        }
        if let sys = systemCandidates.first(where: { fm.fileExists(atPath: $0) }) {
            return GPhotoLibraryConfig(libraryPath: sys)
        }
        return nil
    }

    /// Extracts a clean display model name (e.g. `"Sony ILCE-7C"`) from `gp_camera_get_summary` output.
    public static func parseSummaryModel(_ summary: String) -> String? {
        var manufacturer = ""
        var model = ""
        for rawLine in summary.components(separatedBy: .newlines) {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            if line.hasPrefix("Manufacturer:") {
                manufacturer = line.dropFirst("Manufacturer:".count).trimmingCharacters(in: .whitespaces)
            } else if line.hasPrefix("Model:") {
                model = line.dropFirst("Model:".count).trimmingCharacters(in: .whitespaces)
            }
        }
        guard !model.isEmpty else { return nil }
        let brand = manufacturer
            .replacingOccurrences(of: "Corporation", with: "")
            .replacingOccurrences(of: "Inc.", with: "")
            .replacingOccurrences(of: "Corp.", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        if !brand.isEmpty, !model.lowercased().hasPrefix(brand.lowercased()) {
            return "\(brand) \(model)"
        }
        return model
    }

    /// Only virtual RAM transfer JPEG slots (`/capt*.jpg` or `/capt*.jpeg`) are safe to clear after download;
    /// card-backed paths and RAW/ambiguous files like `/capt-test.raw` are always preserved (C3).
    public static func shouldDeleteCameraFile(folder: String, name: String) -> Bool {
        let cleanFolder = folder.trimmingCharacters(in: .whitespacesAndNewlines)
        let lowerName = name.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        let isJPEG = lowerName.hasSuffix(".jpg") || lowerName.hasSuffix(".jpeg")
        return cleanFolder == "/" && lowerName.hasPrefix("capt") && isJPEG
    }

    /// Validates that downloaded JPEG bytes are structurally complete (SOI through outer EOI) and decodable (C3).
    public static func isValidCompleteJPEG(_ data: Data) -> Bool {
        guard data.count > 1024, data[0] == 0xFF, data[1] == 0xD8 else { return false }
        var splitter = MJPEGStreamSplitter(maxBufferBytes: max(16 * 1024 * 1024, data.count + 1024))
        guard !splitter.append(data).isEmpty else { return false }
        return PhotoProcessor.decodeOrientedCGImage(from: data, maxPixelSize: 64) != nil
    }

    /// Distinguishes fatal USB disconnect / port I/O errors from transient camera busy errors (`-1`).
    public static func isDisconnectError(_ code: Int32) -> Bool {
        // GP_ERROR_IO (-7), GP_ERROR_TIMEOUT (-10), GP_ERROR_IO_USB_FIND (-52), GP_ERROR_IO_USB_CLAIM (-53), GP_ERROR_MODEL_NOT_FOUND (-105)
        switch code {
        case -7, -10, -51, -52, -53, -105:
            return true
        default:
            return false
        }
    }

    /// True only for transient camera-busy error codes (`-1` generic / `-110` busy) worth a single retry.
    public static func isTransientBusyError(_ code: Int32) -> Bool {
        code == -1 || code == -110
    }

    /// True when macOS `PTPCamera` or another host process holds the USB interface claim (`-53`).
    public static func isUSBClaimError(_ code: Int32) -> Bool {
        code == -53
    }

    /// Loads `libgphoto2`, initializes the tethered USB camera once, and returns its display model name.
    public func open(config: GPhotoLibraryConfig) -> String? {
        openWithResult(config: config).model
    }

    /// Opens the camera and also returns the raw `gp_camera_init` error code (e.g. `-53` for USB claim lock).
    public func openWithResult(config: GPhotoLibraryConfig) -> (model: String?, errorCode: Int32) {
        lock.lock()
        defer { lock.unlock() }
        closeLocked()

        if let camlibs = config.camlibsPath {
            setenv("CAMLIBS", camlibs, 1)
        }
        if let iolibs = config.iolibsPath {
            setenv("IOLIBS", iolibs, 1)
        }

        guard let handle = dlopen(config.libraryPath, RTLD_NOW | RTLD_LOCAL) else {
            return (nil, -1)
        }
        guard let loaded = loadSymbols(from: handle) else {
            dlclose(handle)
            return (nil, -1)
        }

        guard let ctx = loaded.gp_context_new() else {
            dlclose(handle)
            return (nil, -1)
        }
        var cam: UnsafeMutableRawPointer?
        let newRC = loaded.gp_camera_new(&cam)
        guard newRC == 0, let cam else {
            loaded.gp_context_unref(ctx)
            dlclose(handle)
            return (nil, newRC)
        }

        let initRC = loaded.gp_camera_init(cam, ctx)
        guard initRC == 0 else {
            _ = loaded.gp_camera_unref(cam)
            loaded.gp_context_unref(ctx)
            dlclose(handle)
            return (nil, initRC)
        }

        self.dylibHandle = handle
        self.sym = loaded
        self.context = ctx
        self.camera = cam

        // Read model name directly from the open USB session (0ms extra process cost).
        let textBuf = UnsafeMutableRawPointer.allocate(byteCount: Self.cameraTextBytes, alignment: 1)
        defer { textBuf.deallocate() }
        textBuf.initializeMemory(as: UInt8.self, repeating: 0, count: Self.cameraTextBytes)
        if loaded.gp_camera_get_summary(cam, textBuf, ctx) == 0 {
            let cstr = textBuf.assumingMemoryBound(to: CChar.self)
            let summary = String(cString: cstr)
            if let parsed = Self.parseSummaryModel(summary) {
                return (parsed, 0)
            }
        }
        return ("USB Tethered Camera", 0)
    }

    /// Grabs one live-view JPEG frame over the open USB session (~35ms steady on Sony A7C/ZV-E10).
    public func capturePreviewJPEG() -> (data: Data?, errorCode: Int32) {
        lock.lock()
        defer { lock.unlock() }
        guard let sym, let cam = camera, let ctx = context else {
            return (nil, -1)
        }

        var file: UnsafeMutableRawPointer?
        let newRC = sym.gp_file_new(&file)
        guard newRC == 0, let file else { return (nil, newRC) }
        defer { _ = sym.gp_file_unref(file) }

        let rc = sym.gp_camera_capture_preview(cam, file, ctx)
        guard rc == 0 else { return (nil, rc) }

        var ptr: UnsafePointer<CChar>?
        var size: UInt = 0
        let dataRC = sym.gp_file_get_data_and_size(file, &ptr, &size)
        guard dataRC == 0, let ptr, size > 512 else {
            return (nil, dataRC == 0 ? -1 : dataRC)
        }
        return (Data(bytes: ptr, count: Int(size)), 0)
    }

    /// Triggers full-resolution still capture on the persistent USB handle with automatic 1-shot transient retry.
    public func captureStillJPEG() -> (data: Data?, errorCode: Int32) {
        lock.lock()
        defer { lock.unlock() }
        guard let sym, let cam = camera, let ctx = context else {
            return (nil, -1)
        }

        let drainRC = drainEventsLocked(sym: sym, cam: cam, ctx: ctx)
        if drainRC != 0 {
            return (nil, drainRC)
        }

        let pathBuf = UnsafeMutableRawPointer.allocate(byteCount: Self.cameraFilePathBytes, alignment: 1)
        defer { pathBuf.deallocate() }

        var lastRC: Int32 = -1
        for attempt in 0..<2 {
            pathBuf.initializeMemory(as: UInt8.self, repeating: 0, count: Self.cameraFilePathBytes)
            let capRC = sym.gp_camera_capture(cam, Self.gpCaptureImage, pathBuf, ctx)
            lastRC = capRC
            if capRC == 0 {
                let namePtr = pathBuf.assumingMemoryBound(to: CChar.self)
                let folderPtr = pathBuf.advanced(by: Self.cameraFilePathFolderOffset).assumingMemoryBound(to: CChar.self)

                var file: UnsafeMutableRawPointer?
                let newRC = sym.gp_file_new(&file)
                guard newRC == 0, let file else { return (nil, newRC) }
                defer { _ = sym.gp_file_unref(file) }

                let getRC = sym.gp_camera_file_get(cam, folderPtr, namePtr, Self.gpFileTypeNormal, file, ctx)
                guard getRC == 0 else { return (nil, getRC) }

                var ptr: UnsafePointer<CChar>?
                var size: UInt = 0
                let dataRC = sym.gp_file_get_data_and_size(file, &ptr, &size)
                let jpegData: Data?
                if dataRC == 0, let ptr, size > 1024 {
                    let candidate = Data(bytes: ptr, count: Int(size))
                    // C3: Validate full JPEG structure and decodability before any virtual transfer cleanup.
                    jpegData = Self.isValidCompleteJPEG(candidate) ? candidate : nil
                } else {
                    jpegData = nil
                }

                // Only clear virtual RAM transfer JPEG slot AFTER full validation succeeds; preserve card-backed and RAW files.
                if jpegData != nil {
                    let folderStr = String(cString: folderPtr)
                    let nameStr = String(cString: namePtr)
                    if Self.shouldDeleteCameraFile(folder: folderStr, name: nameStr) {
                        _ = sym.gp_camera_file_delete(cam, folderPtr, namePtr, ctx)
                    }
                }
                return (jpegData, jpegData != nil ? 0 : -1)
            }

            if !Self.isTransientBusyError(capRC) || attempt == 1 {
                break
            }
            // Brief settle + event drain recovers transient Sony PTP busy errors cleanly.
            Thread.sleep(forTimeInterval: 0.15)
            let retryDrainRC = drainEventsLocked(sym: sym, cam: cam, ctx: ctx)
            if retryDrainRC != 0 {
                return (nil, retryDrainRC)
            }
        }
        return (nil, lastRC)
    }

    public func close() {
        lock.lock()
        defer { lock.unlock() }
        closeLocked()
    }

    private func closeLocked() {
        if let sym, let cam = camera, let ctx = context {
            _ = sym.gp_camera_exit(cam, ctx)
            _ = sym.gp_camera_unref(cam)
            sym.gp_context_unref(ctx)
        }
        camera = nil
        context = nil
        sym = nil
        if let handle = dylibHandle {
            dlclose(handle)
            dylibHandle = nil
        }
    }

    /// Drains queued camera events; returns a non-zero disconnect error code if USB I/O fails during drain (M11).
    @discardableResult
    private func drainEventsLocked(sym: Symbols, cam: UnsafeMutableRawPointer, ctx: UnsafeMutableRawPointer) -> Int32 {
        for _ in 0..<6 {
            var evType: Int32 = 0
            var evData: UnsafeMutableRawPointer?
            let rc = sym.gp_camera_wait_for_event(cam, 30, &evType, &evData, ctx)
            if let evData {
                free(evData)
            }
            if rc != 0 {
                return Self.isDisconnectError(rc) ? rc : 0
            }
            if evType == Self.gpEventTimeout {
                break
            }
        }
        return 0
    }

    private func loadSymbols(from handle: UnsafeMutableRawPointer) -> Symbols? {
        func resolve<T>(_ name: String, as type: T.Type) -> T? {
            guard let raw = dlsym(handle, name) else { return nil }
            return unsafeBitCast(raw, to: type)
        }
        guard let gp_context_new = resolve("gp_context_new", as: GPContextNewFn.self),
              let gp_context_unref = resolve("gp_context_unref", as: GPContextUnrefFn.self),
              let gp_camera_new = resolve("gp_camera_new", as: GPCameraNewFn.self),
              let gp_camera_init = resolve("gp_camera_init", as: GPCameraInitFn.self),
              let gp_camera_exit = resolve("gp_camera_exit", as: GPCameraExitFn.self),
              let gp_camera_unref = resolve("gp_camera_unref", as: GPCameraUnrefFn.self),
              let gp_camera_get_summary = resolve("gp_camera_get_summary", as: GPCameraGetSummaryFn.self),
              let gp_camera_capture_preview = resolve("gp_camera_capture_preview", as: GPCameraCapturePreviewFn.self),
              let gp_camera_capture = resolve("gp_camera_capture", as: GPCameraCaptureFn.self),
              let gp_camera_wait_for_event = resolve("gp_camera_wait_for_event", as: GPCameraWaitForEventFn.self),
              let gp_camera_file_get = resolve("gp_camera_file_get", as: GPCameraFileGetFn.self),
              let gp_camera_file_delete = resolve("gp_camera_file_delete", as: GPCameraFileDeleteFn.self),
              let gp_file_new = resolve("gp_file_new", as: GPFileNewFn.self),
              let gp_file_unref = resolve("gp_file_unref", as: GPFileUnrefFn.self),
              let gp_file_get_data_and_size = resolve("gp_file_get_data_and_size", as: GPFileGetDataAndSizeFn.self) else {
            return nil
        }
        return Symbols(
            gp_context_new: gp_context_new,
            gp_context_unref: gp_context_unref,
            gp_camera_new: gp_camera_new,
            gp_camera_init: gp_camera_init,
            gp_camera_exit: gp_camera_exit,
            gp_camera_unref: gp_camera_unref,
            gp_camera_get_summary: gp_camera_get_summary,
            gp_camera_capture_preview: gp_camera_capture_preview,
            gp_camera_capture: gp_camera_capture,
            gp_camera_wait_for_event: gp_camera_wait_for_event,
            gp_camera_file_get: gp_camera_file_get,
            gp_camera_file_delete: gp_camera_file_delete,
            gp_file_new: gp_file_new,
            gp_file_unref: gp_file_unref,
            gp_file_get_data_and_size: gp_file_get_data_and_size
        )
    }
}
