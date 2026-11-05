"""Bounded GPU preview tiles using the export renderer's existing rasterizers."""
import numpy as np
from libs import layer_renderer as renderer


def build_layer_tiles(document, capture_paths, include_foreground=True,
                      max_pixels=16_000_000):
    visible = [layer for layer in document.layers if layer.visible]
    if not include_foreground:
        visible = visible[:-1]
    if sum(max(1, round(layer.width)) * max(1, round(layer.height))
           for layer in visible) > max_pixels:
        return None
    warnings, captures, tiles = [], {}, []
    for layer in visible:
        box = renderer._layer_geometry(layer, warnings, layer.id)
        if box is None:
            continue
        if layer.type == 'photo':
            tile = renderer._photo_tile(layer, capture_paths, captures, box, warnings, layer.id)
        elif layer.type == 'image':
            tile = renderer._image_tile(layer, document, box, warnings, layer.id)
        elif layer.type == 'text':
            tile = renderer._text_tile(layer, box, warnings, layer.id)
        else:
            continue
        if tile is None:
            continue
        premultiplied, alpha = tile
        # OpenGL needs straight RGBA; the shared rasterizers use premultiplied BGR.
        colour = np.divide(premultiplied, alpha[..., None],
                           out=np.zeros_like(premultiplied), where=alpha[..., None] > 0)
        rgba = np.empty((*alpha.shape, 4), dtype=np.uint8)
        rgba[:, :, :3] = np.rint(np.clip(colour[:, :, ::-1], 0, 255)).astype(np.uint8)
        rgba[:, :, 3] = np.rint(alpha * renderer._layer_opacity(layer) * 255).astype(np.uint8)
        tiles.append((layer.id, rgba.shape[1], rgba.shape[0], rgba.tobytes()))
    return tiles
