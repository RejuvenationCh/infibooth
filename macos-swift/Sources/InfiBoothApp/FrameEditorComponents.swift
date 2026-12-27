import AppKit
import InfiBoothCore
import SwiftUI

// MARK: - Commit-on-Enter / Unfocus Input Controls
struct CommittedNumberField: View {
    let targetID: String
    let label: String
    let value: Double
    let palette: StudioPalette
    var precision: Int = 0
    var readBack: (() -> Double)? = nil
    let onCommit: (Double) -> Void

    var body: some View {
        CommittedNumberFieldBody(
            label: label,
            value: value,
            palette: palette,
            precision: precision,
            readBack: readBack,
            onCommit: onCommit
        )
        .id("\(targetID)-\(label)")
    }
}

private struct CommittedNumberFieldBody: View {
    let label: String
    let value: Double
    let palette: StudioPalette
    var precision: Int = 0
    var readBack: (() -> Double)? = nil
    let onCommit: (Double) -> Void

    @State private var draft: String = ""
    @State private var baselineDraft: String = ""
    @State private var suppressNextBlurCommit: Bool = false
    @FocusState private var isFocused: Bool

    private func formatted(_ val: Double) -> String {
        if precision <= 0 {
            return String(Int(round(val)))
        }
        return String(format: "%.\(precision)f", val)
    }

    private func commit() {
        let cleaned = draft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard cleaned != baselineDraft else {
            draft = formatted(value)
            return
        }
        if let parsed = Double(cleaned), parsed.isFinite, abs(parsed) <= 100_000 {
            onCommit(parsed)
            let settled = formatted(readBack?() ?? parsed)
            draft = settled
            baselineDraft = settled
        } else {
            let settled = formatted(value)
            draft = settled
            baselineDraft = settled
        }
    }

    var body: some View {
        HStack(spacing: 4) {
            Text(label)
                .font(.caption2.monospaced())
                .foregroundStyle(.secondary)
                .frame(width: 22, alignment: .leading)
            TextField(label, text: $draft)
                .labelsHidden()
                .textFieldStyle(.plain)
                .font(.caption.monospacedDigit())
                .focused($isFocused)
                .onSubmit {
                    suppressNextBlurCommit = true
                    commit()
                    isFocused = false
                }
                .onExitCommand {
                    suppressNextBlurCommit = true
                    let settled = formatted(value)
                    draft = settled
                    baselineDraft = settled
                    isFocused = false
                }
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 3.5)
        .background(Color(studioHex: palette.bgRaised), in: RoundedRectangle(cornerRadius: 5, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .stroke(isFocused ? Color(studioHex: palette.accent) : Color.clear, lineWidth: 1)
        )
        .onAppear {
            let initial = formatted(value)
            draft = initial
            baselineDraft = initial
        }
        .onChange(of: value) { _, newValue in
            if !isFocused {
                let updated = formatted(newValue)
                draft = updated
                baselineDraft = updated
            }
        }
        .onChange(of: isFocused) { wasFocused, nowFocused in
            if wasFocused && !nowFocused {
                if suppressNextBlurCommit {
                    suppressNextBlurCommit = false
                } else {
                    commit()
                }
            } else if !wasFocused && nowFocused {
                let initial = formatted(value)
                draft = initial
                baselineDraft = initial
                suppressNextBlurCommit = false
            }
        }
    }
}

struct CommittedTextField: View {
    let targetID: String
    let placeholder: String
    let text: String
    let palette: StudioPalette
    var readBack: (() -> String)? = nil
    let onCommit: (String) -> Void

    var body: some View {
        CommittedTextFieldBody(
            placeholder: placeholder,
            text: text,
            palette: palette,
            readBack: readBack,
            onCommit: onCommit
        )
        .id("\(targetID)-\(placeholder)")
    }
}

private struct CommittedTextFieldBody: View {
    let placeholder: String
    let text: String
    let palette: StudioPalette
    var readBack: (() -> String)? = nil
    let onCommit: (String) -> Void

