from dataclasses import replace

from app.domain.document import ParsingMethod

from .assembly import assemble_document
from .constants import ParserWarning as W
from .exceptions import DocumentParserError, EmptyFileError, EmptyPDFError, EncryptedPDFError, InvalidInputError, InvalidPDFError
from .ocr import OCRBackend
from .reading_order import order_page_blocks
from .types import PageMetadata, ParsedContent, SourceBlock
from .limits import (MAX_PDF_PAGES, MAX_UPLOAD_BYTES, MAX_EMBEDDED_IMAGE_PIXELS,
    MAX_DOCUMENT_RENDER_PIXELS, raster_pixels, content_budget)
from .exceptions import PDFPageLimitError, UploadTooLargeError, ParserBudgetError


def has_pdf_signature(data: bytes) -> bool:
    # Allow a BOM/leading whitespace but do not mistake another format for PDF.
    return data[:1024].lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"%PDF-")


def _text_blocks(native: list[tuple], page_number: int) -> list[SourceBlock]:
    result = []
    for index, block in enumerate(native):
        if len(block) < 7:
            raise InvalidPDFError("Unexpected PDF block structure")
        if block[6] != 0:  # Images are not text evidence.
            continue
        if not isinstance(block[4], str):
            raise InvalidPDFError("PDF text block is not Unicode text")
        result.append(SourceBlock(block[4], index, page_number, tuple(float(n) for n in block[:4])))
    return result


def _character_count(blocks: list[SourceBlock]) -> int:
    return sum(sum(not char.isspace() for char in block.text) for block in blocks)


def _supplement_native(native: list[SourceBlock], ocr: list[SourceBlock]) -> list[SourceBlock]:
    """Keep OCR text only in regions without a readable native text block."""
    import pymupdf as fitz

    boxes = [fitz.Rect(block.bbox) for block in native if any(c.isalnum() for c in block.text)]
    first_index = max(block.source_index for block in native) + 1
    return [
        replace(block, source_index=first_index + index)
        for index, block in enumerate(ocr)
        if any(c.isalnum() for c in block.text)
        and not any((fitz.Rect(block.bbox) & box).get_area() > 0 for box in boxes)
    ]


