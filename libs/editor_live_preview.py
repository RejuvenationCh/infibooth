"""Bounded GPU preview tiles using the export renderer's existing rasterizers."""
import numpy as np
from libs import layer_renderer as renderer


def _tile_to_rgba_bytes(premultiplied, alpha, opacity):
    # OpenGL needs straight RGBA; the shared rasterizers use premultiplied BGR.
    colour = np.divide(premultiplied, alpha[..., None],
                       out=np.zeros_like(premultiplied), where=alpha[..., None] > 0)
    rgba = np.empty((*alpha.shape, 4), dtype=np.uint8)
    rgba[:, :, :3] = np.rint(np.clip(colour[:, :, ::-1], 0, 255)).astype(np.uint8)
    rgba[:, :, 3] = np.rint(alpha * opacity * 255).astype(np.uint8)
    return rgba.shape[1], rgba.shape[0], rgba.tobytes()


def render_document_with_tiles(document, capture_paths, include_foreground=True,
                               max_pixels=16_000_000):
    """Render both the composite BGR canvas and GPU RGBA layer tiles in one decode/raster pass."""
    warnings = []
    renderer._STATE.warnings = warnings

    page_width, page_height = renderer._page_size(document)
    renderer._validate_document(document, warnings)
    canvas = np.full((page_height, page_width, 3), 255, dtype=np.uint8)
    capture_paths = list(capture_paths or [])
    capture_cache = {}
    asset_cache = {}

    layers = list(renderer._iter_layers(document))
    visible_layers = [layer for layer in layers if renderer._is_visible(layer)]
    hidden_foreground = visible_layers[-1] if (not include_foreground and visible_layers) else None

    active_visible = [l for l in visible_layers if l is not hidden_foreground]
    collect_tiles = sum(
        max(1, round(renderer._attr(l, 'width', 0) or 0))
        * max(1, round(renderer._attr(l, 'height', 0) or 0))
        for l in active_visible
    ) <= max_pixels
    tiles = [] if collect_tiles else None

    for index, layer in enumerate(layers):
        label = renderer._layer_label(layer, index)
        try:
            if layer is hidden_foreground or not renderer._is_visible(layer):
                continue
            opacity = renderer._layer_opacity(layer)
            if opacity <= 0.0:
                continue
            geometry = renderer._layer_geometry(layer, warnings, label)
            if geometry is None:
                continue
            x, y, width, height = geometry

            layer_type = renderer._attr(layer, 'type')
            if layer_type == 'photo':
                tile = renderer._photo_tile(layer, capture_paths, capture_cache, geometry,
                                            warnings, label)
            elif layer_type == 'image':
                tile = renderer._image_tile(layer, document, geometry, warnings, label,
                                            asset_cache=asset_cache)
            elif layer_type == 'text':
                tile = renderer._text_tile(layer, geometry, warnings, label)
            else:
                renderer._warn(warnings, f'Layer {label}: unsupported layer type {layer_type!r}; skipped')
                continue
            if tile is None:
                continue

            premultiplied, alpha = tile
            if collect_tiles:
                try:
                    tw, th, rgba_bytes = _tile_to_rgba_bytes(premultiplied, alpha, opacity)
                    tiles.append((renderer._attr(layer, 'id'), tw, th, rgba_bytes))
                except MemoryError:
                    tiles = None
                    collect_tiles = False

            if opacity < 1.0:
                alpha = alpha.astype(np.float32, copy=True) * opacity
                premultiplied = premultiplied * opacity

            angle = renderer._layer_rotation(layer)
            if angle > 1e-9:
                premultiplied, alpha = renderer._rotate_tile(premultiplied, alpha, angle)
                centre_x = x + width / 2.0
                centre_y = y + height / 2.0
                left = renderer._round_half_up(centre_x - premultiplied.shape[1] / 2.0)
                top = renderer._round_half_up(centre_y - premultiplied.shape[0] / 2.0)
            else:
                left, top = x, y

            renderer._composite(canvas, premultiplied, alpha, left, top)
        except RuntimeError:
            raise
        except Exception as exc:
            renderer._warn(warnings, f'Layer {label}: unexpected render error ({exc}); skipped')

    return canvas, tiles


def build_layer_tiles(document, capture_paths, include_foreground=True,
                      max_pixels=16_000_000):
    visible = [layer for layer in document.layers if layer.visible]
    if not include_foreground:
        visible = visible[:-1]
    if sum(max(1, round(layer.width)) * max(1, round(layer.height))
           for layer in visible) > max_pixels:
        return None
    warnings, captures, asset_cache, tiles = [], {}, {}, []
    for layer in visible:
        box = renderer._layer_geometry(layer, warnings, layer.id)
        if box is None:
            continue
        if layer.type == 'photo':
            tile = renderer._photo_tile(layer, capture_paths, captures, box, warnings, layer.id)
        elif layer.type == 'image':
            tile = renderer._image_tile(layer, document, box, warnings, layer.id,
                                        asset_cache=asset_cache)
        elif layer.type == 'text':
            tile = renderer._text_tile(layer, box, warnings, layer.id)
        else:
            continue
        if tile is None:
            continue
        premultiplied, alpha = tile
        tw, th, rgba_bytes = _tile_to_rgba_bytes(premultiplied, alpha, renderer._layer_opacity(layer))
        tiles.append((layer.id, tw, th, rgba_bytes))
    return tiles
