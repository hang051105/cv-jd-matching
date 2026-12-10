from app.domain.document import DocumentBlock, DocumentSection, ParsedDocument, ParsingMethod

from .canonicalizer import canonicalize_text, has_removed_controls
from .constants import ParserWarning
from .types import BlockLayout, ParsedContent, PageMetadata, SourceBlock


def assemble_document(raw_text: str, source_blocks: list[SourceBlock], method: ParsingMethod,
                      warnings: list[str] | None = None, *, pages: tuple[PageMetadata, ...] = (),
                      trim_extractor_newlines: bool = True) -> ParsedContent:
    """Build all offsets only after normalization and final block ordering."""
    from .limits import content_budget
    content_budget(len(source_blocks),len(raw_text))
    warning_codes = list(warnings or [])
    blocks, layout, chunks = [], [], []
    offset = 0
    for source in source_blocks:
        text = canonicalize_text(source.text)
        if has_removed_controls(source.text):
            warning_codes.append(ParserWarning.CONTROL_CHARACTERS_REMOVED.value)
        if trim_extractor_newlines:
            text = text.strip("\n")
        if not text.strip():
            continue
        if chunks:
            chunks.append("\n\n")
            offset += 2
        block_id = f"block-{len(blocks) + 1:04d}"
        blocks.append(DocumentBlock(id=block_id, text=text, start=offset, end=offset + len(text),
                                    page=source.page, section=source.story or "Document", column=source.column))
        layout.append(BlockLayout(block_id, source.page, source.bbox, source.source_index, len(layout), source.story))
        chunks.append(text)
        offset += len(text)
    canonical = "".join(chunks)
    sections = []
    if canonical:
        sections.append(DocumentSection(id="section-0001", name="Document", text=canonical,
                                        start=0, end=len(canonical), block_ids=[block.id for block in blocks]))
    else:
        warning_codes.append(ParserWarning.EMPTY_TEXT.value)
    parsed = ParsedDocument(raw_text=raw_text, canonical_text=canonical, blocks=blocks, sections=sections,
                            parsing_method=method, warnings=list(dict.fromkeys(warning_codes)))
    return ParsedContent(parsed, tuple(layout), pages)
