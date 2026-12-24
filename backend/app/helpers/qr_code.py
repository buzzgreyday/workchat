"""
The QR code an issued link is printed as.

Written by qrcode's pure-Python PNG writer (pypng), named outright rather than
left to qrcode's default. The default is Pillow whenever Pillow is installed,
and Pillow was here only for this: a large C imaging library to draw a black
and white grid. It carried an advisory with no fixed release (ImageMath
division, GHSA-rr9w-vmjp-9cg9) that this code could not reach, and keeping
that reasoning true cost more than dropping the dependency. Naming the writer
means a Pillow that comes back as some other package's dependency is still
not what draws these.
"""

from io import BytesIO

import qrcode
from qrcode.image.pure import PyPNGImage


def get_qr_code(url: str) -> bytes:
    """`url` as a PNG: black on white, one-module border, five pixels a module."""
    img = qrcode.make(url, box_size=5, border=1, image_factory=PyPNGImage)

    buffer = BytesIO()
    img.save(buffer)

    return buffer.getvalue()
