"""Validate uploaded bytes before any AI operation. Nothing is persisted here."""
import warnings
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from app.schemas.analysis import ImageInfo


class InvalidImageError(ValueError):
    pass


def inspect_image(data: bytes) -> ImageInfo:
    if not data:
        raise InvalidImageError("Uploaded image is empty")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as image:
                if image.format not in ("JPEG", "PNG"):
                    raise InvalidImageError("Only JPEG and PNG images are supported")
                width, height = image.size
                if width * height > 20_000_000:
                    raise InvalidImageError("Image dimensions exceed 20 million pixels")
                fmt = image.format
                image.verify()
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise InvalidImageError("Invalid, corrupt or oversized image") from exc
    return ImageInfo(width=width, height=height, format=fmt)
