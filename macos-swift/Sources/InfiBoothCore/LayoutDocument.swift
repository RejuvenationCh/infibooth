import Foundation

public struct LayoutPage: Codable, Equatable, Sendable {
    public var width: Int
    public var height: Int
    public var dpi: Int

    public init(width: Int = 600, height: Int = 1800, dpi: Int = 300) {
        let clampedW = max(100, min(LayoutDocument.maxPageDimension, width))
        let clampedH = max(100, min(LayoutDocument.maxPageDimension, height))
        let area = Double(clampedW) * Double(clampedH)
        if area > Double(LayoutDocument.maxPagePixelArea) {
            let scale = sqrt(Double(LayoutDocument.maxPagePixelArea) / area)
            self.width = max(100, Int(floor(Double(clampedW) * scale)))
            self.height = max(100, Int(floor(Double(clampedH) * scale)))
        } else {
            self.width = clampedW
            self.height = clampedH
        }
        self.dpi = max(72, min(1200, dpi))
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let rawW = try c.decodeIfPresent(Int.self, forKey: .width) ?? 600
        let rawH = try c.decodeIfPresent(Int.self, forKey: .height) ?? 1800
        let rawDPI = try c.decodeIfPresent(Int.self, forKey: .dpi) ?? 300
        self.init(width: rawW, height: rawH, dpi: rawDPI)
    }
}

public struct LayoutPrintOptions: Codable, Equatable, Sendable {
    public var duplicateHorizontal: Bool
    public var duplicateVertical: Bool

    enum CodingKeys: String, CodingKey {
        case duplicateHorizontal = "duplicate_horizontal"
        case duplicateVertical = "duplicate_vertical"
    }

    public init(duplicateHorizontal: Bool = false, duplicateVertical: Bool = false) {
        self.duplicateHorizontal = duplicateHorizontal
        self.duplicateVertical = duplicateVertical
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.duplicateHorizontal = try c.decodeIfPresent(Bool.self, forKey: .duplicateHorizontal) ?? false
        self.duplicateVertical = try c.decodeIfPresent(Bool.self, forKey: .duplicateVertical) ?? false
    }
}

public struct LayoutAsset: Codable, Equatable, Sendable {
    public var filename: String
    public var data: String

    public init(filename: String, data: String) {
        self.filename = filename
        self.data = data
    }
}

public struct LayoutCrop: Codable, Equatable, Sendable {
    public var x: Double
    public var y: Double
    public var zoom: Double

    public init(x: Double = 0.5, y: Double = 0.5, zoom: Double = 1.0) {
        self.x = x
        self.y = y
        self.zoom = max(0.25, zoom)
    }
}

public enum LayoutLayerType: String, Codable, Equatable, Sendable {
    case photo
    case image
    case text
}

public struct LayoutLayer: Codable, Equatable, Identifiable, Sendable {
    public var id: String
    public var type: LayoutLayerType
    public var name: String
    public var x: Double
    public var y: Double
    public var width: Double
    public var height: Double
    public var rotation: Double
    public var opacity: Double
    public var visible: Bool
    public var locked: Bool
    public var lockAspectRatio: Bool?

    // Photo layer properties
    public var source: Int?
    public var crop: LayoutCrop?

    // Image / artwork layer properties
    public var asset: String?
    public var fit: String?

    // Text layer properties
    public var text: String?
    public var font: String?
    public var fontSize: Double?
    public var color: String?
    public var align: String?
    public var bold: Bool?
    public var italic: Bool?
    public var lineSpacing: Double?

    enum CodingKeys: String, CodingKey {
        case id, type, name, x, y, width, height, rotation, opacity, visible, locked
        case lockAspectRatio = "lock_aspect_ratio"
        case source, crop, asset, fit
        case text, font, color, align, bold, italic
        case fontSize = "font_size"
        case lineSpacing = "line_spacing"
    }

