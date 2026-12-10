"""Explicit, hash-pinned activation; dry-run by default, no .env or default URI."""
import argparse,asyncio,hashlib,json
from pathlib import Path
from motor.motor_asyncio import AsyncIOMotorClient
from app.repositories.taxonomy_lifecycle_repository import TaxonomyLifecycleRepository
from app.services.taxonomy_service import TaxonomyService
from data_pipeline.taxonomy_release_validation import validate_artifact

async def activate(db,artifact,expected_default,*,execute=False):
 validate_artifact(artifact)
 repo=TaxonomyLifecycleRepository(db)
 state=await repo.overview()
 actual=(state['default'] or {}).get('version')
 if actual!=expected_default:raise ValueError('Default version differs from explicit expected baseline')
 if state['draft']:raise ValueError('Existing editable taxonomy must be resolved separately; never overwritten')
 if await repo.get_version(artifact['version']):raise ValueError('Target version already exists; refusing overwrite or republish')
 base=await repo.get_version(expected_default)
 old={r['concept_id']:r for r in await repo.verify(base)}
 new={r['concept_id']:r for r in artifact['concepts']}
 if old.keys()-new.keys():raise ValueError('Candidate removes existing concepts; explicit migration review required')
 for cid in old.keys()&new.keys():
  if any(old[cid].get(k)!=new[cid].get(k) for k in ['canonical','entity_type','group']) or not set(old[cid]['aliases'])<=set(new[cid]['aliases']):
   raise ValueError('Candidate changes existing concept identity/group or removes aliases')
 pins={}
 for name in ['jobs','job_versions']:
  pins[name]=await db[name].find({},{'_id':1,'taxonomy_version':1,'results_taxonomy_version':1}).to_list(length=None)
 report={'status':'PREFLIGHT_PASSED','database':db.name,'base':expected_default,'candidate':artifact['version'],'concepts':len(new),'added':len(new.keys()-old.keys()),'changed':sum(old[i]!=new[i] for i in old.keys()&new.keys()),'existing_pins_checked':sum(map(len,pins.values())),'executed':False}
 if not execute:return report
 await repo.ensure_indexes()
 await repo.clone(artifact['version'],expected_default,'reviewed-release','Explicit hash-pinned activation after source and regression verification')
 await repo.apply_reviewed_artifact(artifact)
 await repo.verify(artifact)
 await repo.publish(artifact['version'])
 runtime=TaxonomyService(repo);await runtime.refresh()
 if runtime.version!=artifact['version']:raise RuntimeError('Default runtime differs after activation')
 await repo.verify(base)
 for name,rows in pins.items():
  for old_pin in rows:
   now=await db[name].find_one({'_id':old_pin['_id']},{'_id':1,'taxonomy_version':1,'results_taxonomy_version':1})
   if now!=old_pin:raise RuntimeError('Existing job pin changed during activation; investigate without automatic rollback')
 report.update(status='ACTIVATED',executed=True,old_pins_preserved=True)
 return report

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--mongo-uri',required=True);p.add_argument('--database',required=True)
 p.add_argument('--artifact',type=Path,required=True);p.add_argument('--expected-sha256',required=True)
 p.add_argument('--expected-default',required=True);p.add_argument('--execute',action='store_true')
 p.add_argument('--report',type=Path,required=True);a=p.parse_args()
 if a.report.exists():raise FileExistsError('Report path already exists')
 raw=a.artifact.read_bytes()
 if hashlib.sha256(raw).hexdigest()!=a.expected_sha256:raise ValueError('Artifact checksum mismatch')
 artifact=json.loads(raw)
 async def run():
  client=AsyncIOMotorClient(a.mongo_uri,tz_aware=True,serverSelectionTimeoutMS=5000)
  try:return await activate(client[a.database],artifact,a.expected_default,execute=a.execute)
  finally:client.close()
 report=asyncio.run(run());a.report.parent.mkdir(parents=True,exist_ok=True)
 a.report.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');print(report['status'])
if __name__=='__main__':main()
