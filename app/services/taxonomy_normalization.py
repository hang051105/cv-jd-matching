"""Shared runtime lookup keys and source-span mapping, independent of release IDs/hashes.

Compatibility Unicode folding is retained from the existing runtime (including
full-width technical text), followed by NFC/casefold and whitespace folding.
Only five whole-token Vietnamese spelling variants are equivalent. Punctuation
is preserved: dots, hashes, plus signs, slashes and hyphens remain meaningful.
"""
import re
import unicodedata

from data_pipeline.taxonomy_mining_rules import normalize_taxonomy_text as shared_normalize_taxonomy_text

NORMALIZATION_VERSION = '1.5.8'
REACT_HOOK_ALIASES = frozenset(('usecallback', 'usecontext', 'useeffect', 'usememo', 'usereducer', 'useref'))
FRONTEND_ALIAS_CONTEXT_RULES = {
    "vue": ("Vue.js", r"\b(?:javascript|typescript|react|vuejs|vue\.js|frontend|front.end|framework|nuxt(?:\.?js)?|pinia|vuex)\b", r""),
    "bem": ("BEM (Block Element Modifier)", r"\b(?:css|naming|block|modifier|frontend)\b", r""),
    "client caching": ("Client-Side Caching", r"\b(?:browser|web|frontend|http|service.worker)\b", r""),
    "dom": ("Document Object Model (DOM)", r"\b(?:html|document|browser|javascript|frontend|web)\b", r""),
    "ember": ("Ember.js", r"\b(?:javascript|framework|frontend|web)\b", r"\b(?:coal|fireplace)\b"),
    "gwt": ("Google Web Toolkit", r"\b(?:java|google|web|toolkit)\b", r""),
    "htl": ("HTML Template Language (HTL)", r"\b(?:adobe|aem|template|templating)\b", r""),
    "reducing js size": ("JavaScript Bundle Optimization", r"\b(?:bundle|webpack|vite|tree.shaking|minification|frontend|web)\b", r""),
    "mui": ("Material UI (MUI)", r"\b(?:material|react|component|frontend)\b", r"\b(?:mui.x)\b"),
    "mobile-first": ("Mobile-First Design", r"\b(?:web|css|responsive|html|frontend|layout)\b", r""),
    "pwa": ("Progressive Web Apps (PWA)", r"\b(?:web|progressive|browser|service.worker|installable)\b", r""),
    "ssr": ("Server-Side Rendering (SSR)", r"\b(?:rendering|react|next|nuxt|vue|web|frontend)\b", r""),
    "spa": ("Single-Page Application (SPA)", r"\b(?:web|browser|single.page|angular|react|vue|frontend)\b", r"\b(?:wellness|massage)\b"),
    "ssg": ("Static Site Generation (SSG)", r"\b(?:static|generation|gatsby|hugo|jekyll|next|nuxt|site)\b", r""),
    "tailwind": ("Tailwind CSS", r"\b(?:css|utility|frontend|class|framework)\b", r"\b(?:aviation|aircraft)\b"),
}
TESTING_ALIAS_CONTEXT_RULES = {
    "pest": ("Pest (PHP Testing Framework)", r"\b(?:php|laravel|phpunit|test(?:ing|s)?)\b", r"\b(?:insect|pesticide|agricultur\w*)\b"),
    "unittest": ("Python unittest", r"\b(?:python|pytest|stdlib|standard.library)\b", r"\b(?:php|javascript)\b"),
    "mantis": ("MantisBT", r"\b(?:bugs?|defects?|tracking|tracker|mantisbt)\b", r"\b(?:insect|praying)\b"),
    "msw": ("Mock Service Worker (MSW)", r"\b(?:mock|worker|javascript|typescript|react|jest|api|network)\b", r"\b(?:social.work|waste)\b"),
    "rtm": ("Requirements Traceability Matrix", r"\b(?:requirements?|traceability|test(?:ing|s)?|matrix)\b", r"\b(?:release.to.manufactur\w*|real.time.messaging)\b"),
    "serenity": ("Serenity BDD", r"\b(?:bdd|tdd|java|jvm|selenium|test(?:ing|s)?)\b", r"\b(?:wellness|meditation)\b"),
    "sqa": ("Software Quality Assurance", r"\b(?:software|qa|assurance|test(?:ing|s)?)\b", r"\b(?:supplier|scottish)\b"),
    "pom": ("Page Object Model (POM)", r"\b(?:page.objects?|selenium|playwright|browser|ui.test\w*)\b", r"\b(?:maven|pom\.xml|project.object.model)\b"),
    "faker": ("JavaScript Faker Libraries", r"\b(?:javascript|typescript|npm|jest|react|msw|node(?:\.js)?)\b", r"\b(?:python|php|ruby)\b"),
    "xunit": ("xUnit.net", r"\b(?:\.?net|c#|csharp|nunit|mstest|visual.studio|nuget)\b", r"\b(?:architecture.family|xunit.patterns|python|ruby)\b"),
    "spirent": ("Spirent Network Test Platforms", r"\b(?:smartbits?|smartbit|testcenter|veriwave|abacus|test.equipment)\b", r"\b(?:employer|company.name)\b"),
    "zephyr": ("SmartBear Zephyr", r"\b(?:smartbear|jira|test.management|test.cases?|qtest)\b", r"\b(?:rtos|embedded|kernel|wind)\b"),
    "maestro": ("Maestro UI Testing", r"\b(?:mobile|ui|flow|android|ios|yaml|test(?:ing|s)?)\b", r"\b(?:orchestra|conductor|payment.card)\b"),
    "tosca": ("Tricentis Tosca", r"\b(?:tricentis|model.based|automation|test(?:ing|s)?)\b", r"\b(?:oasis|orchestrat\w*|opera)\b"),
    "mocha": ("Mocha (JavaScript Testing Framework)", r"\b(?:javascript|typescript|node(?:\.js)?|chai|test(?:ing|s)?)\b", r"\b(?:coffee|drink|barista)\b"),
    "chai": ("Chai (JavaScript Assertion Library)", r"\b(?:javascript|typescript|node(?:\.js)?|mocha|assertion|test(?:ing|s)?)\b", r"\b(?:tea|drink|barista)\b"),
    "karate": ("Karate API Testing", r"\b(?:api|http|gherkin|test(?:ing|s)?|automation)\b", r"\b(?:martial|dojo|black.belt)\b"),
    "cypress": ("Cypress Testing Framework", r"\b(?:javascript|typescript|browser|frontend|e2e|test(?:ing|s)?|kiểm thử|selenium|playwright)\b", r"\b(?:tree|forestry|wood)\b"),
    "detox": ("Detox Mobile Testing", r"\b(?:react.native|mobile|android|ios|e2e|test(?:ing|s)?)\b", r"\b(?:diet|nutrition|cleanse)\b"),
    "enzyme": ("Enzyme React Testing", r"\b(?:react|javascript|component|jest|test(?:ing|s)?)\b", r"\b(?:protein|biolog\w*|catalys\w*)\b"),
    "karma": ("Karma JavaScript Test Runner", r"\b(?:javascript|browser|jasmine|angular|test(?:ing|s)?)\b", r"\b(?:religion|spiritual|buddhis\w*)\b"),
    "pact": ("Pact Contract Testing", r"\b(?:contract|consumer|provider|api|microservices?|test(?:ing|s)?)\b", r"\b(?:treaty|politic\w*)\b"),
    "ava": ("AVA JavaScript Test Runner", r"\b(?:javascript|typescript|node(?:\.js)?|test(?:ing|s)?)\b", r"\b(?:person.name|candidate.name)\b"),
    "ldra": ("LDRA Tool Suite", r"\b(?:embedded|verification|validation|tool.suite|c\+\+|test(?:ing|s)?)\b", r""),
}
AI_ALIAS_CONTEXT_RULES = {
    "llm": ("Large Language Models (LLM)", r"\b(?:language.models?|generative|ai|transformers?|rag|inference)\b", r"\b(?:law.degree|master.of.laws)\b"),
    "llms": ("Large Language Models (LLM)", r"\b(?:language.models?|generative|ai|transformers?|rag|inference)\b", r"\b(?:law.degree|master.of.laws)\b"),
    "ml": ("Machine Learning", r"\b(?:machine.learning|models?|training|learning|ai|data.science|python)\b", r"\b(?:millilit\w*|dosage|fluid)\b"),
    "cnn": ("Convolutional Neural Networks (CNN)", r"\b(?:convolution\w*|neural|deep.learning|vision|models?|pytorch|tensorflow)\b", r"\b(?:news|broadcast|reporter)\b"),
    "diffusers": ("Hugging Face Diffusers", r"\b(?:hugging.face|python|pytorch|diffusion.models?|stable.diffusion|pipelines?)\b", r"\b(?:fragrance|essential.oil|lighting.device)\b"),
    "nlg": ("Natural Language Generation", r"\b(?:language|text|generation|nlp|llm|ai)\b", r"\b(?:currency|guilder)\b"),
    "nlp": ("Natural Language Processing (NLP)", r"\b(?:language|text|tokens?|spacy|llm|machine.learning|xử lý ngôn ngữ tự nhiên)\b", r"\b(?:neuro.linguistic|therapy)\b"),
    "nlu": ("Natural Language Understanding", r"\b(?:language|intent|text|chatbot|dialogflow|nlp|ai)\b", r""),
    "ocr": ("Optical Character Recognition (OCR)", r"\b(?:optical|character|recognition|document|images?|text|tesseract)\b", r"\b(?:cash.rate|interest.rate)\b"),
    "rnn": ("Recurrent Neural Networks", r"\b(?:recurrent|neural|sequence|lstm|pytorch|tensorflow|deep.learning)\b", r""),
    # 23/11/2026: RAG's own mechanics (chunking, embedding, vector search) anchor it.
    "rag": ("Retrieval-Augmented Generation (RAG)", r"\b(?:generation|llm|language.models?|llamaindex|langchain|ai|pipeline|chunking|embeddings?|vector|retrieval|chatbots?)\b", r"\b(?:red.amber.green|status.dashboard|cloth)\b"),
    "cot": ("Chain-of-Thought (CoT)", r"\b(?:chain.of.thought|reasoning|prompt\w*|llm|language.models?|ai)\b", r"\b(?:infant|sleep|bed|commitment.of.traders)\b"),
    "dgl": ("Deep Graph Library", r"\b(?:graph|neural|pytorch|python|library)\b", r""),
    "dnn": ("Deep Neural Networks", r"\b(?:neural|deep.learning|network.architecture|pytorch|tensorflow)\b", r""),
    "gmm": ("Gaussian Mixture Models", r"\b(?:gaussian|mixture|probability|clustering|statistic\w*|machine.learning)\b", r"\b(?:generalized.method.of.moments)\b"),
    "gan": ("Generative Adversarial Networks", r"\b(?:generative|adversarial|neural|deep.learning|pytorch|tensorflow)\b", r""),
    "gpt": ("Generative Pre-trained Transformer", r"\b(?:pretrained|pre.trained|transformer|language.models?|model.family)\b", r"\b(?:partition.table|custom.gpts?|gpts.store)\b"),
    "gemini": ("Google Gemini", r"\b(?:google|ai|model|multimodal|language.model)\b", r"\b(?:zodiac|astrology|exchange)\b"),
    "knn": ("K-Nearest Neighbors", r"\b(?:nearest|neighbors?|classification|regression|scikit|machine.learning)\b", r""),
    "lgbm": ("LightGBM", r"\b(?:lightgbm|gradient|boosting|trees?|classification|regression|machine.learning)\b", r""),
    "lstm": ("Long Short-Term Memory", r"\b(?:recurrent|neural|sequence|pytorch|tensorflow|deep.learning)\b", r""),
    "fine-tuning": ("Machine Learning Model Fine-Tuning", r"\b(?:models?|llm|pretrained|training|peft|transformers?)\b", r"\b(?:guitar|piano|engine.adjustment)\b"),
    "model fine-tuning": ("Machine Learning Model Fine-Tuning", r"\b(?:machine.learning|ai|llm|pretrained|training|peft|transformers?)\b", r"\b(?:cad|financial)\b"),
    "pca": ("Principal Component Analysis", r"\b(?:principal|component|variance|dimensionality|statistic\w*|machine.learning)\b", r"\b(?:patient.controlled|analgesia)\b"),
    "pyg": ("PyTorch Geometric", r"\b(?:pytorch|graph|geometric|python|neural)\b", r"\b(?:currency|guarani)\b"),
    "rlhf": ("Reinforcement Learning from Human Feedback", r"\b(?:reinforcement|human.feedback|preference|llm|training|reward)\b", r""),
    "svm": ("Support Vector Machine", r"\b(?:support.vector|classification|regression|kernel|scikit|machine.learning)\b", r"\b(?:storage.virtual.machine)\b"),
    # 23/11/2026: 'AI tools', 'AI-powered', 'AI & Modern Analytics', 'AI/ML'.
    "ai": ("Artificial Intelligence (AI)", r"\b(?:artificial|intelligence|machine.learning|generative|models?|llm|agents?|big.data|iot|python|công cụ|tích hợp|giải pháp|ứng dụng|tools?|powered|analytics|ml|copilot|chatgpt|nlp|chatbots?)\b", r"\b(?:adobe|illustrator)\b"),
    "virtual assistant": ("AI Virtual Assistant", r"\b(?:software|conversational|chatbot|language.model|ai|dialogflow)\b", r"\b(?:administrative|appointment.scheduling|human.remote)\b"),
    "trợ lý ảo": ("AI Virtual Assistant", r"\b(?:phần mềm|hội thoại|chatbot|ai|mô hình|dialogflow)\b", r"\b(?:nhân viên|hành chính)\b"),
    "openai": ("OpenAI AI Services", r"\b(?:api|models?|llm|integration|integrat\w*|sdk|services?|production|inference)\b", r"\b(?:employer|company.name|employed.by)\b"),
    "anthropic": ("Anthropic AI Services", r"\b(?:api|models?|llm|integration|integrat\w*|sdk|services?|production|inference)\b", r"\b(?:employer|company.name|employed.by)\b"),
    "deepseek": ("DeepSeek Models", r"\b(?:models?|llm|language.model|inference|weights|training)\b", r"\b(?:employer|company.name)\b"),
    "mistral": ("Mistral AI Models", r"\b(?:models?|llm|language.model|inference|weights|training)\b", r"\b(?:wind|weather|meteorolog\w*)\b"),
    "h2o": ("H2O-3", r"\b(?:machine.learning|h2o.ai|automl|models?|platform|training)\b", r"\b(?:water|molecule|chemical)\b"),
    "haystack": ("deepset Haystack", r"\b(?:deepset|llm|rag|ai|retrieval|pipelines?)\b", r"\b(?:django|needle|farm)\b"),
    "autogen": ("Microsoft AutoGen", r"\b(?:microsoft|ai.agents?|llm|agentic|conversation)\b", r"\b(?:gnu|configure.script)\b"),
    "icefall": ("k2-fsa Icefall", r"\b(?:k2|speech|asr|kaldi|training|recipes)\b", r"\b(?:glacier|mountain)\b"),
    "model development": ("Machine Learning Model Development", r"\b(?:machine.learning|ai|llm|training|neural|predictive)\b", r"\b(?:cad|financial|architectural)\b"),
    "model deployment": ("Machine Learning Model Deployment", r"\b(?:machine.learning|ai|llm|inference|serving|bentoml)\b", r"\b(?:cad|financial|architectural)\b"),
    "model evaluation": ("Machine Learning Model Evaluation", r"\b(?:machine.learning|ai|llm|training|neural|predictive)\b", r"\b(?:cad|financial|architectural)\b"),
}
DATABASE_ALIAS_CONTEXT_RULES = {
    'hive': ('Apache Hive', '\\b(?:hadoop|warehouse|sql)\\b', '\\b(?:beehive)\\b'),
    'spark': ('Apache Spark', '\\b(?:pyspark|hadoop|distributed|sql|scala|akka|technologies)\\b', '\\b(?:electric.ignition)\\b'),
    'synapse': ('Azure Synapse Analytics', '\\b(?:azure|analytics|warehouse)\\b', '\\b(?:neuroscience)\\b'),
    'master data services': ('SQL Server Master Data Services', '\\b(?:sql.server|microsoft|mds)\\b', '\\b(?:generic.consulting)\\b'),
    'iceberg': ('Apache Iceberg', '\\b(?:lakehouse|table.format|apache|spark)\\b', '\\b(?:glacier)\\b'),
    'pig': ('Apache Pig', '\\b(?:hadoop|pig.latin|apache)\\b', '\\b(?:livestock)\\b'),
    'storm': ('Apache Storm', '\\b(?:stream.processing|apache|distributed)\\b', '\\b(?:weather)\\b'),
    'cdc': ('Change Data Capture (CDC)', '\\b(?:replication|database|debezium|change.capture)\\b', '\\b(?:disease.prevention)\\b'),
    'data vault': ('Data Vault Modeling', '\\b(?:warehouse|hubs|satellites|modeling)\\b', '\\b(?:password.security)\\b'),
    'erwin': ('erwin Data Modeler', '\\b(?:schema|modeling|quest)\\b', '\\b(?:person.name)\\b'),
    'idq': ('Informatica Data Quality', '\\b(?:informatica|data.quality)\\b', '\\b(?:unrelated.acronym)\\b'),
    'scd': ('Slowly Changing Dimensions (SCD)', '\\b(?:dimensions|warehouse|dimensional)\\b', '\\b(?:sickle.cell)\\b'),
    'cosmos': ('Azure Cosmos DB', '\\b(?:azure|document.database)\\b', '\\b(?:astronomy)\\b'),
    'mongo': ('MongoDB', '\\b(?:bson|mongodb|database)\\b', '\\b(?:person.name)\\b'),
    'kvs': ('Key-Value Store (KVS)', '\\b(?:storage|key.value|database)\\b', '\\b(?:school.acronym)\\b'),
    'memcache': ('Memcached', '\\b(?:cache.server|memcached|distributed.cache)\\b', '\\b(?:generic.memo)\\b'),
    'dataguard': ('Oracle Data Guard', '\\b(?:oracle|standby|replication)\\b', '\\b(?:generic.data.protection)\\b'),
    'ctes': ('Common Table Expressions (CTEs)', '\\b(?:with.clause|sql|query)\\b', '\\b(?:career.education)\\b'),
    'dml': ('Data Manipulation Language (DML)', '\\b(?:sql|query|database)\\b', '\\b(?:unrelated.acronym)\\b'),
    'sharding': ('Database Sharding', '\\b(?:database|mongodb|shard.keys?)\\b', '\\b(?:blockchain)\\b'),
    'access': ('Microsoft Access', '\\b(?:microsoft|office|desktop.database|mdb|accdb)\\b', '\\b(?:physical.access)\\b'),
    'oracle': ('Oracle Database', '\\b(?:sql|pl/sql|rdbms|database)\\b', '\\b(?:mythology)\\b'),
    'rac': ('Oracle Real Application Clusters', '\\b(?:oracle|clustered.database)\\b', '\\b(?:automotive.club)\\b'),
    'rdb': ('Relational Database (RDB)', '\\b(?:database|relational|sql)\\b', '\\b(?:unrelated.acronym)\\b'),
    'chroma': ('ChromaDB', '\\b(?:embeddings|vectors?|retrieval|database)\\b', '\\b(?:color.theory)\\b'),
    'ab initio': ('Ab Initio Data Integration', '\\b(?:etl|data.integration|pipelines?)\\b', '\\b(?:quantum.chemistry)\\b'),
    'cdap': ('CDAP Data Platform', '\\b(?:cask|data.application|pipelines?)\\b', '\\b(?:unrelated.acronym)\\b'),
    'cloudera': ('Cloudera Data Platform', '\\b(?:hadoop|data.platform|cdp)\\b', '\\b(?:employer.company)\\b'),
    'informatica': ('Informatica Data Management Tools', '\\b(?:etl|powercenter|data.integration|data.management)\\b', '\\b(?:employer.company)\\b'),
    'convex': ('Convex Backend Platform', '\\b(?:reactive.database|backend|server.functions?)\\b', '\\b(?:convex.geometry)\\b'),
    'snowflake': ('Snowflake Data Platform', r'\b(?:cloud(?:\s+data)?\s+warehouse|cloud.database|data.platform)\b', r'\b(?:snowflake\s+schema)\b'),
    'presto': ('Presto SQL Query Engine', '\\b(?:distributed.sql|query.engine)\\b', '\\b(?:music.tempo)\\b'),
    'alembic': ('Alembic Database Migrations', '\\b(?:sqlalchemy|schema.migration|database.migration)\\b', '\\b(?:distillation)\\b'),
    'toad': ('Quest Toad', '\\b(?:quest|database.administration|sql.developer)\\b', '\\b(?:amphibian)\\b'),
    'sybase': ('Sybase Database Products', '\\b(?:sql.server|database|ase|sql.anywhere)\\b', '\\b(?:employer.company)\\b'),
    'pinecone': ('Pinecone Vector Database', '\\b(?:vector.search|embeddings|vector.database)\\b', '\\b(?:botany)\\b'),
}
CONTEXTUAL_ALIAS_KEYS = (frozenset(('ci', 'espresso', 'tesseract', 'rest')) | REACT_HOOK_ALIASES
                         | frozenset(FRONTEND_ALIAS_CONTEXT_RULES) | frozenset(TESTING_ALIAS_CONTEXT_RULES)
                         | frozenset(AI_ALIAS_CONTEXT_RULES) | frozenset(DATABASE_ALIAS_CONTEXT_RULES))
