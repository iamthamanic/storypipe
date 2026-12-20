"""Optional offline asset authoring. Never loaded by episode production."""
from importlib import import_module

from .errors import StoryPipeError


def trace(image, **options):
    """Trace PIL pixels with the caller's explicit palette and curve settings."""
    try:
        provider = import_module("vtracer")
    except ModuleNotFoundError as exc:
        if exc.name != "vtracer":
            raise
        raise StoryPipeError("MISSING_PROVIDER", "Install vtracer==1.0.0 for offline tracing") from exc
    rgba = image.convert("RGBA")
    return provider.Config(**options).convert_pixels(rgba.tobytes(), *rgba.size)
