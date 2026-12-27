import InfiBoothCore
import SwiftUI

/// Adaptive Liquid Glass container that groups sibling floating controls so they
/// share lensing and morph smoothly on macOS 26+, falling back cleanly on macOS 14-25.
struct AdaptiveGlassContainer<Content: View>: View {
    let spacing: CGFloat
    @ViewBuilder let content: () -> Content

    init(spacing: CGFloat = 12, @ViewBuilder content: @escaping () -> Content) {
        self.spacing = spacing
        self.content = content
    }

    var body: some View {
        #if compiler(>=6.2)
        if #available(macOS 26.0, *) {
            GlassEffectContainer(spacing: spacing) {
                content()
            }
        } else {
            content()
        }
        #else
        content()
        #endif
    }
}

/// Applies Apple Liquid Glass strictly to floating controls/chrome on macOS 26+,
/// honoring Reduce Transparency and providing a crisp system material fallback on macOS 14-25.
struct AdaptiveGlassSurfaceModifier<S: Shape>: ViewModifier {
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    let shape: S
    let interactive: Bool
    let clearOverMedia: Bool
    let fallbackColor: Color

    private func materialFallback(_ content: Content) -> some View {
        content
            .background(.regularMaterial, in: shape)
            .overlay(shape.stroke(Color.primary.opacity(0.12), lineWidth: 0.75))
            .shadow(color: .black.opacity(0.14), radius: 10, y: 4)
    }

    func body(content: Content) -> some View {
        if reduceTransparency {
            content
                .background(fallbackColor, in: shape)
                .overlay(shape.stroke(Color.primary.opacity(0.18), lineWidth: 1))
        } else {
            #if compiler(>=6.2)
            if #available(macOS 26.0, *) {
                if clearOverMedia {
                    content.glassEffect(interactive ? .clear.interactive() : .clear, in: shape)
                } else {
                    content.glassEffect(interactive ? .regular.interactive() : .regular, in: shape)
                }
            } else {
                materialFallback(content)
            }
            #else
            materialFallback(content)
            #endif
        }
    }
}

extension View {
    func adaptiveGlassCapsule(
        interactive: Bool = true,
        clearOverMedia: Bool = false,
        fallbackColor: Color = Color(nsColor: .controlBackgroundColor)
    ) -> some View {
        modifier(
            AdaptiveGlassSurfaceModifier(
                shape: Capsule(),
                interactive: interactive,
                clearOverMedia: clearOverMedia,
                fallbackColor: fallbackColor
            )
        )
    }

    func adaptiveGlassRoundedRect(
        cornerRadius: CGFloat = 14,
        interactive: Bool = true,
        clearOverMedia: Bool = false,
        fallbackColor: Color = Color(nsColor: .controlBackgroundColor)
    ) -> some View {
        modifier(
            AdaptiveGlassSurfaceModifier(
                shape: RoundedRectangle(cornerRadius: cornerRadius, style: .continuous),
                interactive: interactive,
                clearOverMedia: clearOverMedia,
                fallbackColor: fallbackColor
            )
        )
    }
}

/// Tactile, theme-matched macOS Studio button style with comfortable vertical breathing room,
/// hover/press states, and zero harsh pure-white AppKit bezels.
enum StudioButtonVariant {
    case primary
    case secondary
    case destructive
    case subtle
}

struct StudioButtonStyle: ButtonStyle {
    let palette: StudioPalette
    var variant: StudioButtonVariant = .secondary
    var compact: Bool = false
    var fullWidth: Bool = false

    func makeBody(configuration: Configuration) -> some View {
        StudioButtonBody(
            configuration: configuration,
            palette: palette,
            variant: variant,
            compact: compact,
            fullWidth: fullWidth
        )
    }
}

private struct StudioButtonBody: View {
    let configuration: ButtonStyle.Configuration
    let palette: StudioPalette
    let variant: StudioButtonVariant
    let compact: Bool
    let fullWidth: Bool

    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var isHovering = false

    private var hPad: CGFloat { compact ? 10 : 14 }
    private var vPad: CGFloat { compact ? 5.5 : 8 }
    private var radius: CGFloat { compact ? 7 : 9 }

    private var fillColor: Color {
        switch variant {
        case .primary:
            return Color(studioHex: isHovering ? palette.accentHover : palette.accent)
        case .secondary:
            return Color(studioHex: isHovering ? palette.selected : palette.bgRaised)
        case .destructive:
            return Color(studioHex: palette.error).opacity(isHovering ? 0.18 : 0.10)
        case .subtle:
            return isHovering ? Color(studioHex: palette.bgRaised) : .clear
        }
    }

    private var strokeColor: Color {
        switch variant {
        case .primary:
            return Color.black.opacity(palette.isDark ? 0.25 : 0.08)
        case .secondary:
            return Color(studioHex: palette.borderStrong)
        case .destructive:
            return Color(studioHex: palette.error).opacity(isHovering ? 0.65 : 0.40)
        case .subtle:
            return isHovering ? Color(studioHex: palette.borderStrong) : .clear
        }
    }

