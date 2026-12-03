import io

from PIL import Image, ImageOps


def prepare_image(raw: bytes, max_side: int = 1600) -> bytes:
    """Fix phone rotation, shrink big photos (faster AI calls) and return JPEG bytes."""
    img = Image.open(io.BytesIO(raw))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((max_side, max_side))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()
