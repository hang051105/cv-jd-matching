"""Complete reviewed gap dispositions and decompose compounds without mining concepts."""
import argparse,asyncio,copy,json,re,unicodedata
from collections import Counter,defaultdict
from datetime import datetime,timezone
from pathlib import Path
from bson import json_util
from pymongo import MongoClient
from motor.motor_asyncio import AsyncIOMotorClient
from app.core.config import Settings
from app.services.taxonomy_normalization import normalize_taxonomy_text as norm,normalized_spans
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository
from data_pipeline.taxonomy_release_validation import FIELDS,concept_id,validate_concepts,validate_artifact
from data_pipeline.hashing import digest
from scripts.rjdb_experiment import ROOT,write_new,file_hash
from scripts.taxonomy_completion_rules import NEW,LINKS,ALIASES,SPLITS,NO_GLOBAL_ALIAS,REJECTIONS

OUT=ROOT/'artifacts/taxonomy-completion-20261016'
SOURCE=ROOT/'artifacts/taxonomy-expansion-20261016/reviewed-final/review-decisions.json'
VERSION='4.1.0';BASE='4.0.0';ACTOR='codex:user_authorized_taxonomy_completion_20261016'

def clean(value):
    value=''.join(' ' if unicodedata.category(c)=='Cc' else c for c in value)
    value=' '.join(value.split()).strip(' \t\r\n,;:*')
    while value.endswith(')') and value.count(')')>value.count('('):value=value[:-1].rstrip()
    return value

def prepare():
    OUT.mkdir(exist_ok=True)
    settings=Settings();client=MongoClient(settings.mongo_uri.get_secret_value(),serverSelectionTimeoutMS=5000)
    try:
        db=client[settings.mongo_db_name];client.admin.command('ping')
        versions=list(db.taxonomy_versions.find({}));drafts=[r for r in versions if r['status'] in ('DRAFT','VALIDATED')]
        assert any(r['version']==BASE and r['status']=='PUBLISHED' and r['is_default'] for r in versions)
        assert not drafts,'Existing draft must be inspected before continuing'
        assert not any(r['version']==VERSION for r in versions)
        concepts=list(db.taxonomy_concepts.find({'taxonomy_version':BASE}))
        pending=list(db.taxonomy_proposals.find({'status':{'$in':['PENDING','NEEDS_FIX']}}))
        for name,value in [('versions-before',versions),('base-concepts-before',concepts),('pending-before',pending)]:
            with (OUT/(name+'.extended-json')).open('x',encoding='utf-8') as f:f.write(json_util.dumps(value,ensure_ascii=False))
        selected=[r for r in json.loads(SOURCE.read_text(encoding='utf-8')) if r['source']=='it_benchmark_gap' and r['action'] in ('NEEDS_FIX','COMPOSITE_REQUIREMENT')]
        assert Counter(r['action'] for r in selected)==Counter(NEEDS_FIX=310,COMPOSITE_REQUIREMENT=209)
        write_new(OUT/'input.json',selected)
        write_new(OUT/'prepare.json',{'version':VERSION,'base':BASE,'source_sha256':file_hash(SOURCE),'selected':len(selected),
            'pending_count':len(pending),'base_runtime_hash':next(r['runtime_hash'] for r in versions if r['version']==BASE)})
        print(json.dumps({'selected':len(selected),'live_pending':len(pending),'base_concepts':len(concepts)}))
    finally:client.close()

