"""Reproducible local taxonomy review; no database access or runtime activation.

Only explicitly reviewed identities below can enter the candidate. All other
observations receive a disposition, never an automatically guessed identity.
Evidence and decisions are kept in the existing pending ledger.
"""
from __future__ import annotations

import copy
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from app.services.taxonomy_normalization import normalize_taxonomy_text as norm
from app.services.taxonomy_acronyms import parenthetical_acronym
from data_pipeline.hashing import digest, file_sha256
from data_pipeline.taxonomy_release_validation import concept_id, validate_artifact, validate_concepts

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'data/taxonomy_runtime/taxonomy_v4.2.11.json'
PENDING = ROOT / 'data/taxonomy_review_pending_20261030.json'
OUTPUT = ROOT / 'data/taxonomy_runtime/taxonomy_v4.2.12.json'
REVIEW_KEY = 'taxonomy_review_4212_20261106'

# canonical | existing group | direct association | observed spellings | official source
# Associations are descriptive RELATED_TO only: no substitution is authorized.
NEW = '''
jOOQ|DATA_ACCESS|Java||https://www.jooq.org/doc/latest/manual/
pnpm|PACKAGE_MANAGEMENT|Node.js||https://pnpm.io/
openpyxl|DOCUMENT_TOOLS|Python||https://openpyxl.readthedocs.io/en/stable/
Hono|BACKEND|JavaScript||https://hono.dev/docs
ethers.js|BLOCKCHAIN_WEB3|Web3||https://docs.ethers.org/v6/
Web3.js|BLOCKCHAIN_WEB3|Web3||https://docs.web3js.org/
Mapbox|GEOSPATIAL|Geographic Information Systems (GIS)||https://docs.mapbox.com/
OpenSearch|DATABASE_SEARCH|Elasticsearch||https://docs.opensearch.org/latest/
TimescaleDB|DATABASE_TIMESERIES|PostgreSQL||https://assets.timescale.com/resources/TimescaleDB_Starter_Guide.pdf
Argo Workflows|DEVOPS|Kubernetes||https://argo-workflows.readthedocs.io/en/latest/
Oracle Linux|OPERATING_SYSTEM|Linux||https://docs.oracle.com/en/operating-systems/oracle-linux/
Jaeger|OBSERVABILITY_TOOL|Tracing||https://www.jaegertracing.io/docs/
FreeRTOS|OPERATING_SYSTEM|Real-Time Operating System (RTOS)||https://www.freertos.org/
JavaFX|DESKTOP_UI|Java||https://openjfx.io/
ExoPlayer|MOBILE|Android||https://developer.android.com/media/media3/exoplayer
NGXS|STATE_MANAGEMENT|Angular||https://www.ngxs.io/
Apache MINA|NETWORK_PROGRAMMING|Java||https://mina.apache.org/
ServiceStack|BACKEND|.NET||https://docs.servicestack.net/
fastText|DATA_AI|Natural Language Processing (NLP)||https://fasttext.cc/
ControlNet|DATA_AI|Stable Diffusion||https://github.com/lllyasviel/ControlNet
OpenVAS|CYBERSECURITY|Vulnerability Assessment||https://github.com/greenbone/openvas-scanner
Promptfoo|SOFTWARE_TESTING|Large Language Models (LLM)||https://www.promptfoo.dev/docs/intro/
DeepEval|SOFTWARE_TESTING|Large Language Models (LLM)||https://deepeval.com/docs/getting-started
Ragas|SOFTWARE_TESTING|Retrieval-Augmented Generation (RAG)||https://docs.ragas.io/en/stable/
AdonisJS|BACKEND|Node.js||https://docs.adonisjs.com/introduction
Alpine.js|FRONTEND|JavaScript||https://alpinejs.dev/
ApexCharts|DATA_ANALYTICS|JavaScript||https://apexcharts.com/docs/installation/
ArduPilot|ROBOTICS|Embedded Systems||https://ardupilot.org/ardupilot/
Auth.js|IDENTITY_ACCESS|Next.js||https://authjs.dev/
Auth0|IDENTITY_ACCESS|Identity and Access Management (IAM)||https://auth0.com/docs
Bitrix24|ENTERPRISE_CRM|Customer Relationship Management (CRM)||https://www.bitrix24.com/
BLIP-2|DATA_AI|Hugging Face Transformers||https://huggingface.co/docs/transformers/model_doc/blip-2
Bolt.new|AI_CODING_TOOLS|JavaScript||https://bolt.new/
CameraX|MOBILE|Android||https://developer.android.com/media/camera/camerax
Castle Windsor|BACKEND|Dependency Injection||https://github.com/castleproject/Windsor
CocoaLumberjack|DEV_TOOL|Cocoa||https://github.com/CocoaLumberjack/CocoaLumberjack
Codebeamer|ALM_ITSM|Application Lifecycle Management (ALM)||https://www.ptc.com/en/products/codebeamer
Compose Multiplatform|USER_INTERFACE|Kotlin||https://kotlinlang.org/compose-multiplatform/
CopilotKit|AI_CODING_TOOLS|React||https://docs.copilotkit.ai/
Corgi Engine|GAME_DEV|Unity||https://corgi-engine.moremountains.com/
DataGrip|DATABASE_DEV_TOOL|SQL||https://www.jetbrains.com/datagrip/
Deeplearning4j|DATA_AI|Java||https://github.com/deeplearning4j/deeplearning4j
DevExtreme|FRONTEND|JavaScript||https://docs.devexpress.com/
EasyOCR|DATA_AI|Optical Character Recognition (OCR)||https://github.com/JaidedAI/EasyOCR
Fail2ban|CYBERSECURITY|Linux||https://github.com/fail2ban/fail2ban
Flake8|STATIC_ANALYSIS_TOOL|Python||https://flake8.pycqa.org/en/latest/
GoJS|FRONTEND|JavaScript||https://gojs.net/latest/
Great Expectations|DATA_ENGINEERING|Python||https://docs.greatexpectations.io/docs/home/
HikariCP|DATA_ACCESS|Java||https://github.com/brettwooldridge/HikariCP
HLS.js|MEDIA_ENCODING|JavaScript||https://github.com/video-dev/hls.js
IndexedDB|DATABASE|JavaScript||https://www.w3.org/TR/IndexedDB/
iText|DOCUMENT_TOOLS|Java||https://itextpdf.com/
JointJS|FRONTEND|JavaScript||https://www.jointjs.com/
KeystoneJS|CONTENT_MANAGEMENT|Node.js||https://keystonejs.com/
Koa|BACKEND|Node.js|KoaJS|https://koajs.com/
kotlinx.serialization|DATA_ENCODING|Kotlin||https://kotlinlang.org/docs/serialization.html
LevelDB|STORAGE_SYSTEM|C++||https://github.com/google/leveldb
llama.cpp|DATA_AI|C++|LlamaCPP|https://github.com/ggml-org/llama.cpp
LLDB|DEV_TOOL|C++||https://lldb.llvm.org/
Matter.js|GAME_DEV|JavaScript||https://brm.io/matter-js/
MediatR|BACKEND|.NET||https://github.com/LuckyPennySoftware/MediatR
MockK|SOFTWARE_TESTING|Kotlin||https://mockk.io/
Microsoft Sentinel|CYBERSECURITY|Security Information and Event Management (SIEM)||https://learn.microsoft.com/en-us/azure/sentinel/overview
Node-RED|LOW_CODE_AUTOMATION|Node.js||https://nodered.org/
October CMS|CONTENT_MANAGEMENT|Laravel|OctoberCMS|https://octobercms.com/
OpenNMS|OBSERVABILITY_TOOL|Network Monitoring||https://www.opennms.com/
OpenProject|PROJECT_MANAGEMENT|Project Management||https://www.openproject.org/
OpenStreetMap|GEOSPATIAL|Geographic Information Systems (GIS)||https://wiki.openstreetmap.org/wiki/Main_Page
OpenVINO|DATA_AI|Machine Learning Model Deployment||https://docs.openvino.ai/
OpenVPN|NETWORKING|VPN||https://openvpn.net/community/
Payload CMS|CONTENT_MANAGEMENT|TypeScript||https://payloadcms.com/docs
PixiJS|GRAPHICS_COMPUTING|JavaScript|Pixi.js|https://pixijs.com/
PlayCanvas|GAME_DEV|JavaScript||https://developer.playcanvas.com/
PM2|DEVOPS|Node.js||https://pm2.keymetrics.io/docs/usage/quick-start/
ProGuard|DEV_TOOL|Java||https://www.guardsquare.com/manual/home
Project Reactor|REACTIVE_PROGRAMMING|Java||https://projectreactor.io/docs
Propel ORM|DATABASE_ORM|PHP|PropelORM|https://propelorm.org/
Pydantic AI|DATA_AI|Pydantic|PydanticAI|https://ai.pydantic.dev/
Pydub|AUDIO_ENGINEERING|Python||https://github.com/jiaaro/pydub
PyMuPDF|DOCUMENT_TOOLS|Python||https://pymupdf.readthedocs.io/en/latest/
Querydsl|DATA_ACCESS|Java||https://github.com/querydsl/querydsl
QGIS|GEOSPATIAL|Geographic Information Systems (GIS)||https://qgis.org/
Ray Serve|DATA_AI|Python|RayServe|https://docs.ray.io/en/latest/serve/index.html
RestSharp|API_INTEGRATION|.NET||https://restsharp.dev/
RTK Query|STATE_MANAGEMENT|Redux Toolkit||https://redux-toolkit.js.org/rtk-query/overview
RWKV|DATA_AI|Recurrent Neural Networks||https://github.com/BlinkDL/RWKV-LM
RxAndroid|REACTIVE_PROGRAMMING|RxJava||https://github.com/ReactiveX/RxAndroid
SnapKit|MOBILE|Swift||https://snapkit.github.io/SnapKit/
TestArchitect|SOFTWARE_TESTING|Test Automation||https://docs.testarchitect.com/
TestFlight|MOBILE|iOS||https://developer.apple.com/testflight/
Video.js|MEDIA_ENCODING|JavaScript||https://videojs.org/
Oracle VirtualBox|DEVOPS|Virtualization|VirtualBox|https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/
Visual Paradigm|MODELING_TOOL|UML||https://www.visual-paradigm.com/
Web3.py|BLOCKCHAIN_WEB3|Python||https://web3py.readthedocs.io/en/stable/
WebAssembly|RUNTIME_PLATFORM|JavaScript||https://webassembly.org/
WebGPU|GRAPHICS_COMPUTING|JavaScript||https://www.w3.org/TR/webgpu/
Wear OS|OPERATING_SYSTEM|Android|wearOS|https://developer.android.com/wear
WidgetKit|MOBILE|SwiftUI||https://developer.apple.com/documentation/widgetkit
WPGraphQL|CONTENT_MANAGEMENT|WordPress||https://www.wpgraphql.com/
ZeroMQ|MESSAGING_STREAMING|TCP/IP||https://zeromq.org/
Unit of Work|SOFTWARE_DESIGN|Design Patterns|UnitOfWork|https://martinfowler.com/eaaCatalog/unitOfWork.html
WooCommerce|ECOMMERCE_PLATFORM|WordPress|Woo Commerce|https://woocommerce.com/documentation/
'''

