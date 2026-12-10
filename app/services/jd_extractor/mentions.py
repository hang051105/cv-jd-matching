"""Offset-preserving cache scan with entity-type context guards."""
import copy
import re

from app.domain.document import ParsedDocument
from app.domain.entity import EntityMention, EntityType, NormalizationMethod
from app.services.taxonomy_service import TaxonomyService, normalize_term
from app.services.taxonomy_normalization import normalize_taxonomy_text, normalized_spans, contextual_alias_is_safe, contextual_concept, CONTEXTUAL_ALIAS_KEYS

from .open_world import slots, PRACTICAL
from .cues import UNKNOWN_CUE, FALLBACK, PREP, ASCII_STOP, LEAD_IN, ASCII_NAME
from .candidates import Candidate, PRIORITIES, candidate_priority, resolve, _ability_owner
from .structure import ClauseSpan, NON_ACTIVE_SECTIONS, evidence, stable_id

LEXICAL_SLASH = re.compile(r'(?<!\w)(?:CI/CD|TCP/IP|I/O|(?:Oracle\s+)?PL[-/]SQL|A/B testing|SAP S/4HANA|Google Cloud Pub/Sub)(?!\w)', re.I)
TEST_NAME = re.compile(r'(?<!\w)(?:IELTS|TOEIC|TOEFL)(?!\w)', re.I)
CAPABILITY = re.compile(r'\b(?:khả năng\s+truy vấn\s+cơ sở dữ liệu|ability to query databases?)\b', re.I)

# These taxonomy categories are especially context-sensitive in Vietnamese JDs.
# A lexical hit alone is not enough: e.g. "xây dựng tài liệu" must not become
# MAJOR=Xây dựng, and "Ba Đình" must not become ROLE=BA.
CONTEXTUAL_TYPES = {'MAJOR', 'INDUSTRY', 'ROLE'}


def _major_context(text: str, end: int) -> bool:
    prefix = text[:end]
    # A degree qualifier may intervene before "in"; it does not change the
    # education scope. Keep this local so an earlier degree cannot turn a later
    # industry requirement into a major.
    # A colon-introduced education list retains its owner across member lines.
    # The segmenter bounds this list before an independent predicate/heading.
    education_list = re.match(r'(?i)^\s*(?:(?:final[- ]year student\s+or\s+recent\s+)?graduates?\s+in)\s*:', text)
    local = normalize_term(prefix if education_list else re.split(r'[.;\n]', prefix.rstrip(' .\t'))[-1])
    local = re.sub(r'[*_`]+','',local)
    # Specialist reading proficiency is not an education-major declaration.
    specialist=list(re.finditer(r'(?i)(?:tiếng\s+\w+|english|japanese)\s+chuyên\s+ngành\b',local))
    if specialist and not re.search(r'(?i)\b(?:tốt nghiệp|degree|diploma|major in|ngành học)\b',local[specialist[-1].end():]):
        return False
    # A field list belongs to its education predicate until an independent
    # requirement begins. Its final member must not lose context at an arbitrary
    # 100-character cutoff; keep source sentence/line boundaries instead.
    fields = list(re.finditer(
        r'\b(?:(?:degree|diploma)\s*(?:\([^()\n]{0,60}\)\s*)?'
        r'(?:(?:or|/)\s*(?:an?\s+)?(?:above|higher|professional certificates?|'
        r'(?:bachelor|master|doctoral|phd)(?:[’\']s)?(?:\s+degree)?)\s*){0,4}'
        r'(?:in|of)|(?:fresh\s+)?graduates?\s+in)\b',local,re.I))
    if fields:
        tail=local[fields[-1].end():]
        return not bool(re.search(r'\b(?:experience|kinh nghiệm|proficient|knowledge|'
                                  r'understanding|thành thạo|làm việc|worked|working)\b',tail,re.I))
    if re.search(r'\bmajoring\s+in\b[^.;\n]{0,100}$', local, re.I):
        return True
    if re.search(r'\bdegree\s*(?:\([^()\n]{0,60}\)\s*)?'
                 r'(?:or\s+(?:an?\s+)?(?:bachelor|master|doctoral|phd)(?:[’\']s)?\s*(?:degree\s*)?)?'
                 r'in\b[^.;\n]{0,100}$', local, re.I):
        return True
    if (re.search(r'\b(?:bachelor|master|doctoral|college|university)\b[^.;\n]{0,100}\b(?:degree|diploma)\b[^.;\n]{0,80}\bwith\s+[^.;\n]{1,80}$', local, re.I)
            and re.match(r'\s+major\b', text[end:], re.I)):
        return True
    return bool(re.search(
        r'\b(?:chuyên ngành|chuyên nghành|ngành học|major in|major:|degree in|'
        r'tốt nghiệp[^.;\n]{0,100}?(?:ngành|chuyên ngành|chuyên nghành)|'
        r'(?:đại học|cao đẳng|college|university)[^.;\n]{0,80}?(?:ngành|chuyên ngành|major))\b',
        local, re.I))


def _industry_context(text: str, start: int, end: int, section: str, *, allow_implicit=False) -> bool:
    if section == 'industry_requirements':
        return True
    # Type a reviewed domain from its local source frame, rather than letting
    # a same-spelling education major win a cross-type taxonomy collision.
    local = normalize_term(re.split(r'[.;\n!?]', text[:start])[-1])
    if allow_implicit and re.search(r'\b(?:kiến thức|hiểu biết|am hiểu|knowledge|understanding)\b[^.;\n]{0,75}$', local, re.I):
        return True
    if allow_implicit and re.search(r'\b(?:kinh nghiệm|từng làm|đã làm|worked|experience)\b[^.;\n]{0,100}'
                 r'\b(?:doanh nghiệp|công ty|dự án|hệ thống nghiệp vụ|business systems?|ngành|companies|projects?|industry|sector)\b[^.;\n]{0,65}$', local, re.I):
        return True
    if allow_implicit and re.search(r'\bkinh nghiệm\s+làm\s*$', local, re.I):
        return True
    if re.match(r'(?i)\s+(?:industry|sector|domain|services)\b',text[end:]):
        return True
    if re.search(r'(?i)\bknowledge\b',text[:start]) and re.match(r'(?i)\s+industry\b',text[end:]):
        return True
    prefix = normalize_term(text[:end])
    # "ngành" is treated as industry only outside explicit education context.
    return bool(re.search(r'\b(?:lĩnh vực|industry|sector|domain)\b[^.;\n]{0,80}$', prefix, re.I) or
                re.search(r'\b(?:kinh nghiệm|experience)[^.;\n]{0,100}\b(?:trong|in)\s+(?:ngành\s+)?[^.;\n]{0,80}$', prefix, re.I) or
                (re.search(r'\bngành\b[^.;\n]{0,50}$', prefix, re.I) and not _major_context(text, end)))


def _role_context(text: str, end: int) -> bool:
    from app.services.skill_candidate_policy import ROLE_NAME
    if '/' in text and ROLE_NAME.fullmatch(text[:end].rsplit('/',1)[-1].strip()):
        return True
    prefix = normalize_term(text[:end])
    return bool(re.search(
        r'\b(?:vị trí|position|job title|chức danh|vai trò|role|'
        r'kinh nghiệm(?: làm việc)?(?:[^.;\n]{0,50})?|experience(?: as| in)?(?:[^.;\n]{0,50})?)\b[^.;\n]{0,80}$',
        prefix, re.I))


def _expected_type(text: str, a: int, b: int, section: str, choices) -> str | None:
    kinds = {kind for kind, *_ in choices}
    # Education cues take precedence over the generic word "ngành".
    if (kinds & {'MAJOR', 'INDUSTRY'} or re.match(
            r'(?i)^\s*(?:final[- ]year student\s+or\s+recent\s+)?graduates?\s+in\s*:',text)) and _major_context(text, b):
        return 'MAJOR'
    # An implicit business-domain frame does not disambiguate a technical
    # discipline (IT/software) from a sector without explicit industry proof.
    business_domain = any(kind=='INDUSTRY' and concept and concept.get('group')
                          and concept['group']!='INDUSTRY_TECHNOLOGY' for kind,concept,_ in choices)
    if 'INDUSTRY' in kinds and _industry_context(text, a, b, section, allow_implicit=business_domain):
        return 'INDUSTRY'
    if 'TECHNICAL_SKILL' in kinds and re.search(
            r'\b(?:sử dụng|using|experience with|kinh nghiệm với)\s*$', text[:a], re.I):
        return 'TECHNICAL_SKILL'
    if 'ROLE' in kinds and (_role_context(text, b) or re.search(
            r'\b(?:vị trí|position|job title|chức danh|vai trò|role)\s*:?\s*$', text[:a], re.I)):
        return 'ROLE'
    return None


def _short_alias_is_safe(surface: str, expected: str | None) -> bool:
    compact = re.sub(r'[^A-Za-zÀ-ỹ]', '', surface, flags=re.UNICODE)
    if not compact or len(compact) > 3:
        return True
    # Context can disambiguate a lower-case short form. Without context, short
    # abbreviations must be explicitly uppercase (BA, QA, QC, IT, R...).
    return expected is not None or surface == surface.upper()