    public init(
        id: String = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased(),
        type: LayoutLayerType,
        name: String,
        x: Double, y: Double, width: Double, height: Double,
        rotation: Double = 0, opacity: Double = 1.0,
        visible: Bool = true, locked: Bool = false,
        lockAspectRatio: Bool? = nil,
        source: Int? = nil, crop: LayoutCrop? = nil,
        asset: String? = nil, fit: String? = nil,
        text: String? = nil, font: String? = nil, fontSize: Double? = nil,
        color: String? = nil, align: String? = nil,
        bold: Bool? = nil, italic: Bool? = nil, lineSpacing: Double? = nil
    ) {
        self.id = id
        self.type = type
        self.name = name
        self.x = x.isFinite ? min(Double(LayoutDocument.maxPageDimension * 2), max(-Double(LayoutDocument.maxPageDimension * 2), x)) : 0
        self.y = y.isFinite ? min(Double(LayoutDocument.maxPageDimension * 2), max(-Double(LayoutDocument.maxPageDimension * 2), y)) : 0
        self.width = width.isFinite ? min(Double(LayoutDocument.maxPageDimension * 2), max(16, width)) : 16
        self.height = height.isFinite ? min(Double(LayoutDocument.maxPageDimension * 2), max(16, height)) : 16
        self.rotation = rotation.isFinite ? rotation : 0
        self.opacity = opacity.isFinite ? min(1.0, max(0.0, opacity)) : 1.0
        self.visible = visible
        self.locked = locked
        self.lockAspectRatio = lockAspectRatio
        self.source = source.map { max(0, min(64, $0)) }
        self.crop = crop
        self.asset = asset
        self.fit = fit
        self.text = text
        self.font = font
        self.fontSize = fontSize.map { $0.isFinite ? max(6, min(600, $0)) : 24 }
        self.color = color
        self.align = align
        self.bold = bold
        self.italic = italic
        self.lineSpacing = lineSpacing
    }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.init(
            id: try c.decodeIfPresent(String.self, forKey: .id) ?? UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased(),
            type: try c.decode(LayoutLayerType.self, forKey: .type),
            name: try c.decodeIfPresent(String.self, forKey: .name) ?? "Layer",
            x: try c.decodeIfPresent(Double.self, forKey: .x) ?? 0,
            y: try c.decodeIfPresent(Double.self, forKey: .y) ?? 0,
            width: try c.decodeIfPresent(Double.self, forKey: .width) ?? 100,
            height: try c.decodeIfPresent(Double.self, forKey: .height) ?? 100,
            rotation: try c.decodeIfPresent(Double.self, forKey: .rotation) ?? 0,
            opacity: try c.decodeIfPresent(Double.self, forKey: .opacity) ?? 1.0,
            visible: try c.decodeIfPresent(Bool.self, forKey: .visible) ?? true,
            locked: try c.decodeIfPresent(Bool.self, forKey: .locked) ?? false,
            lockAspectRatio: try c.decodeIfPresent(Bool.self, forKey: .lockAspectRatio),
            source: try c.decodeIfPresent(Int.self, forKey: .source),
            crop: try c.decodeIfPresent(LayoutCrop.self, forKey: .crop),
            asset: try c.decodeIfPresent(String.self, forKey: .asset),
            fit: try c.decodeIfPresent(String.self, forKey: .fit),
            text: try c.decodeIfPresent(String.self, forKey: .text),
            font: try c.decodeIfPresent(String.self, forKey: .font),
            fontSize: try c.decodeIfPresent(Double.self, forKey: .fontSize),
            color: try c.decodeIfPresent(String.self, forKey: .color),
            align: try c.decodeIfPresent(String.self, forKey: .align),
            bold: try c.decodeIfPresent(Bool.self, forKey: .bold),
            italic: try c.decodeIfPresent(Bool.self, forKey: .italic),
            lineSpacing: try c.decodeIfPresent(Double.self, forKey: .lineSpacing)
        )
    }
}

public struct LayoutDocument: Codable, Equatable, Identifiable, Sendable {
    public var schemaVersion: Int
    public var id: String
    public var name: String
    public var description: String
    public var page: LayoutPage
    public var printOptions: LayoutPrintOptions
    public var assets: [String: LayoutAsset]
    public var layers: [LayoutLayer]

    enum CodingKeys: String, CodingKey {
        case schemaVersion = "schema_version"
        case id, name, description, page, assets, layers
        case printOptions = "print_options"
    }

    public init(
        schemaVersion: Int = 3,
        id: String = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased(),
        name: String = "Untitled Layout",
        description: String = "",
        page: LayoutPage = LayoutPage(),
        printOptions: LayoutPrintOptions = LayoutPrintOptions(),
        assets: [String: LayoutAsset] = [:],
        layers: [LayoutLayer] = []
    ) {
        self.schemaVersion = schemaVersion
        self.id = id
        self.name = name
        self.description = description
        self.page = page
        self.printOptions = printOptions
        self.assets = assets
        self.layers = layers
    }

