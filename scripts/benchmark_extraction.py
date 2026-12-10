"""Offline, reproducible extraction evaluation. Never writes production data.

External JSON: {provenance: str, cases: [{id, kind: JD|CV, text,
mentions: [{surface, entity_type, start?, concept_id?}], split?: str}]}.
Omitted offsets mean the first occurrence. Labels must be complete for span P/R.
The built-in suite is agent-authored regression data, NOT independent human gold.
"""
import argparse
import asyncio
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path

from app.domain.document import ParsedDocument
from app.services.taxonomy_service import TaxonomyService
from app.services.jd_extractor import JDExtractor
from app.services.cv_extractor import CVExtractor


def development_cases():
    cases=[]
    for language,heading,cues in [('vi','Yêu cầu',['','Sử dụng ','Thành thạo ','Có kinh nghiệm với ','Hiểu biết về ']),
                                  ('en','Requirements',['','Experience with ','Knowledge of ','Proficient in ','Skills: '])]:
        for index,cue in enumerate(cues):
            for term in ['Python','NebulaForge','nebulaforge']:
                cases.append(dict(id=f'{language}-{index}-{term}',kind='JD',split='regression',
                    text=heading+'\n- '+cue+term,
                    mentions=[dict(surface=term,entity_type='TECHNICAL_SKILL',**({'concept_id':'taxonomy_85413324ca315760c1d1e3b4b9f5419f638703d4a86c23de9fc6095c00196ba9'} if term=='Python' else {}))],
                    requiredness=['REQUIRED'],expression_types=['ATOM']))
    return dict(provenance='agent-authored regression labels; not human gold; not an independent accuracy estimate',cases=cases)


async def taxonomy_from(path):
    release=json.loads(Path(path).read_text(encoding='utf-8'))
    class Repository:
        async def get_version(self,version):
            return dict(version=version,status='PUBLISHED',runtime_hash=release['runtime_hash'])
        async def verify(self,metadata):
            return release['concepts']
    taxonomy=TaxonomyService(Repository())
    await taxonomy.refresh(release['version'])
    return taxonomy


