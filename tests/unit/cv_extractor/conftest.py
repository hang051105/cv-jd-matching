import asyncio

import pytest

from app.domain.document import ParsedDocument, DocumentBlock
from app.services.cv_extractor import CVExtractor
from app.services.taxonomy_service import TaxonomyService


@pytest.fixture
def taxonomy():
    terms = {
        'TECHNICAL_SKILL': ['Python', 'Java', 'JavaScript', 'Vue.js', 'React', 'Angular',
            'FastAPI', 'PostgreSQL', 'Docker', 'SQL', 'C++', 'C#', '.NET', 'Node.js', 'CI/CD'],
        'ROLE': ['Frontend Developer', 'Backend Developer', 'Business Analyst', 'Accounting', 'Data Analyst'],
        'INDUSTRY': ['Banking', 'B2B SaaS', 'Tài chính'],
        'MAJOR': ['Tài chính', 'Công nghệ thông tin'], 'DEGREE': ['Đại học'],
        'CERTIFICATION': ['ISTQB', 'IELTS', 'TOEIC'], 'LANGUAGE': ['English', 'Japanese'],
        'SOFT_SKILL': ['Communication'],
    }
    aliases = {'PostgreSQL': ['Postgres'], 'Business Analyst': ['BA'], 'Đại học': ['Cử nhân'], 'English': ['Tiếng Anh']}
    rows = [dict(concept_id=f'{kind}:{name}', entity_type=kind, canonical=name,
        aliases=aliases.get(name, []), group=None) for kind, names in terms.items() for name in names]

    class Repository:
        async def get_version(self, version):
            return dict(version=version, status='PUBLISHED', runtime_hash='synthetic')

        async def verify(self, metadata):
            return rows

    service = TaxonomyService(Repository())
    asyncio.run(service.refresh('test-published'))
    return service


def document(text, warnings=None):
    blocks, offset = [], 0
    for i, line in enumerate(text.splitlines(keepends=True)):
        blocks.append(DocumentBlock(id=f'b{i}', start=offset, end=offset + len(line), text=line, page=1 + i // 6))
        offset += len(line)
    return ParsedDocument(raw_text=text, canonical_text=text, blocks=blocks, parsing_method='TEXT', warnings=warnings or [])


@pytest.fixture
def extract(taxonomy):
    extractor = CVExtractor(taxonomy)
    return lambda text: extractor.extract(document(text), document_id='cv-test')
