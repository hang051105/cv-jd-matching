"""Runtime key equivalence, source invariants and fail-closed index refresh."""
import asyncio
import copy
import unicodedata

import pytest

from app.domain.document import DocumentBlock, ParsedDocument
from app.services.taxonomy_normalization import normalize_taxonomy_text as normalize, normalized_spans
from app.services.taxonomy_service import TaxonomyService
from app.services.taxonomy_service import TaxonomyGraph
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor
from data_pipeline.errors import PipelineError
from data_pipeline.taxonomy_release_validation import concept_id, normalize_term as release_normalize


def concept(name, aliases=(), kind='SOFT_SKILL', identifier=None):
    return dict(concept_id=identifier or name, canonical=name, aliases=list(aliases), entity_type=kind, group=None)


def test_reviewed_graph_direction_equivalence_and_nontransitive_relatedness():
    rows = {name: concept(name) for name in ('A', 'B', 'C', 'D', 'E')}
    rows['A']['relations'] = [{'type': 'EQUIVALENT_TO', 'target_concept_id': 'B'}]
    rows['C']['relations'] = [{'type': 'PARENT_OF', 'target_concept_id': 'B'}]
    rows['C']['relations'].append({'type': 'RELATED_TO', 'target_concept_id': 'D'})
    rows['D']['relations'] = [{'type': 'RELATED_TO', 'target_concept_id': 'E'}]
    graph = TaxonomyGraph(rows)
    assert graph.resolve('B', 'A')['equivalent'] is True
    assert graph.resolve('A', 'C') == dict(type='SPECIALIZATION_OF', direction='NARROWER', path=['A', 'B', 'C'], equivalent=False)
    assert graph.resolve('C', 'A')['direction'] == 'BROADER'
    assert graph.resolve('D', 'C')['type'] == 'RELATED_TO'
    assert graph.resolve('C', 'E') is None
    rows['A']['relations'].clear()
    assert graph.resolve('A', 'C')['direction'] == 'NARROWER'


def test_shared_classification_is_not_a_graph_relation():
    rows = {name: concept(name) for name in ('A', 'B')}
    for row in rows.values():
        row['group'] = 'COMMON'
    assert TaxonomyGraph(rows).resolve('A', 'B') is None


class Repository:
    def __init__(self, rows):
        self.rows = rows

    async def get_version(self, version):
        return dict(version=version, status='PUBLISHED', runtime_hash='test')

    async def verify(self, metadata):
        return self.rows


def load(rows):
    service = TaxonomyService(Repository(rows))
    asyncio.run(service.refresh('test-published'))
    return service


def document(text):
    blocks, offset = [], 0
    for i, line in enumerate(text.splitlines(keepends=True)):
        blocks.append(DocumentBlock(id=f'b{i}', text=line, start=offset, end=offset+len(line)))
        offset += len(line)
    return ParsedDocument(raw_text=text, canonical_text=text, blocks=blocks, parsing_method='TEXT')


@pytest.mark.parametrize('variant,canonical', [('kĩ','kỹ'),('mĩ','mỹ'),('lí','lý'),('kì','kỳ'),('tỉ','tỷ')])
def test_controlled_whole_token_variants(variant, canonical):
    assert normalize(variant) == normalize(canonical)
    assert normalize(variant.upper()) == canonical
    assert normalize('prefix'+variant+'suffix') == 'prefix'+variant+'suffix'
    assert normalize('id_'+variant) == 'id_'+variant


@pytest.mark.parametrize('source', ['kĩ năng','KĨ NĂNG','  Kĩ   năng  ',unicodedata.normalize('NFD','Kĩ năng')])
def test_unicode_case_whitespace_and_orthography(source):
    assert normalize(source) == 'kỹ năng'
    assert normalize(normalize(source)) == normalize(source)


