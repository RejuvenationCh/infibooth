"""QR PNG generation kept outside the Kivy widgets so it is testable headlessly."""
import io


def build_qr_png(payload: str, box_size: int = 10, border: int = 4) -> bytes:
    """Return a PNG QR code for the exact payload string."""
    import qrcode

    if not payload:
        raise ValueError('QR payload must not be empty')
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    image = qr.make_image(fill_color='black', back_color='white')
    buffer = io.BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


def build_session_qr_png(share_url: str) -> bytes:
    return build_qr_png(share_url)
