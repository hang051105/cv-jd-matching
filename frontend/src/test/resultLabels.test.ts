import {it,expect,vi} from 'vitest';
import {loadResultJD,resultConceptLabel} from '../pages/Results';
import {api} from '../api/services';
import {matching,version} from './fixtures';
it('rejects labels from a different JD and preserves authoritative snapshot labels',()=>{
 const m=structuredClone(matching);m.job_version_id='pinned';
 m.matching_snapshot!.audit['clause:c1']={atom:version.requirement_atoms[0]};
 expect(resultConceptLabel(m,'clause:c1',version)).toBeUndefined();
 m.matching_snapshot!.audit['clause:c1'].required_concept_label='Stored label';
 expect(resultConceptLabel(m,'clause:c1',version)).toBe('Stored label');
});
it('does not fetch latest JD when the pinned version is unavailable',async()=>{
 const m=structuredClone(matching);m.job_version_id='missing';
 m.matching_snapshot!.audit['clause:c1']={atom:{...version.requirement_atoms[0],mention_ids:['x']}};
 vi.spyOn(api,'versions').mockResolvedValue([version]);const read=vi.spyOn(api,'version');
 expect(await loadResultJD('j',m)).toBeNull();expect(read).not.toHaveBeenCalled();
});
it('scans paginated versions and validates the returned version identity',async()=>{
 const m=structuredClone(matching);m.job_version_id='pinned';
 m.matching_snapshot!.audit['clause:c1']={atom:{...version.requirement_atoms[0],mention_ids:['x']}};
 const list=vi.spyOn(api,'versions').mockResolvedValueOnce(Array.from({length:50},(_,i)=>({...version,id:`other-${i}`}))).mockResolvedValueOnce([{...version,id:'pinned',version_number:6}]);
 vi.spyOn(api,'version').mockResolvedValue(version);
 expect(await loadResultJD('j',m)).toBeNull();expect(list).toHaveBeenNthCalledWith(2,'j',50);
});
