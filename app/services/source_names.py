"""Typed source-name references: literal identity without a fabricated taxonomy ID."""
import re,unicodedata
from dataclasses import dataclass

POLICY='TYPED_SOURCE_LITERAL_V1'
HEAD=re.compile(r'(?i)\b(?P<kind>programming languages?|ngôn ngữ lập trình|frameworks?|libraries|thư viện|databases?|hệ quản trị cơ sở dữ liệu|test tools?|công cụ kiểm thử|tools?|công cụ)\s*(?::|：|\bnhư\b|\bsuch as\b|\bincluding\b|\blike\b)\s*')
STOP=set('three two one four five six seven eight nine ten good strong excellent similar related equivalent experience knowledge skills language languages framework frameworks tool tools database databases programming and or using with required preferred analysis design testing test'.split())
@dataclass(frozen=True)
class Name:
    start:int
    end:int
    key:str
    namespace:str

def identity(text):return unicodedata.normalize('NFKC',text).casefold().strip()
def reserved_names(concepts):
    return {identity(v) for c in concepts.values() for v in [c['canonical'],*c.get('aliases',[])] if isinstance(v,str)}


def compound_names(text):
    """Keep a typed, capitalized full name; this is NOT literal scoring proof.

    Recognition of its known prefix cannot establish the identity of the
    compound. Ordinary list heads and grammatical tails are excluded.
    """
    out=[]
    for head in HEAD.finditer(text):
        stop=re.search(r'[;\n]|\.(?=\s|$)',text[head.end():])
        end=head.end()+stop.start() if stop else len(text)
        for part in re.finditer(r'[^,/;]+',text[head.end():end]):
            a=head.end()+part.start();b=head.end()+part.end()
            # Conjunctions are boundaries between objects, never name tokens.
            for item in re.finditer(r'(?<!\w)(?:(?!\b(?:and|or|và|hoặc)\b)[A-Z][A-Za-z0-9.+#_-]*)(?:[ \t]+(?!(?:and|or|và|hoặc)\b)[A-Z][A-Za-z0-9.+#_-]*){1,4}(?!\w)',text[a:b]):
                left,right=a+item.start(),a+item.end()
                label=text[left:right]
                if any(identity(w) in STOP or identity(w) in {'scripts','applications','services'} for w in label.split()):continue
                out.append((left,right))
    return out

def names(text):
    out=[]
    for head in HEAD.finditer(text):
        end=len(text);stop=re.search(r'[;\n]|\.(?=\s|$)',text[head.end():])
        if stop:end=head.end()+stop.start()
        body=text[head.end():end]
        tail=re.search(r'(?i)\s+(?:is (?:a plus|preferred|an advantage)|là (?:một )?(?:lợi thế|điểm cộng))\s*$',body)
        if tail:end=head.end()+tail.start()
        cuts=list(re.finditer(r',|\s+\b(?:and|or|và|hoặc)\b\s+|\s*/\s*',text[head.end():end],re.I))
        for a,b in zip([head.end(),*[head.end()+m.end() for m in cuts]],[*[head.end()+m.start() for m in cuts],end]):
            a+=len(text[a:b])-len(text[a:b].lstrip());b=a+len(text[a:b].rstrip(' .'))
            name=text[a:b]
            if (len(name)<4 or identity(name) in STOP or not re.fullmatch(r'[A-Z][A-Za-z0-9.+#_-]*',name)):continue
            # An opaque new identifier needs distinctive spelling. Ordinary
            # capitalized adjectives/nouns remain unresolved rather than auto-typed.
            if not (any(c.islower() for c in name) and any(c.isupper() for c in name[1:]) or any(c.isdigit() or c in '.+#_' for c in name)):continue
            kind=head['kind'].casefold()
            ns='LANGUAGE' if 'language' in kind or 'ngôn ngữ' in kind else 'FRAMEWORK' if 'framework' in kind else 'DATABASE' if 'database' in kind or 'cơ sở' in kind else 'LIBRARY' if kind in ('libraries','thư viện') else 'TEST_TOOL' if 'test' in kind or 'kiểm thử' in kind else 'TOOL'
            out.append(Name(a,b,identity(name),ns))
    return out

def atom_proof(value,atom):
    if (atom.category!='technical' or atom.unsupported_scope or atom.selected_concept_id or atom.numeric_constraint
            or atom.experience_constraint or atom.skill_duration or atom.qualifier!='NORMAL' or len(atom.mention_ids)!=1):return None
    m=next((m for m in value.mentions if m.id==atom.mention_ids[0]),None)
    if m is None or m.entity_type!='TECHNICAL_SKILL' or m.concept_id is not None or m.normalization_method!='UNRESOLVED':return None
    if m.detection_metadata.get('source_literal_policy')!=POLICY:return None
    for c in value.requirement_clauses:
        def leaf(n):return [n.atom_id] if n.type=='ATOM' else [i for child in n.children for i in leaf(child)]
        if c.requiredness not in ('REQUIRED','PREFERRED') or atom.id not in leaf(c.expression):continue
        from app.services.source_quantities import DURATION
        if any(DURATION.search(ev.text) for ev in c.evidence):continue
        for ev in c.evidence:
            for n in names(ev.text):
                if (m.evidence.start,m.evidence.end)==(ev.start+n.start,ev.start+n.end) and ev.text[n.start:n.end]==m.surface and m.detection_metadata.get('source_literal_namespace')==n.namespace:return n
    return None