    @State private var draft: String = ""
    @State private var baselineDraft: String = ""
    @State private var suppressNextBlurCommit: Bool = false
    @FocusState private var isFocused: Bool

    private func commit() {
        guard draft != baselineDraft else { return }
        onCommit(draft)
        let settled = readBack?() ?? draft
        draft = settled
        baselineDraft = settled
    }

    var body: some View {
        TextField(placeholder, text: $draft)
            .textFieldStyle(.plain)
            .font(.callout)
            .focused($isFocused)
            .onSubmit {
                suppressNextBlurCommit = true
                commit()
                isFocused = false
            }
            .onExitCommand {
                suppressNextBlurCommit = true
                draft = text
                baselineDraft = text
                isFocused = false
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 6)
            .background(Color(studioHex: palette.bgRaised), in: RoundedRectangle(cornerRadius: 6, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 6, style: .continuous)
                    .stroke(isFocused ? Color(studioHex: palette.accent) : Color(studioHex: palette.border), lineWidth: 1)
            )
            .onAppear {
                draft = text
                baselineDraft = text
            }
            .onChange(of: text) { _, newValue in
                if !isFocused {
                    draft = newValue
                    baselineDraft = newValue
                }
            }
            .onChange(of: isFocused) { wasFocused, nowFocused in
                if wasFocused && !nowFocused {
                    if suppressNextBlurCommit {
                        suppressNextBlurCommit = false
                    } else {
                        commit()
                    }
                } else if !wasFocused && nowFocused {
                    draft = text
                    baselineDraft = text
                    suppressNextBlurCommit = false
                }
            }
    }
}

// MARK: - Equatable Tiled Drafting Mat (Eliminates 3,000+ Per-Render Canvas Draw Calls)
struct DraftingMatView: View, Equatable {
    let style: CanvasBackdropStyle
    let bgHex: String
    let markHex: String
    let isDark: Bool

    @MainActor private static var tileCache: [String: NSImage] = [:]

    @MainActor
    private static func patternTile(style: CanvasBackdropStyle, markHex: String, isDark: Bool) -> NSImage {
        let key = "\(style.rawValue):\(markHex):\(isDark)"
        if let cached = tileCache[key] { return cached }
        let step = style == .crosshair ? 28 : 18
        let size = NSSize(width: step, height: step)
        let img = NSImage(size: size, flipped: false) { _ in
            let rgb = StudioPalette.rgbComponents(markHex)
            let alpha: CGFloat = isDark ? 0.09 : 0.12
            NSColor(srgbRed: rgb.r, green: rgb.g, blue: rgb.b, alpha: alpha).set()
            let mid = CGFloat(step) / 2.0
            if style == .crosshair {
                let h = NSBezierPath()
                h.lineWidth = 0.8
                h.move(to: NSPoint(x: mid - 2.5, y: mid))
                h.line(to: NSPoint(x: mid + 2.5, y: mid))
                h.stroke()
                let v = NSBezierPath()
                v.lineWidth = 0.8
                v.move(to: NSPoint(x: mid, y: mid - 2.5))
                v.line(to: NSPoint(x: mid, y: mid + 2.5))
                v.stroke()
            } else {
                NSBezierPath(ovalIn: NSRect(x: mid - 0.8, y: mid - 0.8, width: 1.6, height: 1.6)).fill()
            }
            return true
        }
        tileCache[key] = img
        return img
    }

    var body: some View {
        ZStack {
            Color(studioHex: bgHex)
            if style != .plain {
                Image(nsImage: Self.patternTile(style: style, markHex: markHex, isDark: isDark))
                    .resizable(resizingMode: .tile)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
        }
    }
}

// MARK: - Sample Studio Portrait Generator (For Live Overlay Alignment Verification)
@MainActor
enum SamplePreviewPhoto {
    private static var cache: [Int: NSImage] = [:]