    private var foregroundColor: Color {
        switch variant {
        case .primary:
            let activeFill = isHovering ? palette.accentHover : palette.accent
            return Color(studioHex: StudioPalette.bestForegroundHex(on: activeFill))
        case .secondary, .subtle:
            return Color(studioHex: palette.text)
        case .destructive:
            return Color(studioHex: palette.error)
        }
    }

    var body: some View {
        configuration.label
            .font(compact ? .callout.weight(variant == .primary ? .semibold : .medium) : .callout.weight(.semibold))
            .foregroundStyle(foregroundColor)
            .padding(.horizontal, hPad)
            .padding(.vertical, vPad)
            .frame(maxWidth: fullWidth ? .infinity : nil)
            .background(fillColor, in: RoundedRectangle(cornerRadius: radius, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: radius, style: .continuous)
                    .stroke(strokeColor, lineWidth: 1)
            )
            .opacity(isEnabled ? (configuration.isPressed ? 0.84 : 1.0) : 0.45)
            .scaleEffect((!reduceMotion && configuration.isPressed) ? 0.985 : 1.0)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: isHovering)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.08), value: configuration.isPressed)
            .onHover { hovering in isHovering = hovering }
            .contentShape(RoundedRectangle(cornerRadius: radius, style: .continuous))
    }
}

extension View {
    func studioButton(_ palette: StudioPalette, variant: StudioButtonVariant = .secondary, compact: Bool = false, fullWidth: Bool = false) -> some View {
        buttonStyle(StudioButtonStyle(palette: palette, variant: variant, compact: compact, fullWidth: fullWidth))
    }

    /// Clean theme-matched pill chrome for Menus and Pickers (replaces harsh white NSPopUpButton bezels).
    func studioMenuChrome(_ palette: StudioPalette) -> some View {
        self
            .padding(.horizontal, 10)
            .padding(.vertical, 5.5)
            .background(Color(studioHex: palette.bgRaised), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 7, style: .continuous)
                    .stroke(Color(studioHex: palette.borderStrong), lineWidth: 1)
            )
    }
}

/// Tactile macOS grid-density zoom rocker: [ ⊞ (dense 3×3) ──◯── ⊞ (large 2×2) ]
struct StudioGridZoomRocker: View {
    @Binding var value: CGFloat
    let range: ClosedRange<CGFloat>
    let palette: StudioPalette
    var showPercentage: Bool = true
    var onReset: (() -> Void)? = nil

    var body: some View {
        HStack(spacing: 8) {
            HStack(spacing: 8) {
                Button {
                    value = max(range.lowerBound, round((value - 0.15) * 100) / 100)
                } label: {
                    Image(systemName: "square.grid.3x3")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(Color(studioHex: palette.text2))
                }
                .buttonStyle(.plain)
                .help("Smaller grid items (⌘-)")
                .accessibilityLabel("Smaller grid items")

                GeometryReader { geo in
                    let w = max(1, geo.size.width)
                    let norm = CGFloat((value - range.lowerBound) / max(0.001, range.upperBound - range.lowerBound))
                    let thumbSize: CGFloat = 16
                    let travel = max(1, w - thumbSize)
                    let thumbX = norm * travel

                    ZStack(alignment: .leading) {
                        Capsule()
                            .fill(Color(studioHex: palette.border))
                            .frame(height: 4)

                        Capsule()
                            .fill(Color(studioHex: palette.bgPanel))
                            .frame(width: thumbSize, height: thumbSize)
                            .overlay(
                                Capsule().stroke(Color(studioHex: palette.borderStrong), lineWidth: 1.25)
                            )
                            .shadow(color: .black.opacity(0.10), radius: 2, y: 1)
                            .offset(x: thumbX)
                    }
                    .frame(maxHeight: .infinity)
                    .contentShape(Rectangle())
                    .gesture(
                        DragGesture(minimumDistance: 0)
                            .onChanged { drag in
                                let pct = min(1, max(0, (drag.location.x - thumbSize / 2) / travel))
                                let mapped = range.lowerBound + pct * (range.upperBound - range.lowerBound)
                                value = round(mapped * 100) / 100
                            }
                    )
                }
                .frame(width: 92, height: 18)

                Button {
                    value = min(range.upperBound, round((value + 0.15) * 100) / 100)
                } label: {
                    Image(systemName: "square.grid.2x2")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(Color(studioHex: palette.text2))
                }
                .buttonStyle(.plain)
                .help("Larger grid items (⌘+)")
                .accessibilityLabel("Larger grid items")
            }
            .padding(.horizontal, 10)
            .padding(.vertical, 4)
            .background(Color(studioHex: palette.bgRaised), in: Capsule())
            .overlay(Capsule().stroke(Color(studioHex: palette.border), lineWidth: 1))

            if showPercentage {
                Button("\(Int(round(value * 100)))%") {
                    if let onReset { onReset() } else { value = 1.0 }
                }
                .buttonStyle(.plain)
                .font(.caption2.weight(.medium).monospacedDigit())
                .foregroundStyle(Color(studioHex: palette.text2))
                .frame(minWidth: 34, alignment: .trailing)
                .help("Reset Zoom (⌘0)")
            }
        }
    }
}
