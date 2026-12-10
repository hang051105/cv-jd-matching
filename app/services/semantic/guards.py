"""Candidate quality and concept-specificity guards shared by extraction/matching."""
import re
import unicodedata

STOP={'và','hoặc','với','về','trong','của','là','có','các','những','để','cho','the','a','an','and','or','with','of','in','on','for','to','is','are','etc','e.g','i.e'}
GENERIC_TECH={'automation','programming','software testing','automation testing','manual testing',
 'database','data processing','artificial intelligence (ai)','machine learning','deep learning',
 'cloud computing','computer vision','natural language processing (nlp)','web development',
 'automation testing tools','software development','data analysis'}


def meaningful(text):
    value=text.strip(' .,:;()-').casefold()
    if value in {'experience','knowledge','skills','kinh nghiệm','kiến thức','hiểu biết','khả năng','familiarity','requirements','required','tools','frameworks','concepts','processes','basic','good'}:
        return False
    words=re.findall(r'[\w.+#-]+',value)
    return (2<=len(value)<=250 and 1<=len(words)<=24 and
        any(w not in STOP and any(c.isalpha() for c in w) for w in words)
        and not value.startswith(('for both ','for manual tester','for automation tester')))


def equivalent_label(surface,concept,*,translations=False):
    """Automatic normalization must resemble the concept, not just its context.

    Named technologies cannot be inferred from generic prose. For such names,
    require actual name/alias (ignoring harmless formatting), while broad skills
    may use a strong multilingual semantic match.
    """
    if not translations:
        canonical=concept['canonical'].casefold()
        if concept['entity_type']!='TECHNICAL_SKILL' or canonical in GENERIC_TECH:return True
        compact=lambda t:re.sub(r'[^\w+#]+','',unicodedata.normalize('NFC',t).casefold())
        return any(compact(surface)==compact(label) for label in [concept['canonical'],*concept.get('aliases',[])])
    # Preserve literal identifiers. A descriptive Vietnamese phrase may be a
    # translation of any approved skill, not just a hand-maintained whitelist.
    compact=lambda t:re.sub(r'[^\w+#]+','',unicodedata.normalize('NFC',t).casefold())
    value=compact(surface)
    if any(value==compact(label) for label in [concept['canonical'],*concept.get('aliases',[])]):return True
    if concept['entity_type']!='TECHNICAL_SKILL':return True
    # Single ASCII names (including unknown brands/camelCase) cannot become a
    # different technology just because its vector happens to be nearest.
    if surface.isascii() and re.fullmatch(r'[A-Za-z0-9.+#_-]+',surface.strip()):return False
    return len(surface.split())>=2 and not re.search(r'[+#]|[a-z][A-Z]',surface)



def testing_evidence(required,evidence):
    if re.search(r'(?i)\b(?:testing|test cases?|software defects?|bugs?|kiểm thử)\b',required):
        return bool(re.search(r'(?i)\b(?:testing|test cases?|test automation|software defects?|bugs?|kiểm thử|selenium|playwright|cypress|pytest)\b',evidence))
    return True