    static func image(forSlot slot: Int) -> NSImage {
        let key = slot % 4
        if let cached = cache[key] { return cached }
        let hues: [(NSColor, NSColor)] = [
            (NSColor(srgbRed: 0.28, green: 0.34, blue: 0.44, alpha: 1), NSColor(srgbRed: 0.56, green: 0.42, blue: 0.34, alpha: 1)),
            (NSColor(srgbRed: 0.34, green: 0.28, blue: 0.40, alpha: 1), NSColor(srgbRed: 0.62, green: 0.46, blue: 0.36, alpha: 1)),
            (NSColor(srgbRed: 0.22, green: 0.36, blue: 0.34, alpha: 1), NSColor(srgbRed: 0.52, green: 0.44, blue: 0.34, alpha: 1)),
            (NSColor(srgbRed: 0.38, green: 0.30, blue: 0.28, alpha: 1), NSColor(srgbRed: 0.64, green: 0.50, blue: 0.38, alpha: 1)),
        ]
        let (bg, warm) = hues[key]
        let size = NSSize(width: 600, height: 400)
        let img = NSImage(size: size, flipped: false) { rect in
            NSGradient(starting: bg, ending: warm)?.draw(in: rect, angle: -35)
            // Soft silhouette to verify face framing and crop pan/zoom
            NSColor(white: 1.0, alpha: 0.22).setFill()
            NSBezierPath(ovalIn: NSRect(x: 245, y: 195, width: 110, height: 120)).fill()
            NSBezierPath(ovalIn: NSRect(x: 175, y: 30, width: 250, height: 175)).fill()
            return true
        }
        cache[key] = img
        return img
    }
}

struct CustomFrameSheet: View {
    @Environment(\.dismiss) private var dismiss
    let palette: StudioPalette
    let onCreate: (String, Int, Int, Int) -> Void

    @State private var name: String = "Custom Frame"
    @State private var widthText: String = "1080"
    @State private var heightText: String = "1920"
    @State private var dpiText: String = "300"

    private var parsedValues: (width: Int, height: Int, dpi: Int)? {
        guard let w = Int(widthText.trimmingCharacters(in: .whitespacesAndNewlines)),
              let h = Int(heightText.trimmingCharacters(in: .whitespacesAndNewlines)),
              let d = Int(dpiText.trimmingCharacters(in: .whitespacesAndNewlines)),
              w >= 200, h >= 200,
              w <= LayoutDocument.maxPageDimension, h <= LayoutDocument.maxPageDimension,
              Int64(w) * Int64(h) <= Int64(LayoutDocument.maxPagePixelArea),
              d >= 72, d <= 1200 else {
            return nil
        }
        return (w, h, d)
    }

    private var cleanName: String {
        name.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private var canCreate: Bool {
        !cleanName.isEmpty && parsedValues != nil
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("New Custom Frame")
                .font(.headline)

            Form {
                TextField("Frame Name", text: $name)
                HStack(spacing: 10) {
                    TextField("Width (px)", text: $widthText)
                        .font(.body.monospacedDigit())
                    Text("×")
                        .foregroundStyle(.secondary)
                    TextField("Height (px)", text: $heightText)
                        .font(.body.monospacedDigit())
                }
                TextField("DPI", text: $dpiText)
                    .font(.body.monospacedDigit())
            }
            .formStyle(.grouped)
            .scrollContentBackground(.hidden)
            .frame(height: 155)

            if !canCreate {
                Text("Enter a frame name, width and height between 200 and 12000 px, and DPI between 72 and 1200.")
                    .font(.caption)
                    .foregroundStyle(Color(studioHex: palette.error))
            }

            HStack {
                Spacer()
                Button("Cancel") {
                    dismiss()
                }
                .keyboardShortcut(.cancelAction)
                .studioButton(palette, variant: .secondary, compact: true)

                Button("Create Frame") {
                    guard let vals = parsedValues, !cleanName.isEmpty else { return }
                    onCreate(cleanName, vals.width, vals.height, vals.dpi)
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
                .studioButton(palette, variant: .primary, compact: true)
                .disabled(!canCreate)
            }
        }
        .padding(18)
        .frame(width: 380)
        .background(Color(studioHex: palette.bgPanel))
    }
}

struct FrameCanvasPickerCard: View {
    let name: String
    let url: URL
    let isActive: Bool
    let revision: Int
    let palette: StudioPalette
    let onSelect: () -> Void
    let onOpenLayers: () -> Void
    let onDuplicate: () -> Void
    let onDelete: () -> Void

