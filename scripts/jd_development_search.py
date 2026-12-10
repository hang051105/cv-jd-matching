"""Local TF-IDF retrieval of JD development sources; never extracts or scores CVs."""
import argparse,gzip,hashlib,json,re,sys
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
TOKEN_PATTERN=r'(?u)\.net\b|\w+(?:[.+#/-]\w+)*(?:[+#]+)?'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def write_json(path,value):
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
    temporary.replace(path)

def cached_jds(inventory,baseline):
    """Read only saved JD input fields, verifying every original detail checksum."""
    records=[]
    for line in Path(inventory).read_text(encoding='utf8').splitlines():
        row=json.loads(line);path=Path(baseline)/row['detail']
        raw=path.read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['detail_sha256']:raise ValueError('Changed source detail: '+row['jd_id'])
        source=json.loads(gzip.decompress(raw))['input']
        records.append({'jd_id':row['jd_id'],'title':source.get('title',''),'text':source['text'],
                        'source_detail_sha256':row['detail_sha256']})
    return records

def build_index(records,destination,max_features=30000):
    import numpy as np
    import scipy.sparse as sparse
    import sklearn
    from sklearn.feature_extraction.text import TfidfVectorizer
    destination=Path(destination)
    if destination.exists():raise FileExistsError('Preserve existing index: '+str(destination))
    rows=sorted(records,key=lambda r:r['jd_id'])
    if not rows or len({r['jd_id'] for r in rows})!=len(rows):raise ValueError('Need nonempty unique JD IDs')
    if any(not isinstance(r.get('text'),str) or not r['text'].strip() for r in rows):raise ValueError('JD text missing')
    if not 1<=max_features<=100000:raise ValueError('Feature budget outside 1..100000')
    params={'analyzer':'word','ngram_range':(1,2),'max_features':max_features,'min_df':1,
            'lowercase':True,'sublinear_tf':True,'norm':'l2','token_pattern':TOKEN_PATTERN}
    vectorizer=TfidfVectorizer(**params,dtype=np.float32)
    matrix=vectorizer.fit_transform(r['text'] for r in rows).tocsr()
    destination.mkdir(parents=True,exist_ok=False)
    # No pickle/joblib: only JSON, numeric NumPy arrays and sparse matrices.
    docpath=destination/'documents.jsonl.gz'
    with gzip.open(docpath.with_suffix('.gz.tmp'),'wt',encoding='utf8') as f:
        for r in rows:
            value={**r,'text_sha256':hashlib.sha256(r['text'].encode('utf8')).hexdigest()}
            f.write(json.dumps(value,ensure_ascii=False)+'\n')
    docpath.with_suffix('.gz.tmp').replace(docpath)
    write_json(destination/'vocabulary.json',{k:int(v) for k,v in vectorizer.vocabulary_.items()})
    with (destination/'idf.npy.tmp').open('wb') as f:np.save(f,vectorizer.idf_,allow_pickle=False)
    (destination/'idf.npy.tmp').replace(destination/'idf.npy')
    sparse.save_npz(destination/'matrix.tmp.npz',matrix)
    (destination/'matrix.tmp.npz').replace(destination/'matrix.npz')
    manifest={'policy':'DEVELOPMENT_RETRIEVAL_ONLY_NOT_EXTRACTION_OR_SCORING_V1','created_utc':datetime.now(timezone.utc).isoformat(),
        'sklearn':sklearn.__version__,'params':params,'dtype':'float32','jd_count':len(rows),'features':matrix.shape[1],
        'sparse_matrix_bytes':matrix.data.nbytes+matrix.indices.nbytes+matrix.indptr.nbytes,
        'corpus_sha256':hashlib.sha256(json.dumps([(r['jd_id'],hashlib.sha256(r['text'].encode('utf8')).hexdigest()) for r in rows],ensure_ascii=False).encode('utf8')).hexdigest(),
        'files':{name:sha(destination/name) for name in ('documents.jsonl.gz','vocabulary.json','idf.npy','matrix.npz')},
        'holdout_used':False,'labels_used':False,'business_pipeline_changed':False}
    write_json(destination/'manifest.json',manifest)
    return manifest

def query_index(destination,text,top_k=10):
    import numpy as np
    import scipy.sparse as sparse
    from sklearn.feature_extraction.text import TfidfVectorizer
    destination=Path(destination)
    manifest=json.loads((destination/'manifest.json').read_text(encoding='utf8'))
    for name,checksum in manifest['files'].items():
        if sha(destination/name)!=checksum:raise ValueError('Index checksum mismatch: '+name)
    if not 1<=top_k<=50:raise ValueError('top_k outside 1..50')
    vocabulary=json.loads((destination/'vocabulary.json').read_text(encoding='utf8'))
    params={**manifest['params'],'ngram_range':tuple(manifest['params']['ngram_range'])}
    vectorizer=TfidfVectorizer(**params,vocabulary=vocabulary,dtype=np.float32)
    vectorizer.idf_=np.load(destination/'idf.npy',allow_pickle=False)
    query=vectorizer.transform([text])
    matrix=sparse.load_npz(destination/'matrix.npz')
    with gzip.open(destination/'documents.jsonl.gz','rt',encoding='utf8') as f:rows=[json.loads(line) for line in f]
    if len(rows)!=manifest['jd_count'] or matrix.shape!=(len(rows),len(vocabulary)):raise ValueError('Index shape mismatch')
    scores=(matrix@query.T).toarray().ravel()
    candidates=sorted((i for i,v in enumerate(scores) if v>0),key=lambda i:(-float(scores[i]),rows[i]['jd_id']))[:top_k]
    terms=vectorizer.get_feature_names_out()
    query_terms=[str(terms[i]) for i in sorted(query.indices,key=lambda i:-float(query[0,i]))]
    hits=[]
    for i in candidates:
        r=rows[i];anchor=next((m.start() for term in query_terms if (m:=re.search(re.escape(term),r['text'],re.I))),0)
        a=max(0,anchor-100);b=min(len(r['text']),anchor+220)
        hits.append({'jd_id':r['jd_id'],'title':r.get('title',''),'retrieval_score':float(scores[i]),
                     'evidence':{'start':a,'end':b,'text':r['text'][a:b]},'source_text_sha256':r['text_sha256'],
                     'scoring_decision':None,'extraction_correctness':None})
    return {'policy':manifest['policy'],'query':text,'corpus_sha256':manifest['corpus_sha256'],'hits':hits}

def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
    build=sub.add_parser('build');build.add_argument('--inventory',type=Path,required=True);build.add_argument('--baseline',type=Path,required=True)
    build.add_argument('--index-dir',type=Path,required=True);build.add_argument('--max-features',type=int,default=30000)
    query=sub.add_parser('query');query.add_argument('--index-dir',type=Path,required=True);query.add_argument('--text',required=True);query.add_argument('--top-k',type=int,default=10)
    a=p.parse_args()
    result=build_index(cached_jds(a.inventory,a.baseline),a.index_dir,a.max_features) if a.command=='build' else query_index(a.index_dir,a.text,a.top_k)
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
