"""Frozen Phase 8 DTO fixtures; no matcher, database, network or model calls."""
from datetime import date
from decimal import Decimal

from app.domain.evidence import Evidence
from app.domain.entity import EntityMention
from app.domain.matching import RequirementMatch
from app.domain.requirement import (RequirementAtom, RequirementClause, RequirementExpression,
    JDExtractionResult, ExperienceConstraint, NumericConstraint)
from app.domain.scoring import ScoringConfig
from app.services.matching.models import MatchAudit, MatchingDraft
from app.services.temporal_engine.models import TemporalResult
from app.services.scoring import ScoringEngine


def atomic(identifier='a', category='technical', assertion='USED', authority='EXACT', status='SATISFIED',
           entity_type=None, qualifier='NORMAL', warnings=(), primary=True, temporal=None, comparisons=()):
    evidence = Evidence(document_id='jd', text='requirement', start=0, end=11)
    atom = RequirementAtom(id=identifier, category=category, mention_ids=['m-' + identifier],
        evidence=[evidence], qualifier=qualifier, experience_constraint=temporal.requirement if temporal else None)
    match = RequirementMatch(requirement_id=identifier, status=status,
        candidate_mention_ids=['candidate-' + identifier] if primary else [],
        normalization_method=authority if authority in ('EXACT', 'ALIAS', 'GROUP', 'SEMANTIC', 'UNRESOLVED') else None)
    detail = MatchAudit(atom=atom, expression_type='ATOM',
        primary_candidate_mention_id='candidate-' + identifier if primary else None,
        assertions={'candidate-' + identifier: assertion} if primary else {},
        authorities={'candidate-' + identifier: authority} if primary else {},
        warnings=list(warnings), temporal=temporal, language_comparisons=list(comparisons))
    entity_type = entity_type or {'technical': 'TECHNICAL_SKILL', 'soft_skill': 'SOFT_SKILL',
        'education': 'DEGREE', 'certification': 'CERTIFICATION', 'language': 'LANGUAGE', 'experience': 'ROLE'}[category]
    mention = EntityMention(id='m-' + identifier, entity_type=entity_type, surface='requirement',
        normalization_method='EXACT', concept_id='concept-' + identifier, evidence=evidence)
    return match, detail, mention


def bundle(*items, expression=None, requiredness='REQUIRED'):
    clauses, matches, audit, atoms, mentions = [], [], {}, [], []
    for match, detail, mention in items:
        atoms.append(detail.atom)
        mentions.append(mention)
    if expression:
        tree = RequirementExpression(type=expression,
            children=[RequirementExpression(type='ATOM', atom_id=a.id) for a in atoms])
        clauses.append(RequirementClause(id='c', requiredness=requiredness, expression=tree, evidence=[atoms[0].evidence[0]]))
        matches.append(RequirementMatch(requirement_id='c', status='UNKNOWN', children=[item[0] for item in items]))
        audit['clause:c'] = MatchAudit(expression_type=expression)
        for i, item in enumerate(items):
            audit[f'clause:c/{i}'] = item[1]
    else:
        for match, detail, _ in items:
            identifier = 'c-' + match.requirement_id
            clauses.append(RequirementClause(id=identifier, requiredness=requiredness,
                expression=RequirementExpression(type='ATOM', atom_id=match.requirement_id), evidence=detail.atom.evidence))
            matches.append(match)
            audit['clause:' + identifier] = detail
    jd = JDExtractionResult(document_id='jd', mentions=mentions, requirement_atoms=atoms, requirement_clauses=clauses,
        taxonomy_version='fixture-1', extractor_version='jd-2')
    draft = MatchingDraft(requirement_matches=matches, requirement_clauses=clauses, requirement_tree=None,
        audit=audit, taxonomy_version='fixture-1', jd_extractor_version='jd-2', cv_extractor_version='cv-2',
        reference_date=date(2026, 9, 1))
    return draft, jd


def score(*items, config=None, expression=None, **options):
    draft, jd = bundle(*items, expression=expression)
    return ScoringEngine().score(draft, config or ScoringConfig(), config_version='v1', jd_metadata=jd, **options)


def temporal(months, comparator='GTE', required=3, upper=None, complete=True):
    requirement = ExperienceConstraint(duration=NumericConstraint(comparator=comparator, value=required,
        upper_value=upper, unit='years'))
    amount = Decimal(str(months)) if months is not None else None
    return TemporalResult(reference_date=date(2026, 9, 1), taxonomy_version='fixture-1',
        requirement=requirement, role_weights=ScoringConfig().role_weights, employments=[], segments=[],
        complete=complete, known_months=amount, known_days=None, relevant_months=amount if complete else None,
        relevant_days=None, warnings=[])
