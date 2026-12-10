"""Repair source-backed review clauses on one editable version; dry-run default.

Preserves unrelated recruiter edits, source text, scoring configuration and
publication status. Requires the exact revision for any database mutation.
"""
from __future__ import annotations
import argparse
import asyncio
import copy
import hashlib
import json
from types import SimpleNamespace

from app.schemas.workflow import InterpretationPatch
from app.services.jobs.custom_review import atom_ids, confirmed, stamp_custom

FIELDS=('mentions','requirement_atoms','requirement_clauses','requirement_tree','review_items')


def evidence_key(clause):
    return tuple((e.document_id,e.start,e.end,e.text) for e in clause.evidence)


def merge_reviewed_clauses(previous, fresh):
    """Only re-extract clauses carrying source-discovery/role-binding blockers.

    Known identities cannot disappear. An approved literal can migrate only
    with exactly the same source span, technical category and unchanged literal.
    No confirmation is created for an unseen or semantically changed term.
    """
    from app.domain.requirement import RequirementExpression
    old_mentions={m.id:m for m in previous.mentions}
    affected=set()
    for review in previous.review_items:
        if not review.mandatory or review.resolved:continue
        if review.message.startswith(('UNCLASSIFIED_SOURCE_PROPOSALS:','SKILL_DURATION_BOUND:')):
            affected.add(review.source_id)
        elif review.message.startswith('UNRESOLVED_CONCEPT:'):
            mid=review.source_id
            owners={a.id for a in previous.requirement_atoms if mid in a.mention_ids}
            affected.update(c.id for c in previous.requirement_clauses if owners.intersection(atom_ids(c.expression)))
    value=previous.model_copy(deep=True)
    traces=[]
    fresh_atoms={a.id:a for a in fresh.requirement_atoms}
    fresh_mentions={m.id:m for m in fresh.mentions}
    for old_clause in previous.requirement_clauses:
        if old_clause.id not in affected or old_clause.requiredness not in ('REQUIRED','PREFERRED'):continue
        candidates=[c for c in fresh.requirement_clauses if evidence_key(c)==evidence_key(old_clause)]
        if not candidates:continue
        old_ids=set(atom_ids(old_clause.expression))
        old_atoms=[a for a in previous.requirement_atoms if a.id in old_ids]
        old_mids={i for a in old_atoms for i in a.mention_ids}
        fresh_ids={i for c in candidates for i in atom_ids(c.expression)}
        local_atoms=[copy.deepcopy(fresh_atoms[i]) for i in sorted(fresh_ids)]
        local_mids={i for a in local_atoms for i in a.mention_ids}
        local_mentions=[copy.deepcopy(fresh_mentions[i]) for i in sorted(local_mids)]
        # Require source-preserving recognition, not merely fewer blockers.
        old_known={(old_mentions[i].concept_id,old_mentions[i].surface) for i in old_mids if old_mentions[i].concept_id}
        new_known={(m.concept_id,m.surface) for m in local_mentions if m.concept_id}
        for mid in old_mids:
            old=old_mentions[mid]
            if not old.concept_id or (old.concept_id,old.surface) in new_known:continue
            # A legacy whole-parenthesis role carrier may be replaced only by
            # explicit parsed role alternatives retaining its exact head identity.
            parts=[m for m in local_mentions if old.evidence.start<=m.evidence.start<m.evidence.end<=old.evidence.end]
            heads=[m for m in parts if m.entity_type=='ROLE' and m.concept_id==old.concept_id
                   and m.evidence.start==old.evidence.start]
            if (old.entity_type=='ROLE' and heads and len(parts)>1 and
                all(m.entity_type=='ROLE' and m.concept_id and
                    'SCOPED_ROLE_ALTERNATIVE' in m.detection_reasons for m in parts)):
                new_known.add((old.concept_id,old.surface))
        if not old_known<=new_known:
            raise ValueError(f'Repair would remove a previously normalized source identity: {old_clause.id}: {sorted(old_known-new_known)}')
        mid_map={}
        for mention in local_mentions:
            same=[old_mentions[i] for i in old_mids if (old_mentions[i].surface,old_mentions[i].evidence.start,old_mentions[i].evidence.end)==
                  (mention.surface,mention.evidence.start,mention.evidence.end)]
            if len(same)==1:
                old=same[0];mid_map[mention.id]=old.id;mention.id=old.id
                mention.evidence=old.evidence.model_copy(deep=True)
        for atom in local_atoms:
            atom.mention_ids=[mid_map.get(i,i) for i in atom.mention_ids]
            if atom.experience_constraint:
                for field in ('role_mention_id','industry_mention_id'):
                    identifier=getattr(atom.experience_constraint,field)
                    if identifier:setattr(atom.experience_constraint,field,mid_map.get(identifier,identifier))
        aid_map={}
        preserved=[]
        for atom in local_atoms:
            same=[a for a in old_atoms if a.mention_ids==atom.mention_ids and a.category==atom.category]
            if len(same)!=1:continue
            old=same[0];aid_map[atom.id]=old.id;atom.id=old.id
            atom.evidence=copy.deepcopy(old.evidence)
            if confirmed(previous,old) and old.resolution_status=='RECRUITER_CONFIRMED_CUSTOM':
                mention=next(m for m in local_mentions if m.id in atom.mention_ids)
                if not mention.concept_id:
                    # Preserve the recruiter's selected type. The fresh source
                    # action metadata remains, including its object at scoring.
                    mention.entity_type=old_mentions[mention.id].entity_type
                    atom.qualifier=old.qualifier
                    atom.resolution_status=old.resolution_status
                    atom.reviewed_by,atom.reviewed_at,atom.review_fingerprint=old.reviewed_by,old.reviewed_at,old.review_fingerprint
                    preserved.append(atom.id)
        def rebind(node):
            data=node.model_copy(deep=True)
            if data.type=='ATOM':data.atom_id=aid_map.get(data.atom_id,data.atom_id)
            else:data.children=[rebind(c) for c in data.children]
            return data
        trees=[rebind(c.expression) for c in candidates]
        expression=trees[0] if len(trees)==1 else RequirementExpression(type='ALL_OF',children=trees,source_text=old_clause.expression.source_text)
        updated=old_clause.model_copy(deep=True,update={'expression':expression})
        outside_atom_ids={i for c in value.requirement_clauses if c.id!=old_clause.id for i in atom_ids(c.expression)}
        if old_ids&outside_atom_ids:raise ValueError('Shared atoms require separate review; refusing rewrite')
        value.requirement_clauses=[updated if c.id==old_clause.id else c for c in value.requirement_clauses]
        value.requirement_atoms=[a for a in value.requirement_atoms if a.id not in old_ids]+local_atoms
        outside_mids={i for a in value.requirement_atoms if a.id not in {x.id for x in local_atoms} for i in a.mention_ids}
        value.mentions=[m for m in value.mentions if m.id not in old_mids-outside_mids]
        existing={m.id for m in value.mentions}
        value.mentions.extend(m for m in local_mentions if m.id not in existing)
        source_ids={c.id for c in candidates}|local_mids
        relevant=[r.model_copy(deep=True) for r in fresh.review_items if r.source_id in source_ids or
                  any((e.document_id,e.start,e.end,e.text)==(d.get('document_id'),d.get('start'),d.get('end'),d.get('text'))
                      for e in old_clause.evidence for d in [r.details.get('evidence',{})])]
        removed_sources={old_clause.id}|old_mids
        value.review_items=[r for r in value.review_items if r.source_id not in removed_sources]
        for review in relevant:
            review.source_id=old_clause.id if review.source_id not in local_mids else mid_map.get(review.source_id,review.source_id)
        value.review_items.extend(relevant)
        traces.append({'clause_id':old_clause.id,'old_atoms':len(old_atoms),'new_atoms':len(local_atoms),'preserved_confirmations':preserved})
    value.review_items=list({r.id:r for r in value.review_items}.values())
    roots=[c.expression for c in value.requirement_clauses if c.requiredness in ('REQUIRED','PREFERRED')]
    value.requirement_tree=roots[0] if len(roots)==1 else RequirementExpression(type='ALL_OF',children=roots) if roots else None
    stamp_custom(value,SimpleNamespace(id='system:source-review-repair'),previous)
    from app.services.jobs.custom_review import partition_review
    partition_review(value)
    stamp_custom(value,SimpleNamespace(id='system:source-review-repair'),previous)
    for trace in traces:
        for identifier in trace['preserved_confirmations']:
            atom=next(a for a in value.requirement_atoms if a.id==identifier)
            if not confirmed(value,atom):
                before=next(a for a in previous.requirement_atoms if a.id==identifier)
                keys=[k for k,v in atom.model_dump(mode='json').items() if v!=before.model_dump(mode='json')[k]]
                raise ValueError(f'Repair invalidated an existing confirmation: {identifier}, changed atom fields: {keys}')
    return value,traces


