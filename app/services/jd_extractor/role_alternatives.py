"""Source-declared title alternatives; never infer equivalence of the branches."""
import re
from app.services.taxonomy_normalization import normalize_taxonomy_text as norm


def expanded_alternatives(text, canonical, aliases):
    def resolve(surface):
        key = ('ROLE', norm(surface))
        concept = canonical.get(key) or aliases.get(key)
        if concept:
            return concept
        # These are role-family ellipses only inside an explicit position
        # field. Outside it Frontend/Backend retain their technology meaning.
        if re.fullmatch(r'(?i)(?:front[ -]?end|back[ -]?end|full[ -]?stack)', surface):
            key = ('ROLE', norm(surface + ' Developer'))
            return canonical.get(key) or aliases.get(key)
        return None
    for match in re.finditer(r'(?i)\b(?:vai trò|vị trí|roles?|positions?)\s+(?P<head>[^();\n]+?)\s*\((?:hoặc|or)\s+(?P<body>[^()]+)\)', text):
        spans = [(match.start('head'), match.start('head')+len(match['head'].rstrip()))]
        for part in re.finditer(r'[^+/]+?(?=\s+(?:and|or|và|hoặc)\s+|[+/]|$)', match['body'], re.I):
            a, b = part.span()
            a += len(part.group())-len(part.group().lstrip())
            b = a+len(match['body'][a:b].rstrip())
            # A conjunction is a separator, not a part of the next title.
            prefix = re.match(r'(?i)(?:and|or|và|hoặc)\s+', match['body'][a:b])
            if prefix:a += prefix.end()
            spans.append((match.start('body')+a, match.start('body')+b))
        parts = [(a,b,resolve(text[a:b])) for a,b in spans]
        if len(parts)>1 and all(concept for _,_,concept in parts):
            yield match.start('head'), match.end(), parts
