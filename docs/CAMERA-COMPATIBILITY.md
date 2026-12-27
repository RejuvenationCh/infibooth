# Camera Compatibility

InfiBooth `v3.0.0` connects to tethered USB DSLR and mirrorless cameras over a persistent in-process `libgphoto2` session (`dlopen` on `InfiBooth.app/Contents/Resources/gphoto2/lib/libgphoto2.6.dylib`, with automatic fallback to bundled or system `gphoto2` CLI). It never silently substitutes the Mac webcam when a tethered USB camera is expected.

## Supported Backends

| Backend | `config.ini` value | Behavior |
| --- | --- | --- |
| Auto (default) | `BACKEND = auto` | Connects to tethered USB DSLR/mirrorless via persistent `libgphoto2` (releases macOS `PTPCamera` lock automatically). Never falls back to webcam. |
| gPhoto2 (explicit) | `BACKEND = gphoto2` | Forces tethered USB DSLR/mirrorless mode. |
| Webcam / Capture Card | `BACKEND = opencv` | Explicit native macOS `AVFoundation` video capture (built-in camera, USB webcam, or HDMI capture card). |

## Verified Physical Hardware & Camera Notes

| Camera / Brand | Mode | Status | Notes |
| --- | --- | --- | --- |
| Sony A7C (`ILCE-7C`) | PC Remote (USB-C) | Verified on macOS arm64 | ~25 FPS live preview, 6000x4000 full-res JPEG transfer in ~1.41-1.46s via persistent `libgphoto2`, Motion Photo `.jpg` packing verified end-to-end. |
| Sony ZV-E10 / Alpha bodies | PC Remote (USB-C) | Supported via `libgphoto2` | Set USB Connection to `PC Remote`, disable Smartphone Control / Bluetooth remote, and set `PC Remote Settings -> Still Img. Save Dest.` to `PC+Camera` or `PC Only`. |
| Canon EOS (DSLR & R-series) | USB remote shooting | Supported via `libgphoto2` | Close EOS Utility and disconnect Wi-Fi/Bluetooth pairing before tethering. |
| Nikon DSLR & Z-series | USB PTP / tethering | Supported via `libgphoto2` | Close NX Tether and macOS Image Capture / Photos auto-import. |
| Fujifilm X / GFX | USB tether shooting | Supported via `libgphoto2` | Enable USB Tether Shooting (Auto or Fixed) in camera connection settings. |
| HDMI Capture Card / Webcam | `AVFoundation` | Supported | Choose `Webcam / Capture Card` in the **Camera** tab and select the device from the picker. |

## Troubleshooting USB Tethering on macOS

1. **Use a data-capable USB cable** (many charging-only USB-C cables do not expose PTP).
2. **Release macOS camera locks:** macOS `PTPCamera` (`ptpcamerad`) automatically claims USB cameras on plug-in. InfiBooth releases this lock automatically during connection and reconnect retries; close Photos, Image Capture, and vendor tether utilities if a camera still reports busy.
3. **Sony focus / save destination:** If shutter capture fails while live preview works, confirm the lens has autofocus lock (or use manual focus) and check `Network -> Ctrl w/ Smartphone = Off` and `USB -> PC Remote -> Still Img. Save Dest. = PC+Camera` or `PC Only`.
4. **Test without saving a session:** Use **Test Shot (Dry Run)** in the **Camera** tab to verify full-resolution shutter speed and sensor dimensions before guests arrive.