@pytest.mark.parametrize('term', ['.NET','ASP.NET','C#','C++','Node.js','React.js','CI/CD','REST API','SQL Server','Back-end'])
def test_technical_punctuation_is_identity(term):
    assert normalize(term) == term.casefold()
    assert normalize(term.swapcase()) == normalize(term)


@pytest.mark.parametrize('left,right', [('C#','C'),('C++','C'),('Node.js','Node js'),('.NET','NET'),('CI/CD','CI CD'),('Back-end','Back end')])
def test_distinct_technical_names_remain_distinct(left,right):
    assert normalize(left) != normalize(right)


def test_existing_compatibility_unicode_and_release_ids_are_unchanged():
    assert normalize('ＰＹ') == 'py'
    assert normalize('kĩ năng') == 'kỹ năng'
    assert release_normalize('kĩ năng') == 'kĩ năng'
    assert concept_id('SOFT_SKILL','kĩ năng') != concept_id('SOFT_SKILL','kỹ năng')


def test_normalization_is_not_semantic_or_phrase_aliasing():
    assert normalize('chịu áp lực') != normalize('chịu được áp lực công việc')
    assert normalize('phân tích') != normalize('tư duy phân tích')
    assert normalize('lập trình web') != normalize('frontend development')
    taxonomy = load([concept('Tư duy phân tích',['kỹ năng phân tích'])])
    assert taxonomy.lookup('phân tích dữ liệu','SOFT_SKILL') is None
    assert taxonomy.scan_text('phân tích dữ liệu') == []


@pytest.mark.parametrize('alias,source', [('kỹ năng phân tích','Kĩ năng phân tích'),('kĩ năng phân tích','Kỹ năng phân tích')])
def test_both_alias_directions_share_cache_keys_without_mutating_data(alias,source):
    rows=[concept('Tư duy phân tích',[alias])];before=copy.deepcopy(rows)
    taxonomy=load(rows)
    assert taxonomy.lookup(source,'SOFT_SKILL')['canonical'] == 'Tư duy phân tích'
    assert taxonomy.scan_text(source)[0]['canonical'] == 'Tư duy phân tích'
    assert rows == before
    assert taxonomy.by_alias['SOFT_SKILL','kỹ năng phân tích']['aliases'] == [alias]


@pytest.mark.parametrize('extractor,heading,canonical,alias', [
    (JDExtractor,'Yêu cầu','Tư duy phân tích','kỹ năng phân tích'),
    (CVExtractor,'Kỹ năng','Giao tiếp','kỹ năng giao tiếp'),
])
@pytest.mark.parametrize('transform', [str,lambda text: unicodedata.normalize('NFD',text),lambda text:text.replace(' ','  ')])
def test_jd_cv_aliases_preserve_original_surface_and_evidence(extractor,heading,canonical,alias,transform):
    taxonomy=load([concept(canonical,[alias]),concept('Tư duy logic')])
    source=transform(alias.replace('kỹ','Kĩ'))
    text=heading+'\n'+source+', tư duy logic'
    result=extractor(taxonomy).extract(document(text),document_id='document')
    mention=next(m for m in result.mentions if m.canonical_name==canonical)
    assert mention.surface == source
    assert mention.normalization_method == 'ALIAS'
    assert text[mention.evidence.start:mention.evidence.end] == source == mention.evidence.text
    assert any(m.canonical_name=='Tư duy logic' for m in result.mentions)


@pytest.mark.parametrize('extractor,heading', [(JDExtractor,'Yêu cầu'),(CVExtractor,'Kỹ năng')])
def test_jd_cv_special_character_mentions_stay_distinct(extractor,heading):
    terms=['C','.NET','ASP.NET','C#','C++','Node.js','React.js','CI/CD','REST API','SQL Server']
    taxonomy=load([concept(term,kind='TECHNICAL_SKILL') for term in terms])
    text=heading+'\n.Net, ASP.NET, C#, C++, Node.js, React.js, CI/CD, REST API, SQL Server'
    result=extractor(taxonomy).extract(document(text),document_id='document')
    assert {c['canonical'] for c in taxonomy.scan_text(text)} == set(terms)-{'C'}
    names={m.canonical_name for m in result.mentions if m.concept_id}
    assert names == set(terms)-{'C'}
    assert next(m for m in result.mentions if m.canonical_name=='.NET').surface == '.Net'
    for m in result.mentions:
        assert text[m.evidence.start:m.evidence.end] == m.surface