_ORTHOGRAPHIC_VARIANTS = {'kĩ': 'kỹ', 'mĩ': 'mỹ', 'lí': 'lý', 'kì': 'kỳ', 'tỉ': 'tỷ'}
_VARIANT_PATTERN = re.compile(r'(?<!\w)(?:' + '|'.join(_ORTHOGRAPHIC_VARIANTS) + r')(?!\w)')


def _base_normalize(text: str) -> str:
    return ' '.join(unicodedata.normalize('NFC', unicodedata.normalize('NFKC', text)).casefold().split())


def _normalize_orthography(text: str) -> str:
    return _VARIANT_PATTERN.sub(lambda match: _ORTHOGRAPHIC_VARIANTS[match.group()], text)


def normalize_taxonomy_text(text: str) -> str:
    """Return a deterministic lookup key without modifying the source or concept."""
    return shared_normalize_taxonomy_text(text)


def contextual_alias_is_safe(surface: str, canonical: str, text: str, start: int, end: int,
                             *,source_owner=None,concept_group=None,context_anchor=None,source_section=None) -> bool:
    """Ambiguous abbreviations/product names need local domain evidence.

    An unsafe alias remains unresolved. Normalization and stable IDs are unchanged.
    """
    key = normalize_taxonomy_text(surface)
    if key=='kiểm thử' and canonical=='Software Testing':
        if re.search(r'(?i)\b(?:vị trí|vai trò|positions?|roles?)(?:\s+of)?\s*$',text[:start]):
            return False
        # A bare item must not consume the object of a compound such as
        # test automation, test frameworks or a test plan.
        if text[:start].strip() and not re.search(
                r'(?i)(?:[,;:\n]|\b(?:và|hoặc|hay|and|or|biết|nắm vững|thành thạo|'
                r'kinh nghiệm|kiến thức|kỹ năng|hiểu biết|lĩnh vực)(?:\s+(?:về|trong|với))?)\s*$',text[:start]):
            return False
        # This generic noun is an item only at a source-list boundary. Do not
        # shorten a scoped action such as testing iOS/Android applications.
        if not re.match(r'(?i)^\s*(?:$|[,;:.—–)]|\b(?:và|hoặc|hay|and|or)\b)',text[end:]):
            return False
    if key=='ownership' and canonical=='Trách nhiệm':
        from app.services.professional_traits import responsibility_alias_is_safe,trait_context_is_safe
        if source_section in ('SKILLS','soft_skills'):
            return trait_context_is_safe(text,start,end)
        return responsibility_alias_is_safe(text,start,end)
    # REST is a reviewed architectural acronym, while lowercase "rest" is an
    # ordinary word. Its full expansion remains an exact canonical lookup.
    if key=='rest':
        return canonical=='Representational State Transfer (REST)' and surface=='REST'
    if key not in CONTEXTUAL_ALIAS_KEYS:
        return True
    # Use the current sentence/line, not an unrelated project elsewhere in a CV.
    before = re.split(r'[;\n!?]|\.(?=\s|$)', text[:start])[-1][-80:]
    after = re.split(r'[;\n!?]|\.(?=\s|$)', text[end:])[0][:80]
    context = before + ' ' + after
    anchored=source_domain_context(text,start,end,concept_group) is not None
    if context_anchor and concept_group:
        anchor,left,right=context_anchor
        if (anchor.get('entity_type')=='TECHNICAL_SKILL' and anchor.get('group')==concept_group
                and _context_anchor_bridge(text,start,end,left,right)):
            anchored=True
    if source_owner and key in AI_ALIAS_CONTEXT_RULES:
        owner,left,right=source_owner
        if (owner.get('entity_type')=='TECHNICAL_SKILL' and owner.get('group')
                and owner['group']==concept_group and left<=start<end<=right):
            # An exact, pinned technical head owns this parenthetical context.
            # Do not borrow evidence or conflicts from an adjacent field.
            before=text[left:start];after=text[end:right]
            context=before+' '+after;anchored=True
    if key in FRONTEND_ALIAS_CONTEXT_RULES or key in TESTING_ALIAS_CONTEXT_RULES or key in AI_ALIAS_CONTEXT_RULES or key in DATABASE_ALIAS_CONTEXT_RULES:
        owner, required, conflicting = (FRONTEND_ALIAS_CONTEXT_RULES.get(key)
                                        or TESTING_ALIAS_CONTEXT_RULES.get(key)
                                        or AI_ALIAS_CONTEXT_RULES.get(key)
                                        or DATABASE_ALIAS_CONTEXT_RULES[key])
        return (normalize_taxonomy_text(canonical) == normalize_taxonomy_text(owner)
                and (anchored or bool(re.search(required, context, re.I)))
                and not (conflicting and re.search(conflicting, before + surface + after, re.I)))
    if key in REACT_HOOK_ALIASES:
        return (normalize_taxonomy_text(canonical) == 'react ' + key
                and bool(re.search(r'\breact\b', context, re.I))
                and not re.search(r'\bpreact\b', context, re.I))
    if key == 'espresso':
        return (normalize_taxonomy_text(canonical) == 'android espresso'
                and bool(re.search(r'\b(?:android|androidx|ui tests?|instrumentation|detox)\b', context, re.I))
                and not re.search(r'\b(?:coffee|café|cafe|barista|cà phê)\b', context, re.I))
    if key == 'tesseract':
        return (normalize_taxonomy_text(canonical) == 'tesseract ocr'
                and bool(re.search(r'\b(?:ocr|text recognition|optical character|paddleocr|textract|image.to.text)\b', context, re.I))
                and not re.search(r'\b(?:hypercube|four.dimensional|4d|geometry|hình học)\b', context, re.I))
    codeigniter = bool(re.search(r'\bcodeigniter\b', context, re.I))
    if normalize_taxonomy_text(canonical) == 'codeigniter':
        return codeigniter
    if normalize_taxonomy_text(canonical) == 'continuous integration':
        return not codeigniter and bool(re.search(
            r'\b(?:continuous integration|pipeline|pipelines|integration|build|builds|devops|tích hợp liên tục)\b',
            context, re.I))
    return False