# Whole-name spelling/spacing or product renaming, never version/level removal.
# Ambiguous abbreviations are intentionally absent, including EMR/Room/Glue.
ALIASES = '''
React Query|TanStack Query|https://tanstack.com/query/v4/docs/framework/react/overview
Styled Component|styled-components|https://styled-components.com/docs
Styled Components|styled-components|https://styled-components.com/docs
StyledComponent|styled-components|https://styled-components.com/docs
EF Core|Entity Framework Core|https://learn.microsoft.com/en-us/ef/core/
Nest.js|NestJS|https://docs.nestjs.com/
HuggingFace|Hugging Face|https://huggingface.co/docs
DataMart|Data Mart|https://www.ibm.com/think/topics/data-mart
Power Shell|PowerShell|https://learn.microsoft.com/en-us/powershell/
TritonServer|NVIDIA Triton Inference Server|https://github.com/triton-inference-server/server
IIS|Microsoft IIS|https://learn.microsoft.com/en-us/iis/get-started/introduction-to-iis/iis-web-server-overview
IIS Server|Microsoft IIS|https://learn.microsoft.com/en-us/iis/get-started/introduction-to-iis/iis-web-server-overview
FluxCD|Flux CD|https://fluxcd.io/flux/
DevLake|Apache DevLake|https://devlake.apache.org/
Entra ID|Azure Active Directory|https://learn.microsoft.com/en-us/entra/fundamentals/new-name
MS Entra ID|Azure Active Directory|https://learn.microsoft.com/en-us/entra/fundamentals/new-name
Active MQ|ActiveMQ|https://activemq.apache.org/
After Effect|Adobe After Effects|https://www.adobe.com/products/aftereffects.html
AfterEffect|Adobe After Effects|https://www.adobe.com/products/aftereffects.html
Bash Shell|Bash|https://www.gnu.org/software/bash/
Border Gateway Protocol|BGP|https://www.rfc-editor.org/rfc/rfc4271
Cascading Style Sheets|CSS|https://www.w3.org/Style/CSS/
Check MK|Checkmk|https://checkmk.com/
Check-MK|Checkmk|https://checkmk.com/
Circle-CI|CircleCI|https://circleci.com/docs/
Click-house|ClickHouse|https://clickhouse.com/docs
CocoaPod|CocoaPods|https://cocoapods.org/
Cocos2dx|Cocos2d-x|https://github.com/cocos2d/cocos2d-x
CucumberJS|Cucumber.js|https://github.com/cucumber/cucumber-js
d3js|D3.js|https://d3js.org/
Domain-Driven Design|Domain Driven Design|https://martinfowler.com/bliki/DomainDrivenDesign.html
Electron.js|Electron|https://www.electronjs.org/docs/latest/
ElectronJs|Electron|https://www.electronjs.org/docs/latest/
Ext-JS|Ext JS|https://www.sencha.com/products/extjs/
Ext.js|Ext JS|https://www.sencha.com/products/extjs/
Fast API|FastAPI|https://fastapi.tiangolo.com/
Fire Base|Firebase|https://firebase.google.com/docs
Google Firebase|Firebase|https://firebase.google.com/docs
Graph QL|GraphQL|https://graphql.org/
Hyper- V|Hyper-V|https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/
HyperV|Hyper-V|https://learn.microsoft.com/en-us/windows-server/virtualization/hyper-v/
IntelliJIDEA|IntelliJ IDEA|https://www.jetbrains.com/idea/
KendoUI|Kendo UI|https://www.telerik.com/kendo-ui
Load Runner|LoadRunner|https://www.opentext.com/products/professional-performance-engineering
Material-UI|Material UI (MUI)|https://mui.com/material-ui/
ObjectiveC|Objective-C|https://developer.apple.com/library/archive/documentation/Cocoa/Conceptual/ProgrammingWithObjectiveC/Introduction/Introduction.html
Office365|Office 365|https://www.microsoft.com/en-us/microsoft-365/enterprise/office-365-platform
Rabbit MQ|RabbitMQ|https://www.rabbitmq.com/docs
Redux.js|Redux|https://redux.js.org/
RoR|Ruby on Rails|https://rubyonrails.org/
Route53|Amazon Route 53|https://docs.aws.amazon.com/Route53/latest/DeveloperGuide/Welcome.html
Semantic-UI|Semantic UI|https://semantic-ui.com/
Svelte.js|Svelte|https://svelte.dev/docs
TSQL|T-SQL|https://learn.microsoft.com/en-us/sql/t-sql/language-reference
UnitOfWork|Unit of Work|https://martinfowler.com/eaaCatalog/unitOfWork.html
Woo Commerce|WooCommerce|https://woocommerce.com/documentation/
'''