@pytest.mark.parametrize('left,right', [
    (concept('kĩ năng',identifier='a'),concept('kỹ năng',identifier='b')),
    (concept('A',['kĩ năng'],identifier='a'),concept('B',['kỹ năng'],identifier='b')),
    (concept('kĩ năng',identifier='a'),concept('B',['kỹ năng'],identifier='b')),
])
def test_cross_concept_collision_is_logged_and_failed_refresh_keeps_snapshot(left,right,caplog):
    taxonomy=load([concept('Safe',identifier='safe')])
    old=copy.deepcopy((taxonomy.by_canonical,taxonomy.by_alias,taxonomy.by_id))
    messages=[]
    for rows in ([left,right],[right,left]):
        taxonomy.repository.rows=rows
        with pytest.raises(PipelineError,match='normalization collision') as error:
            asyncio.run(taxonomy.refresh('collision-version'))
        messages.append(str(error.value))
        assert taxonomy.version == 'test-published'
        assert (taxonomy.by_canonical,taxonomy.by_alias,taxonomy.by_id)==old
    assert messages[0] == messages[1]
    assert "['a', 'b']" in caplog.text


def test_same_concept_spellings_and_cross_type_homonyms_are_safe():
    rows=[concept('Kỹ năng giao tiếp',['kĩ năng giao tiếp'],identifier='one'),concept('kĩ năng giao tiếp',kind='CAPABILITY',identifier='two')]
    taxonomy=load(rows)
    assert taxonomy.lookup('Kĩ năng giao tiếp','SOFT_SKILL')['concept_id']=='one'
    assert taxonomy.lookup('Kỹ năng giao tiếp','CAPABILITY')['concept_id']=='two'