    public static let maxPageDimension = 8192
    public static let maxPagePixelArea = 36_000_000

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.schemaVersion = try c.decodeIfPresent(Int.self, forKey: .schemaVersion) ?? 3
        self.id = try c.decodeIfPresent(String.self, forKey: .id) ?? UUID().uuidString.lowercased()
        self.name = try c.decodeIfPresent(String.self, forKey: .name) ?? "Untitled Layout"
        self.description = try c.decodeIfPresent(String.self, forKey: .description) ?? ""
        self.page = try c.decodeIfPresent(LayoutPage.self, forKey: .page) ?? LayoutPage()
        self.printOptions = try c.decodeIfPresent(LayoutPrintOptions.self, forKey: .printOptions) ?? LayoutPrintOptions()
        self.assets = try c.decodeIfPresent([String: LayoutAsset].self, forKey: .assets) ?? [:]
        let decodedLayers = try c.decodeIfPresent([LayoutLayer].self, forKey: .layers) ?? []
        let maxDim = Double(Self.maxPageDimension)
        self.layers = decodedLayers.map { raw in
            var l = raw
            l.x = l.x.isFinite ? max(-maxDim, min(maxDim, l.x)) : 0
            l.y = l.y.isFinite ? max(-maxDim, min(maxDim, l.y)) : 0
            l.width = l.width.isFinite ? max(1, min(maxDim, l.width)) : 100
            l.height = l.height.isFinite ? max(1, min(maxDim, l.height)) : 100
            l.rotation = l.rotation.isFinite ? l.rotation : 0
            l.opacity = l.opacity.isFinite ? max(0.0, min(1.0, l.opacity)) : 1.0
            if l.type == .photo {
                l.source = max(0, l.source ?? 0)
            }
            return l
        }
    }

    /// Sorted unique source indices across all visible photo layers so hidden or sparse sources map contiguously (M9).
    public var visiblePhotoSourceIndices: [Int] {
        var unique = Set<Int>()
        for layer in layers where layer.type == .photo && layer.visible {
            unique.insert(max(0, layer.source ?? 0))
        }
        return unique.sorted()
    }

    /// Maps a layer's photo source number into a contiguous 0..<captureCount capture slot index (preserving repeated slots).
    public func captureIndex(forPhotoSource source: Int) -> Int? {
        visiblePhotoSourceIndices.firstIndex(of: max(0, source))
    }

    public var captureCount: Int {
        visiblePhotoSourceIndices.count
    }

    public var placementCount: Int {
        layers.filter { $0.type == .photo && $0.visible }.count
    }

    /// Aspect ratio (`width / height`) of the primary photo slot for live-view framing guides.
    public var primaryPhotoAspectRatio: CGFloat? {
        let photoLayers = layers.filter { $0.type == .photo && $0.visible && $0.width > 1 && $0.height > 1 }
        guard let first = photoLayers.min(by: { ($0.source ?? 0) < ($1.source ?? 0) }) else {
            return nil
        }
        return CGFloat(first.width / first.height)
    }

    /// Centered crop rectangle of `aspectRatio` fitted inside `container`.
    public static func cropGuideRect(aspectRatio: CGFloat, in container: CGSize) -> CGRect {
        guard aspectRatio > 0.05, container.width > 0, container.height > 0 else {
            return CGRect(origin: .zero, size: container)
        }
        let containerRatio = container.width / container.height
        if aspectRatio > containerRatio {
            let w = container.width
            let h = w / aspectRatio
            return CGRect(x: 0, y: (container.height - h) * 0.5, width: w, height: h)
        } else {
            let h = container.height
            let w = h * aspectRatio
            return CGRect(x: (container.width - w) * 0.5, y: 0, width: w, height: h)
        }
    }

    public static func load(from url: URL) throws -> LayoutDocument {
        let data = try Data(contentsOf: url)
        return try JSONDecoder().decode(LayoutDocument.self, from: data)
    }

    private static let saveIOQueue = DispatchQueue(label: "infibooth.layout.save")

    public func save(to url: URL) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(self)
        try Self.saveIOQueue.sync {
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            try data.write(to: url, options: .atomic)
        }
    }
}

public enum AlignEdge: String, Sendable {
    case left, center, right, top, middle, bottom
}

public enum DistributeAxis: String, Sendable {
    case horizontal, vertical
}

public enum PhotoAspectPreset: String, CaseIterable, Identifiable, Sendable {
    case dslr3x2 = "3:2"
    case wide16x9 = "16:9"
    case classic4x3 = "4:3"
    case portrait4x5 = "4:5"
    case vertical2x3 = "2:3"
    case square1x1 = "1:1"

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .dslr3x2: return "3:2 DSLR"
        case .wide16x9: return "16:9 Wide"
        case .classic4x3: return "4:3 Classic"
        case .portrait4x5: return "4:5 Portrait"
        case .vertical2x3: return "2:3 Vertical"
        case .square1x1: return "1:1 Square"
        }
    }

    public var ratio: Double {
        switch self {
        case .dslr3x2: return 3.0 / 2.0
        case .wide16x9: return 16.0 / 9.0
        case .classic4x3: return 4.0 / 3.0
        case .portrait4x5: return 4.0 / 5.0
        case .vertical2x3: return 2.0 / 3.0
        case .square1x1: return 1.0
        }
    }

    public static let pixelSizePresets: [(label: String, width: Double, height: Double)] = [
        ("600 x 400 (3:2)", 600, 400),
        ("860 x 486 (16:9)", 860, 486),
        ("1080 x 720 (3:2)", 1080, 720),
        ("1200 x 800 (3:2)", 1200, 800),
    ]

    public static func dimensions(for preset: PhotoAspectPreset, fittingWidth: Double) -> (width: Double, height: Double) {
        let w = max(24.0, fittingWidth)
        let h = max(24.0, (w / preset.ratio).rounded())
        return (w.rounded(), h)
    }
}

/// Pure, undoable Frame Editor engine (single-layer aligns to canvas, multi-layer aligns to selection).
public struct LayoutEditorEngine: Sendable {
    public var document: LayoutDocument
    public var selectedIDs: [String] = []
    public private(set) var undoStack: [LayoutDocument] = []
    public private(set) var redoStack: [LayoutDocument] = []
    public var isDirty: Bool = false
    /// Snapshot of the last persisted document so undo/redo after a save updates `isDirty` accurately.
    private var savedDocumentSnapshot: LayoutDocument?
    /// True only for freshly created untouched starter frames so importing artwork onto saved 1-slot frames never overwrites them.
    public var isUntouchedStarter: Bool = false

    public init(document: LayoutDocument = LayoutDocument()) {
        self.document = document
        self.savedDocumentSnapshot = document
    }