class PDFParser:
    def __init__(self, *, ocr_backend: OCRBackend | None = None, min_text_characters: int = 20):
        if isinstance(min_text_characters, bool) or not isinstance(min_text_characters, int) or min_text_characters < 0:
            raise InvalidInputError("min_text_characters must be a nonnegative integer")
        self.ocr_backend = ocr_backend
        self.min_text_characters = min_text_characters

    def parse(self, data: bytes) -> ParsedContent:
        if not isinstance(data, bytes):
            raise InvalidInputError("PDF input must be bytes")
        if not data:
            raise EmptyFileError("PDF upload is empty")
        if len(data) > MAX_UPLOAD_BYTES:
            raise UploadTooLargeError('File exceeds 10 MiB')
        if not has_pdf_signature(data):
            raise InvalidPDFError("PDF signature is missing")
        import pymupdf as fitz

        try:
            with fitz.open(stream=data, filetype="pdf") as pdf:
                if not pdf.is_pdf:
                    raise InvalidPDFError("Input is not a PDF document")
                if pdf.needs_pass or pdf.is_encrypted:
                    raise EncryptedPDFError("Password-protected PDF must be supplied unlocked")
                if pdf.page_count == 0:
                    raise EmptyPDFError("PDF has no pages")
                if pdf.page_count > MAX_PDF_PAGES:
                    raise PDFPageLimitError('PDF exceeds 100 pages')
                warnings, raw_pages, ordered_blocks, metadata = [], [], [], []
                if pdf.is_repaired:
                    warnings.append(W.PDF_REPAIRED.value)
                used_ocr = False
                render_total = 0
                text_total = 0
                for index in range(pdf.page_count):
                    page = pdf.load_page(index)
                    page_number = index + 1
                    # Geometry and image metadata are inspected before extraction/OCR.
                    raster_pixels(float(page.rect.width),float(page.rect.height),72)
                    images=page.get_image_info()
                    significant_raster=False
                    page_area=float(page.rect.width*page.rect.height)
                    for image in images:
                        if image['width']*image['height'] > MAX_EMBEDDED_IMAGE_PIXELS:
                            raise ParserBudgetError('Embedded image exceeds parser pixel budget')
                        bbox=fitz.Rect(image['bbox']) & page.rect
                        if bbox.get_area()/page_area >= .2 and image['width']>=200 and image['height']>=100:
                            significant_raster=True
                    native = _text_blocks(page.get_text("blocks", sort=False), page_number)
                    text_total += sum(len(block.text) for block in native)
                    content_budget(len(ordered_blocks)+len(native),text_total)
                    native_text = "".join(block.text for block in native)
                    chosen = native
                    ocr_text = None
                    page_warnings = []
                    method = ParsingMethod.PDF_LAYOUT
                    count = _character_count(native)
                    has_images = bool(images)
                    if count == 0:
                        page_warnings.append(W.EMPTY_PAGE.value)
                    if count < self.min_text_characters:
                        page_warnings.append(W.LOW_TEXT_DENSITY.value)
                    suspected_scan = significant_raster or count == 0 or (has_images and count < self.min_text_characters)
                    if significant_raster and count >= self.min_text_characters:
                        page_warnings.append(W.HYBRID_RASTER_CONTENT.value)
                    recovered = False
                    raster_inspected = False
                    if suspected_scan:
                        page_warnings.append(W.POSSIBLE_SCANNED_PDF.value)
                        if self.ocr_backend is None:
                            page_warnings.append(W.OCR_NOT_CONFIGURED.value)
                        else:
                            # Reject raster work before invoking any backend allocation.
                            render_total += raster_pixels(float(page.rect.width),float(page.rect.height),getattr(self.ocr_backend,'dpi',300))
                            if render_total > MAX_DOCUMENT_RENDER_PIXELS:
                                raise ParserBudgetError('Document OCR exceeds raster budget')
                            try:
                                hybrid = significant_raster and count >= max(1, self.min_text_characters)
                                partial_ocr = getattr(self.ocr_backend, 'extract_hybrid_blocks', None) if hybrid else None
                                extract = partial_ocr or self.ocr_backend.extract_blocks
                                ocr = _text_blocks(extract(page), page_number)
                                content_budget(len(ordered_blocks)+len(ocr),text_total+sum(len(block.text) for block in ocr))
                                if hybrid:
                                    extra = _supplement_native(native, ocr)
                                    chosen = native + extra
                                    recovered = bool(extra)
                                    # A sparse native header still needs raster text.
                                    body_height = max(b.bbox[3] for b in native) - min(b.bbox[1] for b in native)
                                    raster_inspected = partial_ocr is not None and body_height >= page.rect.height / 2
                                elif _character_count(ocr) > count:
                                    recovered = True
                                    chosen = ocr
                                if recovered:
                                    ocr_text = "".join(block.text for block in chosen)
                                    method = ParsingMethod.OCR
                                    used_ocr = True
                                    page_warnings.append(W.OCR_APPLIED.value)
                                else:
                                    ocr_text = "".join(block.text for block in ocr)
                                    page_warnings.append(W.OCR_NO_IMPROVEMENT.value)
                            except ParserBudgetError:
                                raise
                            except Exception:
                                # Native content is retained on optional OCR failure.
                                page_warnings.append(W.OCR_UNAVAILABLE.value)
                    if recovered:
                        text_total += sum(len(block.text) for block in chosen)-sum(len(block.text) for block in native)
                        content_budget(len(ordered_blocks)+len(chosen),text_total)
                    if significant_raster and not (recovered or raster_inspected):
                        page_warnings.append(W.SIGNIFICANT_RASTER_UNREAD.value)
                    order = order_page_blocks(chosen, float(page.rect.width))
                    page_warnings.extend(order.warnings)
                    if page.rotation:
                        page_warnings.append(W.LAYOUT_UNCERTAIN.value)
                    warnings.extend(page_warnings)
                    # Raw order remains engine/native order, not geometry-sorted order.
                    raw_pages.append("".join(block.text for block in chosen))
                    ordered_blocks.extend(order.blocks)
                    metadata.append(PageMetadata(page_number, float(page.rect.width), float(page.rect.height),
                                    order.column_count, method, tuple(dict.fromkeys(page_warnings)), native_text, ocr_text,has_images))
                return assemble_document("\f".join(raw_pages), ordered_blocks,
                                         ParsingMethod.OCR if used_ocr else ParsingMethod.PDF_LAYOUT,
                                         warnings, pages=tuple(metadata))
        except DocumentParserError:
            raise
        except Exception as exc:
            raise InvalidPDFError("Cannot open or extract PDF content") from exc
