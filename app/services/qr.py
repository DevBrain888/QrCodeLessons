from io import BytesIO

import qrcode
from fastapi.responses import Response


def qr_png(url: str) -> Response:
    image = qrcode.make(url)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return Response(buffer.getvalue(), media_type="image/png")