def _context_anchor_bridge(text,start,end,left,right):
    if not (0<=left<right<=len(text)):return False
    bridge=text[right:start] if right<=start else text[end:left] if end<=left else ''
    if not bridge or len(bridge)>80:return False
    return bool(re.fullmatch(r'(?i)\s*(?:(?:[,/:&]|\b(?:and|or|và|hoặc|như|like|similar|related)\b|\bsuch\s+as\b)\s*)+',bridge))


def independent_technical_anchors(text,rows):
    """Only independently safe pinned hits may disambiguate their siblings.

    Rows carry source start/end, type, resolved concept and lookup method.
    No result resolved through another anchor is fed back into this list.
    """
    from app.services.skill_candidate_policy import skill_context_is_safe
    anchors=[]
    for a,b,kind,concept,method in rows:
        if kind!='TECHNICAL_SKILL' or not concept or not concept.get('group'):continue
        if method not in ('EXACT','ALIAS'):continue
        if method=='ALIAS' and not contextual_alias_is_safe(text[a:b],concept['canonical'],text,a,b):continue
        if not skill_context_is_safe(text,a,b,kind,concept['canonical']):continue
        anchors.append((concept,a,b))
    return anchors


def taxonomy_context_anchor(text,start,end,concept,anchors):
    if not concept or concept.get('entity_type')!='TECHNICAL_SKILL' or not concept.get('group'):return None
    candidates=[item for item in anchors if item[0].get('group')==concept['group']
                and item[0]['concept_id']!=concept['concept_id']
                and _context_anchor_bridge(text,start,end,item[1],item[2])]
    return min(candidates,key=lambda item:min(abs(start-item[2]),abs(end-item[1]))) if candidates else None


