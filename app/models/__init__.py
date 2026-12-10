"""The exact 14 collection registry passed to init_beanie."""

from .application import Application, ApplicationSubmission
from .candidate import Candidate, CVExtraction
from .company import Company
from .document import StoredDocument
from .job import Job, JobVersion
from .language_conversion import LanguageConversionTable
from .matching_result import MatchingResult
from .scoring_config import ScoringConfig
from .taxonomy import TaxonomyConcept, TaxonomyVersion
from .user import User

DOCUMENT_MODELS = [
    User, Company, StoredDocument, Job, JobVersion, Candidate, CVExtraction,
    Application, ApplicationSubmission, MatchingResult, ScoringConfig,
    TaxonomyVersion, TaxonomyConcept, LanguageConversionTable,
]
