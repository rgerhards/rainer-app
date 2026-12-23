from io import BytesIO

from django import forms
from PIL import Image, ImageOps, UnidentifiedImageError


MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 50_000_000
FORMATS = ("JPEG", "PNG", "WEBP")
ACCEPT = "image/jpeg,image/png,image/webp"


def render_jpeg(image, *, max_edge, max_bytes=None, qualities=(88, 82, 75)):
    """Render a correctly oriented, metadata-free JPEG within the requested limits."""
    oriented = ImageOps.exif_transpose(image)
    oriented.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    if "A" in oriented.getbands() or "transparency" in oriented.info:
        transparent = oriented.convert("RGBA")
        rgb = Image.new("RGB", oriented.size, "white")
        rgb.paste(transparent, mask=transparent.getchannel("A"))
    else:
        rgb = oriented.convert("RGB")
    rgb.info.clear()

    while True:
        for quality in qualities:
            output = BytesIO()
            rgb.save(output, format="JPEG", quality=quality, optimize=True)
            if max_bytes is None or output.tell() <= max_bytes:
                return output.getvalue()
        if rgb.size == (1, 1):
            raise ValueError("The JPEG size limit is too small")
        rgb.thumbnail(
            (max(1, rgb.width * 4 // 5), max(1, rgb.height * 4 // 5)),
            Image.Resampling.LANCZOS,
        )


def normalize_photo(uploaded, *, max_edge=2400, max_bytes=None, qualities=(88, 82, 75)):
    """Return original bytes and a resized JPEG without image metadata."""
    if uploaded.size > MAX_UPLOAD_BYTES:
        raise forms.ValidationError("Das Bild darf höchstens 12 MB groß sein.")
    original = uploaded.read(MAX_UPLOAD_BYTES + 1)
    if len(original) > MAX_UPLOAD_BYTES:
        raise forms.ValidationError("Das Bild darf höchstens 12 MB groß sein.")
    try:
        with Image.open(BytesIO(original), formats=FORMATS) as image:
            if image.width * image.height > MAX_PIXELS:
                raise forms.ValidationError("Das Bild darf höchstens 50 Megapixel haben.")
            if getattr(image, "is_animated", False):
                raise forms.ValidationError("Bitte wähle ein einzelnes Bild ohne Animation.")

            return original, render_jpeg(image, max_edge=max_edge, max_bytes=max_bytes, qualities=qualities)
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
        raise forms.ValidationError("Bitte wähle eine lesbare JPEG-, PNG- oder WebP-Datei.") from error