def lines(value):
    return [line.split('|') for line in value.strip().splitlines()]


def inventory(ledger):
    """Retain every proposal/observation reference, including duplicated ledgers."""
    result = [('terms/' + str(i), t['term'], t.get('suggested_entity_type'), t)
              for i, t in enumerate(ledger['terms'])]
    for batch_index, batch in enumerate(ledger.get('audit_batches', [])):
        for key in ('new_concept_proposals', 'alias_or_normalization_proposals',
                    'unverified_observations_not_concept_proposals'):
            for i, item in enumerate(batch.get(key, [])):
                result.append((f'audit_batches/{batch_index}/{key}/{i}',
                               item.get('term', item.get('surface')),
                               item.get('suggested_entity_type', item.get('detected_entity_type')), item))
    return result


def prepare():
    base_bytes, pending_bytes = BASE.read_bytes(), PENDING.read_bytes()
    base, ledger = json.loads(base_bytes), json.loads(pending_bytes)
    validate_artifact(base)
    rows = copy.deepcopy(base['concepts'])
    original = {r['concept_id']: copy.deepcopy(r) for r in rows}
    sources = inventory(ledger)
    normalized_sources = [(ref, norm(term), [norm(s.get('context', '')) for s in item.get('sources', [])])
                          for ref, term, _, item in sources]
    index = defaultdict(dict)

    def register(row):
        for name in (row['canonical'], *row['aliases']):
            index[norm(name)][row['concept_id']] = row

    for row in rows:
        register(row)

    def find(name, kind='TECHNICAL_SKILL'):
        found = [r for r in index.get(norm(name), {}).values() if r['entity_type'] == kind]
        if len(found) != 1:
            raise ValueError(f'Expected one {kind} target for {name!r}: {[r["canonical"] for r in found]}')
        return found[0]

    changes, added, issues = [], [], []
    baseline_groups = {r['group'] for r in rows}
    for canonical, group, target, aliases, url in lines(NEW):
        if any(r['entity_type'] == 'TECHNICAL_SKILL' for r in index.get(norm(canonical), {}).values()):
            issues.append(f'Duplicate existing identity: {canonical}')
            continue
        if group not in baseline_groups:
            issues.append(f'Unreviewed new group: {group} ({canonical})')
        row = dict(concept_id=concept_id('TECHNICAL_SKILL', canonical),
                   entity_type='TECHNICAL_SKILL', canonical=canonical,
                   aliases=aliases.split(';') if aliases else [], group=group)
        rows.append(row)
        register(row)
        added.append((row, target, url))
    for row, target, url in added:
        try:
            owner = find(target)
        except ValueError as error:
            issues.append(str(error))
            continue
        row['relations'] = [dict(type='RELATED_TO', target_concept_id=owner['concept_id'])]
        # A reviewed name must also occur as a term or a bounded named span in
        # one of the retained source contexts. Identity websites alone do not
        # establish that a JD requested this technology.
        names = [row['canonical'], *row['aliases']]
        patterns = [re.compile(r'(?<![\w.+#])' + re.escape(norm(name)) + r'(?![\w+#]|\.[\w])') for name in names]
        refs = [ref for ref, term, contexts in normalized_sources
                if term in {norm(name) for name in names}
                or any(pattern.search(context) for pattern in patterns for context in contexts)]
        if not refs:
            issues.append(f'No retained source evidence for {row["canonical"]}')
        changes.append(dict(action='ADD_CONCEPT', concept=copy.deepcopy(row),
                            official_sources=[url], source_refs=refs,
                            relation_review=dict(type='RELATED_TO', target=owner['canonical'],
                                rationale='Direct documented language, platform, implemented method or ecosystem association; no equivalence or scoring substitution.'),
                            alias_review='Full product name or explicit observed spelling; no generated acronyms.'))
    for surface, target, url in lines(ALIASES):
        try:
            row = find(target)
        except ValueError as error:
            issues.append(str(error))
            continue
        if norm(surface) in {norm(n) for n in [row['canonical'], *row['aliases']]}:
            continue
        if any(r['entity_type'] == row['entity_type'] for r in index.get(norm(surface), {}).values()):
            issues.append(f'Alias ownership collision: {surface}')
            continue
        refs = [ref for ref, term, _, _ in sources if norm(term) == norm(surface)]
        if not refs:
            issues.append(f'Alias without a proposal/observation: {surface}')
        row['aliases'].append(surface)
        register(row)
        changes.append(dict(action='ADD_ALIAS', surface=surface, target_canonical=row['canonical'],
                            target_concept_id=row['concept_id'], official_sources=[url], source_refs=refs,
                            rationale='Reviewed whole-name spelling/spacing or vendor-documented naming; preserves product identity and version scope.'))
    if issues:
        raise ValueError('\n'.join(issues))
    validated = validate_concepts(rows)
    new = {r['concept_id']: r for r in validated}
    assert original.keys() <= new.keys()
    for cid, old in original.items():
        assert all(old.get(k) == new[cid].get(k) for k in ('canonical', 'entity_type', 'group', 'relations'))
        assert set(old['aliases']) <= set(new[cid]['aliases'])

    new_ids = set(new) - set(original)
    alias_changes = {(norm(c['surface']), c['target_concept_id']) for c in changes if c['action'] == 'ADD_ALIAS'}
    # Mirror the runtime's non-colliding parenthetical acronym ownership only
    # for review classification. This adds no explicit alias to the artifact.
    derived = defaultdict(dict)
    for row in validated:
        short = parenthetical_acronym(row['canonical'])
        if short:
            derived[norm(short)][row['concept_id']] = row
    deferred = {
        'system engineer': 'The retained Systems Engineer is domain-unspecified. IT operations versus general systems-engineering scope needs explicit review; no automatic DevOps equivalence.',
        'element tree': 'Sources describe Flutter internals, not Python xml.etree.ElementTree. Do not cross-bind the homonym.',
        'datatables': 'Source describes PrimeNG tables, not verified use of the separate DataTables JavaScript library.',
        'spinejs': 'Game-library context is insufficient to identify the MVC library; verify animation runtime identity first.',
        'openzeppelin': 'Source names the vendor/tool ecosystem without Contracts/Defender scope; no automatic alias to the narrower Contracts library.',
        'emr': 'Amazon EMR versus electronic medical record; context-gated normalization required.',
        'room': 'Android Room Database versus an ordinary room; context-gated normalization required.',
        'glue': 'AWS Glue versus generic glue/integration; context-gated normalization required.',
        'gin': 'Go web framework versus ordinary word; context-gated normalization required.',
        'rds': 'Amazon RDS versus Remote Desktop Services and other meanings; context-gated normalization required.',
        'ecs': 'Amazon ECS versus other platform/vendor meanings; context-gated normalization required.',
        'eks': 'AWS/container context must be retained before approving the acronym.',
        'sqs': 'Verify AWS/message queue context before accepting an unqualified acronym.',
        'sns': 'AWS notification service versus social network service; context-gated normalization required.',
        'elk': 'Verify logging-stack context; not a new technology named ELK.',
        'dry': 'Software design principle versus ordinary adjective; context-gated normalization required.',
        'systems administrator': 'Existing System Administrator may cover the plural spelling, but source-role and specialty review is retained; no broader role equivalence inferred.',
    }
    decisions = []
    action_words = {'triển khai', 'vận hành', 'xây dựng', 'thiết lập', 'phân tích', 'hiểu', 'quản lý',
                    'developing', 'designing', 'implementing', 'creating', 'leading', 'solving',
                    'build', 'from', 'understanding', 'tích', 'vai', 'sau'}
    relation_words = {'similar', 'tương tự', 'ở vị trí tương đương', 'các vị trí tương đương',
                      'related role', 'similar role', 'nhưng không bắt buộc', 'trở lên'}
    for ref, term, kind, item in sources:
        choices_by_id = dict(index.get(norm(term), {}))
        choices_by_id.update(derived.get(norm(term), {}))
        choices = list(choices_by_id.values())
        typed = [r for r in choices if r['entity_type'] == kind]
        choice = typed[0] if len(typed) == 1 else choices[0] if len(choices) == 1 else None
        decision = dict(source_ref=ref, term=term, detected_entity_type=kind)
        if choice:
            cid = choice['concept_id']
            action = ('NEW_CONCEPT' if cid in new_ids else 'NEW_ALIAS'
                      if (norm(term), cid) in alias_changes else 'EXISTING_IDENTITY')
            decision.update(action=action, target_concept_id=cid,
                            target_canonical=choice['canonical'], entity_type=choice['entity_type'],
                            type_changed=kind is not None and kind != choice['entity_type'],
                            reason='Identity dictionary ownership only; source context must still establish category, requiredness and scope.')
        elif choices:
            decision.update(action='NEEDS_TYPE_CONTEXT_REVIEW',
                            reason='Several typed owners; no untyped equivalence is inferred.')
        elif norm(term) in deferred:
            decision.update(action='IDENTITY_OR_CONTEXT_REVIEW', reason=deferred[norm(term)])
        elif norm(term) in action_words or norm(term) in relation_words:
            decision.update(action='NOT_AN_ATOMIC_ENTITY',
                            reason='Action, connective or qualifier belongs to requirement grammar; never a new technology.')
        elif kind == 'ROLE':
            decision.update(action='ROLE_COMPOSITION_OR_IDENTITY_REVIEW',
                            reason='Check role versus product/action, specialty and seniority separately; no alias to a broader role and no combinatorial title dictionary.')
        elif kind in ('CAPABILITY', 'SOFT_SKILL'):
            decision.update(action='REQUIREMENT_STRUCTURE_REVIEW',
                            reason='Preserve action/object/context and modality; not a technology or a sentence-shaped synonym.')
        elif re.search(r'(?i)(?:https?://|www\.|@)|\b(?:APPLY HERE|INTERVIEW PROCESS|MUST HAVE|Job Qualifications)\b', term):
            decision.update(action='METADATA_OR_SECTION_REVIEW',
                            reason='Contact, URL or section surface; repair source boundary rather than create a skill.')
        elif kind in ('CERTIFICATION', 'MAJOR', 'INDUSTRY'):
            decision.update(action='TYPED_IDENTITY_OR_SCOPE_REVIEW',
                            reason='Validate type, full credential/discipline/domain name and level; do not fabricate a technical skill or erase scope.')
        else:
            decision.update(action='UNRESOLVED_NOT_ADDED',
                            reason='Surface triaged but identity/equivalence/context not sufficiently verified; needs focused semantic/source review. Not a confirmed missing concept.')
        decisions.append(decision)
    review = dict(version='4.2.12', base_version=base['version'], base_sha256=file_sha256(BASE),
                  review_date='2026-11-06', status='REVIEWED_LOCAL_CANDIDATE_NOT_ACTIVATED',
                  scope='All entries in the consolidated pending ledger and its audit batches; historical release snapshots are not new proposals.',
                  changes=changes, decisions=decisions,
                  counts=dict(entries=len(decisions), unique_surfaces=len({norm(d['term']) for d in decisions}),
                              new_concepts=len(new_ids), added_aliases=sum(c['action']=='ADD_ALIAS' for c in changes),
                              new_concept_aliases=sum(len(new[cid]['aliases']) for cid in new_ids),
                              total_alias_delta=sum(len(r['aliases']) for r in validated)-base['alias_count'],
                              new_relations=sum(len(new[cid].get('relations', [])) for cid in new_ids),
                              dispositions=dict(Counter(d['action'] for d in decisions))))
    artifact = dict(version='4.2.12', status='VALIDATED', concept_count=len(validated),
                    alias_count=sum(len(r['aliases']) for r in validated), source_hash=digest(review),
                    runtime_hash=digest(validated), concepts=validated)
    validate_artifact(artifact)
    return artifact, review, ledger, pending_bytes


