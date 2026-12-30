"""QR code payload generation and image rendering for Android Wireless Debugging."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import secrets
import string

import qrcode


_PASSWORD_ALPHABET = string.ascii_letters + string.digits


@dataclass(frozen=True)
class QrPairingSession:
    """A single-use Android Wireless Debugging QR pairing session."""

    service_name: str
    password: str

    @property
    def payload(self) -> str:
        """Return standard Android ADB QR payload: WIFI:T:ADB;S:<name>;P:<pass>;;"""
        return f"WIFI:T:ADB;S:{self.service_name};P:{self.password};;"


def generate_pairing_session() -> QrPairingSession:
    """Generate a fresh cryptographically random ADB QR pairing session."""
    service_name = f"studio-{secrets.token_hex(5)}"
    password = "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(12))
    return QrPairingSession(service_name=service_name, password=password)


def render_qr_png_bytes(
    payload: str,
    *,
    box_size: int = 8,
    border: int = 4,
) -> bytes:
    """Render a crisp high-contrast black-on-white QR code as PNG bytes."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=box_size,
        border=border,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    pil_img = img.get_image() if hasattr(img, "get_image") else img
    buf = BytesIO()
    pil_img.save(buf, format="PNG")
    return buf.getvalue()


def format_qr_ascii(payload: str) -> str:
    """Render a QR code as compact Unicode text for terminal output."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        border=2,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    from io import StringIO

    buf = StringIO()
    qr.print_ascii(out=buf, invert=True)
    return buf.getvalue()
