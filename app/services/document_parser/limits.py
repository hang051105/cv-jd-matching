"""Application limits approved for the thesis demo; bytes use binary MiB."""
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 100
MAX_DOCX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_DOCX_ENTRIES = 2000

# Operational allocation ceilings, independent of extraction/scoring heuristics.
MAX_PAGE_DIMENSION_POINTS = 2880  # 40 inches; checked before text/raster extraction.
MAX_RENDER_PIXELS = 40_000_000
MAX_EMBEDDED_IMAGE_PIXELS = 40_000_000
MAX_DOCUMENT_RENDER_PIXELS = 160_000_000
MAX_SOURCE_BLOCKS = 20_000
MAX_TEXT_CHARACTERS = 2_000_000


def raster_pixels(width, height, dpi):
    from math import ceil, isfinite
    from .exceptions import ParserBudgetError
    if not all(isinstance(n,(int,float)) and not isinstance(n,bool) and isfinite(n) and n > 0 for n in (width,height,dpi)):
        raise ParserBudgetError('Invalid page dimensions or raster resolution')
    if max(width,height) > MAX_PAGE_DIMENSION_POINTS:
        raise ParserBudgetError('Page dimensions exceed parser budget')
    pixels=ceil(width*dpi/72)*ceil(height*dpi/72)
    if pixels > MAX_RENDER_PIXELS:
        raise ParserBudgetError('Page raster exceeds parser pixel budget')
    return pixels


def content_budget(block_count, character_count):
    from .exceptions import ParserBudgetError
    if block_count > MAX_SOURCE_BLOCKS or character_count > MAX_TEXT_CHARACTERS:
        raise ParserBudgetError('Document text or block count exceeds parser budget')