    public mutating func markSaved(_ snapshot: LayoutDocument? = nil) {
        let saved = snapshot ?? document
        savedDocumentSnapshot = saved
        isDirty = (document != saved)
    }

    /// Records a single undo checkpoint before a continuous gesture (drag, resize, slider).
    public mutating func beginUndoTransaction() {
        pushUndo()
    }

    private mutating func pushUndo() {
        undoStack.append(document)
        if undoStack.count > 60 { undoStack.removeFirst() }
        redoStack.removeAll()
        isDirty = true
        isUntouchedStarter = false
    }

    @discardableResult
    public mutating func undo() -> Bool {
        guard let prev = undoStack.popLast() else { return false }
        redoStack.append(document)
        document = prev
        selectedIDs = selectedIDs.filter { id in document.layers.contains(where: { $0.id == id }) }
        isDirty = (savedDocumentSnapshot != document)
        return true
    }

    @discardableResult
    public mutating func redo() -> Bool {
        guard let next = redoStack.popLast() else { return false }
        undoStack.append(document)
        document = next
        isDirty = (savedDocumentSnapshot != document)
        return true
    }

    public mutating func addPhotoLayer() -> LayoutLayer {
        pushUndo()
        let nextSource = document.captureCount
        let w = min(Double(document.page.width) * 0.78, 500)
        let h = w * 0.75
        let layer = LayoutLayer(
            type: .photo,
            name: "Photo \(nextSource + 1)",
            x: (Double(document.page.width) - w) / 2.0,
            y: (Double(document.page.height) - h) / 2.0,
            width: w, height: h,
            source: nextSource,
            crop: LayoutCrop()
        )
        document.layers.append(layer)
        selectedIDs = [layer.id]
        return layer
    }

    public mutating func addTextLayer(text: String = "Event Title") -> LayoutLayer {
        pushUndo()
        let w = min(Double(document.page.width) * 0.72, 420)
        let h = 80.0
        let layer = LayoutLayer(
            type: .text,
            name: text,
            x: (Double(document.page.width) - w) / 2.0,
            y: (Double(document.page.height) - h) / 2.0,
            width: w, height: h,
            text: text,
            font: "SF Pro Display",
            fontSize: 42,
            color: "#181B21",
            align: "center",
            bold: true,
            italic: false,
            lineSpacing: 1.15
        )
        document.layers.append(layer)
        selectedIDs = [layer.id]
        return layer
    }

    public struct ArtworkImportOutcome: Sendable {
        public let layer: LayoutLayer
        public let placement: String
        public let detectedCutoutCount: Int
        public let autoAddedSlotCount: Int
        public let resizedCanvas: Bool

        public init(
            layer: LayoutLayer,
            placement: String,
            detectedCutoutCount: Int,
            autoAddedSlotCount: Int,
            resizedCanvas: Bool
        ) {
            self.layer = layer
            self.placement = placement
            self.detectedCutoutCount = detectedCutoutCount
            self.autoAddedSlotCount = autoAddedSlotCount
            self.resizedCanvas = resizedCanvas
        }
    }

    public struct PreparedArtwork: Sendable {
        public let filename: String
        public let dataURI: String
        public let analysis: ImageAnalysisResult?

        public init(filename: String, dataURI: String, analysis: ImageAnalysisResult?) {
            self.filename = filename
            self.dataURI = dataURI
            self.analysis = analysis
        }

        /// Off-main-thread artwork prep (base64 encoding + alpha cutout analysis + decode cache warm).
        public static func prepare(filename: String, imageData: Data, bleedPixels: Double = 4.0) -> PreparedArtwork {
            let analysis = FrameCutoutDetector.analyze(imageData: imageData, bleedPixels: bleedPixels)
            let isJPEG = imageData.count >= 2 && imageData[0] == 0xFF && imageData[1] == 0xD8
            let mime = isJPEG ? "image/jpeg" : "image/png"
            let dataURI = "data:\(mime);base64," + imageData.base64EncodedString()
            _ = CollageRenderer.decodeDataURICGImage(dataURI)
            return PreparedArtwork(filename: filename, dataURI: dataURI, analysis: analysis)
        }
    }

    public mutating func addArtworkLayer(filename: String, imageData: Data) -> LayoutLayer {
        importArtworkSmart(filename: filename, imageData: imageData, autoPlaceWhenEmpty: false).layer
    }

    /// Smart artwork import: transparent PNGs go on top (and auto-place photo slots behind ONLY when starting
    /// from an empty or untouched starter frame), while opaque backgrounds go behind existing photo slots.
    public mutating func importArtworkSmart(
        filename: String,
        imageData: Data,
        bleedPixels: Double = 4.0,
        autoPlaceWhenEmpty: Bool = true
    ) -> ArtworkImportOutcome {
        let prepared = PreparedArtwork.prepare(filename: filename, imageData: imageData, bleedPixels: bleedPixels)
        return applyPreparedArtwork(prepared, autoPlaceWhenEmpty: autoPlaceWhenEmpty)
    }

