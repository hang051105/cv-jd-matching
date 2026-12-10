"""Offline evaluation provenance guards. No labels, DB, model loading or inference."""
import hashlib
import json
import platform
from importlib import metadata
from pathlib import Path

SCHEMA = 'BASIC_EVALUATION_INTEGRITY_V1'

def require(condition, message='Evaluation invariant violated'):
    if not condition:
        raise ValueError(message)

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def file_digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            h.update(chunk)
    return h.hexdigest()

def source_fingerprint(root):
    root=Path(root)
    files=set()
    for name in ('app','scripts','data_pipeline'):
        if (root/name).exists():
            files.update(p for p in (root/name).rglob('*.py') if '__pycache__' not in p.parts)
    for pattern in ('requirements*.txt','pyproject.toml','uv.lock','poetry.lock','Pipfile.lock','data/reference/*.json'):
        files.update(root.glob(pattern))
    hashes={p.relative_to(root).as_posix():file_digest(p) for p in sorted(files)}
    return digest(hashes),hashes

def runtime_context():
    packages={}
    for name in ('numpy','scipy','scikit-learn','sentence-transformers','transformers','torch','pydantic','PyMuPDF','python-docx'):
        try: packages[name]=metadata.version(name)
        except metadata.PackageNotFoundError: packages[name]=None
    return {'python':platform.python_version(),'implementation':platform.python_implementation(),'platform':platform.platform(),'dependencies':packages}

def context(manifest):
    # All scientific settings stay in the signed context; created_at/output paths
    # are provenance, not inputs to extraction/scoring.
    keys=('source_hashes','scoring_config','embedding_revision','model_hashes','reference_date','taxonomy_sha256','versions','selection','seed','automatic_policy','source_fingerprint','code_fingerprint','language_artifact_sha256','runtime')
    return {key:manifest.get(key) for key in keys}

def seal_manifest(manifest):
    manifest['integrity_schema']=SCHEMA
    manifest['runtime']=runtime_context()
    manifest['execution_context_sha256']=digest(context(manifest))
    return manifest

def verify_manifest(manifest):
    require(manifest.get('integrity_schema')==SCHEMA,'Legacy/unfrozen evaluation manifest; prepare a new run')
    require(manifest.get('runtime')==runtime_context(),'Evaluation runtime/dependencies changed')
    require(manifest.get('execution_context_sha256')==digest(context(manifest)),'Frozen evaluation context changed')

def model_hashes(folder):
    folder=Path(folder)
    return {p.relative_to(folder).as_posix():file_digest(p) for p in sorted(folder.rglob('*')) if p.is_file()}

def cache_context(manifest,jd_text,candidates,method,automatic):
    return {'execution_context_sha256':manifest['execution_context_sha256'],'jd_sha256':hashlib.sha256(jd_text.encode()).hexdigest(),
        'candidate_hashes':{c['id']:hashlib.sha256(c['text'].encode()).hexdigest() for c in candidates},'method':method,'automatic':automatic}

def seal_cache(payload,origin):
    return {'integrity_schema':SCHEMA,'origin':origin,'payload_sha256':digest(payload),'payload':payload}

def verify_cache(envelope,expected):
    require(envelope.get('integrity_schema')==SCHEMA,'Legacy cache has no content provenance')
    require(envelope.get('origin')==expected,'Incompatible matching cache context/source')
    require(envelope.get('payload_sha256')==digest(envelope.get('payload')),'Matching cache checksum mismatch')
    return envelope['payload']

def comparable_pools(maps,ids):
    for query_id in ids:
        pools=[{c['id'] for c in rows[query_id]['candidates']} for rows in maps.values()]
        require(all(pool==pools[0] for pool in pools),'Compared methods have different candidate pools: '+query_id)


def text_document(text):
    """Production canonicalizer/assembly for offline text, without PDF claims."""
    from app.services.document_parser.text_parser import parse_text
    return parse_text(text).document


def overlap_audit(left,right,*,threshold=.9,max_comparisons=50000):
    """Bounded exact/near text audit across splits; IDs/text only, no labels.

    Token-shingle Jaccard is an overlap signal, not a gold-label or NLP accuracy
    metric. A truncated audit is explicitly incomplete and cannot clear a gate.
    """
    import unicodedata
    require(0<threshold<=1 and max_comparisons>=1,'Invalid overlap audit limits')
    def normalized(value):
        require(isinstance(value,str),'Overlap audit accepts raw text strings only')
        return ' '.join(unicodedata.normalize('NFKC',value).casefold().split())
    def shingles(value):
        words=value.split();width=min(3,len(words))
        return {tuple(words[i:i+width]) for i in range(len(words)-width+1)} if width else set()
    a={key:normalized(value) for key,value in left.items()}
    b={key:normalized(value) for key,value in right.items()}
    exact=[];near=[];comparisons=0
    for aid,atext in a.items():
        for bid,btext in b.items():
            if comparisons>=max_comparisons:
                return dict(exact=exact,near=near,comparisons=comparisons,truncated=True,threshold=threshold)
            comparisons+=1
            if atext==btext:
                exact.append({'left_id':aid,'right_id':bid});continue
            sa,sb=shingles(atext),shingles(btext)
            similarity=len(sa&sb)/len(sa|sb) if sa|sb else 0
            if similarity>=threshold:
                near.append({'left_id':aid,'right_id':bid,'similarity':similarity})
    return dict(exact=exact,near=near,comparisons=comparisons,truncated=False,threshold=threshold)
