import copy
from dataclasses import dataclass
from typing import Literal, Protocol

from app.domain.entity import EntityMention
from app.services.taxonomy_service import TaxonomyGraph

SemanticRelation = Literal['RELATED', 'EQUIVALENT', 'UNRELATED']


class SemanticProvider(Protocol):
    def compare(self, candidate: EntityMention, required: EntityMention, *, taxonomy_version: str) -> SemanticRelation | None:
        """Thresholded relatedness, not a numerical fit score; None = unavailable."""
        ...


class NumericSemanticProvider(Protocol):
    min_similarity: float
    model_name: str
    def compare(self, requirement_text: str, evidence_text: str) -> float | None: ...


@dataclass(frozen=True)
class Link:
    mention: EntityMention
    method: str
    equivalent: bool = False
    similarity: float | None = None
    semantic_model: str | None = None
    semantic_threshold: float | None = None
    relation_type: str | None = None
    relation_direction: str | None = None
    relation_path: tuple[str, ...] = ()
    semantic_revision: str | None = None


class ConceptMatcher:
    def __init__(self, taxonomy, semantic=None):
        if not taxonomy.version:
            raise ValueError('Load a PUBLISHED pinned taxonomy before matching')
        self.version, self.concepts = taxonomy.version, copy.deepcopy(taxonomy.by_id)
        self.semantic = semantic
        self.graph = TaxonomyGraph(self.concepts)

    def approved(self, mention):
        concept = self.concepts.get(mention.concept_id)
        return concept if concept and concept['entity_type'] == mention.entity_type and mention.normalization_method in ('EXACT', 'ALIAS', 'RECRUITER_SELECTED','SEMANTIC') else None

    def direct(self, candidate, required):
        if candidate.entity_type != required.entity_type:
            return None
        c, r = self.approved(candidate), self.approved(required)
        if c and r and c['concept_id'] == r['concept_id']:
            semantic=[m for m in (candidate,required) if m.normalization_method=='SEMANTIC']
            if semantic:
                return Link(candidate,'SEMANTIC',False,min(m.normalization_score or 0 for m in semantic),
                    semantic[0].detection_metadata.get('model','MiniLM'),.86,
                    semantic_revision=semantic[0].detection_metadata.get('revision'))
            return Link(candidate, 'ALIAS' if 'ALIAS' in (candidate.normalization_method, required.normalization_method) else 'EXACT', True)
        return None

    def grouped(self, candidate, required):
        if candidate.entity_type != required.entity_type:
            return None
        c, r = self.approved(candidate), self.approved(required)
        if not c or not r:
            return None
        group = bool(c.get('group')) and c.get('group') == r.get('group')
        relation = self.graph.resolve(c['concept_id'], r['concept_id'])
        if relation:
            return Link(candidate, 'GROUP', relation['equivalent'], relation_type=relation['type'],
                        relation_direction=relation['direction'], relation_path=tuple(relation['path']))
        # 'work under pressure' is not 'enthusiasm': a shared soft-skill group is
        # classification, not evidence of the required trait (reviewed relations above still count).
        if group and required.entity_type != 'SOFT_SKILL':
            return Link(candidate, 'GROUP', False, relation_type='SAME_GROUP', relation_direction='SYMMETRIC')
        return None

    def generic_group_candidates(self, required, candidates, *, context=None):
        """Explicit category choice, never evidence of named-tool equivalence."""
        root = self.approved(required)
        from app.services.software_classes import TOOL_CLASSES,purpose_proven
        if root and root['entity_type']=='TECHNICAL_SKILL' and root['canonical'] in TOOL_CLASSES:
            links=[]
            for candidate in sorted(candidates,key=lambda m:m.id):
                if 'CV_SOFTWARE_CLASS_OBJECT_CONTEXT' in candidate.detection_reasons:continue
                if candidate.entity_type not in ('TECHNICAL_SKILL','CAPABILITY'):continue
                if candidate.entity_type=='CAPABILITY' and 'CV_NARRATIVE_EVIDENCE' not in candidate.detection_reasons:continue
                direct=self.direct(candidate,required)
                if direct:links.append(direct);continue
                concept=self.approved(candidate)
                relation=self.graph.resolve(concept['concept_id'],root['concept_id']) if concept and candidate.normalization_method in ('EXACT','ALIAS','RECRUITER_SELECTED') else None
                if relation and relation['type']=='SPECIALIZATION_OF' and relation['direction']=='NARROWER':
                    links.append(Link(candidate,'GROUP',False,relation_type='GROUP_MEMBERSHIP',relation_direction='CLASSIFICATION',relation_path=tuple(relation['path'])))
                elif purpose_proven(candidate,root['canonical'],context):
                    links.append(Link(candidate,'GROUP',False,relation_type='GROUP_MEMBERSHIP',relation_direction='SOURCE_TOOL_PURPOSE'))
            return links
        groups = {'Backend Development': 'BACKEND', 'Frontend Development': 'FRONTEND',
                  'Programming': 'PROGRAMMING_LANGUAGE'}
        if not root or root['entity_type'] != 'TECHNICAL_SKILL' or root['canonical'] not in groups:
            return None
        links = []
        for candidate in sorted(candidates, key=lambda m: m.id):
            exact = self.direct(candidate, required)
            if exact:
                links.append(exact)
                continue
            concept = self.approved(candidate)
            if concept and concept['entity_type'] == 'TECHNICAL_SKILL' and concept.get('group') == groups[root['canonical']]:
                links.append(Link(candidate, 'GROUP', False, relation_type='GROUP_MEMBERSHIP',
                                  relation_direction='CLASSIFICATION'))
        return links

    def semantic_relation(self, candidate, required):
        if candidate.entity_type != required.entity_type or self.semantic is None:
            return None
        if hasattr(self.semantic, 'min_similarity'):
            # Numeric providers never invent a discrete equivalence decision.
            return None
        answer = self.semantic.compare(candidate.model_copy(deep=True), required.model_copy(deep=True), taxonomy_version=self.version)
        if answer is not None and answer not in ('RELATED', 'EQUIVALENT', 'UNRELATED'):
            raise ValueError('Semantic provider must return RELATED/EQUIVALENT/UNRELATED/None')
        return answer

    def candidates(self, required, candidates, warnings=None, contexts=None):
        """Across ALL evidence, finish higher-authority tiers before fallback."""
        compatible = sorted((c for c in candidates if c.entity_type == required.entity_type), key=lambda m: m.id)
        for matcher in (self.direct, self.grouped):
            links = [link for c in compatible if (link := matcher(c, required))]
            if links:
                return links
        if self.semantic is not None and hasattr(self.semantic, 'min_similarity'):
            # Multilingual evidence fallback, not a new taxonomy alias/equivalence.
            if self.approved(required) is None or required.entity_type not in ('TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY'):
                return []
            kinds = ({'TECHNICAL_SKILL', 'CAPABILITY'} if required.entity_type in ('TECHNICAL_SKILL', 'CAPABILITY')
                     else {'SOFT_SKILL'})
            threshold = getattr(self.semantic, 'match_min_similarity', .65)
            from app.services.semantic.sentence_transformer_provider import valid_similarity
            links = []
            for candidate in sorted(candidates, key=lambda m: m.id):
                from app.services.semantic.guards import GENERIC_TECH,equivalent_label
                root=self.approved(required)
                if root and root['entity_type']=='TECHNICAL_SKILL' and root['canonical'].casefold() not in GENERIC_TECH:
                    if not equivalent_label(candidate.surface,root):continue
                candidate_concept=self.approved(candidate)
                if (root and candidate_concept and root['canonical'].casefold() in GENERIC_TECH
                    and candidate_concept['canonical'].casefold() in GENERIC_TECH
                    and root['concept_id']!=candidate_concept['concept_id']):
                    continue
                if root and 'testing' in root['canonical'].casefold():
                    import re
                    if not re.search(r'(?i)\b(?:testing|test cases?|test automation|kiểm thử|selenium|playwright|cypress|pytest)\b',candidate.surface+' '+(contexts or {}).get(candidate.id,'')):
                        continue
                # An unknown item in a generic CV Skills list has only a
                # heuristic type. Allow multilingual evidence to cross skill
                # types, but never cross into credentials/roles/industries.
                # A taxonomy surface or a typed sub-heading ('Framework') already
                # fixes the type, so only a truly untyped Skills item may cross.
                unknown_skill = (candidate.normalization_method == 'UNRESOLVED'
                    and candidate.entity_type in ('TECHNICAL_SKILL', 'SOFT_SKILL', 'CAPABILITY')
                    and candidate.evidence.section == 'SKILLS'  # a work sentence has a typed context
                    and not {'CV_TAXONOMY', 'CV_TYPED_SECTION', 'CV_SOURCE_STRUCTURE'} & set(candidate.detection_reasons or ()))
                if (candidate.entity_type not in kinds and not unknown_skill or
                        getattr(candidate, 'assertion', None) not in ('USED', 'STATED', 'LEARNING', 'ASPIRATIONAL') or
                        candidate.evidence.section not in ('SKILLS', 'WORK_EXPERIENCE', 'PROJECTS', 'CAREER_OBJECTIVE')):
                    continue
                try:
                    similarity = valid_similarity(self.semantic.compare(required.surface, candidate.surface))
                    context = (contexts or {}).get(candidate.id,'')
                    if similarity is not None and context.strip():
                        contextual = valid_similarity(self.semantic.compare(required.surface,context[:600]))
                        if contextual is not None:
                            similarity = .8*similarity+.2*contextual
                except Exception:
                    similarity = None
                if similarity is None and warnings is not None and 'SEMANTIC_UNAVAILABLE' not in warnings:
                    warnings.append('SEMANTIC_UNAVAILABLE')
                if similarity is not None and similarity >= threshold:
                    links.append(Link(candidate, 'SEMANTIC', False, similarity,
                        self.semantic.model_name, threshold,
                        semantic_revision=getattr(self.semantic,'model_revision',None)))
            return links
        links = []
        for candidate in compatible:
            relation = self.semantic_relation(candidate, required)
            if relation in ('RELATED', 'EQUIVALENT'):
                links.append(Link(candidate, 'SEMANTIC', relation == 'EQUIVALENT'))
        return links


class TemporalSemanticAdapter:
    def __init__(self, concepts):
        self.concepts = concepts

    def related(self, candidate, required, *, taxonomy_version):
        answer = self.concepts.semantic_relation(candidate, required)
        return None if answer is None else answer in ('RELATED', 'EQUIVALENT')