def context_anchor_proof(anchor,offset=0):
    concept,a,b=anchor
    return {'source_context_anchor_policy':'INDEPENDENT_TAXONOMY_SIBLING_V1',
            'source_context_anchor_concept_id':concept['concept_id'],
            'source_context_anchor_canonical':concept['canonical'],
            'source_context_anchor_group':concept['group'],
            'source_context_anchor_start':offset+a,'source_context_anchor_end':offset+b}


def contextual_concept(surface: str, concept: dict | None, canonical_index: dict,
                       text: str, start: int, end: int) -> dict | None:
    """Resolve LoRA/CSV/IOS homographs using local domain evidence and pinned IDs.

    No bare LoRA alias is registered to the ML concept. Missing or conflicting
    domain evidence stays unresolved, including on snapshots without the method.
    """
    key = normalize_taxonomy_text(surface)
    if key not in ('lora', 'csv', 'ios'):
        return concept
    if concept is None or concept['entity_type'] != 'TECHNICAL_SKILL':
        return concept
    before = re.split(r'[;\n!?]|\.(?=\s|$)', text[:start])[-1][-120:]
    after = re.split(r'[;\n!?]|\.(?=\s|$)', text[end:])[0][:120]
    context = before + ' ' + after
    if key == 'ios':
        networking = bool(re.search(r'\b(?:cisco|routers?|switches?|routing|ccna|ccnp)\b', context, re.I))
        mobile = bool(re.search(r'\b(?:apple|iphone|ipad|swift|swiftui|uikit|xcode|mobile|android|app\s+store)\b', context, re.I))
        # The reviewed mixed-case brand spelling is itself disambiguating;
        # retain networking/conflict guards for IOS and contradictory context.
        if not networking and surface == concept['canonical'] and re.search(r'[a-z][A-Z]',surface):
            mobile=True
        if networking == mobile:
            return None
        name = 'Cisco IOS' if networking else 'iOS'
        return canonical_index.get(('TECHNICAL_SKILL', normalize_taxonomy_text(name)))
    if key == 'csv':
        data_format = bool(re.search(r'\b(?:json|xml|delimiter|delimited|tabular|'
                                    r'spreadsheet|comma[ -]separated|data[ -]format|'
                                    r'csv\s+files?|files?\s+csv)\b', context, re.I))
        validation = bool(re.search(r'\b(?:gamp|gxp|pharma\w*|computer(?:ized)?\s+'
                                   r'system\s+validation|clinical|gmp)\b', context, re.I))
        if not data_format or validation:
            return None
        return canonical_index.get(('TECHNICAL_SKILL', normalize_taxonomy_text('Comma-Separated Values (CSV)')))
    ml = bool(re.search(r'\b(?:qlora|peft|llm|transformers?|fine[ -]?tuning|'
                        r'low[ -]?rank|adapters?|pytorch|language models?)\b', context, re.I))
    radio = bool(re.search(r'\b(?:lorawan|radio|wireless|rf|lpwan|iot|'
                           r'gateway|sensor|vô tuyến|cảm biến)\b', context, re.I))
    if ml == radio:
        return None
    name = 'Low-Rank Adaptation (LoRA)' if ml else 'LoRa'
    return canonical_index.get(('TECHNICAL_SKILL', normalize_taxonomy_text(name)))


