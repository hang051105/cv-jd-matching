from io import BytesIO
from zipfile import ZipFile

from app.domain.document import ParsingMethod

from .assembly import assemble_document
from .constants import ParserWarning as W
from .exceptions import DocumentParserError, EmptyFileError, InvalidDOCXError, InvalidInputError
from .types import ParsedContent, SourceBlock
from .limits import MAX_UPLOAD_BYTES, MAX_DOCX_ENTRIES, MAX_DOCX_UNCOMPRESSED_BYTES, content_budget
from .exceptions import UploadTooLargeError, DOCXEntryLimitError, DOCXUncompressedLimitError


def parse_docx(data: bytes) -> ParsedContent:
    if not isinstance(data, bytes):
        raise InvalidInputError("DOCX input must be bytes")
    if not data:
        raise EmptyFileError("DOCX upload is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise UploadTooLargeError('File exceeds 10 MiB')
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > MAX_DOCX_ENTRIES:
                raise DOCXEntryLimitError('DOCX exceeds 2000 entries')
            if sum(info.file_size for info in entries) > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise DOCXUncompressedLimitError('DOCX exceeds 50 MiB uncompressed')
            if not {"[Content_Types].xml", "word/document.xml"}.issubset(archive.namelist()):
                raise InvalidDOCXError("ZIP archive is not a Word DOCX package")
            if any(info.flag_bits & 1 for info in archive.infolist()):
                raise InvalidDOCXError("Encrypted DOCX archive is unsupported")
        document = Document(BytesIO(data))
        warnings, texts, blocks = [], [], []
        text_size=0
        seen_cells = set()
        paragraph_count=0
        paragraph_characters=0

        def content(container):
            nonlocal paragraph_count,paragraph_characters
            # python-docx 1.2 iterates paragraphs and tables in XML body/cell order.
            for item in container.iter_inner_content():
                if isinstance(item, Paragraph):
                    text=item.text
                    paragraph_count+=1
                    paragraph_characters+=len(text)
                    content_budget(paragraph_count,paragraph_characters)
                    yield text
                elif isinstance(item, Table):
                    warnings.append(W.DOCX_TABLE_PRESENT.value)
                    for row in item.rows:
                        cells = []
                        for cell in row.cells:
                            # Merged grid positions can reference the same XML cell.
                            if cell._tc in seen_cells:
                                cells.append("")
                                warnings.append(W.DOCX_MERGED_CELLS.value)
                            else:
                                seen_cells.add(cell._tc)
                                cells.append("\n".join(content(cell)))
                        yield "\t".join(cells)

        def append_story(container, origin):
            nonlocal text_size
            if container._element.xpath('.//w:txbxContent'):
                warnings.extend([W.DOCX_TEXTBOX_OMITTED.value, 'DOCX_TEXTBOX_OMITTED:'+origin])
            for text in content(container):
                text_size += len(text)
                content_budget(len(blocks)+1,text_size)
                texts.append(text)
                blocks.append(SourceBlock(text,len(blocks),story=origin))

        append_story(document,'DOCX_BODY:word/document.xml')
        # Read each defined story once. Linked sections share their existing part;
        # absent headers must not be materialized by accessing .part implicitly.
        seen_parts=set()
        seen_text=set()
        for section in document.sections:
            for kind in ('header','first_page_header','even_page_header','footer','first_page_footer','even_page_footer'):
                story=getattr(section,kind)
                if story.is_linked_to_previous:
                    continue
                part=str(story.part.partname).lstrip('/')
                if part in seen_parts:
                    continue
                seen_parts.add(part)
                # Independent section copies can repeat identical header/footer text.
                signature=(kind.split('_')[-1],story._element.xml.encode('utf-8'))
                if signature in seen_text:
                    continue
                seen_text.add(signature)
                append_story(story,'DOCX_'+kind.upper()+':'+part)
        for relation in document.part.rels.values():
            if not relation.is_external and any(term in relation.reltype for term in ('footnotes','endnotes')):
                warnings.append('DOCX_UNSUPPORTED_STORY:'+str(relation.target_part.partname).lstrip('/'))
        return assemble_document("\n".join(texts), blocks, ParsingMethod.DOCX, warnings)
    except DocumentParserError:
        raise
    except Exception as exc:
        raise InvalidDOCXError("Cannot open or extract Word DOCX content") from exc
