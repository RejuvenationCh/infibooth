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
        if #available(macOS 26.0, *) {
            GlassEffectContainer(spacing: spacing) {
                content()
            }
        } else {
            content()
        }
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

    func body(content: Content) -> some View {
        if reduceTransparency {
            content
                .background(fallbackColor, in: shape)
                .overlay(shape.stroke(Color.primary.opacity(0.18), lineWidth: 1))
        } else if #available(macOS 26.0, *) {
            if clearOverMedia {
                content.glassEffect(interactive ? .clear.interactive() : .clear, in: shape)
            } else {
                content.glassEffect(interactive ? .regular.interactive() : .regular, in: shape)
            }
        } else {
            content
                .background(.regularMaterial, in: shape)
                .overlay(shape.stroke(Color.primary.opacity(0.12), lineWidth: 0.75))
                .shadow(color: .black.opacity(0.14), radius: 10, y: 4)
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
