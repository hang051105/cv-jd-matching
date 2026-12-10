"""Frozen, label-free RAW_AUTO lexical JD coverage; no ranking or human review."""
from __future__ import annotations
import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from scripts import evaluation_integrity as integrity

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'artifacts/evaluation-data-20261010/sources/rjdb/data/dev.jsonl'
TAXONOMY=ROOT/'data/taxonomy_runtime/taxonomy_v4.1.0.json'
PROTOCOL=ROOT/'docs/audit/REMAINING_EVALUATION_PROTOCOL_20261023.md'
ORIGINAL=ROOT/'artifacts/completion-development/basic-completion-dev-20261022/manifest.json'
REVIEW=ROOT/'docs/audit/JD_BLOCKER_REVIEW_20261023.md'


def classify_title(title):
    title=' '.join(title.split()).casefold()
    if not title:return 'REVIEW','MISSING_EXPLICIT_TITLE'
    if re.search(r'\b(?:atoll|telecom|radio.frequency|rf engineer)\b',title):
        return 'REVIEW','TELECOM_ADJACENT_SCOPE_DECISION'
    if re.search(r'\b(?:childcare|hairdress\w*|barber\w*|cosmetolog\w*|construction trades|mechanical drafters?|food industry|financial specialists?|credit analyst|public relations|transportation|mobile home installer)\b',title):
        return 'EXCLUDE','EXPLICIT_OTHER_OCCUPATION'
    head=re.search(r'\b(?:engineer|developer|programmer|architect|administrator|analyst|specialist|tester|manager|lead|director|sde)\b',title)
    specialty=re.search(r'\b(?:software|systems?|infrastructure|network|security|devops|data|database|web|mobile apps?|full.?stack|front.?end|back.?end|cloud|aix|linux|unix|sap|edi|mscrm|crm|tableau|bi|selenium|automation|solr|it|technology|backup|back up|recovery|java|python)\b|\.net|c#',title)
    if head and specialty:return 'INCLUDE','EXPLICIT_IT_ROLE_AND_SPECIALTY'
    return 'REVIEW','TITLE_DOMAIN_NOT_ESTABLISHED'


def title_of(text):
    match=re.search(r'(?im)^\s*#{1,6}\s*Job Title\s*\r?\n\s*([^\r\n]+)',text)
    return match[1].strip() if match else ''


def read_rows(path):
    rows=[]
    for index,line in enumerate(Path(path).read_text(encoding='utf-8').splitlines()):
        if not line.strip():continue
        # Deliberately never access CV/relevance fields, even for cohort selection.
        text=json.loads(line)['Job-Description']
        integrity.require(isinstance(text,str) and text.strip(),'Missing raw JD')
        title=title_of(text); decision,reason=classify_title(title)
        rows.append(dict(id=f'dev-{index:04d}',jd=text,title=title,decision=decision,reason=reason,
            sha256=sha256(text.encode('utf-8')).hexdigest()))
    return rows


def select_cohort(rows,limit=30):
    return sorted((r for r in rows if r['decision']=='INCLUDE'),key=lambda r:(r['sha256'],r['id']))[:limit]


def write_new(path,value):
    with Path(path).open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)


class Freeze:
    def __init__(self,root,inputs):
        self.root=Path(root);self.fingerprint,self.code=integrity.source_fingerprint(root)
        self.inputs={str(Path(p).resolve()):integrity.file_digest(p) for p in inputs}
    def guard(self):
        integrity.require(integrity.source_fingerprint(self.root)[0]==self.fingerprint,'Source changed after freeze')
        integrity.require(all(integrity.file_digest(p)==h for p,h in self.inputs.items()),'Frozen input changed')


def descendants(node):
    yield node
    for child in node.children:yield from descendants(child)


def atom_ids(node):
    return {n.atom_id for n in descendants(node) if n.type=='ATOM'}


def primary_gate(value,text):
    from app.core.exceptions import WorkflowError
    from app.domain.scoring import ScoringConfig
    from app.services.jobs.review_validation import validate_interpretation,validate_positive_scoring_scope
    try:
        validate_positive_scoring_scope(value,ScoringConfig())
        validate_interpretation(value,value.document_id,text,ready=True)
    except WorkflowError as exc:return exc.code
    return 'PASS'