async def run(args):
    from bson import ObjectId
    from motor.motor_asyncio import AsyncIOMotorClient
    from app.core.api_config import APISettings
    from app.domain.document import ParsedDocument
    from app.services.workflow.runtime import RuntimeFactory
    from app.services.jobs.review_validation import validate_interpretation,validate_count_taxonomy_scope
    settings=APISettings();client=AsyncIOMotorClient(settings.mongo_uri.get_secret_value(),tz_aware=True)
    try:
        db=client[settings.mongo_db_name]
        raw=await db.job_versions.find_one({'_id':ObjectId(args.version_id),'status':'NEEDS_REVIEW'})
        if not raw or raw['content_revision']!=args.expected_revision:raise ValueError('Editable version/revision mismatch')
        doc=await db.documents.find_one({'_id':raw['source_document_id']})
        source_hash=hashlib.sha256(doc['canonical_text'].encode()).hexdigest()
        old=InterpretationPatch.model_validate({k:raw[k] for k in FIELDS})
        # This repair relies on explicit source grammar and exact taxonomy
        # identities, never semantic guesses when replacing reviewed content.
        runtime=RuntimeFactory(db,semantic=None)
        engine=await runtime.jd_extractor(raw['taxonomy_version'])
        parsed=ParsedDocument.model_validate({k:doc[k] for k in ('canonical_text','blocks','sections','parsing_method','warnings')})
        fresh=await asyncio.to_thread(engine.extract,parsed,document_id=str(doc['_id']),input_context=raw['input_context'])
        merged,traces=merge_reviewed_clauses(old,fresh)
        validate_interpretation(merged,str(doc['_id']),doc['canonical_text'],ready=True)
        validate_count_taxonomy_scope(merged,await runtime.taxonomy(raw['taxonomy_version']))
        report=dict(status='VERIFIED_DRY_RUN',clauses=traces,source_sha256=source_hash,
                    ready=True,existing_status=raw['status'],taxonomy_version=raw['taxonomy_version'],extractor_version=fresh.extractor_version)
        if args.apply:
            latest_doc=await db.documents.find_one({'_id':doc['_id']},{'canonical_text':1})
            assert hashlib.sha256(latest_doc['canonical_text'].encode()).hexdigest()==source_hash
            result=await db.job_versions.update_one({'_id':raw['_id'],'content_revision':args.expected_revision,
                'status':'NEEDS_REVIEW','taxonomy_version':raw['taxonomy_version'],'extractor_version':raw['extractor_version']},
                {'$set':{**merged.model_dump(),'extractor_version':fresh.extractor_version},'$inc':{'content_revision':1}})
            if result.modified_count!=1:raise ValueError('Concurrent edit; repair not applied')
            report.update(status='APPLIED_NOT_PUBLISHED',content_revision=args.expected_revision+1)
        print(json.dumps(report,ensure_ascii=False),flush=True)
    finally:client.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version-id',required=True)
    parser.add_argument('--expected-revision',type=int,required=True)
    parser.add_argument('--apply',action='store_true')
    asyncio.run(run(parser.parse_args()))
