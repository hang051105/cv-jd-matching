"""Professional-trait aliases must describe a person, not an asset or system."""
import re

def _context(text):
    # Context lookup view only: source text and evidence coordinates stay intact.
    return re.sub(r'[*_`]+','',text)

def trait_context_is_safe(text,start,end):
    surface=' '.join(text[start:end].casefold().split())
    before=_context(re.split(r'[.;\n!?]',text[:start])[-1][-100:])
    after=_context(re.split(r'[.;\n!?]',text[end:])[0][:100])
    if surface=='ownership':
        if (re.search(r'(?i)\b(?:stock|share|equity|property|patent|copyright|intellectual property|data)\s+$',before)
                or re.match(r'(?i)\s+(?:rights?|structure|stake|shares?|of\s+(?:stocks?|shares?|property|patents?))\b',after)):
            return False
    if surface in {'thích nghi','chịu áp lực','chịu được áp lực','làm việc dưới áp lực'}:
        if re.search(r'(?i)\b(?:hệ thống|mô hình|thuật toán|thiết bị|systems?|models?|algorithms?|devices?)\s*$',before):
            return False
    return True

def responsibility_alias_is_safe(text,start,end):
    if not trait_context_is_safe(text,start,end):return False
    before=_context(re.split(r'[.;\n!?]',text[:start])[-1][-100:])
    after=_context(re.split(r'[.;\n!?]',text[end:])[0][:100])
    if text.strip(' \t\r\n.,;:').casefold()=='ownership':return True
    return bool(re.search(r'(?i)\b(?:sense of|strong|full|demonstrate|shows?|action and)\s*$',before)
                or re.search(r'(?i)\b(?:take|takes|taking|taken)(?:\s+[\w-]+){0,3}\s+$',before)
                or re.match(r'(?i)\s+of\s+(?:deliverables|tasks|work|projects?|results|outcomes)\b',after)
                or re.search(r'(?i)\b(?:soft skills|kỹ năng mềm)\s*:[^.;\n]*$',before))
