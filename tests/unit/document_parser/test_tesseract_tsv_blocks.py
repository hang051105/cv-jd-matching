"""Direct Tesseract TSV → block tuples (13/11/2026 OCR repair)."""
from app.services.document_parser.ocr import tsv_blocks

HEADER = 'level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'


def row(block, line, word, left, conf, text):
    return f'5\t1\t{block}\t1\t{line}\t{word}\t{left}\t100\t50\t20\t{conf}\t{text}\n'


def test_words_keep_tesseract_spacing_and_lines():
    tsv = HEADER + row(1, 1, 1, 0, 95, 'dữ') + row(1, 1, 2, 60, 94, 'liệu') + row(1, 2, 1, 0, 96, 'Python')
    (block,) = tsv_blocks(tsv, 0.24)
    assert block[4] == 'dữ liệu\nPython\n'
    assert block[6] == 0 and block[0] == 0 and block[2] == 110 * 0.24


def test_low_confidence_noise_lines_are_dropped():
    tsv = HEADER + row(1, 1, 1, 0, 20, 'GPT') + row(1, 1, 2, 60, 15, 'TU') + row(2, 1, 1, 0, 93, 'HỌC VẤN')
    blocks = tsv_blocks(tsv, 1.0)
    assert [b[4] for b in blocks] == ['HỌC VẤN\n']
