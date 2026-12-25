import Foundation

public struct LayoutPage: Codable, Equatable, Sendable {
    public var width: Int
    public var height: Int
    public var dpi: Int

    public init(width: Int = 600, height: Int = 1800, dpi: Int = 300) {
        self.width = max(100, width)
        self.height = max(100, height)
        self.dpi = max(72, dpi)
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
        source: Int? = nil, crop: LayoutCrop? = nil,
        asset: String? = nil, fit: String? = nil,
        text: String? = nil, font: String? = nil, fontSize: Double? = nil,
        color: String? = nil, align: String? = nil,
        bold: Bool? = nil, italic: Bool? = nil, lineSpacing: Double? = nil
    ) {
        self.id = id
        self.type = type
        self.name = name
        self.x = x
        self.y = y
        self.width = max(16, width)
        self.height = max(16, height)
        self.rotation = rotation
        self.opacity = min(1.0, max(0.0, opacity))
        self.visible = visible
        self.locked = locked
        self.source = source
        self.crop = crop
        self.asset = asset
        self.fit = fit
        self.text = text
        self.font = font
        self.fontSize = fontSize
        self.color = color
        self.align = align
        self.bold = bold
        self.italic = italic
        self.lineSpacing = lineSpacing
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

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        self.schemaVersion = try c.decodeIfPresent(Int.self, forKey: .schemaVersion) ?? 3
        self.id = try c.decodeIfPresent(String.self, forKey: .id) ?? UUID().uuidString.lowercased()
        self.name = try c.decodeIfPresent(String.self, forKey: .name) ?? "Untitled Layout"
        self.description = try c.decodeIfPresent(String.self, forKey: .description) ?? ""
        self.page = try c.decodeIfPresent(LayoutPage.self, forKey: .page) ?? LayoutPage()
        self.printOptions = try c.decodeIfPresent(LayoutPrintOptions.self, forKey: .printOptions) ?? LayoutPrintOptions()
        self.assets = try c.decodeIfPresent([String: LayoutAsset].self, forKey: .assets) ?? [:]
        self.layers = try c.decodeIfPresent([LayoutLayer].self, forKey: .layers) ?? []
    }

    public var captureCount: Int {
        let sources = layers.compactMap { $0.type == .photo ? ($0.source ?? 0) : nil }
        return sources.isEmpty ? 0 : (sources.max()! + 1)
    }

    public var placementCount: Int {
        layers.filter { $0.type == .photo }.count
    }

    public static func load(from url: URL) throws -> LayoutDocument {
        let data = try Data(contentsOf: url)
        return try JSONDecoder().decode(LayoutDocument.self, from: data)
    }

    public func save(to url: URL) throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
        let data = try encoder.encode(self)
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: url, options: .atomic)
    }
}

public enum AlignEdge: String, Sendable {
    case left, center, right, top, middle, bottom
}

public enum DistributeAxis: String, Sendable {
    case horizontal, vertical
}

/// Pure, undoable Frame Editor engine (single-layer aligns to canvas, multi-layer aligns to selection).
public struct LayoutEditorEngine: Sendable {
    public var document: LayoutDocument
    public var selectedIDs: [String] = []
    public private(set) var undoStack: [LayoutDocument] = []
    public private(set) var redoStack: [LayoutDocument] = []
    public var isDirty: Bool = false

    public init(document: LayoutDocument = LayoutDocument()) {
        self.document = document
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
    }

    @discardableResult
    public mutating func undo() -> Bool {
        guard let prev = undoStack.popLast() else { return false }
        redoStack.append(document)
        document = prev
        selectedIDs = selectedIDs.filter { id in document.layers.contains(where: { $0.id == id }) }
        return true
    }

    @discardableResult
    public mutating func redo() -> Bool {
        guard let next = redoStack.popLast() else { return false }
        undoStack.append(document)
        document = next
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

    public mutating func addArtworkLayer(filename: String, imageData: Data) -> LayoutLayer {
        pushUndo()
        let assetID = UUID().uuidString.replacingOccurrences(of: "-", with: "").prefix(16).lowercased()
        let b64 = "data:image/png;base64," + imageData.base64EncodedString()
        document.assets[String(assetID)] = LayoutAsset(filename: filename, data: b64)
        let layer = LayoutLayer(
            type: .image,
            name: filename,
            x: 0, y: 0,
            width: Double(document.page.width),
            height: Double(document.page.height),
            asset: String(assetID),
            fit: "contain"
        )
        document.layers.append(layer)
        selectedIDs = [layer.id]
        return layer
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
}