    @State private var loadedInfo: TemplateThumbnailInfo?
    @ScaledMetric(relativeTo: .body) private var previewHeight: CGFloat = 136

    var body: some View {
        let info = loadedInfo ?? CollageRenderer.cachedTemplateThumbnail(at: url, maxPixelSize: 280)
        VStack(alignment: .leading, spacing: 8) {
            ZStack(alignment: .topLeading) {
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .fill(Color(studioHex: palette.bgCanvas))

                if let info {
                    Image(decorative: info.cgImage, scale: 1.0)
                        .resizable()
                        .aspectRatio(contentMode: .fit)
                        .clipShape(RoundedRectangle(cornerRadius: 3, style: .continuous))
                        .shadow(color: .black.opacity(palette.isDark ? 0.48 : 0.18), radius: 5, y: 2)
                        .padding(10)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ProgressView()
                        .controlSize(.small)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }

                if isActive {
                    HStack(spacing: 4) {
                        Image(systemName: "checkmark.circle.fill")
                            .font(.caption2)
                        Text("Active")
                            .font(.caption2.weight(.semibold))
                    }
                    .foregroundStyle(.white)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 3)
                    .background(Color(studioHex: palette.accent), in: Capsule())
                    .padding(7)
                }
            }
            .frame(height: previewHeight)

            VStack(alignment: .leading, spacing: 4) {
                Text(name)
                    .font(.callout.weight(isActive ? .semibold : .medium))
                    .foregroundStyle(Color(studioHex: palette.text))
                    .lineLimit(2)
                    .multilineTextAlignment(.leading)

                HStack(spacing: 6) {
                    if let info {
                        Text("\(info.pageWidth)×\(info.pageHeight) · \(info.photoSlotCount) \(info.photoSlotCount == 1 ? "photo" : "photos")")
                            .font(.caption2.monospacedDigit())
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                    } else {
                        Text("Loading preview…")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }

                    Spacer(minLength: 4)

                    Button(action: onDuplicate) {
                        Image(systemName: "plus.square.on.square")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .frame(width: 22, height: 22)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Duplicate \(name)")
                    .accessibilityLabel("Duplicate \(name)")

                    Button(action: onDelete) {
                        Image(systemName: "trash")
                            .font(.caption)
                            .foregroundStyle(Color(studioHex: palette.error))
                            .frame(width: 22, height: 22)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help("Delete \(name)")
                    .accessibilityLabel("Delete \(name)")
                }
            }
            .padding(.horizontal, 2)
        }
        .padding(8)
        .background(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(Color(studioHex: isActive ? palette.selected : palette.bgRaised))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(isActive ? Color(studioHex: palette.accent) : Color(studioHex: palette.border), lineWidth: isActive ? 1.5 : 1)
        )
        .contentShape(Rectangle())
        .onTapGesture {
            onSelect()
        }
        .contextMenu {
            Button("Edit Layers", action: onOpenLayers)
            Button("Duplicate Frame", action: onDuplicate)
            Divider()
            Button("Delete Frame", role: .destructive, action: onDelete)
        }
        .accessibilityElement(children: .combine)
        .accessibilityLabel(isActive ? "\(name), active frame" : name)
        .accessibilityAddTraits(isActive ? .isSelected : [])
        .accessibilityAction(named: "Edit Layers", onOpenLayers)
        .accessibilityAction(named: "Duplicate Frame", onDuplicate)
        .accessibilityAction(named: "Delete Frame", onDelete)
        .task(id: "\(url.path):\(revision)") {
            let target = url
            let rendered = await Task.detached(priority: .utility) {
                CollageRenderer.templateThumbnail(at: target, maxPixelSize: 280)
            }.value
            if !Task.isCancelled {
                loadedInfo = rendered
            }
        }
    }
}
