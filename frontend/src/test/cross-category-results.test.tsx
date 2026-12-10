import {screen,fireEvent,within} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {api} from '../api/services';
import {app} from './helpers';
import {matching,version} from './fixtures';

it('shows an alternative once in its winning category and names the chosen branch',async()=>{
 const data=structuredClone(matching);
 data.scoring_snapshot!.category_scores=[{category:'technical',score:null,effective_weight:0},{category:'certification',score:1,effective_weight:1}];
 data.scoring_snapshot!.requirement_scores=[{requirement_id:'c1',path:'clause:c1',score:1,inputs:{winning_category:'certification',winning_child_path:'clause:c1/1'},children:[
  {requirement_id:'technical',path:'clause:c1/0',score:.8,children:[]},
  {requirement_id:'cert',path:'clause:c1/1',score:1,children:[]}]}];
 data.matching_snapshot!.audit={
  'clause:c1':{expression_type:'ANY_OF'},
  'clause:c1/0':{atom:version.requirement_atoms[0],required_concept_label:'Python'},
  'clause:c1/1':{atom:{...version.requirement_atoms[0],category:'certification'},required_concept_label:'AWS Certificate'}};
 vi.spyOn(api,'detail').mockResolvedValue({candidate_profile:{full_name:'An',email:'a@b.test',phone:'123',address:'HN'},current_submission:null,matching:data,diagnostics:[]});
 app('/jobs/j/applications/a');
 fireEvent.click(await screen.findByRole('button',{name:'Chứng chỉ'}));
 const panel=screen.getByRole('region',{name:'Chi tiết Chứng chỉ'});
 expect(within(panel).getByText('Cần ít nhất một')).toBeInTheDocument();
 expect(within(panel).queryByText(/Nhánh dùng để tính điểm/)).not.toBeInTheDocument();
 expect(within(panel).getByText('AWS Certificate')).toBeInTheDocument();
 expect(document.querySelectorAll('.requirement-detail')).toHaveLength(1);
 fireEvent.click(screen.getByRole('button',{name:'Kỹ năng chuyên môn'}));
 expect(document.querySelectorAll('.requirement-detail')).toHaveLength(0);
});
