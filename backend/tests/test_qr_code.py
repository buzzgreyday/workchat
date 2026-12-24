"""
The QR code an issued link is printed as — drawn without Pillow.

Read back with pypng, the library that wrote it, so the test needs nothing the
application does not already install.
"""
import os

import png

from app.helpers.qr_code import get_qr_code


def test_the_qr_code_is_a_png_of_whole_modules():
    data = get_qr_code("https://chat.example.test/?claim=abc")

    width, height, rows, info = png.Reader(bytes=data).read()
    rows = [list(row) for row in rows]

    assert data.startswith(b"\x89PNG\r\n\x1a\n")
    assert width == height
    # Five pixels a module, a one-module border either side: a version-N code is
    # 17 + 4N modules wide, so the side is (17 + 4N + 2) * 5.
    assert width % 5 == 0 and (width // 5 - 2 - 17) % 4 == 0
    assert info["greyscale"] and info["bitdepth"] == 1
    # Black and white both, so something was drawn; the border row is white.
    assert {0, 1} <= {pixel for row in rows for pixel in row}
    assert set(rows[0]) == {1}


async def test_issuing_a_qr_link_answers_with_the_png(client):
    resp = await client.post(
        "/admin/issue-token",
        headers={"X-Admin-Key": os.environ["ADMIN_KEY"]},
        json={"subject": "qr-hire", "company": "Acme", "max_queries": 5, "type": "qr"},
    )

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "image/png"
    assert resp.content.startswith(b"\x89PNG\r\n\x1a\n")