def evaluate(cases,jd,cv):
    tp=fp=fn=typed_tp=0
    preserved=expected_count=unresolved=mention_count=ambiguous=clause_count=no_active=0
    coverage=[];latencies=[];rows=[];top3_hits=concept_labels=concept_hits=0
    checks={key:[0,0] for key in ('requiredness','expression_types','numeric_constraints')}
    review_counts={};assertion_hits=assertion_total=0
    for case in cases:
        if case.get('review_status') not in (None,'complete'):
            raise ValueError('Pending annotations cannot be evaluated as gold: '+case['id'])
        print('Evaluating '+case['id'],file=sys.stderr,flush=True)
        text=case['text'];expected=set();typed=set()
        for label in case['mentions']:
            start=label.get('start',text.index(label['surface']));end=start+len(label['surface'])
            if text[start:end]!=label['surface']:raise ValueError('Invalid label evidence: '+case['id'])
            expected.add((start,end));typed.add((start,end,label['entity_type']))
        begun=time.perf_counter()
        result=(jd if case['kind']=='JD' else cv).extract(ParsedDocument(canonical_text=text,parsing_method='TEXT'),document_id=case['id'])
        latencies.append(time.perf_counter()-begun)
        actual={(m.evidence.start,m.evidence.end) for m in result.mentions}
        actual_typed={(m.evidence.start,m.evidence.end,m.entity_type.value) for m in result.mentions}
        tp+=len(actual&expected);fp+=len(actual-expected);fn+=len(expected-actual);typed_tp+=len(actual_typed&typed)
        items=result.review_items
        for item in items:
            status=item.details.get('review_status')
            if status:review_counts[status]=review_counts.get(status,0)+1
        gaps={(i.details['evidence']['start'],i.details['evidence']['end']) for i in items if i.message.startswith('UNEXPLAINED_SPAN:')}
        preserved+=len(expected&(actual|gaps));expected_count+=len(expected)
        mention_count+=len(result.mentions);unresolved+=sum(m.concept_id is None for m in result.mentions)
        if case['kind']=='JD':
            clause_count+=len(result.requirement_clauses)
            def unclear(node):return node.type=='AMBIGUOUS' or any(unclear(c) for c in node.children)
            ambiguous+=sum(unclear(c.expression) for c in result.requirement_clauses)
            no_active+=result.requirement_tree is None
            def node_types(node):return [node.type.value,*[t for c in node.children for t in node_types(c)]]
            measured={'requiredness':[c.requiredness.value for c in result.requirement_clauses],
                'expression_types':[t for c in result.requirement_clauses for t in node_types(c.expression)],
                'numeric_constraints':[n.model_dump(mode='json') for a in result.requirement_atoms
                    for n in [a.numeric_constraint,a.experience_constraint.duration if a.experience_constraint else None] if n]}
            for key,predicted in measured.items():
                if key in case:
                    checks[key][1]+=1;checks[key][0]+=predicted==case[key]
        coverage.extend(i.details['coverage'] for i in items if i.message.startswith('EXTRACTION_COVERAGE:'))
        for label in case['mentions']:
            if label.get('assertion') is not None:
                assertion_total+=1
                a=label.get('start',text.index(label['surface']))
                assertion_hits+=any(m.evidence.start==a and m.surface==label['surface'] and getattr(m,'assertion',None)==label['assertion'] for m in result.mentions)
            if not label.get('concept_id'):continue
            concept_labels+=1
            concept_hits+=any(m.surface==label['surface'] and m.concept_id==label['concept_id'] for m in result.mentions)
            top3_hits+=any(m.surface==label['surface'] and (m.concept_id==label['concept_id'] or any(s.concept_id==label['concept_id'] for s in m.semantic_suggestions)) for m in result.mentions)
        rows.append(dict(id=case['id'],split=case.get('split','unspecified'),language=case.get('language'),layout=case.get('layout'),role_family=case.get('role_family'),true_positive=len(actual&expected),false_positive=len(actual-expected),false_negative=len(expected-actual),missing=sorted(expected-actual),extra=sorted(actual-expected),latency_seconds=latencies[-1]))
    ratio=lambda a,b:a/b if b else None
    precision=ratio(tp,tp+fp);recall=ratio(tp,tp+fn)
    f1=2*precision*recall/(precision+recall) if precision is not None and recall is not None and precision+recall else 0
    groups={}
    for dimension in ('language','layout','role_family'):
        grouped={}
        for row in rows:
            label=row.get(dimension) or 'UNSPECIFIED'
            acc=grouped.setdefault(label,dict(cases=0,tp=0,fp=0,fn=0))
            acc['cases']+=1
            for k,field in [('tp','true_positive'),('fp','false_positive'),('fn','false_negative')]:acc[k]+=row[field]
        for acc in grouped.values():
            acc['precision']=ratio(acc['tp'],acc['tp']+acc['fp']);acc['recall']=ratio(acc['tp'],acc['tp']+acc['fn'])
        groups[dimension]=grouped
    return dict(cases=len(cases),span_precision=precision,span_recall=recall,span_f1=f1,groups=groups,assertion_accuracy=ratio(assertion_hits,assertion_total),
        typed_span_precision=ratio(typed_tp,tp+fp),typed_span_recall=ratio(typed_tp,expected_count),
        detected_or_review_preservation=ratio(preserved,expected_count),mean_explained_coverage=statistics.mean(coverage) if coverage else None,
        unresolved_mention_ratio=ratio(unresolved,mention_count),ambiguous_clause_ratio=ratio(ambiguous,clause_count),
        jd_without_active_tree=no_active,suggestion_or_exact_top3_recall=ratio(top3_hits,concept_labels),
        exact_concept_accuracy=ratio(concept_hits,concept_labels),labelled_case_accuracy={k:dict(correct=v[0],total=v[1],accuracy=ratio(*v)) for k,v in checks.items()},review_status_counts=review_counts,
        latency_first_seconds=latencies[0] if latencies else None,latency_median_seconds=statistics.median(latencies) if latencies else None,latency_max_seconds=max(latencies) if latencies else None,rows=rows)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dataset');parser.add_argument('--taxonomy',default='data/taxonomy_runtime/taxonomy_v3.9.0.json')
    parser.add_argument('--semantic',action='store_true');parser.add_argument('--cache',default='.semantic-cache');parser.add_argument('--output')
    args=parser.parse_args();dataset=json.loads(Path(args.dataset).read_text(encoding='utf-8')) if args.dataset else development_cases()
    taxonomy=asyncio.run(taxonomy_from(args.taxonomy));provider=None
    if args.semantic:
        from app.services.semantic.sentence_transformer_provider import SentenceTransformerProvider
        provider=SentenceTransformerProvider(cache_dir=args.cache,offline=True)
    result=evaluate(dataset['cases'],JDExtractor(taxonomy,semantic=provider),CVExtractor(taxonomy,semantic=provider))
    result.update(provenance=dataset['provenance'],dataset_sha256=hashlib.sha256(json.dumps(dataset,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
        taxonomy_version=taxonomy.version,semantic=bool(provider),model=getattr(provider,'model_name',None),revision=getattr(provider,'model_revision',None),
        limitations=['Coverage/preservation are not accuracy.','Built-in labels are regression-only; use independent, complete human annotations for thesis accuracy.','No production database is accessed.'])
    payload=json.dumps(result,ensure_ascii=False,indent=2)
    if args.output:Path(args.output).write_text(payload,encoding='utf-8')
    else:print(payload)


if __name__=='__main__':main()
