import asyncio

import pytest

from app.services.taxonomy_service import TaxonomyService
from app.services.jd_extractor import JDExtractor
from app.domain.document import ParsedDocument, ParsingMethod, DocumentBlock


@pytest.fixture
def taxonomy():
    # Synthetic test knowledge only; never exported or imported into reviewed taxonomy.
    rows = []
    terms = {
        'TECHNICAL_SKILL': ['Automation', 'C', 'Docker', 'Kubernetes', 'Cloud Computing', 'AWS', 'GCP', 'Azure', 'Python', 'Git', 'FastAPI', 'Node.js', 'NestJS', 'SQL', 'R', 'Power BI', 'Tableau',
                            'Redis', 'Kafka', 'Oracle', 'User Story', 'Use Case', 'CI/CD', 'TCP/IP', 'PL/SQL',
                            'C++', 'C#', '.NET', 'PostgreSQL', 'Go', 'AI', 'Back-end', 'Front-end'],
        'ROLE': ['Business Analyst', 'QA/QC'],
        'INDUSTRY': ['B2B SaaS', 'Tài chính', 'Công nghệ thông tin', 'Phần mềm', 'Thương mại điện tử',
                     'Bảo hiểm', 'Du lịch', 'Giáo dục'],
        'MAJOR': ['Tài chính', 'Công nghệ thông tin', 'Hệ thống thông tin', 'Giáo dục', 'Kinh tế',
                  'Quản trị kinh doanh', 'Xây dựng', 'Bảo hiểm', 'Du lịch', 'Luật', 'Kỹ thuật phần mềm',
                  'Thương mại điện tử', 'AI'],
        'DEGREE': ['Đại học'],
        'CERTIFICATION': ['IELTS', 'TOEIC', 'ISTQB'], 'LANGUAGE': ['English'],
        'SOFT_SKILL': ['Communication'],
    }
    for kind, names in terms.items():
        for name in names:
            aliases = {
                'Cloud Computing': ['cloud'], 'PostgreSQL': ['Postgres'], 'Business Analyst': ['BA'], 'English': ['tiếng Anh'],
                'Communication': ['giao tiếp'],
                'Công nghệ thông tin': ['IT'], 'Kỹ thuật phần mềm': ['Phần mềm'],
            }.get(name, [])
            rows.append(dict(concept_id=f'{kind}:{name}', entity_type=kind, canonical=name, aliases=aliases, group=None))
    class Repository:
        async def get_version(self, version):
            return dict(version=version, status='PUBLISHED', runtime_hash='test')
        async def verify(self, metadata):
            return rows
    service = TaxonomyService(Repository())
    asyncio.run(service.refresh('test-published'))
    return service


@pytest.fixture
def extract(taxonomy):
    service = JDExtractor(taxonomy)
    def run(text):
        blocks, position = [], 0
        for index, line in enumerate(text.splitlines(keepends=True)):
            blocks.append(DocumentBlock(id=f'b{index}', text=line, start=position, end=position + len(line), page=1))
            position += len(line)
        document = ParsedDocument(raw_text=text, canonical_text=text, blocks=blocks, parsing_method=ParsingMethod.TEXT)
        result = service.extract(document, document_id='jd-test')
        return result
    return run
