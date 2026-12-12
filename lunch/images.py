from io import BytesIO

from PIL import Image

from core.images import MAX_PIXELS, normalize_photo, render_jpeg


PHOTO_MAX_EDGE = 2048
PHOTO_MAX_BYTES = 600_000
THUMBNAIL_MAX_EDGE = 96
JPEG_STRUCTURE_KEYS = {"jfif", "jfif_version", "jfif_unit", "jfif_density"}


def normalize_dish_photo(upload):
    _, photo = normalize_photo(upload, max_edge=PHOTO_MAX_EDGE, max_bytes=PHOTO_MAX_BYTES)
    return photo


def dish_photo_variant(photo, *, thumbnail):
    with Image.open(BytesIO(photo), formats=("JPEG",)) as image:
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("The stored dish photo exceeds the pixel limit")
        if thumbnail:
            return render_jpeg(image, max_edge=THUMBNAIL_MAX_EDGE)
        # Previously normalized images that already fit can be served without another JPEG encoding.
        if (
            max(image.size) <= PHOTO_MAX_EDGE
            and len(photo) <= PHOTO_MAX_BYTES
            and image.mode == "RGB"
            and not image.getexif()
            and image.info.keys() <= JPEG_STRUCTURE_KEYS
        ):
            return photo
        return render_jpeg(image, max_edge=PHOTO_MAX_EDGE, max_bytes=PHOTO_MAX_BYTES)
