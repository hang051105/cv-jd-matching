"""Order-independent mention arbitration; lexical context is collected separately."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Candidate:
    start: int
    end: int
    kind: str | None
    concept: dict | None
    method: object
    reason: str
    priority: int
    owns_span: bool = False

    @property
    def row(self):
        return self.start, self.end, self.kind, self.concept, self.method


PRIORITIES = {'TAXONOMY_ACRONYM': 25, 'SOURCE_STRUCTURE': 55, 'CERTIFICATE_OWNER': 10, 'ROLE_ALTERNATIVE': 15, 'CAPABILITY_OWNER': 20,
    'SPECIAL_TOKEN': 30, 'TAXONOMY': 40, 'SOFT_SKILL_PATTERN': 45, 'TYPED_CONTEXT': 50, 'UNKNOWN_CUE': 60,
    'RULE_PATTERN': 57, 'DOTTED_NAME': 65, 'KNOWN_LIST': 55, 'TYPED_SECTION': 75, 'FALLBACK': 90}

def candidate_priority(reason,surface):
    if reason=='TOOL_CLASS_OBJECT_CONTEXT':return 95
    # A directly cued single identifier is more specific than a broader unknown
    # list item. A cued coordination must still be split into its named members.
    if reason=='UNKNOWN_CUE' and re.fullmatch(r'[\w.+#-]+',surface):return 52
    return PRIORITIES.get(reason,55)


def _ability_owner(text, start):
    """A coordinated action inherits its explicit ability cue within one sentence."""
    cue=r'(?i)\b(?:có\s+khả\s+năng|khả\s+năng|ability\s+to|able\s+to)\s*'
    prefix=text[:start]
    if re.search(cue+'$',prefix):return True
    heads=list(re.finditer(cue,prefix))
    if not heads:return False
    body=prefix[heads[-1].end():]
    return (not re.search(r'[;\n]|\.(?=\s)',body)
        and bool(re.search(r'(?i)\b(?:or|hoặc|hay)\s*$',body)))


def resolve(candidates, *, text=''):
    """Prefer explicit owners, then authoritative names and the longest span.

    True same-span/type collisions coalesce provenance. A taxonomy cross-type
    ambiguity is retained rather than resolved by incidental collection order.
    """
    ordered = sorted(candidates, key=lambda c: (c.priority, -(c.end-c.start), c.start,
        c.end, c.kind, (c.concept or {}).get('concept_id', ''), c.reason))
    chosen = []
    recognition_arguments = set()
    named_arguments = set()
    interaction_arguments = set()
    for candidate in ordered:
        overlaps = [c for c in chosen if candidate.start < c.end and c.start < candidate.end]
        if not overlaps:
            chosen.append(candidate)
        elif candidate.kind=='TECHNICAL_SKILL' and candidate.concept and all(
                c.reason=='SOURCE_COMPOUND_NAME_OWNER' and c.start<=candidate.start
                and candidate.end<=c.end for c in overlaps):
            chosen.append(candidate)
            named_arguments.add((candidate.start,candidate.end,candidate.kind))
        elif candidate.kind in ('TECHNICAL_SKILL','SOFT_SKILL') and candidate.concept and all(
                c.reason in ('SOURCE_PREDICATE','SOURCE_ACTION_OWNER') and c.owns_span
                and c.start<=candidate.start and candidate.end<=c.end
                and (c.start,c.end)!=(candidate.start,candidate.end) for c in overlaps):
            # A known argument stays discoverable with its original identity;
            # only the enclosing action is an independent scoring criterion.
            chosen.append(candidate)
            recognition_arguments.add((candidate.start,candidate.end,candidate.kind))
        elif candidate.kind=='TECHNICAL_SKILL' and candidate.concept and all(
                c.reason=='INTERACTION_RECIPIENT' and c.start<=candidate.start and candidate.end<=c.end for c in overlaps):
            chosen.append(candidate);interaction_arguments.add((candidate.start,candidate.end,candidate.kind))
        elif candidate.kind=='TECHNICAL_SKILL' and candidate.concept and all(
                c.kind=='CAPABILITY' and c.owns_span and c.start<=candidate.start
                and candidate.end<=c.end and (c.start,c.end)!=(candidate.start,candidate.end)
                and (len({(arg.start,arg.end) for arg in candidates
                    if arg.kind=='TECHNICAL_SKILL' and arg.concept
                    and c.start<=arg.start and arg.end<=c.end})>1
                    or _ability_owner(text,c.start))
                for c in overlaps):
            # A source predicate and its explicitly named arguments are not
            # competing labels. Preserve both evidence spans; never expand
            # this exception to role/degree/certificate lexical collisions.
            chosen.append(candidate)
            if all(len({(arg.start,arg.end) for arg in candidates
                    if arg.kind=='TECHNICAL_SKILL' and arg.concept
                    and c.start<=arg.start and arg.end<=c.end})==1 for c in overlaps):
                recognition_arguments.add((candidate.start,candidate.end,candidate.kind))
        elif all(c.start == candidate.start and c.end == candidate.end and c.kind != candidate.kind
                 and c.reason == candidate.reason == 'TAXONOMY' and c.concept is None
                 and candidate.concept is None for c in overlaps):
            chosen.append(candidate)
    output = []
    for candidate in sorted(chosen, key=lambda c:(c.start,c.end,c.kind)):
        supporting = sorted({c.reason for c in candidates if (c.start,c.end,c.kind)==
            (candidate.start,candidate.end,candidate.kind) and
            (c.concept or {}).get('concept_id') == (candidate.concept or {}).get('concept_id')})
        if (candidate.start,candidate.end,candidate.kind) in recognition_arguments:
            supporting.append('CAPABILITY_ARGUMENT')
        if (candidate.start,candidate.end,candidate.kind) in named_arguments:
            supporting.append('NAMED_OBJECT_CONTEXT_ARGUMENT')
        if (candidate.start,candidate.end,candidate.kind) in interaction_arguments:
            supporting.append('INTERACTION_CONTEXT_ARGUMENT')
        output.append((candidate, supporting))
    return output
