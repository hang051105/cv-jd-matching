from app.domain.document import ParsingMethod

from .assembly import assemble_document
from .canonicalizer import canonicalize_text
from .types import ParsedContent, SourceBlock


def parse_text(raw_jd_text: str) -> ParsedContent:
    from .limits import content_budget
    if isinstance(raw_jd_text,str):
        content_budget(1,len(raw_jd_text))
    canonicalize_text(raw_jd_text)  # Typed validation even for empty/invalid input.
    return assemble_document(raw_jd_text, [SourceBlock(raw_jd_text, 0)], ParsingMethod.TEXT,
                             trim_extractor_newlines=False)
