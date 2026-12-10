import pytest
from pydantic import ValidationError

from app.domain.requirement import (
    ExperienceConstraint, ExpressionType, JDExtractionResult, MentionQualifier,
    NumericComparator, NumericConstraint, Requiredness, RequirementAtom,
    RequirementClause, RequirementExpression, RequirementImportance,
)


@pytest.mark.parametrize("kind", ["ALL_OF", "ANY_OF", "OPEN_ANY_OF"])
def test_nested_expression_round_trip(kind):
    expression = RequirementExpression(type=kind, children=[
        RequirementExpression(type="ATOM", atom_id="python"),
        RequirementExpression(type="ALL_OF", children=[
            RequirementExpression(type="ATOM", atom_id="sql"),
            RequirementExpression(type="ATOM", atom_id="role"),
        ]),
    ])
    assert expression.children[1].children[0].atom_id == "sql"
    assert RequirementExpression.model_validate_json(expression.model_dump_json()) == expression


def test_ambiguous_retains_source_without_inventing_logic():
    expression = RequirementExpression(type="AMBIGUOUS", source_text="SQL, R hoặc Python")
    assert expression.type == ExpressionType.AMBIGUOUS
    assert expression.children == []


@pytest.mark.parametrize("payload", [
    {"type": "ATOM"},
    {"type": "ATOM", "atom_id": "a", "children": [{"type": "ATOM", "atom_id": "b"}]},
    {"type": "ANY_OF"},
    {"type": "ALL_OF", "atom_id": "a"},
    {"type": "OPEN_ANY_OF"},
    {"type": "AMBIGUOUS"},
])
def test_invalid_expression(payload):
    with pytest.raises(ValidationError):
        RequirementExpression.model_validate(payload)


def test_gt_and_gte_are_distinct_after_serialization():
    gt = NumericConstraint(comparator="GT", value=2, unit="years")
    gte = NumericConstraint(comparator="GTE", value=2, unit="years")
    assert gt != gte
    assert NumericConstraint.model_validate_json(gt.model_dump_json()).comparator == NumericComparator.GT
    assert NumericConstraint.model_validate_json(gte.model_dump_json()).comparator == NumericComparator.GTE


def test_source_range_and_same_employment_constraints_are_retained():
    constraint = ExperienceConstraint(
        duration=NumericConstraint(comparator="BETWEEN", value=1, upper_value=2, unit="years"),
        role_mention_id="ba", industry_mention_id="b2b-saas",
    )
    assert constraint.duration.upper_value == 2
    assert constraint.duration.comparator == NumericComparator.BETWEEN
    assert constraint.role_mention_id == "ba"
    assert constraint.industry_mention_id == "b2b-saas"


@pytest.mark.parametrize("payload", [
    {"comparator": "BETWEEN", "value": 1},
    {"comparator": "BETWEEN", "value": 2, "upper_value": 1},
    {"comparator": "GT", "value": 2, "upper_value": 3},
    {"comparator": "GTE", "value": float("inf")},
])
def test_invalid_numeric_constraints(payload):
    with pytest.raises(ValidationError):
        NumericConstraint.model_validate(payload)


@pytest.mark.parametrize("requiredness,expected", [
    (Requiredness.REQUIRED, RequirementImportance.NORMAL),
    (Requiredness.PREFERRED, RequirementImportance.LOW),
    (Requiredness.RESPONSIBILITY, None),
    (Requiredness.INFORMATIONAL, None),
])
def test_importance_defaults(evidence, requiredness, expected):
    clause = RequirementClause(
        id="clause", requiredness=requiredness,
        expression=RequirementExpression(type="ATOM", atom_id="a"), evidence=[evidence],
    )
    assert clause.importance == expected
    explicit = RequirementClause.model_validate(clause.model_dump() | {"importance": "HIGH"})
    assert explicit.importance == RequirementImportance.HIGH


def test_extraction_preserves_qualifier_evidence_and_versions(evidence):
    atom = RequirementAtom(id="a", category="technical", qualifier="EXAMPLE", evidence=[evidence])
    result = JDExtractionResult(
        document_id="doc-1", taxonomy_version="tax-2", extractor_version="jd-2",
        requirement_atoms=[atom], requirement_tree=RequirementExpression(type="ATOM", atom_id="a"),
    )
    assert result.requirement_atoms[0].qualifier == MentionQualifier.EXAMPLE
    assert JDExtractionResult.model_validate_json(result.model_dump_json()) == result
    with pytest.raises(ValidationError):
        RequirementAtom(id="empty", category="technical", evidence=[])
