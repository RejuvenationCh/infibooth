import AppKit
import InfiBoothCore
import SwiftUI

struct AsyncTemplateCanvasThumb: View {
    let url: URL
    let revision: Int
    let maxPixelSize: CGFloat
    let isDark: Bool

    @State private var loaded: TemplateThumbnailInfo?

    var body: some View {
        let info = loaded ?? CollageRenderer.cachedTemplateThumbnail(at: url, maxPixelSize: maxPixelSize)
        Group {
            if let info {
                Image(decorative: info.cgImage, scale: 1.0)
                    .resizable()
                    .aspectRatio(contentMode: .fit)
                    .clipShape(RoundedRectangle(cornerRadius: 3, style: .continuous))
                    .shadow(color: .black.opacity(isDark ? 0.45 : 0.16), radius: 4, y: 2)
            } else {
                ProgressView()
                    .controlSize(.small)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .task(id: "\(url.path):\(revision):\(Int(round(maxPixelSize)))") {
            let target = url
            let px = maxPixelSize
            let rendered = await Task.detached(priority: .utility) {
                CollageRenderer.templateThumbnail(at: target, maxPixelSize: px)
            }.value
            if !Task.isCancelled {
                loaded = rendered
            }
        }
    }
}

struct LiveFilterSwatchGrid: View {
    let selected: PhotoFilterPreset
    let sourceCG: CGImage?
    var sourceRevision: UInt64 = 0
    var beautyEnabled: Bool = false
    var beautyStrength: Double = 0.55
    var filterStrength: Double = 1.0
    let palette: StudioPalette
    let onSelect: (PhotoFilterPreset) -> Void

    @State private var swatches: [PhotoFilterPreset: CGImage] = [:]

    private static let fallbackSampleCG: CGImage? = {
        let w = 160
        let h = 108
        guard let cs = CGColorSpace(name: CGColorSpace.sRGB),
              let ctx = CGContext(
                data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
              ) else { return nil }
        // Warm studio portrait-tone backdrop + balanced highlights/shadows so every filter reads clearly.
        let colors = [
            CGColor(srgbRed: 0.20, green: 0.28, blue: 0.42, alpha: 1),
            CGColor(srgbRed: 0.85, green: 0.62, blue: 0.46, alpha: 1),
            CGColor(srgbRed: 0.94, green: 0.84, blue: 0.72, alpha: 1),
        ] as CFArray
        if let grad = CGGradient(colorsSpace: cs, colors: colors, locations: [0.0, 0.55, 1.0]) {
            ctx.drawLinearGradient(grad, start: CGPoint(x: 0, y: 0), end: CGPoint(x: CGFloat(w), y: CGFloat(h)), options: [])
        }
        ctx.setFillColor(CGColor(srgbRed: 0.76, green: 0.24, blue: 0.22, alpha: 1))
        ctx.fillEllipse(in: CGRect(x: 18, y: 20, width: 46, height: 46))
        ctx.setFillColor(CGColor(srgbRed: 0.22, green: 0.54, blue: 0.44, alpha: 1))
        ctx.fillEllipse(in: CGRect(x: 96, y: 42, width: 46, height: 46))
        ctx.setFillColor(CGColor(srgbRed: 0.96, green: 0.82, blue: 0.68, alpha: 1))
        ctx.fillEllipse(in: CGRect(x: 56, y: 28, width: 48, height: 48))
        return ctx.makeImage()
    }()

    var body: some View {
        let cols = [GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8)]
        LazyVGrid(columns: cols, spacing: 8) {
            ForEach(PhotoFilterPreset.allCases) { preset in
                let isSelected = selected == preset
                Button {
                    onSelect(preset)
                } label: {
                    VStack(spacing: 4) {
                        ZStack(alignment: .topTrailing) {
                            RoundedRectangle(cornerRadius: 6, style: .continuous)
                                .fill(Color(studioHex: palette.bgCanvas))
                            if let cg = swatches[preset] {
                                Image(decorative: cg, scale: 1.0)
                                    .resizable()
                                    .aspectRatio(contentMode: .fill)
                                    .frame(height: 56)
                                    .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                            } else {
                                ProgressView()
                                    .controlSize(.mini)
                                    .frame(height: 56)
                            }
                            if isSelected {
                                Image(systemName: "checkmark.circle.fill")
                                    .font(.caption2)
                                    .foregroundStyle(.white, Color(studioHex: palette.accent))
                                    .padding(4)
                            }
                        }
                        .frame(height: 56)

                        Text(preset.label)
                            .font(.caption2.weight(isSelected ? .semibold : .regular))
                            .foregroundStyle(isSelected ? Color(studioHex: palette.accent) : Color(studioHex: palette.text))
                            .lineLimit(1)
                    }
                    .padding(4)
                    .background(
                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .fill(Color(studioHex: isSelected ? palette.selected : palette.bgRaised))
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 8, style: .continuous)
                            .stroke(isSelected ? Color(studioHex: palette.accent) : Color(studioHex: palette.border), lineWidth: isSelected ? 1.5 : 1)
                    )
                }
                .buttonStyle(.plain)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(isSelected ? .isSelected : [])
            }
        }
        .task(id: "\(sourceRevision):\(sourceCG != nil):\(beautyEnabled):\(Int(round(beautyStrength * 100))):\(Int(round(filterStrength * 100)))") {
            let input = sourceCG ?? Self.fallbackSampleCG
            guard let input else { return }
            let bOn = beautyEnabled
            let bStr = beautyStrength
            let fStr = filterStrength
            let generated = await Task.detached(priority: .userInitiated) {
                PhotoProcessor.generateFilterSwatches(
                    from: input,
                    maxPixelSize: 160,
                    beautyEnabled: bOn,
                    beautyStrength: bStr,
                    filterStrength: fStr
                )
            }.value
            if !Task.isCancelled {
                swatches = generated
            }
        }
    }
}
