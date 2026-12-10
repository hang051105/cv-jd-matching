import {render,screen,within} from '@testing-library/react';
import {expect,it} from 'vitest';
import {GapSummary} from '../components/GapSummary';

it('keeps missing and related skills adjacent inside one category',()=>{
 render(<GapSummary items={[
  'Kỹ năng mềm - chỉ có kỹ năng liên quan: Tư duy phản biện',
  'Kỹ năng chuyên môn - thiếu: Cloud Computing',
  'Kinh nghiệm - thiếu: Ngân hàng',
  'Kỹ năng chuyên môn - chỉ có kỹ năng liên quan: PostgreSQL',
  'Kỹ năng mềm - thiếu: Giao tiếp',
 ]}/>);
 expect(screen.getAllByRole('heading',{level:3}).map(n=>n.textContent)).toEqual(['Kỹ năng chuyên môn','Kinh nghiệm','Kỹ năng mềm']);
 const technical=screen.getByRole('heading',{name:'Kỹ năng chuyên môn'}).parentElement!;
 expect(within(technical).getByText('Cloud Computing')).toBeInTheDocument();
 expect(within(technical).getByText('PostgreSQL')).toBeInTheDocument();
 expect(within(technical).getByText('Thiếu')).toBeInTheDocument();
 expect(within(technical).getByText('Chỉ có kỹ năng liên quan')).toBeInTheDocument();
});