class MentionExtractor:
    def __init__(self, taxonomy: TaxonomyService):
        if not taxonomy.version:
            raise ValueError('Load a pinned PUBLISHED taxonomy before constructing JDExtractor')
        self.version = taxonomy.version
        self.canonical = copy.deepcopy(taxonomy.by_canonical)
        self.aliases = copy.deepcopy(taxonomy.by_alias)
        self.terms: dict[str, list[tuple[str, dict, NormalizationMethod]]] = {}
        for index, method in ((self.aliases, NormalizationMethod.ALIAS), (self.canonical, NormalizationMethod.EXACT)):
            for (kind, term), concept in index.items():
                entries = self.terms.setdefault(term, [])
                entries[:] = [e for e in entries if e[0] != kind]
                entries.append((kind, concept, method))
        # Inflect common compound technology nouns, keeping the exact source
        # span. Explicit taxonomy names and aliases take precedence.
        for (kind, term), concept in self.canonical.items():
            if kind == 'TECHNICAL_SKILL' and re.search(r'\s(?:warehouse|database|pipeline|protocol|framework)$', term):
                self.terms.setdefault(term+'s', [(kind, concept, NormalizationMethod.ALIAS)])
        for (kind, term), concept in self.aliases.items():
            if kind == 'DEGREE' and "'" in term:
                self.terms.setdefault(term.replace("'", '’'), [(kind, concept, NormalizationMethod.ALIAS)])
        # A single-token suffix inside an unknown hyphenated identifier is
        # not a standalone name. Multiword concepts keep their existing match
        # in modifier phrases such as cross-browser compatibility.
        self.pattern = re.compile(r'(?<![\w.+#])(?:' + '|'.join(
            ('(?<!-)' if ' ' not in t else '')+re.escape(t)
            for t in sorted(self.terms,key=lambda t:(-len(t),t))) + r')(?![\w+#]|\.[\w])') if self.terms else None

    def compact_technical_context(self, text, normalized):
        """Short taxonomy-backed lists disambiguate lowercase abbreviations."""
        if not self.pattern or len(text.split())>12 or re.search(r'[!?;:]',text):return False
        anchors=set();remaining=list(normalized)
        for match in self.pattern.finditer(normalized):
            technical=[c for k,c,_ in self.terms[match.group()] if k=='TECHNICAL_SKILL' and c]
            if len(technical)!=1:continue
            if len(match.group())>=3 or re.search(r'[+#.]',match.group()):anchors.add(technical[0]['concept_id'])
            remaining[match.start():match.end()]=[' ']*(match.end()-match.start())
        # A connector inside a hyphenated identifier (ruby-on-rails) is not
        # a standalone prose function word.
        leftovers=set(re.findall(r'(?<![\w-])\w+(?![\w-])',''.join(remaining)))
        return len(anchors)>=2 and not leftovers.intersection({'the','to','will','can','we','you','is','are','with','on','a','an','in','of','has','have','be','that','for'})

    def extract(self, document: ParsedDocument, document_id: str, span: ClauseSpan, parent: str) -> tuple[list[EntityMention], bool]:
        self.unclassified_proposals = []
        self.interaction_context_ranges=[]
        self.tool_class_objects=[]
        text = document.canonical_text[span.start:span.end]
        normalized, mapping = normalized_spans(text)
        compact_technical_list=self.compact_technical_context(text,normalized)
        found: list[tuple[int, int, str, dict | None, NormalizationMethod]] = []
        ambiguous = False
        ambiguous_spans=[]
        pool = []
        from app.services.software_classes import source_frames as software_frames,usage_intent,TOOL_CLASSES
        class_frames={}
        for frame in software_frames(text):
            concept=self.canonical.get(('TECHNICAL_SKILL',normalize_taxonomy_text(frame.canonical)))
            if concept:
                usage=usage_intent(text,frame.head_start,frame.end)
                pool.append(Candidate(frame.start,frame.end,'TECHNICAL_SKILL',concept,NormalizationMethod.ALIAS,'TOOL_CLASS_SOURCE_FRAME' if usage else 'TOOL_CLASS_OBJECT_CONTEXT',5 if usage else 95,usage))
                class_frames[frame.start,frame.end]=frame
                if not usage:self.tool_class_objects.append((span.start+frame.start,span.start+frame.end))
        from app.services.management_scope import management_claims
        management={}
        if span.section not in NON_ACTIVE_SECTIONS:
            for claim in management_claims(text):
                concept=self.canonical.get(('ROLE',normalize_taxonomy_text('Manager')))
                if concept is None:continue
                pool.append(Candidate(claim.start,claim.end,'ROLE',concept,
                    NormalizationMethod.EXACT if normalize_taxonomy_text(text[claim.start:claim.end])==normalize_taxonomy_text(concept['canonical']) else NormalizationMethod.ALIAS,
                    'GENERIC_MANAGEMENT_ROLE',15,True))
                management[claim.start,claim.end]=claim
        collecting_base = True
        stage = 'TAXONOMY'
        def add(row, reason=None):
            reason = reason or stage
            priority = candidate_priority(reason,text[row[0]:row[1]])
            pool.append(Candidate(*row, reason, priority, reason.endswith('_OWNER')))
            if collecting_base:
                found.append(row)
        dated_activity = re.fullmatch(
            r'(?i)[^.!?\n]*\bkinh nghiệm\s+(?:làm việc\s+)?trong\s+'
            r'(?P<activity>phân tích dữ liệu)\s*[.!]?\s*', text)
        activity_concept = 'Data Analytics'
        if not dated_activity:
            dated_activity = re.fullmatch(
                r'(?i)[^.!?\n]*\bkinh nghiệm\s+làm\s+(?P<activity>Mobile)\s*[.!]?\s*', text)
            activity_concept = 'Mobile Application Development'
        activity_span = None
        if dated_activity:
            from .constraints import duration_matches
            concept = self.canonical.get(('TECHNICAL_SKILL', normalize_taxonomy_text(activity_concept)))
            if concept and len(duration_matches(text[:dated_activity.start('activity')])) == 1:
                a, b = activity_span = dated_activity.span('activity')
                pool.append(Candidate(a, b, 'TECHNICAL_SKILL', concept, NormalizationMethod.ALIAS,
                                      'EXPERIENCE_ACTIVITY_OWNER', 15, True))
        itil_glosses = [match.span('gloss') for match in re.finditer(
            r'(?i)\bITIL\s*\(\s*(?P<gloss>Information Technology Infrastructure(?: Library)?)\s*\)', text
        )] if ('TECHNICAL_SKILL', 'itil') in self.canonical else []
        from app.services.source_candidates import candidates,acronym_matches
        from app.services.driver_licenses import license_spans,canonical_license
        for a,b,grade in license_spans(text):
            concept=self.canonical.get(('CERTIFICATION',normalize_taxonomy_text(canonical_license(grade)))) if grade else None
            method=(NormalizationMethod.EXACT if concept and normalize_taxonomy_text(text[a:b])==normalize_taxonomy_text(concept['canonical'])
                    else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED)
            add((a,b,'CERTIFICATION',concept,method),'CERTIFICATE_OWNER')
        from app.services.role_acronyms import scoped_role_expansions
        role_expansions={}
        for expansion in scoped_role_expansions(text,self.canonical):
            if _major_context(text,expansion.head_end):continue
            key=(expansion.start,expansion.end,expansion.concept['concept_id'])
            role_expansions[key]=expansion
            pool.append(Candidate(expansion.start,expansion.end,'ROLE',expansion.concept,
                NormalizationMethod.ALIAS,'SCOPED_ROLE_INITIALS',5,True))
            found.append((expansion.start,expansion.end,'ROLE',expansion.concept,NormalizationMethod.ALIAS))
        # Acronym resolution is derived from the pinned taxonomy, never a table
        # of special cases (e.g. any approved major/degree can supply initials).
        for m in re.finditer(r'(?<!\w)[A-ZĐÀ-Ỹ]{2,8}(?!\w)',text):
            if _major_context(text, m.end()):
                kind = 'MAJOR'
            elif re.search(r'(?i)\b(?:vị trí|vai trò|roles?|positions?)\s*:?[^.;\n]{0,120}$',text[:m.start()]):
                kind = 'ROLE'
            elif _industry_context(text, m.start(), m.end(), span.section):
                kind = 'INDUSTRY'
            elif re.search(r'\b(?:tốt nghiệp|degree|đại học|cao đẳng|college|university)\b[^.;\n]{0,80}$', text[:m.start()], re.I):
                kind = 'DEGREE'
            else:
                continue
            matches={c['concept_id']:c for (k,_),c in self.canonical.items() if k==kind and acronym_matches(m.group(),c['canonical'])}
            if kind=='DEGREE' and not matches:
                # 23/11/2026: 'Đại học CNTT' names the major after the degree word;
                # the initials resolve only when exactly one approved major matches.
                kind='MAJOR'
                matches={c['concept_id']:c for (k,_),c in self.canonical.items() if k==kind and acronym_matches(m.group(),c['canonical'])}
            if len(matches)==1:add((*m.span(),kind,next(iter(matches.values())),NormalizationMethod.ALIAS),'TAXONOMY_ACRONYM')
        for item in candidates(text):
            pool.append(Candidate(item.start,item.end,item.kind,None,NormalizationMethod.UNRESOLVED,'SOURCE_STRUCTURE',55))
        # For a named tool object, its purpose clause is evidence, not a second
        # bag of technology names (applies to any tool, not a DevTools rule).
        from app.services.source_candidates import LEAD
        lead=LEAD.match(text)
        purpose=None
        if lead and re.search(r'biết|sử dụng|proficien',lead.group(),re.I):
            name=re.match(r'[A-Z][\w.+#-]*(?:\s+[A-Z][\w.+#-]*)*',text[lead.end():])
            purpose=re.search(r'\b(?:để|nhằm|in order to)\b',text[lead.end():]) if name else None
            if purpose:
                a,b=lead.end(),lead.end()+name.end()
                key=('TECHNICAL_SKILL',normalize_taxonomy_text(text[a:b]))
                concept=self.canonical.get(key) or self.aliases.get(key)
                method=NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
                pool.append(Candidate(a,b,'TECHNICAL_SKILL',concept,method,'SOURCE_IDENTIFIER',35))
                purpose=lead.end()+purpose.start()
        protected = list(LEXICAL_SLASH.finditer(text)) + list(CAPABILITY.finditer(text))
        education_labels = list(re.finditer(r'\b(?:chuyên ngành|ngành|chương trình|hệ)\s+đào tạo\b', text, re.I))

        lexical_matches=list(self.pattern.finditer(normalized)) if self.pattern else []
        from app.services.taxonomy_normalization import independent_technical_anchors,taxonomy_context_anchor,context_anchor_proof
        anchor_rows=[]
        for hit in lexical_matches:
            left,right=mapping[hit.start()][0],mapping[hit.end()-1][1]
            choices=self.terms[hit.group()]
            expected_anchor=_expected_type(text,left,right,span.section,choices)
            if expected_anchor and expected_anchor!='TECHNICAL_SKILL':continue
            for kind,concept,method in choices:
                resolved=contextual_concept(text[left:right],concept,self.canonical,text,left,right)
                anchor_rows.append((left,right,kind,resolved,method))
        independent_anchors=independent_technical_anchors(text,anchor_rows)
        alias_anchor_proofs={}
        from .expressions import parenthetical_groups
        parentheses=parenthetical_groups(text);source_owners=[];alias_owner_proofs={}
        for hit in lexical_matches:
            left,right=mapping[hit.start()][0],mapping[hit.end()-1][1]
            choices=self.terms[hit.group()]
            heads=[c for k,c,method in choices if k=='TECHNICAL_SKILL' and c and method==NormalizationMethod.EXACT]
            if len(heads)!=1 or normalize_taxonomy_text(text[left:right])!=hit.group():continue
            expected_owner=_expected_type(text,left,right,span.section,choices)
            if expected_owner and expected_owner!='TECHNICAL_SKILL':continue
            for group in parentheses:
                if right<=group.start() and not text[right:group.start()].strip():
                    source_owners.append((heads[0],left,group.end()))
        for match in lexical_matches:
            a, b = mapping[match.start()][0], mapping[match.end() - 1][1]
            if activity_span == (a, b) or any(left <= a and b <= right for left, right in itil_glosses):
                continue
            if normalize_taxonomy_text(text[a:b]) != match.group():
                continue
            if any(p.start() <= a and b <= p.end() and (a, b) != p.span() for p in protected):
                continue
            if any(label.start() <= a and b <= label.end() for label in education_labels):
                continue
            choices = self.terms[match.group()]
            resolved_choices = []
            for kind, concept, method in choices:
                resolved = contextual_concept(text[a:b], concept, self.canonical, text, a, b)
                resolved_choices.append((kind, resolved,
                    NormalizationMethod.UNRESOLVED if resolved is None else
                    NormalizationMethod.ALIAS if resolved['concept_id'] != concept['concept_id'] else method))
            choices = resolved_choices
            owners=[owner for owner in source_owners if owner[1]<=a<b<=owner[2]]
            source_owner=min(owners,key=lambda owner:owner[2]-owner[1]) if owners else None
            verified=[]
            for kind,concept,method in choices:
                if method!=NormalizationMethod.ALIAS:
                    verified.append((kind,concept,method));continue
                safe=contextual_alias_is_safe(text[a:b],concept['canonical'],text,a,b,
                    source_owner=source_owner,concept_group=concept.get('group'),source_section=span.section)
                if not safe:
                    anchor=taxonomy_context_anchor(text,a,b,concept,independent_anchors)
                    if anchor and contextual_alias_is_safe(text[a:b],concept['canonical'],text,a,b,
                            concept_group=concept.get('group'),context_anchor=anchor):
                        safe=True;alias_anchor_proofs[a,b,kind,concept['concept_id']]=context_anchor_proof(anchor,span.start)
                if safe:
                    from app.services.taxonomy_normalization import source_domain_context
                    domain_proof=source_domain_context(text,a,b,concept.get('group'))
                    if domain_proof:
                        domain_proof={**domain_proof,'source_domain_start':span.start+domain_proof['source_domain_start'],'source_domain_end':span.start+domain_proof['source_domain_end']}
                        alias_anchor_proofs[a,b,kind,concept['concept_id']]=domain_proof
                    verified.append((kind,concept,method))
                    if source_owner and not contextual_alias_is_safe(text[a:b],concept['canonical'],text,a,b):
                        owner,left,right=source_owner
                        alias_owner_proofs[a,b,kind,concept['concept_id']]={
                            'concept_id':owner['concept_id'],'canonical':owner['canonical'],
                            'start':span.start+left,'end':span.start+right,'text':text[left:right]}
                elif not (normalize_taxonomy_text(text[a:b]) == 'kiểm thử' and concept['canonical'] == 'Software Testing'):
                    verified.append((kind,None,NormalizationMethod.UNRESOLVED))
            choices=verified
            if TEST_NAME.fullmatch(text[a:b]):
                choices = [c for c in choices if c[0] == 'CERTIFICATION']

            expected = _expected_type(text, a, b, span.section, choices)
            if (expected is None and all(kind == 'TECHNICAL_SKILL' for kind, _, _ in choices)
                    and _major_context(text, b)
                    and re.search(r'(?i)\bor\s+(?:an?\s+)?related\s+(?:field|discipline)\b', text[b:])):
                expected = 'MAJOR'
            prefix = normalize_term(text[:a])
            if not expected and re.search(r'\b(?:trường|university|college|học viện)\b[^.;\n]{0,80}$', prefix, re.I):
                choices = [c for c in choices if c[0] not in ('MAJOR', 'INDUSTRY')]
            in_technical_list = bool(re.search(r'\b(?:ngôn ngữ|framework|language)\b[^()]*\([^()]*$', text[:a], re.I))
            # Approved punctuation-bearing canonical names remain exact after
            # case normalization; the short-word guard is for ambiguous aliases.
            exact_name = any(
                kind == 'TECHNICAL_SKILL' and concept and method == NormalizationMethod.EXACT
                and (concept['canonical'] == text[a:b] or re.search(r'[^\w\s]', concept['canonical']))
                for kind, concept, method in choices)
            reviewed_brand_case=bool(re.search(r'[a-z][A-Z]',text[a:b])) and any(
                kind=='TECHNICAL_SKILL' and concept and text[a:b] in [concept['canonical'],*concept.get('aliases',[])]
                for kind,concept,_ in choices)
            reviewed_punctuation_alias=bool(re.search(r'[.+#/]',text[a:b])) and any(
                kind=='TECHNICAL_SKILL' and concept and method==NormalizationMethod.ALIAS
                and normalize_taxonomy_text(text[a:b]) in {normalize_taxonomy_text(v) for v in concept.get('aliases',[])}
                for kind,concept,method in choices)
            guarded_alias = (match.group() in CONTEXTUAL_ALIAS_KEYS
                             and any(kind == 'TECHNICAL_SKILL' for kind, _, _ in choices))
            if (not _short_alias_is_safe(text[a:b], expected) and not in_technical_list
                    and not exact_name and not guarded_alias and not reviewed_brand_case and not reviewed_punctuation_alias
                    and not (compact_technical_list and any(k=='TECHNICAL_SKILL' for k,_,_ in choices))):
                continue

            if expected:
                choices = [c for c in choices if c[0] == expected] or [(expected, None, NormalizationMethod.UNRESOLVED)]
            else:
                kinds = {c[0] for c in choices}
                contextual = kinds & CONTEXTUAL_TYPES
                if contextual and span.section in NON_ACTIVE_SECTIONS:
                    choices = [c for c in choices if c[0] not in CONTEXTUAL_TYPES]
                elif contextual and kinds - CONTEXTUAL_TYPES:
                    # A technical alias is not also a major/industry without
                    # education or industry context (for example AI).
                    choices = [c for c in choices if c[0] not in CONTEXTUAL_TYPES]
                elif len(kinds) > 1 and contextual:
                    # Preserve an actual cross-type collision for active recruiter
                    # review, but do not silently choose MAJOR/INDUSTRY/ROLE.
                    ambiguous = True
                    ambiguous_spans.append((a,b))
                    choices = [(k, None, NormalizationMethod.UNRESOLVED) for k in sorted(kinds)]
                elif contextual:
                    # A single contextual taxonomy hit without its required
                    # linguistic context is noise, not an entity mention.
                    choices = [c for c in choices if c[0] not in CONTEXTUAL_TYPES]

            for kind, concept, method in choices:
                object_class=concept and concept['canonical'] in TOOL_CLASSES and not usage_intent(text,a,b)
                if object_class:self.tool_class_objects.append((span.start+a,span.start+b))
                add((a, b, kind, concept, method),'TOOL_CLASS_OBJECT_CONTEXT' if object_class else None)

        stage = 'SPECIAL_TOKEN'
        for pattern, kind in ((LEXICAL_SLASH, 'TECHNICAL_SKILL'), (TEST_NAME, 'CERTIFICATION'), (CAPABILITY, 'CAPABILITY')):
            for match in pattern.finditer(text):
                if not any(a <= match.start() and match.end() <= b for a, b, *_ in found):
                    from app.services.skill_candidate_policy import technical_lookup_key
                    key = kind, technical_lookup_key(match.group()) if kind=='TECHNICAL_SKILL' else normalize_taxonomy_text(match.group())
                    concept = self.canonical.get(key) or self.aliases.get(key)
                    method = NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
                    if concept and normalize_taxonomy_text(match.group())!=key[1]:method=NormalizationMethod.ALIAS
                    add((*match.span(), kind, concept, method))

        # Explicitly named unknown technologies retain an unresolved surface. This
        # is detection of source text, not creation of taxonomy knowledge.
        collecting_base = False
        stage = 'UNKNOWN_CUE'
        unknown = UNKNOWN_CUE
        for match in unknown.finditer(text):
            a, b = match.span('term')
            descriptive_head=re.fullmatch(r'(?P<name>[A-Z][\w.+#/-]*)\s+(?:framework|library|tool|platform|language)',text[a:b])
            if descriptive_head:b=a+descriptive_head.end('name')
            from .constraints import DURATION
            quantities=[q.start() for q in DURATION.finditer(text) if a<q.start()<b]
            if quantities:b=min(quantities)
            b=a+len(text[a:b].rstrip('.'))
            b=a+len(text[a:b].rstrip())
            if a==b:continue
            surface = text[a:b]
            if any(a < y and x < b for x, y, *_ in found):
                continue
            capitalized = any(c.isupper() for c in surface) and normalize_term(surface) not in ('có', 'công', 'phân')
            lowercase = (match['cue'].casefold() != 'xây dựng' and surface.isascii()
                and re.fullmatch(r'[a-z][a-z0-9.+#_-]{2,}', surface) and surface.casefold() not in ASCII_STOP)
            if capitalized or lowercase:
                add((a, b, 'TECHNICAL_SKILL', None, NormalizationMethod.UNRESOLVED))

        # Typed textual contexts preserve unrecognized targets, never fabricate IDs.
        stage = 'TYPED_CONTEXT'
        degree_fields = re.search(
            r'(?i)\b(?:degree|diploma)\s+in\s+(?P<fields>[^.;:!?—–]{1,120}?)'
            r'\s*,?\s+or\s+(?:an?\s+)?related\s+(?:field|discipline)\b', text)
        if degree_fields:
            origin = degree_fields.start('fields')
            for field in re.finditer(r'[^,]+', degree_fields['fields']):
                surface = field.group().strip()
                if not re.fullmatch(r"[A-Za-zÀ-ỹ][\w &'’/-]{1,48}", surface):
                    continue
                a = origin+field.start()+len(field.group())-len(field.group().lstrip())
                b = a+len(surface)
                key = ('MAJOR', normalize_taxonomy_text(surface))
                concept = self.canonical.get(key) or self.aliases.get(key)
                method = (NormalizationMethod.EXACT if key in self.canonical else
                          NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED)
                add((a,b,'MAJOR',concept,method),'SOURCE_DEGREE_FIELD_OWNER')
        contexts = (
            ('MAJOR', r'\b(?:chuyên ngành|chuyên nghành|major in|ngành học|tốt nghiệp[^.;\n]{0,30}?\bngành)(?:\s+đào tạo)?\s*:?\s+(?P<term>[^,;]+)'),
            ('INDUSTRY', r'\b(?:lĩnh vực|industry|sector|domain)\s+(?P<term>[^,;]+)'),
            ('ROLE', r'\b(?:vai trò|vị trí|position|role)\s*:?\s+(?P<term>[^,;(]+)'),
        )
        if re.search(r'kinh nghiệm|experience', text, re.I) and any(k == 'ROLE' for _, _, k, *_ in found):
            contexts += (('INDUSTRY', r'\b(?:trong|in)\s+(?P<term>[^,;]+)'),)
        for kind, pattern in contexts:
            for match in re.finditer('(?=' + pattern + ')' if kind == 'MAJOR' else pattern, text, re.I):
                a, b = match.span('term')
                b = a + len(text[a:b].rstrip(' .'))
                if kind == 'INDUSTRY' and re.match(r'(?i)(?:is|are|was|were)\b',text[a:b]):
                    # Postnominal 'gaming industry is a plus': the predicate
                    # after industry is not the name of another sector.
                    continue
                if kind == 'ROLE' and normalize_term(text[a:b]) in {'ứng tuyển', 'đang ứng tuyển', 'cần tuyển'}:
                    continue
                if kind == 'MAJOR':
                    if re.search(r'(?i)(?:tiếng\s+\w+|english|japanese)\s+chuyên\s+ngành\s*$',text[:a]):
                        continue
                    trailing = re.search(r'\s+(?:hoặc\s+)?(?:tương đương|(?:ngành\s+)?liên quan)\b|\s+(?:or\s+)?(?:equivalent|related)\b', text[a:b], re.I)
                    if trailing:
                        b = a + trailing.start()
                    known_fields=[(x,y) for x,y,k,concept,_ in found
                                  if a<y and x<b and k=='MAJOR' and concept]
                    if known_fields and re.search(r'(?i)\bmajor in\s*$',text[:a]):
                        # A known field may overlap the list-sized typed proposal.
                        # It explains its own member, never an unknown sibling.
                        from app.services.source_candidates import top_level_separators
                        separators=top_level_separators(text,a,b)
                        for left,right in zip([a,*[m.end() for m in separators]],
                                              [*[m.start() for m in separators],b]):
                            left+=len(text[left:right])-len(text[left:right].lstrip())
                            right=left+len(text[left:right].rstrip(' .'))
                            # Recover only a preceding list member. A qualifier
                            # after a known field is not a new named field.
                            if left>=right or right>min(x for x,y in known_fields):continue
                            if any(left<y and x<right for x,y,*_ in found):continue
                            value=text[left:right]
                            from .relations import equivalence_phrase_only
                            if equivalence_phrase_only(value) or re.search(
                                    r'(?i)\b(?:related|equivalent)\s+(?:fields?|majors?|disciplines?)\b|'
                                    r'\b(?:experience|knowledge|proficient|working|kinh nghiệm|làm việc)\b|\d',value):continue
                            if re.fullmatch(r"[^\W\d_][\w+.#-]*(?:\s+[^\W\d_][\w+.#-]*){0,5}",value):
                                add((left,right,'MAJOR',None,NormalizationMethod.UNRESOLVED))
                if a < b and not any(a < y and x < b for x, y, *_ in found):
                    add((a, b, kind, None, NormalizationMethod.UNRESOLVED))

        # Dotted technical names must not collapse to a shorter approved concept.
        # A slash-delimited title list supplies role context even for a title
        # not yet in the taxonomy. Do not re-emit it as an unknown technology.
        from app.services.skill_candidate_policy import ROLE_NAME
        if '/' in text:
            for part in re.finditer(r'[^/]+',text):
                a,b=part.span();a+=len(part.group())-len(part.group().lstrip());b=a+len(text[a:b].rstrip())
                if ROLE_NAME.fullmatch(text[a:b]) and not any(c.start==a and c.end==b and c.kind=='ROLE' for c in pool):
                    key=('ROLE',normalize_taxonomy_text(text[a:b]))
                    concept=self.canonical.get(key) or self.aliases.get(key)
                    method=NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
                    add((a,b,'ROLE',concept,method),'TYPED_CONTEXT')
        stage = 'DOTTED_NAME'
        candidates = list(re.finditer(r'(?<![\w.])[A-Za-z][\w]*(?:\.[\w]+)+(?!\w)', text))
        from app.services.skill_candidate_policy import mixed_role_list
        if any(c.kind == 'TECHNICAL_SKILL' for c in pool) and not mixed_role_list(text):
            for match in re.finditer(r'(?:[,/]|\b(?:and|or|và|hoặc)\b)\s*(?P<term>[A-Z][\w.+#-]*(?:\s+(?!(?:and|or)\b)[A-Z][A-Za-z0-9.+#-]*){0,3})(?=\s*(?:[,/]|\b(?:and|or|và|hoặc)\b|$))', text):
                candidates.append(match)
        for match in candidates:
            a, b = match.span('term') if 'term' in match.re.groupindex else match.span()
            if text[a:b].casefold().rstrip('.') in {'e.g', 'i.e', 'v.v', 'ph.d'}:
                continue
            if not any(a < y and x < b for x, y, *_ in found):
                add((a, b, 'TECHNICAL_SKILL', None, NormalizationMethod.UNRESOLVED))

        # A named role's parenthetical alternatives are roles as well, not
        # independent technical-skill requirements.
        for role in re.finditer(r'\b(?:vai trò|vị trí|role|position)\s+([^();\n]+)\s*\((hoặc|or)\s+([^()]+)\)', text, re.I):
            a, b = role.start(1), role.end()
            # The domain has one role reference per duration. Preserve the
            # complete alternative as unresolved instead of asserting that
            # every role is separately required or inventing an equivalence.
            add((a, b, 'ROLE', None, NormalizationMethod.UNRESOLVED), 'ROLE_ALTERNATIVE')

        # Recognize source phrases independently of the approved dictionary.
        # These remain UNRESOLVED until an admin publishes a concept/alias.
        if span.section not in NON_ACTIVE_SECTIONS:
            stage = 'RULE_PATTERN'
            patterns = (
                ('TECHNICAL_SKILL', r'\b(?:tối ưu hiệu năng|tối ưu hiệu suất)\b'),
                ('SOFT_SKILL', r'\b(?:dẫn dắt|lãnh đạo|đào tạo|xây dựng đội ngũ|chia sẻ kiến thức|tư duy làm chủ|ownership|nhiều ý tưởng|sáng tạo|chủ động|tham vọng|thích nghi|tự học|mentoring|leadership|knowledge sharing|adaptability)\b'),
                ('SOFT_SKILL', r'\bdiễn đạt(?:\s+tốt)?\b'),
                ('CAPABILITY', r'\bxây dựng\s+prototype\b'),
                ('CAPABILITY', r'\bthu thập\s+và\s+phân tích\s+yêu cầu\s+nghiệp vụ\b'),
                ('CAPABILITY', r'\bxây dựng\s+các\s+tài liệu\s+đặc tả\s+yêu cầu\b'),
                ('CAPABILITY', r'\bcông cụ\s+mô hình hóa\b|\bcông cụ\s+thiết kế\s+giao diện\b'),
                ('TECHNICAL_SKILL', r'(?<!\w)SRS(?!\w)'),
                ('SOFT_SKILL', r'\btổ chức\s+các\s+cuộc\s+họp\b'),
                ('SOFT_SKILL', r'\b(?:trình bày|tổng hợp thông tin|chịu(?:\s+được)?\s+áp lực(?:\s+công việc)?|làm việc\s+(?:độc lập\s+)?dưới áp lực|cam kết\s+với\s+chất lượng\s+sản phẩm)\b'),
                ('CAPABILITY', r'\b(?:đọc hiểu và làm việc được với stack khác ngoài stack sở trường|side projects?|dự án cá nhân|sản phẩm cá nhân|startup|hackathon|ý tưởng khởi nghiệp)\b'),
                ('CERTIFICATION', r'\b(?:chứng chỉ|chứng nhận|certification|certificate)\s+(?P<term>[^,;\n]+)'),
                ('LANGUAGE', r'\b(?:ngoại ngữ|language)\s*:\s*(?P<term>[^,;\n]+)'),
                ('SOFT_SKILL', r'\b(?:kỹ năng mềm|kĩ năng mềm|soft skills?)\s*:\s*(?P<term>[^;\n]+)'),
                ('TECHNICAL_SKILL', r'\b(?:kỹ năng chuyên môn|kĩ năng chuyên môn|technical skills?|công nghệ|framework|thư viện|lập trình|thành thạo|sử dụng)\s*:?\s+(?P<term>[A-Za-z][A-Za-z0-9.+#/-]*(?:[ \t]+[A-Z][A-Za-z0-9.+#/-]*){0,5})(?!\w)'),
            )
            for kind, pattern in patterns:
                for match in re.finditer(pattern, text, re.I if kind != 'TECHNICAL_SKILL' else 0):
                    a, b = match.span('term') if 'term' in match.re.groupindex else match.span()
                    b = a + len(text[a:b].rstrip(' .:'))
                    if kind == 'CERTIFICATION':
                        suffix=re.search(r'(?i)\s+(?:là\s+(?:một\s+)?(?:lợi thế|điểm cộng)|is\s+(?:a plus|an advantage|preferred))\b',text[a:b])
                        if suffix:b=a+suffix.start()
                        if re.match(r'(?i)^(?:là|is|are|preferred|optional|lợi thế|điểm cộng)\b',text[a:b]):continue
                    if kind == 'LANGUAGE' and (
                            re.search(r'(?i)\b(?:programming|query|lập trình)\s+language\s*:\s*$',text[:a])
                            or re.match(r'(?i)^(?:không\s+(?:yêu cầu|cần)|not required|none|no requirement)\b',text[a:b])):
                        continue
                    if any(label.start() <= a and b <= label.end() for label in education_labels):
                        continue
                    # An explicit certificate name owns embedded technology words.
                    if kind == 'CERTIFICATION' and any(k == kind and a < y and x < b for x,y,k,*_ in found):
                        continue
                    if a >= b or b-a > 160:
                        continue
                    key = kind, normalize_taxonomy_text(text[a:b])
                    concept = self.canonical.get(key) or self.aliases.get(key)
                    method = NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
                    add((a,b,kind,concept,method), 'CERTIFICATE_OWNER' if kind == 'CERTIFICATION' else 'CAPABILITY_OWNER' if kind == 'CAPABILITY' else 'SOFT_SKILL_PATTERN' if kind == 'SOFT_SKILL' else 'RULE_PATTERN')

        # Preserve a source-backed capability when a requirement contains no known names.
        # Explicit context supplies its type; taxonomy resolution remains separate.
        if not found and span.section not in NON_ACTIVE_SECTIONS:
            fallback = FALLBACK.search(text)
            if fallback:
                a, b = fallback.span('term')
                prep = PREP.match(text[a:b])
                if prep:
                    a += prep.end()
                kind = 'SOFT_SKILL' if re.search(r'giao tiếp|hợp tác|làm việc nhóm|chủ động|tư duy phản biện', text, re.I) else 'TECHNICAL_SKILL'
                if 0 < b-a <= 160:
                    add((a,b,kind,None,NormalizationMethod.UNRESOLVED), 'FALLBACK')

        section_kind = {'technical_skills':'TECHNICAL_SKILL', 'soft_skills':'SOFT_SKILL',
                        'certification_requirements':'CERTIFICATION'}.get(span.section)
        stage = 'TYPED_SECTION'
        if section_kind:
            # Typed lists also work for lowercase, previously unseen names.
            for part in re.finditer(r'[^,;]+', text):
                a,b = part.span()
                a += len(text[a:b])-len(text[a:b].lstrip())
                b = a+len(text[a:b].rstrip(' .'))
                lead=LEAD_IN.match(text[a:b])
                if lead and lead.end() and ASCII_NAME.fullmatch(text[a+lead.end():b]):
                    a+=lead.end()
                if a < b and b-a <= 100 and len(text[a:b].split()) <= 10 and not any(a < y and x < b for x,y,*_ in found):
                    add((a,b,section_kind,None,NormalizationMethod.UNRESOLVED))

        # "Tiếng Anh giao tiếp" describes language proficiency, not a separate
        # interpersonal skill. An explicit conjunction keeps independent skills.
        language_spans = [(a,b) for a,b,kind,*_ in found if kind == 'LANGUAGE']
        language_noise = lambda item: (item[2] == 'SOFT_SKILL'
            and re.fullmatch(r'(?:(?:kỹ năng|kĩ năng|khả năng|communication skills? in)\s+)?(?:giao tiếp|communication(?: skills?)?|communicating)', normalize_term(text[item[0]:item[1]]))
            and any((end <= item[0] and re.fullmatch(r'\s*(?:(?:có thể|để|for|in)\s*)?', text[end:item[0]], re.I))
                or (item[1] <= start and re.fullmatch(r'\s*(?:(?:tốt|thành thạo|hiệu quả|fluently|well)\s+)?(?:bằng|in|using)\s*', text[item[1]:start], re.I))
                for start,end in language_spans))
        pool = [c for c in pool if not language_noise(c.row)]
        pool = [c for c in pool if not (c.kind == 'SOFT_SKILL'
            and re.fullmatch(r'(?:business\s+)?communication(?:\s+skills?)?', text[c.start:c.end], re.I)
            and any(end <= c.start and re.fullmatch(r'\s*\([^)]*', text[end:c.start])
                for _, end in language_spans))]

        explicit_capability_examples = any(c.kind == 'CAPABILITY' for c in pool) and bool(re.search(r'\bnhư\b|\([^)]*,', text, re.I))
        from .open_world import typed_programming_frame
        programming_frame=typed_programming_frame(text,[(c.start,c.end) for c in pool if c.kind=='TECHNICAL_SKILL' and c.concept])
        if programming_frame:
            left,head_end,purpose_start,stop,names=programming_frame
            pool=[c for c in pool if not (left<=c.start and c.end<=head_end or purpose_start<=c.start and c.end<=stop)]
            found=[c.row for c in pool]
            explicit_capability_examples=False
        if span.section not in NON_ACTIVE_SECTIONS and not explicit_capability_examples and not any(k in ('INDUSTRY','DEGREE','MAJOR','LANGUAGE','CERTIFICATION') for _,_,k,*_ in found) and (not any(k=='ROLE' for _,_,k,*_ in found) or (re.search(r'(?i)có tư duy', text) or PRACTICAL.search(text))):
            # One-item-per-line members under a knowledge list head. An unknown
            # member takes the technical type only when a sibling of the same list
            # is a reviewed technical concept; otherwise admission decides.
            from .open_world import line_list_slots
            line_members = {(s.start, s.end) for s in line_list_slots(text)}
            technical_sibling = any(
                (self.canonical.get(('TECHNICAL_SKILL', normalize_taxonomy_text(text[a:b])))
                 or self.aliases.get(('TECHNICAL_SKILL', normalize_taxonomy_text(text[a:b]))))
                for a, b in line_members)
            for slot in slots(text, [(a,b) for a,b,kind,concept,method in found if concept is not None or LEXICAL_SLASH.fullmatch(text[a:b])],
                              typed_ranges=[(c.start,c.end) for c in pool if c.kind=='SOFT_SKILL']):
                a,b=slot.start,slot.end
                owned=[item for item in found if a<=item[0] and item[1]<=b]
                # Special constraints and typed role/education scopes retain their renderer.
                if slot.kind is None and any(k in ('ROLE','INDUSTRY','DEGREE','MAJOR','LANGUAGE','CERTIFICATION') for _,_,k,*_ in owned):
                    continue
                if slot.kind is None and owned:
                    # Whole taxonomy terms resolve as before. Do not manufacture a
                    # broader prose alias from a known member with trailing context.
                    if owned:
                        continue
                    if not re.fullmatch(r'[\w.+# /-]+',text[a:b]) or len(text[a:b].split())>6:
                        continue
                key=normalize_taxonomy_text(text[a:b])
                allowed=[slot.kind] if slot.kind else ['TECHNICAL_SKILL','SOFT_SKILL','CAPABILITY']
                choices=[(kind,self.canonical.get((kind,key)) or self.aliases.get((kind,key))) for kind in allowed]
                resolved=[(kind,concept) for kind,concept in choices if concept]
                if len(resolved)>1:
                    ambiguous=True
                kind,concept=resolved[0] if len(resolved)==1 else (slot.kind,None)
                if kind is None:
                    from .admission import admission
                    proposal=Candidate(a,b,None,None,NormalizationMethod.UNRESOLVED,'KNOWN_LIST',55)
                    accepted,decision=admission(proposal,text)
                    sibling_typed = not accepted and technical_sibling and (a,b) in line_members
                    if sibling_typed:
                        accepted=True
                    if not accepted:
                        self.unclassified_proposals.append(dict(start=span.start+a,end=span.start+b,
                            surface=text[a:b],proposed_type=None,reason='KNOWN_LIST',decision=decision))
                        continue
                    kind='TECHNICAL_SKILL'  # named identifier or explicit technical scope, not a fallback
                if not concept and slot.kind is None and mixed_role_list(text):continue
                method=NormalizationMethod.EXACT if (kind,key) in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
                if programming_frame and (programming_frame[0]<=a and b<=programming_frame[1]
                        or programming_frame[2]<=a and b<=programming_frame[3]):continue
                add((a,b,kind,concept,method), 'CAPABILITY_OWNER' if slot.kind else
                    'LIST_SIBLING_TYPED' if kind=='TECHNICAL_SKILL' and not concept and (a,b) in line_members and technical_sibling else 'KNOWN_LIST')

        # Source credential syntax outranks the occupation words inside an
        # unknown certificate. Keep vendor/name/level evidence without guessing
        # a taxonomy identity. A repeated level label inherits only its type.
        credential=re.compile(
            r'(?<!\w)(?P<name>(?!(?:The|An|A)\b)[A-Z][A-Za-z0-9.+#-]*(?:\s+(?!Certified\b)[A-Z][A-Za-z0-9.+#-]*){0,3}'
            r'\s+Certified\s+[A-Z][A-Za-z0-9.+#-]*(?:\s+[A-Z][A-Za-z0-9.+#-]*|\s+\d+){0,5})'
        )
        credential_title_ranges=[]
        for hit in credential.finditer(text):
            a,b=hit.span('name')
            if any(c.kind=='CERTIFICATION' and c.concept and a<c.end and c.start<b for c in pool):continue
            short=re.match(r'\s*\((?P<name>[A-Z][A-Z0-9]{1,9})\)',text[b:])
            if short and acronym_matches(short['name'],text[a:b]) and any(
                    c.kind=='CERTIFICATION' and c.concept
                    and (c.start,c.end)==(b+short.start('name'),b+short.end('name')) for c in pool):
                # Keep the approved acronym as the one criterion. Its explicit
                # source expansion supplies type context, not a second atom.
                credential_title_ranges.append((a,b))
                continue
            key=('CERTIFICATION',normalize_taxonomy_text(text[a:b]));concept=self.canonical.get(key) or self.aliases.get(key)
            method=NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
            add((a,b,'CERTIFICATION',concept,method),'CERTIFICATE_OWNER')
            level=re.search(r'(?P<label>[A-Z][A-Za-z-]+)\s+\d+$',hit.group())
            if level:
                tail=re.match(r',\s*(?P<name>'+re.escape(level['label'])+r'\s+\d+)\b',text[b:])
                if tail:add((b+tail.start('name'),b+tail.end('name'),'CERTIFICATION',None,NormalizationMethod.UNRESOLVED),'CERTIFICATE_OWNER')

        # A full title owns embedded technology/short role hits. Lookup the
        # whole span first; absent a reviewed alias, retain its unresolved type.
        from app.services.role_spans import role_spans
        for a, b in role_spans(text):
            if any(left<=a and b<=right for left,right in credential_title_ranges):continue
            # A source-owned composite alternative already keeps its complete
            # specialty and nested choice. A shorter title fragment must not
            # replace it or expose the remaining alternatives as technologies.
            if any(c.kind=='ROLE' and c.reason=='ROLE_ALTERNATIVE'
                   and c.start<=a and b<=c.end for c in pool):continue
            if re.match(r'(?i)\s+(?:industr(?:y|ies)|sectors?)\b',text[b:]):continue
            if any(c.kind=='CERTIFICATION' and c.concept and a<c.end and c.start<b for c in pool):
                continue
            if any(c.owns_span and ((c.kind=='CAPABILITY' and c.start<=a and b<=c.end)
                    or c.kind in {'CERTIFICATION','DEGREE','MAJOR'} and a<c.end and c.start<b) for c in pool):
                continue
            from .source_frames import named_tool_list_context
            if named_tool_list_context(text,a):
                key=('TECHNICAL_SKILL',normalize_taxonomy_text(text[a:b]))
                concept=self.canonical.get(key) or self.aliases.get(key)
                method=NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
                pool=[c for c in pool if not(a<c.end and c.start<b)]
                pool.append(Candidate(a,b,'TECHNICAL_SKILL',concept,method,'TOOL_LIST_OBJECT',5,True))
                continue
            # Keep the strongest approved full title and its local alias proof.
            # It also needs title-owner priority: merely skipping this pass
            # lets a generic management head outrank Project/IT Project Manager.
            approved = [c for c in pool if c.kind=='ROLE' and c.concept and c.start<=a and b<=c.end]
            if approved:
                from dataclasses import replace
                owner = min(approved, key=lambda c: (-(c.end-c.start), c.priority))
                prefix = text[owner.start:a]
                suffix = text[b:owner.end]
                crop_cue = bool(re.fullmatch(r'(?i)\s*(?:(?:vị trí|vai trò|roles?|positions?)\s*:?\s*)?(?:an?\s+)?',prefix)
                                and not suffix.strip())
                promoted = replace(owner, start=a if crop_cue else owner.start,
                                   end=b if crop_cue else owner.end, priority=min(owner.priority,5), owns_span=True)
                old_key = (owner.start, owner.end, owner.concept['concept_id'])
                if old_key in role_expansions:
                    role_expansions.setdefault((promoted.start,promoted.end,owner.concept['concept_id']),role_expansions[old_key])
                pool = [c for c in pool if not (c.kind=='ROLE' and c.concept
                        and c.concept['concept_id']==owner.concept['concept_id']
                        and owner.start<=c.start and c.end<=owner.end)] + [promoted]
                continue
            key = ('ROLE', normalize_taxonomy_text(text[a:b]))
            concept = self.canonical.get(key) or self.aliases.get(key)
            object_context=re.search(r'(?i)\b(?:work(?:ing)? with|using|use|developing|writing|building|maintaining)\b[^.;\n]{0,180}$',text[:a])
            explicit_role=re.search(r'(?i)\b(?:as|positions?|roles?|vị trí|vai trò)\s+(?:an?\s+)?$',text[:a])
            if concept is None and object_context and not explicit_role:
                # An action's object must not reappear as an unknown technology
                # after its spurious role proposal is rejected. A recognized
                # action keeps its predicate as an unresolved capability.
                from .open_world import ACTION_HEAD
                word=text[a:b].split()[0].casefold()
                action=word[:-3] if word.endswith('ing') else word
                is_action=bool(ACTION_HEAD.fullmatch(action) or word.endswith('ing') and ACTION_HEAD.fullmatch(action+'e'))
                pool=[c for c in pool if not (c.concept is None and c.kind=='TECHNICAL_SKILL'
                    and a<=c.start and c.end<=b)]
                if is_action:
                    pool.append(Candidate(a,b,'CAPABILITY',None,NormalizationMethod.UNRESOLVED,'CAPABILITY_OWNER',20,True))
                self.unclassified_proposals.append(dict(start=span.start+a,end=span.start+b,
                    surface=text[a:b],proposed_type=None,reason='WHOLE_ROLE_TITLE',decision='ACTION_OBJECT_NOT_ROLE'))
                continue
            method = NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
            pool = [c for c in pool if not (a < c.end and c.start < b)]
            pool.append(Candidate(a, b, 'ROLE', concept, method, 'WHOLE_ROLE_TITLE', 5, True))

        # A labelled competency owns explanatory prose, while its full clause
        # remains evidence. Tool/list headings have already been segmented.
        label = re.match(r'(?i)^\s*([^:;]{2,80}):\s*(.+)$',text)
        if label and (re.search(r'(?i)\b(?:skills?|abilities|capabilities)\b',label[1]) or re.match(
                r'(?i)(?:capable|ability|expertise|hands.on|strong|experience|maintain\w*|keen|regularly|understanding)\b',label[2])):
            end=label.end(1)
            # The label owns explanatory prose, but a named technology listed in
            # the value ('AI evaluation skills: … like Promptfoo, DeepEval, or
            # Ragas') is a criterion of its own, never prose to discard.
            pool=[c for c in pool if c.end<=end or (c.concept is not None and c.kind=='TECHNICAL_SKILL'
                  and re.search(r'[A-Z0-9+#]',text[c.start:c.end]) is not None)]
            if not pool:
                a,b=label.span(1)
                pool.append(Candidate(a,b,'CAPABILITY',None,NormalizationMethod.UNRESOLVED,'LABEL_PRIMARY',5,True))
        continuation=re.search(r'(?i);\s*both verbal and written\b',text)
        if continuation and re.search(r'(?i)\bcommunication\b',text[:continuation.start()]):
            pool=[c for c in pool if c.end<=continuation.start()]
        # Named objects keep their name; grammatical expertise cues are not
        # aliases. No product/vendor equivalence is invented here.
        for cue in re.finditer(r'(?i:\b(?:knowledgeable about|designing with|knowledge in))\s+(?P<name>[A-Z][\w.+#-]*(?:\s+[A-Z][\w.+#-]*)*)',text):
            a,b=cue.span('name')
            b=a+len(text[a:b].rstrip('.'))
            # The case-insensitive cue must not admit arbitrary lowercase prose.
            while b>a and not text[a:b].split()[-1][:1].isupper():
                b=a+len(text[a:b].rsplit(' ',1)[0]) if ' ' in text[a:b] else a
            if a>=b or not text[a:a+1].isupper():continue
            existing=[c for c in pool if c.start==a and c.end==b and c.concept]
            if existing:continue
            key=('TECHNICAL_SKILL',normalize_taxonomy_text(text[a:b]))
            concept=self.canonical.get(key) or self.aliases.get(key)
            method=NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
            pool=[c for c in pool if not(a<c.end and c.start<b)]
            pool.append(Candidate(a,b,'TECHNICAL_SKILL',concept,method,'NAMED_OBJECT',35,True))
        # Expand a complete, source-declared role alternative only when every
        # member has an approved identity. Unknown specialties retain the
        # original unresolved composite and its scoring guard.
        from .role_alternatives import expanded_alternatives
        for left,right,parts in expanded_alternatives(text,self.canonical,self.aliases):
            pool=[c for c in pool if not(left<c.end and c.start<right)]
            for a,b,concept in parts:
                pool.append(Candidate(a,b,'ROLE',concept,NormalizationMethod.ALIAS,'SCOPED_ROLE_ALTERNATIVE',5,True))
        output_actions={}
        for action in re.finditer(r'(?i)(?:[:,]\s*)(?P<verb>review|rà soát)(?=\s*[,;.]|$)',text):
            owner=re.search(r'(?i)(?:chất lượng\s+đầu ra|output\s+quality|quality\s+of\s+(?:the\s+)?output)[^:;]*:',text[:action.start('verb')])
            if not owner:continue
            a,b=action.span('verb')
            pool=[c for c in pool if not(c.concept is None and a<c.end and c.start<b)]
            pool.append(Candidate(a,b,'CAPABILITY',None,NormalizationMethod.UNRESOLVED,'CAPABILITY_OWNER',20,True))
            output_actions[a,b]=text[owner.start():owner.end()-1]
        cleaned=[]
        for c in pool:
            a,b=c.start,c.end
            if c.kind=='TECHNICAL_SKILL':
                surface=text[a:b]
                if re.fullmatch(r'(?i)(?:strong\s+)?proficiency|at minimum|highly|various',surface):continue
                if re.fullmatch(r'(?i)v\d+(?:/v?\d+)*',surface) and any(x.kind=='TECHNICAL_SKILL' and x.start<a and x.concept for x in pool):continue
                if re.search(r'(?i)\b(?:in|at|based in|located in)\s+[A-Z][\w ]{1,50},\s*$',text[:a]) and re.fullmatch(r'[A-Z]{2}',surface):continue
                if c.concept is None:
                    scaffold=re.match(r'(?i)(?:strong|highly|various)\s+',surface)
                    if scaffold:a+=scaffold.end()
            cleaned.append(Candidate(a,b,c.kind,c.concept,c.method,c.reason,c.priority,c.owns_span))
        pool=cleaned

        # A local ITIL gloss explains the named framework. Its internal words
        # do not introduce separate industry or academic requirements.
        if itil_glosses:
            pool = [c for c in pool if not any(a <= c.start and c.end <= b for a, b in itil_glosses)]
        if activity_span:
            a, b = activity_span
            pool = [c for c in pool if c.reason == 'EXPERIENCE_ACTIVITY_OWNER' or not (c.start < b and a < c.end)]

        # An explicitly expanded acronym owns its parenthetical occurrence.
        # Resolve against the expansion in this clause, including when the
        # dictionary already resolved the acronym to a different concept.
        # This never installs a global alias or affects a later occurrence.
        for definition in re.finditer(r'\(\s*([A-Z][A-Z0-9]{1,7})\s*\)', text):
            edge=len(text[:definition.start()].rstrip())
            from .source_frames import aligned_short_form
            def local_definition(candidate):
                if acronym_matches(definition[1],text[candidate.start:candidate.end]):return True
                if candidate.kind!='TECHNICAL_SKILL' or not aligned_short_form(
                        definition[1],text[candidate.start:candidate.end]):return False
                return not any(other.concept and other.concept['concept_id']!=candidate.concept['concept_id']
                    and definition.start(1)<=other.start and other.end<=definition.end(1) for other in pool)
            expansions=[c for c in pool if c.end==edge and c.concept
                and local_definition(c)]
            if not expansions:continue
            owner=min(expansions,key=lambda c:(c.priority,-(c.end-c.start)))
            a,b=definition.span(1)
            pool=[c for c in pool if not(a<c.end and c.start<b)]
            pool.append(Candidate(a,b,owner.kind,owner.concept,NormalizationMethod.ALIAS,
                'LOCAL_ACRONYM_DEFINITION',5,True))

        # Explanatory objects of a named competency are not independent tool
        # requirements. Keep the whole clause as evidence; resume at a new
        # explicit skill cue so a later independent requirement survives.
        explanation=re.search(r'(?i)\bskills?\s+(?:to\s+(?:liaise|communicate|coordinate)\b|including\b)',text)
        if explanation and any(c.concept and c.end<=explanation.start()+len('skills') for c in pool):
            tail=explanation.end()
            independent=re.search(r'(?i);|\b(?:and\s+)?(?:proficiency in|knowledge of|experience with|thành thạo|sử dụng)\b',text[tail:])
            stop=tail+independent.start() if independent else len(text)
            pool=[c for c in pool if not(c.kind=='TECHNICAL_SKILL' and tail<=c.start<stop)]

        # All discovery branches contribute candidates; arbitration is centralized.
        mentions = []
        language_purpose = re.search(r'\b(?:sufficient|adequate)\s+for\b', text, re.I) if language_spans else None
        if language_purpose:
            pool = [c for c in pool if c.start < language_purpose.start()]
        if purpose is not None:
            pool=[c for c in pool if c.start<purpose]
        from app.services.skill_candidate_policy import valid_skill_surface, duration_word, skill_context_is_safe
        # Strong industry labels establish type for an unseen compact name.
        # Do not use a vague field/domain cue as the same kind of assertion.
        from app.services.source_candidates import GRAMMATICAL_ITEMS
        industry_slots=[]
        for candidate in pool:
            if candidate.concept or candidate.kind not in (None,'TECHNICAL_SKILL'):continue
            if _major_context(text,candidate.end):continue
            surface=text[candidate.start:candidate.end]
            match=(re.fullmatch(r'(?i:ngành|industr(?:y|ies)|sectors?)\s*:?\s*(?P<name>[\w.+#/-]+(?:[ \t]+[\w.+#/-]+){0,3})',surface)
                   or re.fullmatch(r'(?P<name>[\w.+#/-]+(?:[ \t]+[\w.+#/-]+){0,3})\s+(?i:industr(?:y|ies)|sectors?)',surface))
            if not match:continue
            words=match['name'].casefold().split()
            if any(w in GRAMMATICAL_ITEMS or w in {'knowledge','experience','skills','lĩnh','vực'} for w in words):continue
            a=candidate.start+match.start('name');b=candidate.start+match.end('name')
            key=('INDUSTRY',normalize_taxonomy_text(text[a:b]))
            concept=self.canonical.get(key) or self.aliases.get(key)
            method=NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED
            industry_slots.append(Candidate(a,b,'INDUSTRY',concept,method,'EXPLICIT_INDUSTRY_SLOT',30))
        pool.extend(industry_slots)
        # In a learning relationship, 'industry experts/veterans' names other
        # people, not an industry-employment condition on the applicant. Keep
        # the entire willingness predicate as a source-owned soft requirement;
        # no taxonomy identity or automatic proof is invented for it.
        for learning in re.finditer(
                r'(?i)\b(?:a\s+)?(?:(?:keen|strong)\s+)?(?:desire|willingness|eagerness)\s+to\s+learn\s+from\s+'
                r'(?:our|their|the)\s+(?:industry\s+)?(?:veterans|experts|professionals|colleagues|team(?:\s+members)?)\b',text):
            a,b=learning.span()
            pool=[c for c in pool if not (a<=c.start and c.end<=b)]
            pool.append(Candidate(a,b,'SOFT_SKILL',None,NormalizationMethod.UNRESOLVED,
                                  'SOFT_SKILL_PATTERN',5,True))
        learning_topic = re.fullmatch(
            r'(?i)\s*((?:an?\s+)?(?:desire|willingness|eagerness)\s+to\s+learn\s+'
            r'(?:more\s+)?about\s+[^.;!?]+?)\s*[.!?]?\s*', text)
        if learning_topic:
            a, b = learning_topic.span(1)
            pool = [c for c in pool if not (a <= c.start < c.end <= b)]
            pool.append(Candidate(a,b,'SOFT_SKILL',None,NormalizationMethod.UNRESOLVED,
                                  'SOFT_SKILL_PATTERN',5,True))
        applicant_disposition = re.fullmatch(
            r'(?i)\s*((?:interest in\s+[^.;!?]+?\s+and\s+(?:a\s+)?commitment to|'
            r'your dedication to|you bring both vision and practical know-how in)\s+[^.;!?]+?)\s*[.!?]?\s*', text)
        if applicant_disposition and not any(candidate.concept for candidate in pool):
            a, b = applicant_disposition.span(1)
            pool = [c for c in pool if not (a <= c.start < c.end <= b)]
            pool.append(Candidate(a,b,'SOFT_SKILL',None,NormalizationMethod.UNRESOLVED,
                                  'SOURCE_APPLICANT_DISPOSITION',5,True))
        unspecified_degree = re.match(r'(?i)\s*(?:an?\s+)?(?P<degree>degree)(?=\s+in\s+)', text)
        if unspecified_degree and span.section == 'preferred':
            from app.services.qualification_choice import UNQUANTIFIED
            if UNQUANTIFIED.search(text):
                a, b = unspecified_degree.span('degree')
                pool.append(Candidate(a,b,'DEGREE',None,NormalizationMethod.UNRESOLVED,
                                      'SOURCE_DEGREE_LEVEL_UNSPECIFIED',5,True))
        from .relations import counted_source_members
        counted=counted_source_members(text,[(c.start,c.end) for c in pool if c.concept])
        if counted:
            for left,right in counted[1]:
                opening=text.find('(',left,right)
                if opening<0:continue
                end=opening
                while end>left and text[end-1].isspace():end-=1
                # Keep an unseen named field head separate from known examples.
                # A resolved subspan still owns its established interpretation.
                if any(c.concept and left<c.end and c.start<end for c in pool):continue
                if re.fullmatch(r'[A-Z][\w.+#/-]*(?:\s+[A-Z][\w.+#/-]*){0,5}',text[left:end]):
                    pool.append(Candidate(left,end,'TECHNICAL_SKILL',None,NormalizationMethod.UNRESOLVED,
                                          'COUNTED_FIELD_HEAD',52))
        from .admission import jd_alias_context_safe
        from .constraints import DURATION
        pool=[c for c in pool if not DURATION.fullmatch(text[c.start:c.end].strip()) and valid_skill_surface(text[c.start:c.end],c.kind)
            and jd_alias_context_safe(text,c.start,c.end,c.kind)
            and skill_context_is_safe(text,c.start,c.end,c.kind,(c.concept or {}).get('canonical'))
            and (not (c.kind=='LANGUAGE' or (c.kind=='TECHNICAL_SKILL' and not c.concept)) or skill_context_is_safe(document.canonical_text,span.start+c.start,span.start+c.end,c.kind,(c.concept or {}).get('canonical')))
            and not (c.kind=='TECHNICAL_SKILL' and duration_word(text,c.start,c.end))]
        # A role-list label is structure, while the following named roles remain
        # evidence. Limit this to explicit experience syntax and actual roles.
        role_label = re.search(r'(?i)\bexperience\s+(?:in|as)\s+(?:the\s+)?(?P<label>positions?|roles?)\s*:', text)
        if role_label and any(c.kind == 'ROLE' and c.start >= role_label.end() for c in pool):
            a, b = role_label.span('label')
            pool = [c for c in pool if not (a <= c.start and c.end <= b)]
        from .admission import admission
        uncertain_fields=[]
        if span.section!='industry_requirements':
            for candidate in pool:
                if candidate.kind not in (None,'INDUSTRY','TECHNICAL_SKILL') or candidate.concept:continue
                prefix=re.split(r'[.;\n]',text[:candidate.start])[-1]
                surface=text[candidate.start:candidate.end]
                vague=(re.search(r'(?i)\b(?:lĩnh vực|domains?|fields?)\s*(?:of\s+)?$',prefix)
                       or re.match(r'(?i)\s+(?:domains?|fields?)\b',text[candidate.end:])
                       or re.match(r'(?i)^(?:lĩnh vực|domains?|fields?)\s+',surface)
                       or re.search(r'(?i)\s+(?:domains?|fields?)$',surface))
                declared=re.search(r'(?i)\b(?:ngành|industr(?:y|ies)|sectors?)\s*:?\s*$',prefix) or re.match(r'(?i)\s+(?:industr(?:y|ies)|sectors?)\b',text[candidate.end:])
                stronger=any(slot.start<candidate.end and candidate.start<slot.end for slot in industry_slots)
                if vague and not declared and not stronger:uncertain_fields.append(candidate)
        if uncertain_fields:
            for candidate in uncertain_fields:
                self.unclassified_proposals.append(dict(start=span.start+candidate.start,end=span.start+candidate.end,
                    surface=text[candidate.start:candidate.end],proposed_type=None,reason='SOURCE_FIELD_CONTEXT',
                    decision='SOURCE_FIELD_TYPE_UNRESOLVED'))
            retained=[]
            recorded={(p['start'],p['end']) for p in self.unclassified_proposals}
            for c in pool:
                uncertain=not c.concept and c.kind in (None,'INDUSTRY','TECHNICAL_SKILL') and any(c.start<f.end and f.start<c.end for f in uncertain_fields)
                if not uncertain:
                    retained.append(c);continue
                bounds=(span.start+c.start,span.start+c.end)
                if bounds not in recorded:
                    self.unclassified_proposals.append(dict(start=bounds[0],end=bounds[1],surface=text[c.start:c.end],
                        proposed_type=None,reason='SOURCE_FIELD_CONTEXT',decision='SOURCE_FIELD_TYPE_UNRESOLVED'))
                    recorded.add(bounds)
            pool=retained
        from app.services.interaction_frames import interaction_frames,singular_role_title,POLICY as INTERACTION_POLICY
        interactions=interaction_frames(text,development_teams=True);interaction_members=[]
        for frame in interactions:
            concept=self.canonical.get(('SOFT_SKILL',normalize_taxonomy_text('Hợp tác')))
            pool.append(Candidate(frame.predicate_start,frame.predicate_end,'SOFT_SKILL',concept,
                NormalizationMethod.ALIAS if concept else NormalizationMethod.UNRESOLVED,'INTERACTION_PREDICATE_OWNER',3,True))
            self.interaction_context_ranges.extend((span.start+a,span.start+b) for a,b in frame.context_ranges())
            for a,b in frame.members:
                key=('ROLE',normalize_taxonomy_text(singular_role_title(text[a:b])))
                role=self.canonical.get(key) or self.aliases.get(key)
                pool.append(Candidate(a,b,'ROLE',role,NormalizationMethod.ALIAS if role else NormalizationMethod.UNRESOLVED,
                    'INTERACTION_RECIPIENT',4,True))
                interaction_members.append((a,b,frame))
        from .preference_scope import owned_preferred_identifier
        bounds=owned_preferred_identifier(document.canonical_text,span.start,span.end) if span.section=='preferred' else None
        if bounds is not None:
            left,right=bounds
            if not any(c.concept and left<c.end and c.start<right for c in pool):
                pool.append(Candidate(left,right,'TECHNICAL_SKILL',None,NormalizationMethod.UNRESOLVED,
                                      'SOURCE_IDENTIFIER',35))
        from .constraints import DURATION
        from app.services.source_criteria import predicates,owned_modifiers
        quantities=[m.span() for m in DURATION.finditer(text)]
        from app.services.source_actions import action_frame,unquantified_experience
        action=action_frame(text, include_knowledge=True) if span.section not in NON_ACTIVE_SECTIONS and not quantities else None
        if action is not None:
            from app.services.source_criteria import whole_predicate
            from app.services.source_skill_labels import LABELS
            if whole_predicate(text[action.start:action.end]) is not None:
                # A translated action head cannot truncate an already provable
                # action/object frame. Explicit product/tool names still win.
                pool=[c for c in pool if not(c.concept and c.kind=='TECHNICAL_SKILL'
                      and c.start==action.start and c.end<action.end
                      and LABELS.get(normalize_taxonomy_text(text[c.start:c.end]))==c.concept['canonical'])]
        action_owners={}
        if action is not None and not any(c.concept and (c.start<=action.start and action.end<=c.end
                or c.kind in ('ROLE','MAJOR','DEGREE','INDUSTRY','CERTIFICATION','LANGUAGE')
                and c.start<action.end and action.start<c.end) for c in pool):
            # Existing technical-object rules remain authoritative for known
            # named objects. New literal action objects retain their full scope.
            technical_objects=[c for c in pool if c.kind=='TECHNICAL_SKILL' and c.concept
                               and action.start<=c.start<c.end<=action.end]
            if not technical_objects:
                left=min([action.start,*[c.start for c in pool if c.concept
                          and c.kind=='SOFT_SKILL' and c.start<action.start<c.end<=action.end]])
                if action.modality == 'KNOWLEDGE':
                    # The modality is part of this owner. Dropping the lead-in
                    # would let a literal action proof treat knowledge as ability.
                    left = len(text)-len(text.lstrip())
                pool.append(Candidate(left,action.end,'CAPABILITY',None,NormalizationMethod.UNRESOLVED,
                                      'SOURCE_ACTION_OWNER',17,True))
                action_owners[left,action.end]=action
        generic_experience=unquantified_experience(text) if span.section not in NON_ACTIVE_SECTIONS else None
        if generic_experience:
            bounds=generic_experience.span('vi' if generic_experience['vi'] else 'en')
            pool.append(Candidate(*bounds,'CAPABILITY',None,NormalizationMethod.UNRESOLVED,
                                  'UNQUANTIFIED_EXPERIENCE_OWNER',17,True))
        modifiers=list(owned_modifiers(text,[(c.start,c.end,c.kind,str(c.start)) for c in pool if c.concept]))
        pool=[c for c in pool if not (not c.concept and c.kind in (None,'TECHNICAL_SKILL')
              and any(a<=c.start and c.end<=b for a,b in [*quantities,*[(a,b) for a,b,_ in modifiers]]))]
        if span.section not in NON_ACTIVE_SECTIONS and not quantities:
            for predicate in predicates(text):
                # A complete known owner (including its qualifier) remains authoritative.
                if any(c.concept and c.start<=predicate.start and predicate.end<=c.end for c in pool):continue
                # Product policy: an approved technical object is the criterion,
                # rather than a second action wrapper around the same object.
                if any(c.kind=='TECHNICAL_SKILL' and c.concept
                       and predicate.start<=c.start<c.end<=predicate.end for c in pool):continue
                from app.services.source_criteria import whole_predicate
                owner_start=predicate.start
                crossing=[c for c in pool if c.concept and c.start<predicate.start<c.end<=predicate.end]
                if any(whole_predicate(text[c.start:predicate.end]) is None for c in crossing):continue
                if crossing:owner_start=min(c.start for c in crossing)
                if any(c.kind in ('ROLE','MAJOR','DEGREE','INDUSTRY','CERTIFICATION','LANGUAGE')
                       and c.start<predicate.end and predicate.start<c.end for c in pool):continue
                if any(c.kind=='CAPABILITY' and c.owns_span and c.start<=predicate.start and predicate.end<=c.end
                       and (c.start,c.end)!=(predicate.start,predicate.end) for c in pool):continue
                pool.append(Candidate(owner_start,predicate.end,'CAPABILITY',None,NormalizationMethod.UNRESOLVED,
                                      'SOURCE_PREDICATE',18,True))
        from app.services.source_names import names as source_names
        from app.services.source_names import compound_names
        if span.section not in NON_ACTIVE_SECTIONS:
            for a,b in compound_names(text):
                contained=[c for c in pool if c.concept and a<=c.start<c.end<=b]
                if (not contained or len({c.concept['concept_id'] for c in contained})>1
                        or any(c.concept and c.start<b and a<c.end
                               and not (a<=c.start<c.end<=b) for c in pool)
                        or any(c.start==a and c.end==b for c in contained)
                        or any(c.kind!='TECHNICAL_SKILL' for c in contained)):
                    continue
                pool.append(Candidate(a,b,'TECHNICAL_SKILL',None,NormalizationMethod.UNRESOLVED,
                                      'SOURCE_COMPOUND_NAME_OWNER',32,True))
        source_literals={}
        if span.section not in NON_ACTIVE_SECTIONS:
            for ref in source_names(text):
                if any(c.start<ref.end and ref.start<c.end and (c.concept or c.reason.startswith('TAXONOMY') or c.kind in ('ROLE','MAJOR','DEGREE','INDUSTRY','CERTIFICATION','LANGUAGE')) for c in pool):continue
                key=('TECHNICAL_SKILL',normalize_taxonomy_text(text[ref.start:ref.end]))
                known=self.canonical.get(key) or self.aliases.get(key)
                if known is not None:
                    # A name the pinned taxonomy already knows is that concept,
                    # never a new literal that would conflict with it.
                    pool.append(Candidate(ref.start,ref.end,'TECHNICAL_SKILL',known,
                        NormalizationMethod.EXACT if key in self.canonical else NormalizationMethod.ALIAS,
                        'SOURCE_LITERAL_KNOWN_CONCEPT',21,True))
                    continue
                source_literals[ref.start,ref.end]=ref
                # A literal identifies an argument; it must not replace an
                # enclosing action owner (priority 20) or prove that action.
                pool.append(Candidate(ref.start,ref.end,'TECHNICAL_SKILL',None,NormalizationMethod.UNRESOLVED,'SOURCE_LITERAL_OWNER',21,True))
        from app.services.source_names import HEAD as TYPED_OBJECT_HEAD
        source_class_context=set()
        counted_field_context=bool(re.search(r'(?i)\b(?:at least|minimum|tối thiểu|ít nhất)\s+(?:[2-9]|two|three|four|five|hai|ba)\s+(?:of|trong)\b',text))
        if not counted_field_context and not quantities:
            for head in TYPED_OBJECT_HEAD.finditer(text):
                # An illustrative head is the requirement owner. Its following
                # examples are arguments, so removing the head loses the criterion.
                from app.services.illustrative_scope import EXAMPLE_INTRO
                if EXAMPLE_INTRO.search(head.group()):continue
                next_head=TYPED_OBJECT_HEAD.search(text,head.end())
                end=next_head.start() if next_head else len(text)
                if any(c.kind=='TECHNICAL_SKILL' and head.end()<=c.start<c.end<=end for c in pool):
                    source_class_context.update((c.start,c.end) for c in pool if c.kind=='TECHNICAL_SKILL' and head.start()<=c.start<c.end<=head.end())
        # Apply the same technical-object policy to all capability owners,
        # including open-world and rule-pattern candidates, not only predicates.
        technical=[c for c in pool if c.kind=='TECHNICAL_SKILL' and c.concept]
        ability_owners={(c.start,c.end) for c in pool if c.kind=='CAPABILITY' and c.owns_span
                        and _ability_owner(text,c.start)}
        # Preserve separate alternative actions with their own arguments. A
        # single 'build services using Python' retains the established technical
        # criterion policy; it is not a coordinated pair of capability owners.
        coordinated_ability = len(ability_owners)>1 and bool(re.search(r'(?i)\b(?:or|hoặc|hay)\b',text))
        pool=[c for c in pool if not (c.kind=='CAPABILITY' and c.concept is None
              and any(c.start<=t.start<t.end<=c.end for t in technical)
              and not (coordinated_ability and (c.start,c.end) in ability_owners))]
        # Recover the noun before a new applicant predicate; do not save a
        # whole sentence as a technology or turn its grammatical tail into a
        # missing-concept review. Following objects have their own candidates.
        from dataclasses import replace
        from .admission import applicant_predicate_boundary
        bounded=[]
        for c in pool:
            cut=applicant_predicate_boundary(text[c.start:c.end]) if c.kind=='TECHNICAL_SKILL' and not c.concept else None
            if cut is not None:
                end=c.start+len(text[c.start:c.start+cut].rstrip(' ,'))
                if end<=c.start:continue
                c=replace(c,end=end)
            bounded.append(c)
        pool=bounded
        admitted=[]
        known_technical_ranges=[(c.start,c.end) for c in pool if c.kind=='TECHNICAL_SKILL' and c.concept]
        for candidate in pool:
            accepted,decision=admission(candidate,text,known_technical_ranges=known_technical_ranges)
            if accepted:
                admitted.append(candidate)
            else:
                self.unclassified_proposals.append(dict(start=span.start+candidate.start,
                    end=span.start+candidate.end,surface=text[candidate.start:candidate.end],
                    proposed_type=candidate.kind,reason=candidate.reason,decision=decision))
        for candidate, reasons in resolve(admitted,text=text):
            a, b, kind, concept, method = candidate.row
            # Capitalization alone does not turn an English verb or executive
            # grade into a technology name. Keep explicit technology contexts.
            if kind == 'TECHNICAL_SKILL':
                surface = text[a:b].casefold()
                tail = text[b:]
                if ((surface == 'go' and re.match(r'\s+(?:the|an?)\s+', tail, re.I))
                        or (surface == 'c' and re.match(r'[-–]level\b', tail, re.I))
                        or (surface == 'express' and re.match(r'\s+(?:your|our|their|his|her)\b', tail, re.I))):
                    continue
            if kind == 'TECHNICAL_SKILL' and concept is None:
                surface = text[a:b]
                # A candidate crossing a closing parenthesis cannot own its
                # preceding domain list; retain the original clause for review.
                if surface.count('(') != surface.count(')'):
                    continue
                # Coordinated generic heads share the scoped design object.
                if (surface.casefold() in {'integration', 'development'}
                        and re.search(r'\bdesign\s+and\s*$', text[:a], re.I)):
                    continue
            from .relations import equivalence_phrase_only
            if equivalence_phrase_only(text[a:b]) and not concept:
                # A free-standing source name in a typed field is not an OR
                # modifier merely because its spelling is "Similar".
                bare_comparison=text[a:b].casefold() in ('similar','equivalent')
                attached=bool(re.search(r'(?i)(?:\b(?:or|hoặc|hay)|,)\s*$',text[:a]))
                if not bare_comparison or attached:continue
            ev = evidence(document, document_id, span.start + a, span.start + b, span.section, parent)
            owner_proof=alias_owner_proofs.get((a,b,kind,concept['concept_id'])) if concept else None
            if owner_proof:reasons.append('SOURCE_OWNER_CONTEXT')
            if (a,b) in source_class_context:reasons.append('SOURCE_CLASS_CONTEXT')
            metadata={'source_owner_'+key:value for key,value in owner_proof.items()} if owner_proof else {}
            if (a,b) in output_actions:
                metadata.update(source_owned_action='OUTPUT_REVIEW_V1',source_action_object=output_actions[a,b])
            if (a,b) in action_owners and 'SOURCE_ACTION_OWNER' in reasons:
                import json
                metadata['source_action_frame']=json.dumps(action_owners[a,b].details(),ensure_ascii=False)
            if 'UNQUANTIFIED_EXPERIENCE_OWNER' in reasons:
                metadata['unquantified_experience']='GENERIC_UNQUANTIFIED'
            if (a,b) in source_literals and 'SOURCE_LITERAL_OWNER' in reasons:
                from app.services.source_names import POLICY as SOURCE_LITERAL_POLICY
                metadata.update(source_literal_policy=SOURCE_LITERAL_POLICY,source_literal_namespace=source_literals[a,b].namespace)
            if (a,b) in class_frames:metadata.update(class_frames[a,b].proof(text,span.start))
            if concept:metadata.update(alias_anchor_proofs.get((a,b,kind,concept['concept_id']),{}))
            expansion=role_expansions.get((a,b,concept['concept_id'])) if concept else None
            if expansion:metadata.update(expansion.proof(text,span.start))
            for left,right,frame in interaction_members:
                if left<=a and b<=right:
                    metadata.update(interaction_policy=INTERACTION_POLICY,
                        interaction_owner_id=stable_id('mention',document_id,span.start+frame.predicate_start,span.start+frame.predicate_end,'SOFT_SKILL'),
                        interaction_recipient_start=span.start+left,interaction_recipient_end=span.start+right)
            if kind=='ROLE' and (a,b) in management:
                claim=management[a,b]
                if text[a:b].casefold()=='lead':
                    concept=self.canonical.get(('ROLE',normalize_taxonomy_text('Manager')))
                    if concept:
                        method=NormalizationMethod.ALIAS
                        metadata['normalization_policy']='EXPLICIT_BARE_LEAD_IS_GENERIC_MANAGEMENT_V1'
                if 'GENERIC_MANAGEMENT_ROLE' not in reasons:reasons.append('GENERIC_MANAGEMENT_ROLE')
                metadata.update(scope_kind='GENERIC_MANAGEMENT',duration_start=span.start+claim.duration_start,
                                duration_end=span.start+claim.duration_end)
            mentions.append(EntityMention(
                id=stable_id('mention', document_id, ev.start, ev.end, kind),
                entity_type=EntityType(kind), surface=ev.text,
                concept_id=concept['concept_id'] if concept else None,
                canonical_name=concept['canonical'] if concept else None,
                normalization_method=method, normalization_score=1.0 if concept else None,
                evidence=ev, detection_reasons=reasons,
                detection_metadata=metadata))
        if ambiguous and class_frames:
            # A reviewed source-owned class has already arbitrated the homonym
            # inside its span (e.g. financial software vs a finance major).
            # Unrelated unresolved collisions retain their original review.
            ambiguous=any(not any(f.start<=a and b<=f.end for f in class_frames.values())
                          for a,b in ambiguous_spans)
        return mentions, ambiguous
