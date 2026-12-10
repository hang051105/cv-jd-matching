from app.domain.candidate import EducationFact
from app.domain.scoring import ScoringConfig
from app.services.processing.normalization import normalize_mentions
from app.services.scoring import ScoringEngine
from .conftest import mention, cv_of, jd_of


def test_vietnamese_major_initials_match_full_subject_without_alias(taxonomy, run):
    assert taxonomy.lookup('CNTT', 'MAJOR') is None
    target = mention('CNTT', 'MAJOR')
    jd = jd_of(target, category='education')
    jd.mentions = normalize_mentions(jd.mentions, taxonomy)
    subject = mention('Công nghệ thông tin', 'MAJOR', assertion='OBTAINED')
    cv = cv_of(subject, link_used=False)
    cv.educations.append(EducationFact(id='education', major_mention_id=subject.id,
        evidence=[subject.evidence], assertion='OBTAINED'))
    matching = run(jd, cv)
    assert matching.requirement_matches[0].status == 'SATISFIED'
    assert matching.requirement_matches[0].normalization_method == 'ALIAS'
    scored = ScoringEngine().score(matching, ScoringConfig(), config_version='test', jd_metadata=jd)
    assert scored.requirement_scores[0].score == 1
