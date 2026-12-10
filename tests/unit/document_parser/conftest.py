"""Synthetic binary fixture factories, executed only when the user runs tests.

No internet, source CVs, pilot labels, filesystem output or downloaded fonts.
"""

from io import BytesIO

import pytest


@pytest.fixture
def parser_pdf_factory():
    import pymupdf as fitz

    def build(pages, *, encrypted=False, scanned=False):
        with fitz.open() as document:
            for items in pages:
                page = document.new_page(width=600, height=800)
                for x, y, text in items:
                    page.insert_text((x, y), text, fontname="helv", fontsize=11)
                if scanned:
                    image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 16, 16), False)
                    image.clear_with(230)
                    page.insert_image(fitz.Rect(30, 200, 300, 500), pixmap=image)
            if encrypted:
                return document.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")
            return document.tobytes()

    return build


@pytest.fixture
def parser_docx_factory():
    from docx import Document

    def build(items):
        document = Document()
        for kind, value in items:
            if kind == "paragraph":
                document.add_paragraph(value)
            elif kind == "table":
                table = document.add_table(rows=len(value), cols=max(map(len, value)))
                for row_index, row in enumerate(value):
                    for column_index, text in enumerate(row):
                        table.cell(row_index, column_index).text = text
            else:
                raise AssertionError("Unknown fixture item")
        output = BytesIO()
        document.save(output)
        return output.getvalue()

    return build


@pytest.fixture
def parser_zero_page_pdf():
    # Minimal valid PDF container with an empty page tree; no PDF is generated now.
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Count 0 /Kids [] >>"]
    output = b"%PDF-1.4\n"
    offsets = [0]
    for number, content in enumerate(objects, 1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode("ascii") + content + b"\nendobj\n"
    xref = len(output)
    output += b"xref\n0 3\n0000000000 65535 f \n"
    for offset in offsets[1:]:
        output += f"{offset:010d} 00000 n \n".encode("ascii")
    output += f"trailer\n<< /Size 3 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii")
    return output
