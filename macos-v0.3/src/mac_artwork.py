"""Pixel budget for square thumbnails displayed in the macOS workspace."""
from music_tags import resize_image

# The largest fixed artwork slot is 192 points. A 2× image stays ready when
# AppKit moves an existing window from a standard screen onto a Retina screen.
RETINA_COVER_EDGE = 384


def fallback_preview(native_png, edge, ffmpeg):
    """Give the optional Tk view its own layout-sized raster."""
    return resize_image(native_png, edge, ffmpeg, thumbnail=True) if native_png and edge else None
