import {render,screen} from '@testing-library/react';
import {it,expect} from 'vitest';
import {CVSkills,visibleSkill} from '../pages/Results';
import type {CVExtraction} from '../api/types';
import {version,evidence} from './fixtures';
it('removes narrative duplication and original-term suffix but retains useful skill evidence',()=>{
 const cv={mentions:[{...version.mentions[0],concept_id:null},{...version.mentions[0],id:'cap',entity_type:'CAPABILITY',surface:'Phát triển mô hình dài'}],employments:[],educations:[],certifications:[],languages:[]} as unknown as CVExtraction;
 render(<CVSkills cv={cv}/>);expect(screen.getAllByText('Python').length).toBeGreaterThan(0);expect(screen.queryByText(/Thuật ngữ gốc|Năng lực ghi trong CV|Phát triển mô hình dài/)).not.toBeInTheDocument();
});
it('uses containing source evidence to suppress historical accuracy false positives',()=>{
 const m={...version.mentions[0],entity_type:'SOFT_SKILL',surface:'chính xác'};
 const cv={employments:[{evidence:[{...evidence,text:'đạt độ chính xác 87%',end:30}]}],educations:[]} as unknown as CVExtraction;
 expect(visibleSkill(m,cv)).toBe(false);expect(visibleSkill({...m,evidence:{...evidence,text:'Làm việc chính xác, cẩn thận'}})).toBe(true);
});

