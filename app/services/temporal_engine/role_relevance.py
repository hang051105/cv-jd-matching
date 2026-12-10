"""Published concept authority first; semantic relatedness is injectable only."""
import copy
import re
from decimal import Decimal
from typing import Protocol

from app.domain.entity import EntityMention
from app.domain.scoring import RoleWeights
from app.services.taxonomy_service import TaxonomyService, TaxonomyGraph
from .models import RoleRelevance


class SemanticRoleProvider(Protocol):
    def related(self, candidate: EntityMention, required: EntityMention, *, taxonomy_version: str) -> bool | None:
        """Return related/not related/unavailable; threshold policy belongs to the provider."""
        ...


class RoleResolver:
    def __init__(self, taxonomy: TaxonomyService, semantic: SemanticRoleProvider | None = None):
        if not taxonomy.version:
            raise ValueError('A loaded PUBLISHED taxonomy is required')
        self.version = taxonomy.version
        self.concepts = copy.deepcopy(taxonomy.by_id)
        self.semantic = semantic
        self.graph = TaxonomyGraph(self.concepts)

    def approved(self, mention: EntityMention | None, kind: str):
        # A recruiter-selected concept (JD072 'Data Engineering' -> Data Engineer) is an
        # approved identity, as in ConceptMatcher.approved; its confirmation is checked upstream.
        if mention is None or mention.entity_type != kind or mention.normalization_method not in ('EXACT', 'ALIAS', 'RECRUITER_SELECTED'):
            return None
        concept = self.concepts.get(mention.concept_id)
        return concept if concept and concept['entity_type'] == kind else None

    def resolve(self, candidate: EntityMention | None, required: EntityMention | None, weights: RoleWeights,
                related_allowed: bool = False) -> RoleRelevance:
        relevance = self._resolve(candidate, required, weights)
        if related_allowed and relevance.factor is not None and relevance.authority != 'UNRELATED':
            # The JD itself accepts related titles ('or related fields', 'hoặc tương đương').
            floor = weights.allowed_semantic if relevance.authority == 'SEMANTIC' else weights.allowed_related
            if relevance.factor < Decimal(str(floor)):
                relevance = relevance.model_copy(update={'factor': Decimal(str(floor)),
                                                         'reason': relevance.reason + '_RELATED_ALLOWED'})
        return relevance

    @staticmethod
    def _grade_of(candidate_concept, required_concept):
        from app.services.role_titles import grade_variant
        return grade_variant([candidate_concept['canonical'], *candidate_concept.get('aliases', [])],
                             [required_concept['canonical'], *required_concept.get('aliases', [])])

    def _resolve(self, candidate: EntityMention | None, required: EntityMention | None, weights: RoleWeights) -> RoleRelevance:
        if required is None:
            return RoleRelevance(factor=Decimal(1), authority='UNCONSTRAINED', reason='NO_ROLE_CONSTRAINT')
        c, r = self.approved(candidate, 'ROLE'), self.approved(required, 'ROLE')
        if r and r['canonical']=='Manager' and 'GENERIC_MANAGEMENT_ROLE' in required.detection_reasons and c is None:
            return RoleRelevance(factor=None,authority='UNRESOLVED',reason='UNRESOLVED_MANAGEMENT_ROLE')
        # Resolve an explicit standalone name or first alternative against an approved
        # candidate role. Front-end alone never satisfies front-end + back-end.
        branch = re.fullmatch(r'\s*(full[ -]?stack|front[ -]?end|back[ -]?end)(?:\s+(?:developer|engineer))?\s*(?:\((?:hoặc|or)\s+[^()]+\))?\s*', required.surface, re.I)
        if c and r is None and branch:
            stem = re.sub(r'[\s-]', '', branch[1]).casefold()
            names = [c['canonical'], *c.get('aliases', [])]
            if any(re.fullmatch(rf'{stem}(?:developer|engineer)?', re.sub(r'[\s-]', '', name).casefold()) for name in names):
                return RoleRelevance(factor=Decimal(str(weights.exact)), authority='EXPLICIT_ROLE_BRANCH', reason='MATCHED_EXPLICIT_FIRST_ROLE_ALTERNATIVE' if '(' in required.surface else 'MATCHED_EXPLICIT_ROLE_NAME')
        if c and r:
            generic_management=r['canonical']=='Manager' and 'GENERIC_MANAGEMENT_ROLE' in required.detection_reasons
            if generic_management and getattr(candidate,'assertion',None) in ('NEGATED','ASPIRATIONAL','LEARNING'):
                return RoleRelevance(factor=Decimal(0),authority='UNRELATED',reason='MANAGEMENT_ROLE_NOT_ASSERTED_AS_HELD')
            if c['concept_id'] == r['concept_id']:
                return RoleRelevance(factor=Decimal(str(weights.exact)), authority='EXACT_ALIAS', reason='SAME_APPROVED_CONCEPT')
            same_group = bool(c.get('group')) and c.get('group') == r.get('group')
            relation = self.graph.resolve(c['concept_id'], r['concept_id'])
            if r['canonical']=='Manager' and 'GENERIC_MANAGEMENT_ROLE' in required.detection_reasons:
                if relation and relation['type']=='SPECIALIZATION_OF' and relation['direction']=='NARROWER':
                    return RoleRelevance(factor=Decimal(str(weights.exact)),authority='TAXONOMY',reason='REVIEWED_GENERIC_MANAGEMENT_SCOPE')
                return RoleRelevance(factor=Decimal(0),authority='UNRELATED',reason='NOT_REVIEWED_MANAGEMENT_ROLE')
            if relation and relation['equivalent']:
                return RoleRelevance(factor=Decimal(str(weights.exact)), authority='TAXONOMY', reason='REVIEWED_EQUIVALENT_ROLE')
            if relation and relation['type']=='SPECIALIZATION_OF' and relation['direction']=='NARROWER':
                if getattr(candidate,'assertion',None) in ('NEGATED','ASPIRATIONAL','LEARNING'):
                    return RoleRelevance(factor=Decimal(0),authority='UNRELATED',reason='SPECIALIZED_ROLE_NOT_ASSERTED_AS_HELD')
                if self._grade_of(c, r):
                    # 'Senior BA' differs from 'Business Analyst' only by grade (decision E2).
                    return RoleRelevance(factor=Decimal(str(weights.exact)),authority='TAXONOMY',
                                         reason='REVIEWED_SENIORITY_OF_SAME_ROLE')
                return RoleRelevance(factor=Decimal(str(weights.narrower)),authority='TAXONOMY',
                                     reason='REVIEWED_SPECIALIZED_ROLE_SATISFIES_GENERAL')
            if same_group or relation:
                reason = ('REVIEWED_RELATION' if relation and relation['type'] == 'RELATED_TO' else
                          'REVIEWED_' + relation['type'] if relation else 'SAME_GROUP')
                # A broader held title does not prove the required specialty; a sibling in
                # the same group is a different specialty.
                weight = (weights.broader if relation and relation['direction'] == 'BROADER'
                          else weights.related if relation else weights.same_group)
                return RoleRelevance(factor=Decimal(str(weight)), authority='TAXONOMY', reason=reason)
        if (r and c is None and candidate is not None and getattr(candidate.normalization_method, 'value', candidate.normalization_method) == 'UNRESOLVED'
                and 'GENERIC_MANAGEMENT_ROLE' not in required.detection_reasons
                and getattr(candidate, 'assertion', None) not in ('NEGATED', 'ASPIRATIONAL', 'LEARNING')):
            # A held title outside the taxonomy whose words equal, or narrow, an
            # approved role name ('Agile Business Analyst' -> 'Business Analyst').
            from app.services.role_titles import match as title_match
            same = title_match(candidate, required, None, r)
            if same:
                return RoleRelevance(factor=Decimal(str(weights.exact if same == 'EXACT' else weights.narrower)),
                                     authority='SOURCE_TITLE_LITERAL',
                                     reason='SAME_ROLE_TITLE_LITERAL' if same == 'EXACT' else 'NARROWER_ROLE_TITLE_LITERAL')
        if r is None and candidate is None and 'ROLE_TITLE_LITERAL' in required.detection_reasons:
            # An employment without a held title cannot prove a specific source title.
            return RoleRelevance(factor=Decimal(0), authority='UNRELATED', reason='NO_HELD_TITLE_FOR_LITERAL_ROLE')
        if r is None and candidate is not None and 'ROLE_TITLE_LITERAL' in required.detection_reasons:
            # ROLE_TITLE_LITERAL_V1: same title words (case, accents, grade ignored),
            # or a narrower title ending with them. Other titles never count as equal.
            from app.services.role_titles import match as title_match
            same = title_match(candidate, required, c)
            if same:
                if same == 'NARROWER' and getattr(candidate,'assertion',None) in ('NEGATED','ASPIRATIONAL','LEARNING'):
                    return RoleRelevance(factor=Decimal(0),authority='UNRELATED',reason='SPECIALIZED_ROLE_NOT_ASSERTED_AS_HELD')
                return RoleRelevance(factor=Decimal(str(weights.exact if same == 'EXACT' else weights.narrower)),
                                     authority='SOURCE_TITLE_LITERAL',
                                     reason='SAME_ROLE_TITLE_LITERAL' if same == 'EXACT' else 'NARROWER_ROLE_TITLE_LITERAL')
            if not self.semantic:
                return RoleRelevance(factor=Decimal(0), authority='UNRELATED', reason='DIFFERENT_ROLE_TITLE_LITERAL')
        if self.semantic and candidate is not None:
            answer = self.semantic.related(candidate.model_copy(deep=True), required.model_copy(deep=True), taxonomy_version=self.version)
            if answer is not None and type(answer) is not bool:
                raise ValueError('Semantic provider must return bool or None, not similarity/confidence')
            if answer is True:
                return RoleRelevance(factor=Decimal(str(weights.semantic)), authority='SEMANTIC', reason='SEMANTIC_RELATED')
            if answer is False:
                return RoleRelevance(factor=Decimal(0), authority='UNRELATED', reason='NO_ROLE_RELATION')
            return RoleRelevance(factor=None, authority='UNRESOLVED', reason='SEMANTIC_UNAVAILABLE')
        if c and r:
            return RoleRelevance(factor=Decimal(0), authority='UNRELATED', reason='NO_PUBLISHED_ROLE_RELATION')
        return RoleRelevance(factor=None, authority='UNRESOLVED', reason='UNRESOLVED_ROLE')
