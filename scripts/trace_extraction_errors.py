"""Exhaustive observational error inventory, not automatic causal diagnosis."""
import asyncio
from collections import Counter,defaultdict
import hashlib
import json
import re
from scripts.rjdb_experiment import ROOT,append,write_new,file_hash,fingerprint
from scripts.green_dotin_experiment import green,dotin,SKILLS
from scripts.benchmark_extraction import taxonomy_from


def main():
    out=ROOT/'artifacts/extraction-trace-20261016-complete'
    out.mkdir(exist_ok=True)
    target=out/'errors.jsonl'
    if target.exists():raise FileExistsError('Preserve existing audit')
    taxonomy=asyncio.run(taxonomy_from(ROOT/'data/taxonomy_runtime/taxonomy_v3.9.0.json'))
    from app.services.taxonomy_normalization import normalize_taxonomy_text
    terms={key[1] for index in (taxonomy.by_canonical,taxonomy.by_alias) for key in index if key[0] in SKILLS}
    component_pattern=re.compile(r'(?<![\w.+#])(?:'+'|'.join(re.escape(v) for v in sorted(terms,key=lambda v:(-len(v),v)))+r')(?![\w+#]|\.[\w])')
    indexed={}
    for split in ('dev','test'):
        indexed.update({r['id']:r for r in green(split)})
    indexed.update({r['id']:r for r in dotin('train')})
    indexed.update({r['id']:r for r in dotin('test')})
    stats={};examples=defaultdict(list);top=defaultdict(Counter);inputs={}
    locations=[ROOT/'artifacts/green-dotin-experiment-20261015',ROOT/'artifacts/skillspan-experiment-20261015']
    total_records=0
    for folder in locations:
        for path in sorted(folder.glob('*.jsonl')):
            key=folder.name+'/'+path.stem
            inputs[str(path.relative_to(ROOT))]=file_hash(path)
            c=Counter(records=0,tp=0,fp=0,fn=0)
            for line in path.read_text(encoding='utf-8').splitlines():
                row=json.loads(line);c['records']+=1;total_records+=1
                if folder.name.startswith('skillspan'):
                    text=row['text'];gold=set(map(tuple,row['gold']));pred=set(map(tuple,row['predicted']))
                    all_gold=[];identifier=f"skillspan-{row['split']}-{row['row']}"
                else:
                    original=indexed[row['id']];text=original['text'];all_gold=[tuple(v) for v in row['gold']]
                    types={'SKILL'} if row['dataset']=='green' else {'Tech Tools','Soft Skills','Job Specific Skills'}
                    gold={(a,b) for kind,a,b in all_gold if kind in types}
                    pred={(m['start'],m['end']) for m in row['mentions'] if m['type'] in SKILLS}
                    identifier=row['id']
                c['tp']+=len(pred&gold);c['fp']+=len(pred-gold);c['fn']+=len(gold-pred)
                # Never emit raw personal/contact spans in CV traces.
                sensitive=[(a,b) for kind,a,b in all_gold if kind in {'Name','Location','Email Address','College Name','Companies worked at'}]
                def safe(a,b):
                    chars=list(text[a:b])
                    for x,y in sensitive:
                        for i in range(max(a,x),min(b,y)):chars[i-a]='█'
                    return re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]+','[EMAIL]',''.join(chars))
                for direction,spans,other in [('FP',pred-gold,gold),('FN',gold-pred,pred)]:
                    for a,b in sorted(spans):
                        surface=text[a:b]
                        flags=[]
                        if any(a<y and x<b for x,y in other):flags.append('BOUNDARY_OVERLAP')
                        if any(a<y and x<b for x,y in sensitive):flags.append('PERSONAL_OR_COMPANY_REGION')
                        wrong_types=[kind for kind,x,y in all_gold if (x,y)==(a,b) and (x,y) not in gold]
                        if wrong_types:flags.append('OTHER_GOLD_ENTITY_TYPE')
                        known=[kind for kind in SKILLS if taxonomy.lookup(surface,kind)]
                        if known:flags.append('EXACT_TAXONOMY_SURFACE')
                        if direction=='FN' and not known and not flags:
                            if component_pattern.search(normalize_taxonomy_text(surface)):flags.append('KNOWN_COMPONENT_INSIDE_GOLD')
                        if len(surface)<=3:flags.append('SHORT_SURFACE')
                        if not flags:flags=['NO_DIRECT_EVIDENCE_CLASSIFICATION']
                        for flag in flags:c[direction+':'+flag]+=1
                        item={'condition':key,'id':identifier,'split':row['split'],'direction':direction,'start':a,'end':b,
                            'surface':safe(a,b),'context':safe(max(0,a-75),min(len(text),b+75)),
                            'flags':flags,'other_gold_types':wrong_types,'text_sha256':hashlib.sha256(text.encode()).hexdigest()}
                        append(target,item)
                        if row['split']=='dev':top[(key,direction)].update([safe(a,b)])
                        for flag in flags:
                            ekey=(key,direction,flag)
                            if len(examples[ekey])<8:examples[ekey].append(item)
            stats[key]=dict(c)
            print(key+' '+str(dict(c)),flush=True)
    write_new(out/'summary.json',{'source_fingerprint':fingerprint()[0],'input_hashes':inputs,'prediction_records':total_records,
        'conditions':stats,'note':'Flags overlap and are observations; taxonomy-known does not prove context should be accepted. Personal/company regions are redacted.'})
    write_new(out/'dev-top-surfaces.json',{' | '.join(k):v.most_common(40) for k,v in top.items()})
    write_new(out/'examples.json',{' | '.join(k):v for k,v in examples.items()})
    print('AUDIT_COMPLETE records='+str(total_records),flush=True)


if __name__=='__main__':main()