    /// Commits off-main-thread prepared artwork onto the document on @MainActor in O(1).
    public mutating func applyPreparedArtwork(
        _ prepared: PreparedArtwork,
        autoPlaceWhenEmpty: Bool = true
    ) -> ArtworkImportOutcome {
        let isStarterDoc = document.layers.isEmpty || (
            isUntouchedStarter
            && document.layers.count == 1
            && document.layers[0].type == .photo
            && !isDirty
        )
        pushUndo()
        let analysis = prepared.analysis
        let hasTransparency = analysis?.hasTransparency ?? false
        let cutouts = analysis?.cutouts ?? []

        var resizedCanvas = false
        if isStarterDoc, let a = analysis, a.pixelWidth >= 100, a.pixelHeight >= 100 {
            if document.page.width != a.pixelWidth || document.page.height != a.pixelHeight {
                document.page.width = a.pixelWidth
                document.page.height = a.pixelHeight
                resizedCanvas = true
            }
        }

        let assetID = UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16).lowercased()
        document.assets[String(assetID)] = LayoutAsset(filename: prepared.filename, data: prepared.dataURI)

        let layer = LayoutLayer(
            type: .image,
            name: prepared.filename,
            x: 0, y: 0,
            width: Double(document.page.width),
            height: Double(document.page.height),
            asset: String(assetID),
            fit: "contain"
        )

        var autoAdded = 0
        if hasTransparency {
            if autoPlaceWhenEmpty && isStarterDoc && !cutouts.isEmpty {
                document.layers.removeAll { $0.type == .photo }
                let renderRect = Self.overlayContentRect(for: layer, imageWidth: analysis?.pixelWidth ?? document.page.width, imageHeight: analysis?.pixelHeight ?? document.page.height)
                let scaleX = Double(renderRect.width) / Double(max(1, analysis?.pixelWidth ?? document.page.width))
                let scaleY = Double(renderRect.height) / Double(max(1, analysis?.pixelHeight ?? document.page.height))
                for (i, cutout) in cutouts.enumerated() {
                    let slot = LayoutLayer(
                        type: .photo,
                        name: "Photo \(i + 1)",
                        x: (Double(renderRect.minX) + cutout.x * scaleX).rounded(),
                        y: (Double(renderRect.minY) + cutout.y * scaleY).rounded(),
                        width: max(24.0, (cutout.width * scaleX).rounded()),
                        height: max(24.0, (cutout.height * scaleY).rounded()),
                        source: i,
                        crop: LayoutCrop()
                    )
                    document.layers.append(slot)
                }
                autoAdded = cutouts.count
            }
            document.layers.append(layer)
        } else {
            document.layers.insert(layer, at: 0)
        }

