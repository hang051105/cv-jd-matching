"""Real raster-page OCR smoke, no user data and no DB writes."""
import json
import fitz
from app.services.document_parser.isolated import IsolatedDocumentParser
from app.services.document_parser.quality import assess_reading


def main():
    source=fitz.open();page=source.new_page()
    page.insert_text((40,60),'EXPERIENCE AND SKILLS',fontsize=20)
    page.insert_text((40,100),'Python software engineering, API development and database design.',fontsize=14)
    page.insert_text((40,140),'Three years building reliable backend services for customers.',fontsize=14)
    pix=page.get_pixmap(matrix=fitz.Matrix(2,2))
    scan=fitz.open();scan.new_page().insert_image(page.rect,pixmap=pix)
    parsed=IsolatedDocumentParser(ocr_enabled=True).parse_file(scan.tobytes(garbage=4,deflate=True),document_type='CV',original_filename='smoke.pdf')
    quality=assess_reading(parsed)
    if 'Python' not in parsed.document.canonical_text or parsed.document.parsing_method!='OCR' or quality.status=='INSUFFICIENT':
        raise RuntimeError('Real raster OCR smoke failed')
    print(json.dumps({'status':'ok','languages':'eng+vie','method':parsed.document.parsing_method,'reading_status':quality.status}))


if __name__=='__main__':main()