def build():
    docs=json_util.loads((OUT/'base-concepts-before.extended-json').read_text(encoding='utf-8'))
    rows=[{k:r[k] for k in FIELDS if k in r} for r in docs];baseline=copy.deepcopy(rows)
    index=defaultdict(dict);changes=[];issues=[];relations=[]
    def register(r):
        for s in [r['canonical'],*r['aliases']]:index[norm(s)][r['concept_id']]=r
    for r in rows:register(r)
    def find(name):
        kind=None
        if ':' in name and name.split(':',1)[0] in {'TECHNICAL_SKILL','SOFT_SKILL','ROLE','INDUSTRY','LANGUAGE','MAJOR','DEGREE','CERTIFICATION'}:kind,name=name.split(':',1)
        found=[r for r in index.get(norm(clean(name)),{}).values() if kind is None or r['entity_type']==kind]
        return found[0] if len(found)==1 else None
    def add_alias(surface,target,reason):
        surface=clean(surface)
        if not surface or re.search(r'[<>;]|[\x00-\x1f]',surface):return
        key=norm(surface)
        if key in {norm(s) for s in [target['canonical'],*target['aliases']]}:return
        conflicts=[r for r in index.get(key,{}).values() if r['entity_type']==target['entity_type']]
        if conflicts:
            issues.append({'alias_collision':surface,'requested_target':target['canonical'],'existing_owners':[r['canonical'] for r in conflicts]});return
        target['aliases'].append(surface);index[key][target['concept_id']]=target
        changes.append({'action':'ADD_ALIAS','surface':surface,'target_concept_id':target['concept_id'],'target_canonical':target['canonical'],'reason':reason})
    added=[]
    for canonical,kind,group,parents,aliases,evidence in NEW:
        target=find(kind+':'+canonical)
        if not target:
            target={'concept_id':concept_id(kind,canonical),'entity_type':kind,'canonical':canonical,'group':group,'aliases':[],'relations':[]}
            rows.append(target);register(target);added.append((target,parents,evidence))
            changes.append({'action':'ADD_CONCEPT','canonical':canonical,'concept_id':target['concept_id'],'entity_type':kind,'group':group,'evidence':evidence})
        for a in aliases:add_alias(a,target,'Reviewed name variant of explicit concept')
    for target,parents,evidence in added:
        for p in parents:
            parent=find(p)
            if not parent:issues.append({'missing_parent':p,'concept':target['canonical']});continue
            edge={'type':'RELATED_TO','target_concept_id':parent['concept_id']}
            if parent['concept_id']!=target['concept_id'] and edge not in target['relations']:
                target['relations'].append(edge);relations.append({'source':target['canonical'],'target':parent['canonical'],'type':'RELATED_TO','evidence':evidence})
        if not target['relations']:issues.append({'no_relation':target['canonical']})
    for surface,name in ALIASES.items():
        target=find(name)
        if not target:issues.append({'missing_alias_target':name,'surface':surface})
        else:add_alias(surface,target,'Explicit reviewed synonym; not a split conjunction fragment')
    links={norm(clean(k)):v for k,v in LINKS.items()};splits={norm(clean(k)):v for k,v in SPLITS.items()}
    rejected={norm(clean(k)):v for k,v in REJECTIONS.items()}
    normalized_noalias={norm(k) for k in NO_GLOBAL_ALIAS}
    for surface,name in LINKS.items():
        target=find(name)
        if not target:issues.append({'missing_link_target':name,'surface':surface})
    for surface,names in SPLITS.items():
        for name in names:
            if not find(name):issues.append({'missing_component':name,'compound':surface})
    if issues:
        p=OUT/'build-issues.json';i=1
        while p.exists():p=OUT/f'build-issues-{i}.json';i+=1
        write_new(p,issues);print(json.dumps({'issues':issues},ensure_ascii=False));return
    # Scan canonical/alias occurrences, retaining source offsets. Restrict
    # ordinary homographs so prose "access" is not an Access database proposal.
    pattern=re.compile(r'(?<![\w.+#])(?:'+'|'.join(re.escape(k) for k in sorted(index,key=lambda k:(-len(k),k)))+r')(?![\w+#]|\.[\w])')
    ambiguous_words={'access','less','go','rest','spring','spark','word','excel','windows','as','is','it','r','c','cloud','mobile','web','publisher','message','level','options'}
    records=json.loads((OUT/'input.json').read_text(encoding='utf-8'));review=[];proposals={}
    def node(row,surface,span=None,context_only=False):
        return {'surface':surface,'canonical':row['canonical'],'entity_type':row['entity_type'],'concept_id':row['concept_id'],
            'source_span':span,'context_only_link':context_only,'action':'ADDED' if row['concept_id'] not in {r['concept_id'] for r in baseline} else 'ALREADY_EXISTS'}
    def lexical(text):
        normalized,mapping=normalized_spans(text);found=[]
        for m in pattern.finditer(normalized):
            a,b=mapping[m.start()][0],mapping[m.end()-1][1];surface=text[a:b]
            options=[r for r in index[m.group()].values() if r['entity_type'] in {'TECHNICAL_SKILL','SOFT_SKILL','LANGUAGE','CERTIFICATION'}]
            if len(options)!=1:continue
            if norm(surface) in ambiguous_words and surface==surface.lower():continue
            if norm(surface)=='solid' and surface!='SOLID':continue
            if len(re.sub(r'\W','',surface))<=2 and surface!=surface.upper():continue
            found.append(node(options[0],surface,[a,b]))
        return found
    def operator(text):
        if re.search(r'\bor higher\b|version\s*\d',text,re.I):return 'SINGLE_WITH_CONSTRAINT'
        if re.search(r'\band/or\b',text,re.I):return 'AMBIGUOUS'
        has_and=bool(re.search(r'\band\b|&',text,re.I));has_or=bool(re.search(r'\bor\b',text,re.I))
        if has_and and has_or:return 'AMBIGUOUS'
        if has_or:return 'ANY_OF'
        if has_and:return 'ALL_OF'
        return 'AMBIGUOUS' if '/' in text else 'UNSPECIFIED'
    for original in records:
        text=original['term'];key=norm(clean(text));record={'original_term':text,'previous_action':original['action'],
            'occurrences':original['occurrences'],'operator':operator(text),'components':[],'constraints':[]}
        if key in rejected:
            record.update(action='EXCLUDE_UNVERIFIED_OR_INVALID',reason=rejected[key])
        elif key in splits:
            record['components']=[node(find(name),name,None,True) for name in splits[key]]
            record.update(action='DECOMPOSED_REVIEWED',reason='Explicit semantic decomposition; reconstructed heads/qualified names are review proposals, not fabricated source spans.')
        elif key in links:
            target=find(links[key]);record['components']=[node(target,clean(text),None,key in normalized_noalias)]
            record.update(action='RESOLVED_CONTEXT' if key in normalized_noalias else 'RESOLVED',reason='Meaning reviewed against source; ambiguous abbreviations are not installed as global aliases.')
        elif find(clean(text)):
            record['components']=[node(find(clean(text)),clean(text))]
            record.update(action='ALREADY_EXISTS',reason='Existing canonical/alias after normalization; no duplicate added.')
        else:
            record['components']=lexical(text)
            # A coordination of verbs can yield zero or one named component;
            # this is not a failed split and must not create garbage concepts.
            if record['components']:
                record.update(action='DECOMPOSED_SOURCE_TERMS',reason='Named components found with exact source offsets; uncovered prose remains requirement evidence, not a new concept.')
            elif len(key.split())>2:
                record.update(action='RETAIN_REQUIREMENT_TEXT',reason='No independently defined named term in the reviewed phrase; preserve contextual behavior/task evidence instead of manufacturing dictionary concepts.')
            else:
                record.update(action='EXCLUDE_UNDERSPECIFIED',reason=f'"{clean(text)}" lacks a unique occupational/technical meaning or identified product; no justified canonical can be chosen from source.')
        if re.search(r'Java\s*\(\s*version\s*8\s*or higher',text,re.I):record['constraints'].append({'type':'TOOL_VERSION','value':8,'comparison':'>=','applies_to':'Java'})
        if 'CI/CD' in text:record['constraints'].append({'type':'REVIEW_NOTE','message':'CD can mean delivery/deployment; the review proposes delivery but does not rewrite or auto-confirm the original JD expression.'})
        if key==norm('Windows XP/Vista'):record['constraints'].append({'type':'TOOL_VERSION_ALTERNATIVES','values':['XP','Vista'],'applies_to':'Windows'})
        if 'and/or' in text.lower():record['constraints'].append({'type':'REVIEW_NOTE','message':'and/or retained as ambiguous; no automatic ALL_OF/ANY_OF confirmation.'})
        seen=set();record['components']=[c for c in record['components'] if not (c['concept_id'] in seen or seen.add(c['concept_id']))]
        for c in record['components']:
            p=proposals.setdefault(c['concept_id'],{'concept_id':c['concept_id'],'canonical':c['canonical'],'entity_type':c['entity_type'],
                'action':c['action'],'source_terms':[]})
            p['source_terms'].append(text)
        review.append(record)
    assert len(review)==519 and all(r['action']!='NEEDS_FIX' for r in review)
    validated=validate_concepts(rows);TaxonomyLifecycleRepository.validate_rows(validated,review_gate=False)
    artifact={'version':VERSION,'status':'VALIDATED','concept_count':len(validated),'alias_count':sum(len(r['aliases']) for r in validated),
        'source_hash':digest({'input':file_hash(OUT/'input.json'),'review':review,'changes':changes}),'runtime_hash':digest(validated),'concepts':validated}
    validate_artifact(artifact)
    groups=json.loads((ROOT/'data/taxonomy_review_v4.0.0/group_registry.json').read_text(encoding='utf-8'))
    for r in validated:
        if r['group'] not in groups:groups[r['group']]={'definition':'Reviewed '+r['group'].lower().replace('_',' ')+' classification; membership is not equivalence.','entity_types':[]}
        if r['entity_type'] not in groups[r['group']]['entity_types']:groups[r['group']]['entity_types'].append(r['entity_type'])
    summary={'inputs':len(review),'prior_needs_fix':310,'prior_composite':209,'new_concepts':len(added),
        'new_aliases':sum(r['action']=='ADD_ALIAS' for r in changes),'new_relations':len(relations),
        'unique_component_proposals':len(proposals),'actions':dict(Counter(r['action'] for r in review)),
        'version':VERSION,'base':BASE,'concept_count':len(validated),'alias_count':artifact['alias_count']}
    for name,value in [('reviewed-artifact.json',artifact),('completion-decisions.json',review),('atomic-proposals.json',list(proposals.values())),
        ('changes.json',changes),('relation-evidence.json',relations),('group-registry.json',groups),('build-summary.json',summary)]:write_new(OUT/name,value)
    print(json.dumps(summary,ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('command',choices=['prepare','build']);a=p.parse_args();{'prepare':prepare,'build':build}[a.command]()