def clause_blockers(value,clause,text):
    """Enumerate independent latent gates rather than stop at the first node."""
    from app.core.exceptions import WorkflowError
    from app.services.jobs.review_validation import validate_scoring_requirements
    from app.services.jobs.custom_review import confirmed
    codes=set(); ids=atom_ids(clause.expression)
    atoms={a.id:a for a in value.requirement_atoms}; mentions={m.id:m for m in value.mentions}
    for node in descendants(clause.expression):
        local=clause.model_copy(update={'expression':node})
        probe=value.model_copy(update={'requirement_clauses':[local],'requirement_tree':None})
        try:validate_scoring_requirements(probe)
        except WorkflowError as exc:codes.add(exc.code)
    for identifier in ids:
        atom=atoms.get(identifier)
        if atom is None:codes.add('INVALID_REFERENCE');continue
        if atom.unsupported_scope:codes.add('UNSUPPORTED_SCORING_SCOPE')
        if atom.numeric_constraint and atom.category!='language':
            codes.add('UNSUPPORTED_SCORING_CONSTRAINT')
        if atom.selected_concept_id and not confirmed(value,atom):codes.add('SELECTION_REVIEW_REQUIRED')
        from app.services.source_criteria import atom_proof
        from app.services.source_names import atom_proof as literal_proof
        if any(mentions[mid].concept_id is None for mid in atom.mention_ids if mid in mentions) and not confirmed(value,atom) and atom_proof(value,atom) is None and literal_proof(value,atom) is None:
            codes.add('CUSTOM_REVIEW_REQUIRED')
    related={clause.id,*ids,*[mid for aid in ids if aid in atoms for mid in atoms[aid].mention_ids]}
    for item in value.review_items:
        if item.source_id in related and item.mandatory and not item.resolved and not item.message.startswith(('RECRUITER_CONFIRMATION_REQUIRED','AMBIGUOUS_INTERPRETATION:')):
            codes.add('REVIEW_INCOMPLETE')
    return sorted(codes)


WORDS={'a':1,'an':1,'one':1,'two':2,'three':3,'four':4,'five':5,'six':6,'seven':7,'eight':8,'nine':9,'ten':10}
NUMBER=r'\d+(?:[.,]\d+)?|a|an|one|two|three|four|five|six|seven|eight|nine|ten'
QUANTITY=re.compile(r"\b(?P<number>"+NUMBER+r")[ \t-]*(?P<unit>years?|months?)(?:[’']s|[’'])?\b(?:[ \t]+(?P<extra_number>"+NUMBER+r")[ \t-]*months?\b)?",re.I)


def quantity_audit(value,text):
    records=[];used_constraints=set()
    for match in QUANTITY.finditer(text):
        raw=match.group();number=match['number'].casefold()
        amount=WORDS[number] if number in WORDS else float(number.replace(',','.'))
        months=amount*(12 if match['unit'].casefold().startswith('year') else 1)
        if match['extra_number']:
            extra=match['extra_number'].casefold()
            months+=WORDS[extra] if extra in WORDS else float(extra.replace(',','.'))
        suffix=text[match.end():match.end()+30]
        if re.match(r'(?i)\s*(?:degree|old|of age)\b',suffix):
            records.append(dict(raw=raw,start=match.start(),end=match.end(),state='NONPROFESSIONAL',reason='DEGREE_OR_AGE'));continue
        structured=[];scope=[]
        for atom in value.requirement_atoms:
            if not any(ev.start<=match.start() and match.end()<=ev.end for ev in atom.evidence):continue
            constraints=[atom.skill_duration,atom.experience_constraint.duration if atom.experience_constraint else None]
            if atom.numeric_constraint and (atom.numeric_constraint.unit or '').casefold() in ('year','years','month','months'):
                constraints.append(atom.numeric_constraint)
            for slot,constraint in enumerate(constraints):
                if constraint is None or (atom.id,slot) in used_constraints:continue
                factor=12 if (constraint.unit or '').casefold().startswith('year') else 1
                if abs(float(constraint.value)*factor-months)<1e-8:structured.append((atom.id,slot))
            if atom.unsupported_scope:scope.append(atom.id)
        if structured:
            selected=structured[0];used_constraints.add(selected);structured=[selected[0]]
        records.append(dict(raw=raw,start=match.start(),end=match.end(),months=months,
            state='STRUCTURED' if structured else 'SCOPED_REVIEW' if scope else 'LOST',
            structured_atom_ids=sorted(set(structured)),unsupported_atom_ids=sorted(set(scope))))
    return records


def audit_extraction(value,text):
    rows=[]
    for clause in value.requirement_clauses:
        if clause.requiredness not in ('REQUIRED','PREFERRED'):continue
        codes=clause_blockers(value,clause,text)
        probe=value.model_copy(update={'requirement_clauses':[clause],'requirement_tree':None})
        rows.append(dict(id=clause.id,source=[ev.model_dump(mode='json') for ev in clause.evidence],
            primary=primary_gate(probe,text),all_blockers=codes,atom_ids=sorted(atom_ids(clause.expression))))
    return dict(primary=primary_gate(value,text),active_clauses=rows,quantities=quantity_audit(value,text),
        diagnostics=[r.model_dump(mode='json') for r in value.review_items])