def main(write=False):
    artifact, review, ledger, pending_bytes = prepare()
    if write:
        if OUTPUT.exists():
            raise FileExistsError('Candidate already exists; refusing overwrite')
        assert PENDING.read_bytes() == pending_bytes, 'Pending ledger changed during review'
        ledger[REVIEW_KEY] = review
        with OUTPUT.open('x', encoding='utf-8', newline='\n') as handle:
            handle.write(json.dumps(artifact, ensure_ascii=False, indent=2) + '\n')
        PENDING.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(review['counts'], ensure_ascii=False))


def initialize_pair():
    import asyncio
    from scripts.benchmark_extraction import taxonomy_from
    from app.services.jd_extractor import JDExtractor
    global PAIR
    PAIR = (JDExtractor(asyncio.run(taxonomy_from(BASE))),
            JDExtractor(asyncio.run(taxonomy_from(OUTPUT))))


def compare_input(row):
    """Same extractor, exact frozen input/adapter; taxonomy is the only variable."""
    import gzip
    import hashlib
    from scripts.evaluation_integrity import text_document
    from scripts.remaining_jd_audit import primary_gate, clause_blockers
    frozen = ROOT / 'artifacts/jd-core-10226-final-20261028'
    raw = (frozen / row['after_detail']).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == row['after_detail_sha256']
    inp = json.loads(gzip.decompress(raw))['input']
    text = inp['text']
    assert hashlib.sha256(text.encode()).hexdigest() == row['text_sha256']
    values = [engine.extract(text_document(text), document_id=row['jd_id'],
                             input_context=inp['input_context']) for engine in PAIR]
    keys = [{(m.evidence.start, m.evidence.end, m.entity_type.value, m.concept_id)
             for m in value.mentions if m.concept_id} for value in values]
    removed = []
    for start, end, kind, cid in keys[0]-keys[1]:
        removed.append(dict(surface=text[start:end], entity_type=kind, concept_id=cid,
                            covers=[(m.surface, m.canonical_name, m.entity_type.value)
                                    for m in values[1].mentions
                                    if m.evidence.start <= start and m.evidence.end >= end]))
    # Numeric losses are diagnostic, not automatically reclassified as fixed.
    def quantities(value):
        result = []
        for atom in value.requirement_atoms:
            data = atom.model_dump(mode='json')
            if data.get('experience_constraint'):
                result.append(data['experience_constraint'])
        return result
    def blockers(value):
        codes = {code for clause in value.requirement_clauses
                 if clause.requiredness in ('REQUIRED', 'PREFERRED')
                 for code in clause_blockers(value, clause, text)}
        if any(review.mandatory and not review.resolved and not review.message.startswith(
                ('RECRUITER_CONFIRMATION_REQUIRED', 'AMBIGUOUS_INTERPRETATION:'))
               for review in value.review_items):
            codes.add('REVIEW_INCOMPLETE')
        gate = primary_gate(value, text)
        if gate != 'PASS':
            codes.add(gate)
        return sorted(codes)
    return dict(id=row['jd_id'], before=primary_gate(values[0], text),
                after=primary_gate(values[1], text), added_known=len(keys[1]-keys[0]),
                removed_known=removed, quantity_changes=quantities(values[0]) != quantities(values[1]),
                before_codes=blockers(values[0]), after_codes=blockers(values[1]))


