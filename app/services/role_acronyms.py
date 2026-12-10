"""Source-proven role initials/qualifiers, using only a pinned taxonomy.

Names are never installed as global aliases. Shared qualifiers keep source
anchors plus the head's evidence, rather than erasing seniority or specialty.
"""
import re
from dataclasses import dataclass
from app.services.source_candidates import acronym_matches
from app.services.taxonomy_normalization import normalize_taxonomy_text
from app.services.jd_extractor.constraints import duration_matches

QUAL=r'(?:senior|junior|lead|principal|staff|associate|chief)'
QUALIFIED=re.compile(rf'\b(?P<mods>{QUAL}(?:\s*/\s*{QUAL})*)\s+(?P<head>[A-Z]{{2,8}})\b',re.I)


@dataclass(frozen=True)
class RoleExpansion:
    start:int
    end:int
    concept:dict
    head_start:int
    head_end:int
    scope_start:int
    scope_end:int

    def proof(self,text,offset=0):
        return {'role_expansion_policy':'SCOPED_ROLE_INITIALS_V1',
                'source_role_head':text[self.head_start:self.head_end],
                'head_start':offset+self.head_start,'head_end':offset+self.head_end,
                'scope_start':offset+self.scope_start,'scope_end':offset+self.scope_end,
                'scope_text':text[self.scope_start:self.scope_end]}


def _role_scope(text,start,header):
    if header:return True
    prefix=text[:start]
    if re.search(r'(?i)\b(?:vai trò|vị trí|chức danh|roles?|positions?|as)\s*:?\s*(?:an?\s+)?$',prefix):return True
    durations=list(duration_matches(prefix))
    if not durations:return False
    last=durations[-1]
    bridge=prefix[last.end():]
    return bool(re.fullmatch(r'(?i)\s*(?:(?:of\s+)?(?:professional\s+)?experience\s*|kinh nghiệm\s*)?(?:as\s+)?',bridge))


def scoped_role_expansions(text,canonical,*,role_header=False):
    roles={c['concept_id']:c for (kind,_),c in canonical.items() if kind=='ROLE'}
    def base(head):
        matches=[c for c in roles.values() if acronym_matches(head,c['canonical'])]
        return matches[0] if len(matches)==1 else None
    result=[];covered=[]
    for match in QUALIFIED.finditer(text):
        head=match['head']
        if not head.isupper() or not _role_scope(text,match.start(),role_header):continue
        owner=base(head)
        if owner is None:continue
        modifiers=list(re.finditer(QUAL,match['mods'],re.I));expanded=[]
        for i,mod in enumerate(modifiers):
            concept=canonical.get(('ROLE',normalize_taxonomy_text(mod.group()+' '+owner['canonical'])))
            if concept is None:break
            a=match.start('mods')+mod.start()
            b=match.end() if i==len(modifiers)-1 else match.start('mods')+mod.end()
            expanded.append(RoleExpansion(a,b,concept,*match.span('head'),*match.span()))
        else:
            result.extend(expanded);covered.append(match.span())
    for match in re.finditer(r'(?<!\w)[A-Z]{2,8}(?!\w)',text):
        if any(a<=match.start()<b for a,b in covered):continue
        if not _role_scope(text,match.start(),role_header):continue
        if re.match(r'(?i)\s+(?:degree|diploma|bằng|chứng chỉ)\b',text[match.end():]):continue
        owner=base(match.group())
        if owner:result.append(RoleExpansion(*match.span(),owner,*match.span(),*match.span()))
    return result


def role_header_keys(canonical,blocked=()):
    """Unique role initials help structural header detection only, never lookup."""
    proposed={}
    roles={c['concept_id']:c for (kind,_),c in canonical.items() if kind=='ROLE'}
    for c in roles.values():
        short=''.join(w[0] for w in re.findall(r'[^\W\d_]+',c['canonical'])).upper()
        if 2<=len(short)<=8:proposed.setdefault(short,[]).append(c)
    keys=set()
    for short,owners in proposed.items():
        if len(owners)!=1 or normalize_taxonomy_text(short) in blocked:continue
        keys.add(normalize_taxonomy_text(short))
        for qualifier in ['Senior','Junior','Lead','Principal','Staff','Associate','Chief']:
            if ('ROLE',normalize_taxonomy_text(qualifier+' '+owners[0]['canonical'])) in canonical:
                keys.add(normalize_taxonomy_text(qualifier+' '+short))
    return keys