        selectedIDs = [layer.id]
        return ArtworkImportOutcome(
            layer: layer,
            placement: hasTransparency ? "overlay" : "background",
            detectedCutoutCount: cutouts.count,
            autoAddedSlotCount: autoAdded,
            resizedCanvas: resizedCanvas
        )
    }

    private static func overlayContentRect(for overlay: LayoutLayer, imageWidth: Int, imageHeight: Int) -> CGRect {
        let box = CGRect(x: overlay.x, y: overlay.y, width: overlay.width, height: overlay.height)
        if (overlay.fit ?? "contain") == "cover" {
            return box
        }
        return CollageRenderer.aspectFitRect(
            imageSize: CGSize(width: max(1, imageWidth), height: max(1, imageHeight)),
            in: box
        )
    }

    public static func analyzeOverlayAssetDataURI(_ dataURI: String, bleedPixels: Double = 4.0) -> ImageAnalysisResult? {
        let rawB64: String
        if let comma = dataURI.firstIndex(of: ",") {
            rawB64 = String(dataURI[dataURI.index(after: comma)...])
        } else {
            rawB64 = dataURI
        }
        guard let imageData = Data(base64Encoded: rawB64, options: .ignoreUnknownCharacters) else {
            return nil
        }
        return FrameCutoutDetector.analyze(imageData: imageData, bleedPixels: bleedPixels)
    }

    @discardableResult
    public mutating func autoPlacePhotoSlots(
        forOverlayLayerID id: String,
        bleedPixels: Double = 4.0,
        replaceExisting: Bool = true
    ) -> Int {
        guard let overlayIdx = document.layers.firstIndex(where: { $0.id == id }),
              document.layers[overlayIdx].type == .image,
              let assetKey = document.layers[overlayIdx].asset,
              let asset = document.assets[assetKey],
              let analysis = Self.analyzeOverlayAssetDataURI(asset.data, bleedPixels: bleedPixels) else {
            return 0
        }
        return applyAutoPlacedCutouts(analysis, forOverlayLayerID: id, replaceExisting: replaceExisting)
    }

    @discardableResult
    public mutating func applyAutoPlacedCutouts(
        _ analysis: ImageAnalysisResult,
        forOverlayLayerID id: String,
        replaceExisting: Bool = true
    ) -> Int {
        guard let overlayIdx = document.layers.firstIndex(where: { $0.id == id }),
              document.layers[overlayIdx].type == .image,
              !analysis.cutouts.isEmpty else {
            return 0
        }

        pushUndo()
        let overlay = document.layers[overlayIdx]
        if replaceExisting {
            document.layers.removeAll { $0.type == .photo && !$0.locked }
        }
        let renderRect = Self.overlayContentRect(for: overlay, imageWidth: analysis.pixelWidth, imageHeight: analysis.pixelHeight)
        let scaleX = Double(renderRect.width) / Double(max(1, analysis.pixelWidth))
        let scaleY = Double(renderRect.height) / Double(max(1, analysis.pixelHeight))
        let insertIndex = document.layers.firstIndex(where: { $0.id == id }) ?? document.layers.count
        let startSource = (document.layers.compactMap { $0.type == .photo ? max(0, $0.source ?? 0) : nil }.max() ?? -1) + 1

        var created: [LayoutLayer] = []
        for (i, cutout) in analysis.cutouts.enumerated() {
            let srcIdx = startSource + i
            created.append(LayoutLayer(
                type: .photo,
                name: "Photo \(srcIdx + 1)",
                x: (Double(renderRect.minX) + cutout.x * scaleX).rounded(),
                y: (Double(renderRect.minY) + cutout.y * scaleY).rounded(),
                width: max(24.0, (cutout.width * scaleX).rounded()),
                height: max(24.0, (cutout.height * scaleY).rounded()),
                source: srcIdx,
                crop: LayoutCrop()
            ))
        }
        document.layers.insert(contentsOf: created, at: insertIndex)
        selectedIDs = created.map(\.id)
        return created.count
    }

    /// Pairs symmetric left/right column photo slots on duplicate 2x6 strips so each row shares one shot.
    public mutating func pairDuplicateStripSources() {
        let photoIndices = document.layers.indices.filter { document.layers[$0].type == .photo }
        guard photoIndices.count >= 4, photoIndices.count % 2 == 0 else { return }

        let midPageX = Double(document.page.width) * 0.5
        let left = photoIndices
            .filter { (document.layers[$0].x + document.layers[$0].width * 0.5) < midPageX }
            .sorted { document.layers[$0].y < document.layers[$1].y }
        let right = photoIndices
            .filter { (document.layers[$0].x + document.layers[$0].width * 0.5) >= midPageX }
            .sorted { document.layers[$0].y < document.layers[$1].y }
        guard left.count == right.count, !left.isEmpty else { return }

        pushUndo()
        for row in 0..<left.count {
            document.layers[left[row]].source = row
            document.layers[left[row]].name = "Photo \(row + 1) L"
            document.layers[right[row]].source = row
            document.layers[right[row]].name = "Photo \(row + 1) R"
        }
    }

    public mutating func updateLayer(id: String, recordUndo: Bool = true, _ mutate: (inout LayoutLayer) -> Void) {
        guard let idx = document.layers.firstIndex(where: { $0.id == id }),
              !document.layers[idx].locked else { return }
        if recordUndo { pushUndo() } else { isDirty = true }
        mutate(&document.layers[idx])
    }

    public mutating func deleteSelected() {
        let targets = Set(selectedIDs)
        guard !targets.isEmpty else { return }
        pushUndo()
        document.layers.removeAll { targets.contains($0.id) && !$0.locked }
        selectedIDs.removeAll()
    }

    public mutating func duplicateSelected() {
        guard let id = selectedIDs.first,
              let orig = document.layers.first(where: { $0.id == id }) else { return }
        pushUndo()
        var copy = orig
        copy.id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        copy.name = orig.name + " Copy"
        copy.x = min(Double(document.page.width) - copy.width, orig.x + 24)
        copy.y = min(Double(document.page.height) - copy.height, orig.y + 24)
        copy.locked = false
        document.layers.append(copy)
        selectedIDs = [copy.id]
    }

    public mutating func alignSelected(_ edge: AlignEdge) {
        let indices = document.layers.indices.filter { selectedIDs.contains(document.layers[$0].id) && !document.layers[$0].locked }
        guard !indices.isEmpty else { return }
        pushUndo()

        let minX: Double
        let minY: Double
        let maxX: Double
        let maxY: Double
        if indices.count == 1 {
            minX = 0
            minY = 0
            maxX = Double(document.page.width)
            maxY = Double(document.page.height)
        } else {
            minX = indices.map { document.layers[$0].x }.min()!
            minY = indices.map { document.layers[$0].y }.min()!
            maxX = indices.map { document.layers[$0].x + document.layers[$0].width }.max()!
            maxY = indices.map { document.layers[$0].y + document.layers[$0].height }.max()!
        }

        for idx in indices {
            switch edge {
            case .left: document.layers[idx].x = minX
            case .center: document.layers[idx].x = minX + (maxX - minX - document.layers[idx].width) / 2.0
            case .right: document.layers[idx].x = maxX - document.layers[idx].width
            case .top: document.layers[idx].y = minY
            case .middle: document.layers[idx].y = minY + (maxY - minY - document.layers[idx].height) / 2.0
            case .bottom: document.layers[idx].y = maxY - document.layers[idx].height
            }
        }
    }

    public mutating func distributeSelected(_ axis: DistributeAxis) {
        let indices = document.layers.indices.filter { selectedIDs.contains(document.layers[$0].id) && !document.layers[$0].locked }
        guard indices.count >= 3 else { return }
        pushUndo()
        if axis == .horizontal {
            let sorted = indices.sorted { document.layers[$0].x < document.layers[$1].x }
            let first = document.layers[sorted.first!].x
            let lastRight = document.layers[sorted.last!].x + document.layers[sorted.last!].width
            let totalWidth = sorted.reduce(0.0) { $0 + document.layers[$1].width }
            let gap = (lastRight - first - totalWidth) / Double(sorted.count - 1)
            var cursor = first
            for idx in sorted {
                document.layers[idx].x = cursor
                cursor += document.layers[idx].width + gap
            }
        } else {
            let sorted = indices.sorted { document.layers[$0].y < document.layers[$1].y }
            let first = document.layers[sorted.first!].y
            let lastBottom = document.layers[sorted.last!].y + document.layers[sorted.last!].height
            let totalHeight = sorted.reduce(0.0) { $0 + document.layers[$1].height }
            let gap = (lastBottom - first - totalHeight) / Double(sorted.count - 1)
            var cursor = first
            for idx in sorted {
                document.layers[idx].y = cursor
                cursor += document.layers[idx].height + gap
            }
        }
    }

    public mutating func moveLayer(id: String, delta: Int) {
        guard let idx = document.layers.firstIndex(where: { $0.id == id }) else { return }
        let target = max(0, min(document.layers.count - 1, idx + delta))
        guard target != idx else { return }
        pushUndo()
        let item = document.layers.remove(at: idx)
        document.layers.insert(item, at: target)
    }

    public mutating func reorderLayer(id: String, toIndex targetIndex: Int) {
        guard let idx = document.layers.firstIndex(where: { $0.id == id }) else { return }
        let clamped = max(0, min(document.layers.count - 1, targetIndex))
        guard clamped != idx else { return }
        pushUndo()
        let item = document.layers.remove(at: idx)
        document.layers.insert(item, at: clamped)
    }

    public mutating func toggleSelection(id: String, additive: Bool) {
        guard document.layers.contains(where: { $0.id == id }) else { return }
        if additive {
            if let existing = selectedIDs.firstIndex(of: id) {
                selectedIDs.remove(at: existing)
            } else {
                selectedIDs.append(id)
            }
        } else {
            selectedIDs = [id]
        }
    }

    public mutating func selectAll() {
        selectedIDs = document.layers.map(\.id)
    }

    public mutating func applyAspectPreset(_ preset: PhotoAspectPreset, to id: String, lockAspect: Bool = true) {
        applySensorAspect(width: preset.ratio, height: 1.0, to: id, lockAspect: lockAspect)
    }

    public mutating func applySensorAspect(width sensorW: Double, height sensorH: Double, to id: String, lockAspect: Bool = true) {
        guard sensorW > 0, sensorH > 0,
              let idx = document.layers.firstIndex(where: { $0.id == id }),
              !document.layers[idx].locked else { return }
        pushUndo()
        let ratio = sensorW / sensorH
        let layer = document.layers[idx]
        let cx = layer.x + layer.width * 0.5
        let cy = layer.y + layer.height * 0.5
        var nw = max(24.0, layer.width)
        var nh = max(24.0, (nw / ratio).rounded())
        let maxH = Double(document.page.height)
        if nh > maxH {
            nh = maxH
            nw = max(24.0, (nh * ratio).rounded())
        }
        document.layers[idx].width = nw
        document.layers[idx].height = nh
        document.layers[idx].x = (cx - nw * 0.5).rounded()
        document.layers[idx].y = (cy - nh * 0.5).rounded()
        document.layers[idx].lockAspectRatio = lockAspect
    }

    public mutating func resizeLayer(id: String, newWidth: Double?, newHeight: Double?, recordUndo: Bool = true) {
        guard let idx = document.layers.firstIndex(where: { $0.id == id }),
              !document.layers[idx].locked else { return }
        let current = document.layers[idx]
        let locked = current.lockAspectRatio == true
        let ratio = max(0.05, current.width / max(1.0, current.height))
        let minW = locked ? max(24.0, (24.0 * ratio).rounded(.up)) : 24.0
        let minH = locked ? max(24.0, (24.0 / ratio).rounded(.up)) : 24.0

        var w = current.width
        var h = current.height
        if let nw = newWidth, let nh = newHeight {
            w = max(24.0, nw)
            h = max(24.0, nh)
        } else if let nw = newWidth {
            w = max(minW, nw)
            if locked { h = max(24.0, (w / ratio).rounded()) }
        } else if let nh = newHeight {
            h = max(minH, nh)
            if locked { w = max(24.0, (h * ratio).rounded()) }
        } else {
            return
        }
        guard abs(w - current.width) > 0.01 || abs(h - current.height) > 0.01 else { return }
        if recordUndo { pushUndo() } else { isDirty = true }
        document.layers[idx].width = w
        document.layers[idx].height = h
    }

    public mutating func setPhotoCrop(
        id: String,
        x: Double? = nil,
        y: Double? = nil,
        zoom: Double? = nil,
        recordUndo: Bool = true
    ) {
        guard let idx = document.layers.firstIndex(where: { $0.id == id }),
              document.layers[idx].type == .photo,
              !document.layers[idx].locked else { return }
        var crop = document.layers[idx].crop ?? LayoutCrop()
        if let x { crop.x = min(1.0, max(0.0, x)) }
        if let y { crop.y = min(1.0, max(0.0, y)) }
        if let zoom { crop.zoom = min(4.0, max(1.0, zoom)) }
        guard crop != document.layers[idx].crop else { return }
        if recordUndo { pushUndo() } else { isDirty = true }
        document.layers[idx].crop = crop
    }

    public mutating func resetPhotoCrop(id: String) {
        setPhotoCrop(id: id, x: 0.5, y: 0.5, zoom: 1.0, recordUndo: true)
    }

    public mutating func nudgeSelected(dx: Double, dy: Double) {
        guard dx != 0 || dy != 0 else { return }
        let targets = document.layers.indices.filter {
            selectedIDs.contains(document.layers[$0].id) && !document.layers[$0].locked
        }
        guard !targets.isEmpty else { return }
        pushUndo()
        for idx in targets {
            document.layers[idx].x += dx
            document.layers[idx].y += dy
        }
    }

    public mutating func matchAllPhotoSlotsToSelected() {
        guard let selID = selectedIDs.first,
              let ref = document.layers.first(where: { $0.id == selID && $0.type == .photo }) else {
            return
        }
        let targets = document.layers.indices.filter {
            document.layers[$0].type == .photo && !document.layers[$0].locked && document.layers[$0].id != ref.id
        }
        guard !targets.isEmpty else { return }
        pushUndo()
        for idx in targets {
            let cx = document.layers[idx].x + document.layers[idx].width * 0.5
            let cy = document.layers[idx].y + document.layers[idx].height * 0.5
            document.layers[idx].width = ref.width
            document.layers[idx].height = ref.height
            document.layers[idx].x = (cx - ref.width * 0.5).rounded()
            document.layers[idx].y = (cy - ref.height * 0.5).rounded()
            document.layers[idx].lockAspectRatio = ref.lockAspectRatio
        }
    }

    public mutating func autoNumberPhotoSources() {
        let photoIndices = document.layers.indices.filter { document.layers[$0].type == .photo }
        guard !photoIndices.isEmpty else { return }
        let ordered = photoIndices.sorted { a, b in
            let la = document.layers[a], lb = document.layers[b]
            let midAY = la.y + la.height * 0.5
            let midBY = lb.y + lb.height * 0.5
            let tol = min(la.height, lb.height) * 0.45
            if abs(midAY - midBY) <= tol { return la.x < lb.x }
            return midAY < midBY
        }
        pushUndo()
        for (slot, idx) in ordered.enumerated() {
            document.layers[idx].source = slot
            document.layers[idx].name = "Photo \(slot + 1)"
        }
    }

    public mutating func replaceArtwork(forLayerID id: String, filename: String, imageData: Data) {
        let prepared = PreparedArtwork.prepare(filename: filename, imageData: imageData)
        applyPreparedArtworkReplacement(prepared, forLayerID: id)
    }

    public mutating func applyPreparedArtworkReplacement(_ prepared: PreparedArtwork, forLayerID id: String) {
        guard let idx = document.layers.firstIndex(where: { $0.id == id }),
              document.layers[idx].type == .image,
              !document.layers[idx].locked else { return }
        pushUndo()
        let assetID = UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16).lowercased()
        document.assets[String(assetID)] = LayoutAsset(filename: prepared.filename, data: prepared.dataURI)
        document.layers[idx].asset = String(assetID)
        document.layers[idx].name = prepared.filename
    }

    public func copySelectedLayers() -> [LayoutLayer] {
        let sel = Set(selectedIDs)
        return document.layers.filter { sel.contains($0.id) }
    }

    public mutating func pasteLayers(_ layers: [LayoutLayer]) {
        guard !layers.isEmpty else { return }
        pushUndo()
        var newIDs: [String] = []
        for orig in layers {
            var copy = orig
            copy.id = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
            copy.name = orig.name + " Copy"
            copy.x = min(Double(document.page.width) - copy.width, orig.x + 24)
            copy.y = min(Double(document.page.height) - copy.height, orig.y + 24)
            copy.locked = false
            document.layers.append(copy)
            newIDs.append(copy.id)
        }
        selectedIDs = newIDs
    }

    public mutating func renameLayer(id: String, name: String) {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty,
              let idx = document.layers.firstIndex(where: { $0.id == id }),
              document.layers[idx].name != trimmed else { return }
        pushUndo()
        document.layers[idx].name = trimmed
    }

    public mutating func toggleLockSelected() {
        let indices = document.layers.indices.filter { selectedIDs.contains(document.layers[$0].id) }
        guard !indices.isEmpty else { return }
        pushUndo()
        let shouldLock = indices.contains { !document.layers[$0].locked }
        for idx in indices {
            document.layers[idx].locked = shouldLock
        }
    }

    public mutating func toggleVisibilitySelected() {
        let indices = document.layers.indices.filter { selectedIDs.contains(document.layers[$0].id) }
        guard !indices.isEmpty else { return }
        pushUndo()
        let shouldHide = indices.contains { document.layers[$0].visible }
        for idx in indices {
            document.layers[idx].visible = !shouldHide
        }
    }
}