@pytest.mark.parametrize('text', ['  Kĩ   năng phân tích  ',unicodedata.normalize('NFD','Kĩ năng phân tích'),'.Net C# C++ Node.js','ß ﬃ ＰＹ'])
def test_shared_span_mapping_matches_lookup_normalization(text):
    normalized,mapping=normalized_spans(text)
    assert normalized == normalize(text)
    assert len(mapping)==len(normalized)
    assert all(0<=a<b<=len(text) for a,b in mapping)


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Yêu cầu'), (CVExtractor, 'Kỹ năng')])
@pytest.mark.parametrize('context,expected', [
    ('LLM fine-tuning with LoRA adapters', 'Low-Rank Adaptation (LoRA)'),
    ('LoRa radio sensors and LoRaWAN', 'LoRa'),
    ('LoRA', None),
    ('LoRA adapters for IoT radio sensors', None),
    ('LoRA\nLLM fine-tuning', None),
    ('LoRA. LLM fine-tuning', None),
])
def test_lora_domain_resolution_preserves_source_and_snapshot(extractor, heading, context, expected):
    taxonomy = load([concept('LoRa', kind='TECHNICAL_SKILL'),
                     concept('Low-Rank Adaptation (LoRA)', kind='TECHNICAL_SKILL')])
    text = heading + '\n' + context
    result = extractor(taxonomy).extract(document(text), document_id='lora-test')
    hits = [m for m in result.mentions if normalize(m.surface) == 'lora']
    assert hits and all(m.canonical_name == expected for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({expected} if expected else set())
    for mention in hits:
        assert text[mention.evidence.start:mention.evidence.end] == mention.surface
    assert taxonomy.lookup('LoRa', 'TECHNICAL_SKILL')['canonical'] == 'LoRa'


def test_old_snapshot_cannot_resolve_ml_lora_to_radio():
    taxonomy = load([concept('LoRa', kind='TECHNICAL_SKILL')])
    text = 'Yêu cầu\nLLM fine-tuning with LoRA adapters'
    result = JDExtractor(taxonomy).extract(document(text), document_id='old-lora')
    assert all(m.canonical_name != 'LoRa' for m in result.mentions)
    assert taxonomy.scan_text(text) == []


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Yêu cầu'), (CVExtractor, 'Kỹ năng')])
@pytest.mark.parametrize('context,expected', [
    ('Data formats CSV, JSON and XML', 'Comma-Separated Values (CSV)'),
    ('Read CSV files with comma-separated fields', 'Comma-Separated Values (CSV)'),
    ('CSV for GAMP pharmaceutical validation', None),
    ('CSV', None),
    ('CSV JSON files for GxP validation', None),
    ('CSV\nJSON and XML formats', None),
    ('CSV. JSON and XML formats', None),
])
def test_csv_format_requires_local_context(extractor, heading, context, expected):
    taxonomy = load([concept('Comma-Separated Values (CSV)', ['CSV'], kind='TECHNICAL_SKILL'),
                     concept('Computer System Validation', kind='TECHNICAL_SKILL')])
    text = heading + '\n' + context
    result = extractor(taxonomy).extract(document(text), document_id='csv-test')
    hits = [m for m in result.mentions if normalize(m.surface) == 'csv']
    assert hits and all(m.canonical_name == expected for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({expected} if expected else set())
    for mention in hits:
        assert text[mention.evidence.start:mention.evidence.end] == mention.surface


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Yêu cầu'), (CVExtractor, 'Kỹ năng')])
@pytest.mark.parametrize('surface,context,expected', [
    ('Espresso', 'Android UI tests with Espresso', 'Android Espresso'),
    ('Espresso', 'Espresso coffee for a barista', None),
    ('Espresso', 'Espresso', None),
    ('Espresso', 'Espresso\nAndroid UI tests', None),
    ('Espresso', 'Espresso. Android UI tests', None),
    ('Tesseract', 'OCR engines Tesseract PaddleOCR Textract', 'Tesseract OCR'),
    ('Tesseract', 'Render a four-dimensional Tesseract hypercube', None),
    ('Tesseract', 'Tesseract', None),
    ('Tesseract', 'Tesseract. OCR text recognition', None),
    ('Tesseract', 'Tesseract for OCR and 4D hypercube geometry', None),
])
def test_new_ambiguous_product_aliases_require_domain_evidence(extractor, heading, surface, context, expected):
    taxonomy = load([concept('Android Espresso', ['Espresso'], kind='TECHNICAL_SKILL'),
                     concept('Tesseract OCR', ['Tesseract'], kind='TECHNICAL_SKILL')])
    result = extractor(taxonomy).extract(document(heading + '\n' + context), document_id='guard-test')
    hits = [m for m in result.mentions if normalize(m.surface) == normalize(surface)]
    assert hits and all(m.canonical_name == expected for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({expected} if expected else set())


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Yêu cầu'), (CVExtractor, 'Kỹ năng')])
@pytest.mark.parametrize('context,expected', [
    ('Configure IOS on Cisco routers', 'Cisco IOS'),
    ('Develop iOS applications with Swift and Xcode', 'iOS'),
    ('IOS', None),
    ('IOS for Cisco routers and Apple mobile applications', None),
    ('IOS. Configure Cisco routers', None),
    ('IOS\nSwift mobile applications', None),
])
def test_ios_homograph_requires_local_domain(extractor, heading, context, expected):
    taxonomy = load([concept('iOS', kind='TECHNICAL_SKILL'),
                     concept('Cisco IOS', kind='TECHNICAL_SKILL')])
    text = heading + '\n' + context
    result = extractor(taxonomy).extract(document(text), document_id='ios-test')
    hits = [m for m in result.mentions if normalize(m.surface) == 'ios']
    assert hits and all(m.canonical_name == expected for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({expected} if expected else set())
    for mention in hits:
        assert text[mention.evidence.start:mention.evidence.end] == mention.surface


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Yêu cầu'), (CVExtractor, 'Kỹ năng')])
@pytest.mark.parametrize('hook', ['useCallback', 'useContext', 'useEffect', 'useMemo', 'useReducer', 'useRef'])
@pytest.mark.parametrize('prefix,expected', [('React hooks: ', True), ('Preact hooks: ', False), ('', False), ('React and Preact hooks: ', False), ('React. ', False)])
def test_react_hook_alias_does_not_assert_react_for_preact(extractor, heading, hook, prefix, expected):
    canonical = 'React ' + hook
    taxonomy = load([concept(canonical, [hook], kind='TECHNICAL_SKILL')])
    context = prefix + hook
    source = heading + '\n' + context
    result = extractor(taxonomy).extract(document(source), document_id='hook-test')
    hits = [m for m in result.mentions if normalize(m.surface) == normalize(hook)]
    assert hits and all(m.canonical_name == (canonical if expected else None) for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({canonical} if expected else set())


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Yêu cầu'), (CVExtractor, 'Kỹ năng')])
@pytest.mark.parametrize('surface,canonical,cue', [
    ("VUE", "Vue.js", "JavaScript framework"),
    ("BEM", "BEM (Block Element Modifier)", "CSS naming"),
    ("client caching", "Client-Side Caching", "browser HTTP"),
    ("DOM", "Document Object Model (DOM)", "HTML document"),
    ("ember", "Ember.js", "JavaScript framework"),
    ("GWT", "Google Web Toolkit", "Java web toolkit"),
    ("HTL", "HTML Template Language (HTL)", "Adobe AEM template"),
    ("reducing js size", "JavaScript Bundle Optimization", "webpack bundle"),
    ("MUI", "Material UI (MUI)", "React Material components"),
    ("mobile-first", "Mobile-First Design", "web responsive layout"),
    ("PWA", "Progressive Web Apps (PWA)", "progressive web"),
    ("SSR", "Server-Side Rendering (SSR)", "React rendering"),
    ("SPA", "Single-Page Application (SPA)", "single page web"),
    ("SSG", "Static Site Generation (SSG)", "static site generation"),
    ("tailwind", "Tailwind CSS", "CSS utility framework"),
])
@pytest.mark.parametrize('mode', ['local', 'bare', 'other_sentence', 'other_line'])
def test_frontend_matrix_aliases_need_local_evidence(extractor, heading, surface, canonical, cue, mode):
    taxonomy = load([concept(canonical, [surface], kind='TECHNICAL_SKILL')])
    context = {'local': cue + ': ' + surface, 'bare': surface,
               'other_sentence': cue + '. ' + surface,
               'other_line': cue + '\n' + surface}[mode]
    source = heading + '\n' + context
    result = extractor(taxonomy).extract(document(source), document_id='matrix-alias')
    hits = [m for m in result.mentions if normalize(m.surface) == normalize(surface)]
    assert hits and all(m.canonical_name == (canonical if mode == 'local' else None) for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({canonical} if mode == 'local' else set())
    for m in hits:
        assert source[m.evidence.start:m.evidence.end] == m.surface


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Requirements'), (CVExtractor, 'Skills')])
@pytest.mark.parametrize('surface,canonical,cue,conflict', [["Pest","Pest (PHP Testing Framework)","PHP Laravel","insect pesticide"],["unittest","Python unittest","Python standard library","JavaScript test"],["Mantis","MantisBT","defect tracking","praying insect"],["MSW","Mock Service Worker (MSW)","JavaScript network mock","social work"],["RTM","Requirements Traceability Matrix","requirements mapping","release to manufacturing"],["Serenity","Serenity BDD","Java BDD tests","wellness meditation"],["SQA","Software Quality Assurance","software assurance","supplier quality"],["POM","Page Object Model (POM)","Selenium page objects","Maven pom.xml"],["Faker","JavaScript Faker Libraries","JavaScript Jest","Python test data"],["xUnit","xUnit.net","NUnit .NET","Ruby xunit patterns"],["Spirent","Spirent Network Test Platforms","network SmartBits test equipment","employer company name"],["Zephyr","SmartBear Zephyr","SmartBear Jira test management","embedded RTOS kernel"],["Maestro","Maestro UI Testing","Android mobile UI tests","orchestra conductor"],["Tosca","Tricentis Tosca","Tricentis automation","OASIS orchestration"],["Mocha","Mocha (JavaScript Testing Framework)","JavaScript Chai tests","coffee barista"],["Chai","Chai (JavaScript Assertion Library)","JavaScript Mocha assertions","tea drink"],["Karate","Karate API Testing","API HTTP automation","martial dojo"],["Cypress","Cypress Testing Framework","JavaScript browser tests","tree forestry"],["Detox","Detox Mobile Testing","React Native mobile tests","nutrition cleanse"],["Enzyme","Enzyme React Testing","React component Jest","protein catalysis"],["Karma","Karma JavaScript Test Runner","Angular Jasmine browser tests","religion spiritual"],["Pact","Pact Contract Testing","API consumer contract tests","political treaty"],["AVA","AVA JavaScript Test Runner","JavaScript Node tests","person name"],["LDRA","LDRA Tool Suite","embedded verification tool suite","unrelated employer"]])
@pytest.mark.parametrize('mode', ['local', 'bare', 'other_sentence', 'other_line', 'conflict'])
def test_testing_matrix_homonyms_preserve_unresolved_evidence(extractor, heading, surface, canonical, cue, conflict, mode):
    taxonomy = load([concept(canonical, [surface] if normalize(surface) != normalize(canonical) else [], kind='TECHNICAL_SKILL')])
    context = {'local': cue + ': ' + surface, 'bare': surface,
               'other_sentence': cue + '. ' + surface, 'other_line': cue + '\n' + surface,
               'conflict': conflict + ': ' + surface}[mode]
    source = heading + '\n' + context
    result = extractor(taxonomy).extract(document(source), document_id='testing-matrix-alias')
    hits = [m for m in result.mentions if normalize(m.surface) == normalize(surface)]
    assert hits and all(m.canonical_name == (canonical if mode == 'local' else None) for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({canonical} if mode == 'local' else set())
    for m in hits:
        assert source[m.evidence.start:m.evidence.end] == m.surface


@pytest.mark.parametrize('extractor,heading', [(JDExtractor, 'Requirements'), (CVExtractor, 'Skills')])
@pytest.mark.parametrize('surface,canonical,cue,conflict', [["LLM","Large Language Models (LLM)","language models","law degree"],["LLMs","Large Language Models (LLM)","language models","law degree"],["ML","Machine Learning","Python model training","fluid dosage"],["CNN","Convolutional Neural Networks (CNN)","neural vision models","news broadcast"],["Diffusers","Hugging Face Diffusers","Hugging Face Python pipelines","fragrance essential oil"],["NLG","Natural Language Generation","language text generation","currency guilder"],["NLP","Natural Language Processing (NLP)","language text tokens","neuro linguistic therapy"],["NLU","Natural Language Understanding","chatbot intent language","unrelated employer"],["OCR","Optical Character Recognition (OCR)","image text recognition","cash rate"],["RNN","Recurrent Neural Networks","recurrent neural sequence","unrelated employer"],["RAG","Retrieval-Augmented Generation (RAG)","LLM generation pipeline","red amber green status dashboard"],["CoT","Chain-of-Thought (CoT)","LLM reasoning prompts","infant sleep bed"],["DGL","Deep Graph Library","PyTorch graph library","unrelated employer"],["DNN","Deep Neural Networks","neural deep learning","unrelated employer"],["GMM","Gaussian Mixture Models","Gaussian probability clustering","generalized method of moments"],["GAN","Generative Adversarial Networks","generative adversarial neural","unrelated employer"],["GPT","Generative Pre-trained Transformer","pretrained language models","partition table"],["Gemini","Google Gemini","Google multimodal models","zodiac astrology"],["KNN","K-Nearest Neighbors","nearest neighbors classification","unrelated employer"],["LGBM","LightGBM","gradient boosting trees","unrelated employer"],["LSTM","Long Short-Term Memory","recurrent neural sequence","unrelated employer"],["fine-tuning","Machine Learning Model Fine-Tuning","pretrained LLM training","guitar piano"],["Model Fine-Tuning","Machine Learning Model Fine-Tuning","pretrained LLM training","CAD financial"],["PCA","Principal Component Analysis","variance statistics dimensionality","patient controlled analgesia"],["PyG","PyTorch Geometric","PyTorch graph neural","currency guarani"],["RLHF","Reinforcement Learning from Human Feedback","human feedback rewards training","unrelated employer"],["SVM","Support Vector Machine","classification kernel machine learning","storage virtual machine"],["AI","Artificial Intelligence (AI)","generative models agents","Adobe Illustrator"],["Virtual Assistant","AI Virtual Assistant","conversational software chatbot","human remote administrative"],["Trợ lý ảo","AI Virtual Assistant","phần mềm hội thoại","nhân viên hành chính"],["OpenAI","OpenAI AI Services","production LLM integration","employer company name"],["Anthropic","Anthropic AI Services","production LLM integration","employer company name"],["DeepSeek","DeepSeek Models","language models inference","employer company name"],["Mistral","Mistral AI Models","language models inference","wind weather"],["H2O","H2O-3","AutoML platform training","chemical water molecule"],["Haystack","deepset Haystack","deepset retrieval pipelines","Django needle farm"],["AutoGen","Microsoft AutoGen","Microsoft AI agents","GNU configure script"],["Icefall","k2-fsa Icefall","Kaldi speech training recipes","glacier mountain"],["Model Development","Machine Learning Model Development","ML AI neural training","financial CAD"],["Model Deployment","Machine Learning Model Deployment","ML AI inference serving","financial CAD"],["Model Evaluation","Machine Learning Model Evaluation","ML AI neural training","financial CAD"]])
@pytest.mark.parametrize('mode', ['local', 'bare', 'other_sentence', 'other_line', 'conflict'])
def test_ai_matrix_aliases_preserve_scope_and_local_evidence(extractor, heading, surface, canonical, cue, conflict, mode):
    taxonomy = load([concept(canonical, [surface], kind='TECHNICAL_SKILL')])
    context = {'local': cue + ': ' + surface, 'bare': surface,
               'other_sentence': cue + '. ' + surface, 'other_line': cue + '\n' + surface,
               'conflict': conflict + ': ' + surface}[mode]
    source = heading + '\n' + context
    result = extractor(taxonomy).extract(document(source), document_id='ai-matrix-alias')
    hits = [m for m in result.mentions if normalize(m.surface) == normalize(surface)]
    assert hits and all(m.canonical_name == (canonical if mode == 'local' else None) for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({canonical} if mode == 'local' else set())
    for m in hits:
        assert source[m.evidence.start:m.evidence.end] == m.surface




@pytest.mark.parametrize("extractor, heading", [(JDExtractor, "Requirements"), (CVExtractor, "Skills")])
@pytest.mark.parametrize("surface, canonical, cue, conflict", [['Hive', 'Apache Hive', 'Hadoop', 'beehive'], ['SPARK', 'Apache Spark', 'PySpark', 'electric ignition'], ['Synapse', 'Azure Synapse Analytics', 'Azure', 'neuroscience'], ['Master Data Services', 'SQL Server Master Data Services', 'MDS component', 'generic consulting'], ['Iceberg', 'Apache Iceberg', 'lakehouse', 'glacier'], ['Pig', 'Apache Pig', 'Hadoop', 'livestock'], ['Storm', 'Apache Storm', 'stream processing', 'weather'], ['CDC', 'Change Data Capture (CDC)', 'replication', 'disease prevention'], ['Data Vault', 'Data Vault Modeling', 'warehouse', 'password security'], ['ERwin', 'erwin Data Modeler', 'schema', 'person name'], ['IDQ', 'Informatica Data Quality', 'Informatica', 'unrelated acronym'], ['SCD', 'Slowly Changing Dimensions (SCD)', 'dimensions', 'sickle cell'], ['Cosmos', 'Azure Cosmos DB', 'Azure', 'astronomy'], ['Mongo', 'MongoDB', 'BSON', 'person name'], ['KVS', 'Key-Value Store (KVS)', 'storage', 'school acronym'], ['MemCache', 'Memcached', 'cache server', 'generic memo'], ['Dataguard', 'Oracle Data Guard', 'Oracle', 'generic data protection'], ['CTEs', 'Common Table Expressions (CTEs)', 'WITH clause', 'career education'], ['DML', 'Data Manipulation Language (DML)', 'SQL', 'unrelated acronym'], ['sharding', 'Database Sharding', 'MongoDB', 'blockchain'], ['Access', 'Microsoft Access', 'Office', 'physical access'], ['ORACLE', 'Oracle Database', 'SQL', 'mythology'], ['RAC', 'Oracle Real Application Clusters', 'Oracle', 'automotive club'], ['RDB', 'Relational Database (RDB)', 'database', 'unrelated acronym'], ['Chroma', 'ChromaDB', 'embeddings', 'color theory'], ['Ab Initio', 'Ab Initio Data Integration', 'ETL', 'quantum chemistry'], ['CDAP', 'CDAP Data Platform', 'Cask', 'unrelated acronym'], ['Cloudera', 'Cloudera Data Platform', 'Hadoop', 'employer company'], ['Informatica', 'Informatica Data Management Tools', 'ETL', 'employer company'], ['Convex', 'Convex Backend Platform', 'reactive database', 'convex geometry'], ['Snowflake', 'Snowflake Data Platform', 'cloud warehouse', 'snowflake schema'], ['Presto', 'Presto SQL Query Engine', 'distributed SQL', 'music tempo'], ['Alembic', 'Alembic Database Migrations', 'SQLAlchemy', 'distillation'], ['Toad', 'Quest Toad', 'database administration', 'amphibian'], ['Sybase', 'Sybase Database Products', 'SQL server', 'employer company'], ['Pinecone', 'Pinecone Vector Database', 'vector search', 'botany']])
@pytest.mark.parametrize("mode", ["local", "bare", "other_sentence", "other_line", "conflict"])
def test_database_matrix_aliases_preserve_scope_and_local_evidence(extractor, heading, surface, canonical, cue, conflict, mode):
    taxonomy = load([concept(canonical, [surface], kind='TECHNICAL_SKILL')])
    context = {'local': cue + ': ' + surface, 'bare': surface,
               'other_sentence': cue + '. ' + surface, 'other_line': cue + '\n' + surface,
               'conflict': conflict + ': ' + surface}[mode]
    source = heading + '\n' + context
    result = extractor(taxonomy).extract(document(source), document_id='database-matrix-alias')
    hits = [m for m in result.mentions if normalize(m.surface) == normalize(surface)]
    assert hits and all(m.canonical_name == (canonical if mode == 'local' else None) for m in hits)
    assert {c['canonical'] for c in taxonomy.scan_text(context)} == ({canonical} if mode == 'local' else set())
    for m in hits:
        assert source[m.evidence.start:m.evidence.end] == m.surface
