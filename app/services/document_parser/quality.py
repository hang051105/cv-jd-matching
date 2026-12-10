"""Conservative readability diagnostics, independent of taxonomy and fit score.

This is a versioned safety policy, not a calibrated probability of extraction
accuracy. Never treat successful OCR as proof of correct reading order.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class ReadingQuality:
    status: str
    reasons: tuple[str,...]


def assess_reading(parsed):
    text=parsed.document.canonical_text
    reasons=[]
    letters=sum(c.isalpha() for c in text)
    if 'SIGNIFICANT_RASTER_UNREAD' in parsed.document.warnings:
        reasons.append('SIGNIFICANT_RASTER_UNREAD')
    if not text.strip():reasons.append('EMPTY_TEXT')
    if parsed.pages and letters<40:reasons.append('INSUFFICIENT_READABLE_TEXT')
    if text and text.count('\ufffd')/len(text)>.03:reasons.append('EXCESSIVE_REPLACEMENT_CHARACTERS')
    for page in parsed.pages:
        chosen=page.ocr_text if page.parsing_method=='OCR' else page.native_text
        if page.has_images and sum(c.isalpha() for c in (chosen or ''))<20:
            reasons.append('UNREADABLE_IMAGE_PAGE')
    if reasons:return ReadingQuality('INSUFFICIENT',tuple(dict.fromkeys(reasons)))
    warnings=tuple(parsed.document.warnings)
    return ReadingQuality('WARNING' if warnings else 'READABLE',warnings)