def verify_source_corpus():
    """Read-only paired diagnostic on every frozen JD cited by accepted changes."""
    import csv
    from concurrent.futures import ProcessPoolExecutor
    ledger = json.loads(PENDING.read_text(encoding='utf-8'))
    review = ledger[REVIEW_KEY]
    items = {ref: item for ref, _, _, item in inventory(ledger)}
    refs = {ref for change in review['changes'] for ref in change['source_refs']}
    ids = {source['document_id'] for ref in refs for source in items[ref].get('sources', [])}
    manifest = ROOT / 'artifacts/jd-core-10226-final-20261028/paired-analysis/per-jd.csv'
    rows = [row for row in csv.DictReader(manifest.open(encoding='utf-8-sig'))
            if row['jd_id'] in ids or row['before_gate'] == 'PASS' or row['after_gate'] == 'PASS']
    results = []
    with ProcessPoolExecutor(max_workers=4, initializer=initialize_pair) as pool:
        for i, result in enumerate(pool.map(compare_input, rows, chunksize=2), 1):
            results.append(result)
            if i % 50 == 0:
                print('PAIRED_PROGRESS', i, len(rows), flush=True)
    print(json.dumps(dict(records=len(results),
                          non_corpus_source_ids=sorted(ids-{row['jd_id'] for row in rows}),
                          before=dict(Counter(r['before'] for r in results)),
                          after=dict(Counter(r['after'] for r in results)),
                          before_anywhere=dict(Counter(c for r in results for c in r['before_codes'])),
                          after_anywhere=dict(Counter(c for r in results for c in r['after_codes'])),
                          gate_changes=[dict(id=r['id'], before=r['before'], after=r['after'],
                                             added=sorted(set(r['after_codes'])-set(r['before_codes'])),
                                             removed=sorted(set(r['before_codes'])-set(r['after_codes'])))
                                        for r in results if r['before'] != r['after']],
                          pass_gains=[r['id'] for r in results if r['before'] != 'PASS' and r['after'] == 'PASS'],
                          pass_losses=[r['id'] for r in results if r['before'] == 'PASS' and r['after'] != 'PASS'],
                          known_changes=[r for r in results if r['removed_known']],
                          added_known=sum(r['added_known'] for r in results),
                          quantity_changes=[r['id'] for r in results if r['quantity_changes']]), ensure_ascii=False))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--verify-source-corpus', action='store_true')
    args = parser.parse_args()
    if args.verify_source_corpus:
        if args.write:
            parser.error('Verification is read-only; do not combine it with --write')
        verify_source_corpus()
    else:
        main(args.write)