def normalized_spans(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Map normalized code points back to source clusters, including NFKC expansions."""
    characters: list[str] = []
    offsets: list[tuple[int, int]] = []
    for cluster in re.finditer(r'\s+|[^\s]', text):
        a, b = cluster.span()
        if text[a:b].isspace():
            if characters and characters[-1] != ' ':
                characters.append(' ')
                offsets.append((a, b))
            continue
        if unicodedata.combining(text[a]) and offsets:
            base = offsets[-1][0]
            while offsets and offsets[-1][0] == base:
                offsets.pop()
                characters.pop()
            value = _base_normalize(text[base:b])
            characters.extend(value)
            offsets.extend([(base, b)] * len(value))
        else:
            value = _base_normalize(text[a:b])
            characters.extend(value)
            offsets.extend([(a, b)] * len(value))
    while characters and characters[-1] == ' ':
        characters.pop()
        offsets.pop()
    normalized = _normalize_orthography(''.join(characters))
    if normalized != normalize_taxonomy_text(text):
        normalized = normalize_taxonomy_text(text)
        boundaries = [len(_base_normalize(text[:i])) for i in range(len(text) + 1)]
        offsets = []
        for i in range(len(normalized)):
            a = max((p for p, length in enumerate(boundaries) if length <= i), default=0)
            b = next((p for p in range(a + 1, len(boundaries)) if boundaries[p] >= i + 1), len(text))
            offsets.append((a, b))
    return normalized, offsets


def source_domain_context(text,start,end,group):
    """A typed local class can disambiguate an alias without a sibling concept."""
    if not group:return None
    patterns=[]
    if group.startswith('DATABASE_'):
        patterns=[('DATABASE',r'(?i)\b(?:cơ sở dữ liệu|hệ quản trị(?: cơ sở dữ liệu)?|databases?|rdbms)\b')]
    elif group=='DATA_AI':
        patterns=[('DATA_AI',r'\b(?:AI\s*/\s*ML|ML\s*/\s*AI)\b'),('DATA_AI',r'(?i)\b(?:trí tuệ nhân tạo|học máy|khoa học dữ liệu)\b')]
    for domain,pattern in patterns:
        for m in re.finditer(pattern,text):
            if m.start()<=start<end<=m.end():
                return {'source_domain_policy':'TYPED_SOURCE_DOMAIN_V1','source_domain':domain,'source_domain_start':m.start(),'source_domain_end':m.end()}
            bridge=text[m.end():start] if m.end()<=start else text[end:m.start()] if end<=m.start() else None
            if bridge is not None and re.fullmatch(r'(?i)\s*(?:(?:[:(]|như|gồm|such as|including|like)\s*)?',bridge):
                return {'source_domain_policy':'TYPED_SOURCE_DOMAIN_V1','source_domain':domain,'source_domain_start':m.start(),'source_domain_end':m.end()}
    return None
