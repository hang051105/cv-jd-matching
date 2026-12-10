"""Optional PyMuPDF/Tesseract integration; no runtime install or download."""

import csv
import io
import shutil
import subprocess
from dataclasses import dataclass
from typing import Protocol

from .exceptions import OCRUnavailableError

# Lines whose mean Tesseract word confidence is below this are raster noise
# (decorative shapes, photos), not CV text. Measured on the scanned CV set:
# real text lines score ~90+, decorative noise well below 50.
MIN_LINE_CONFIDENCE = 50.0
TESSERACT_TIMEOUT_SECONDS = 120


class OCRBackend(Protocol):
    def extract_blocks(self, page) -> list[tuple]:
        """Return PyMuPDF-compatible block tuples for this page."""
        ...


def tsv_blocks(tsv: str, scale: float) -> list[tuple]:
    """Convert Tesseract TSV words into PyMuPDF-style text block tuples.

    Tesseract's own word segmentation is kept, so Vietnamese words with stacked
    diacritics keep their spaces ('dữ liệu', not 'dữliệu'). Low-confidence lines
    are dropped as raster noise."""
    words: dict[tuple[int, int], dict[int, list[tuple[float, str, tuple[float, float, float, float]]]]] = {}
    for row in csv.DictReader(io.StringIO(tsv), delimiter='\t', quoting=csv.QUOTE_NONE):
        if row.get('level') != '5' or not (row.get('text') or '').strip():
            continue
        confidence = float(row['conf'])
        if confidence < 0:
            continue
        left, top, width, height = (float(row[k]) for k in ('left', 'top', 'width', 'height'))
        box = (left * scale, top * scale, (left + width) * scale, (top + height) * scale)
        block = (int(row['block_num']), int(row['par_num']))
        words.setdefault(block, {}).setdefault(int(row['line_num']), []).append((confidence, row['text'], box))
    result = []
    for number, key in enumerate(sorted(words)):
        lines, boxes = [], []
        for line_number in sorted(words[key]):
            line = words[key][line_number]
            if sum(c for c, _, _ in line) / len(line) < MIN_LINE_CONFIDENCE:
                continue
            text = ' '.join(t for _, t, _ in line)
            if sum(ch.isalnum() for ch in text) < 2:
                continue
            lines.append(text)
            boxes.extend(b for _, _, b in line)
        if lines:
            x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
            x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
            result.append((x0, y0, x1, y1, '\n'.join(lines) + '\n', number, 0))
    return result


@dataclass(frozen=True)
class PyMuPDFOCRBackend:
    language: str = "eng+vie"
    dpi: int = 300
    tessdata: str | None = None

    def extract_blocks(self, page) -> list[tuple]:
        # Full-page OCR: prefer the Tesseract CLI word output when the binary is
        # installed; MuPDF's own OCR text page merges Vietnamese words.
        executable = shutil.which('tesseract')
        if executable:
            try:
                return self._tesseract_blocks(page, executable)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                pass  # retain the MuPDF OCR path below
        return self._extract_blocks(page, full=True)

    def extract_hybrid_blocks(self, page) -> list[tuple]:
        return self._extract_blocks(page, full=False)

    def _tesseract_blocks(self, page, executable: str) -> list[tuple]:
        image = page.get_pixmap(dpi=self.dpi).tobytes('png')
        command = [executable, 'stdin', 'stdout', '-l', self.language, '--psm', '3',
                   '-c', 'preserve_interword_spaces=1']
        if self.tessdata:
            command += ['--tessdata-dir', self.tessdata]
        completed = subprocess.run(command + ['tsv'], input=image, capture_output=True,
                                   timeout=TESSERACT_TIMEOUT_SECONDS, check=True)
        return tsv_blocks(completed.stdout.decode('utf-8'), 72.0 / self.dpi)

    def _extract_blocks(self, page, *, full: bool) -> list[tuple]:
        try:
            textpage = page.get_textpage_ocr(language=self.language, dpi=self.dpi,
                                              full=full, tessdata=self.tessdata)
            return page.get_text("blocks", textpage=textpage, sort=False)
        except (RuntimeError, OSError) as exc:
            raise OCRUnavailableError("OCR runtime/language data unavailable or OCR failed") from exc