def summarize(rows):
    clauses=[c for row in rows for c in row.get('active_clauses',[])]
    allcodes=Counter(code for c in clauses for code in set(c['all_blockers']))
    quantities=Counter(q['state'] for row in rows for q in row.get('quantities',[]))
    return dict(selected_queries=len(rows),extraction_errors=sum('error' in r for r in rows),
        primary_counts=dict(Counter(r.get('primary','EXTRACTION_ERROR') for r in rows)),
        active_clauses=len(clauses),blocked_clauses=sum(bool(c['all_blockers']) for c in clauses),
        all_blocker_clause_counts=dict(allcodes),quantity_states=dict(quantities),
        ranking_metrics=None,ranking_status='NOT_RUN_NO_CANDIDATE_OR_LABEL_ACCESS',
        reviewed_matching_status='REQUIRES_HUMAN_REVIEW',final_holdout_status='EXTERNAL_INPUT_MISSING')


def execute(args):
    from scripts.benchmark_extraction import taxonomy_from
    from app.services.jd_extractor import JDExtractor
    freeze=Freeze(ROOT,[args.source,args.taxonomy,PROTOCOL,args.original_manifest,REVIEW])
    original=json.loads(args.original_manifest.read_text(encoding='utf-8'))
    original_ids=original['selection']['rjdb_dev']
    rows=read_rows(args.source);byid={r['id']:r for r in rows};new=select_cohort(rows)
    integrity.require(len(set(original_ids))==30 and all(i in byid for i in original_ids),'Original30 IDs invalid')
    for identifier in original_ids:
        integrity.require(original['input_hashes'][identifier]['jd']==byid[identifier]['sha256'],'Original JD changed')
    cohorts={'original_inspected_30':original_ids,'predeclared_it_title_30':[r['id'] for r in new]}
    manifest=dict(kind='EXPLORATORY_RAW_AUTO_JD_AUDIT_NOT_FINAL_HOLDOUT',created_at=datetime.now(timezone.utc).isoformat(),
        source_fingerprint=freeze.fingerprint,code_hashes=freeze.code,inputs=freeze.inputs,runtime=integrity.runtime_context(),
        condition='RAW_AUTO_LEXICAL_NO_MODEL',cohorts=cohorts,cohort_overlap=sorted(set(original_ids)&{r['id'] for r in new}),
        pool_references={identifier:[identifier+'-document-0',identifier+'-document-1'] for identifier in set(original_ids)|{r['id'] for r in new}},
        candidate_access='NONE_POOL_IDS_ONLY',labels_access='NONE',selection_rule='Title-only entire dev classification then first30 INCLUDE by SHA256(rawJD),ID')
    manifest['payload_sha256']=integrity.digest(manifest)
    args.output.mkdir(parents=True,exist_ok=False)
    write_new(args.output/'manifest.json',manifest)
    write_new(args.output/'entire_dev_title_classification.json',[{k:v for k,v in r.items() if k!='jd'} for r in rows])
    freeze.guard()
    taxonomy=asyncio.run(taxonomy_from(args.taxonomy));extractor=JDExtractor(taxonomy)
    results={}
    for index,identifier in enumerate(sorted(set().union(*map(set,cohorts.values()))),1):
        freeze.guard()
        integrity.require(integrity.runtime_context()==manifest['runtime'],'Runtime changed after freeze')
        integrity.require(integrity.digest({k:v for k,v in manifest.items() if k!='payload_sha256'})==manifest['payload_sha256'],'Manifest changed')
        row=byid[identifier];doc=integrity.text_document(row['jd'])
        try:
            value=extractor.extract(doc,document_id=identifier)
            write_new(args.output/(identifier+'-extraction.json'),value.model_dump(mode='json'))
            result=audit_extraction(value,doc.canonical_text)
        except Exception as exc:
            result={'error':type(exc).__name__}
        results[identifier]=dict(id=identifier,title=row['title'],jd_sha256=row['sha256'],**result)
        write_new(args.output/(identifier+'-audit.json'),results[identifier])
        print(f'{index}: {identifier} {result.get("primary",result.get("error"))}',flush=True)
    freeze.guard()
    report=dict(manifest_sha256=manifest['payload_sha256'],classification_counts=dict(Counter(r['decision'] for r in rows)),
        cohorts={name:dict(summary=summarize([results[i] for i in identifiers]),query_ids=identifiers) for name,identifiers in cohorts.items()},
        historical_review_reference=str(REVIEW.relative_to(ROOT)),historical_blocked_clauses=101,
        note='Fresh lexical raw-auto outputs; historical full semantic snapshots remain unchanged, no ranking comparison or human review implied.')
    write_new(args.output/'report.json',report)
    print(json.dumps(report,ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true');parser.add_argument('--source',type=Path,default=SOURCE)
    parser.add_argument('--taxonomy',type=Path,default=TAXONOMY)
    parser.add_argument('--original-manifest',type=Path,default=ORIGINAL)
    parser.add_argument('--output',type=Path,default=ROOT/'artifacts/remaining-jd-audit-20261023')
    args=parser.parse_args()
    if not args.execute:parser.error('Explicit --execute required after integration freeze')
    execute(args)

if __name__=='__main__':main()

