import {render,screen} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import {api} from '../api/services';
import {PublicSubmissionStatus} from '../pages/PublicSubmissionStatus';

it('tells the applicant to resubmit while keeping the receipt, without a low fit score',async()=>{
 vi.spyOn(api,'tracking').mockResolvedValue({receipt:'HS-TEST',status:'NEEDS_RESUBMISSION',message:'Hồ sơ đã được giữ lại. Vui lòng nộp lại PDF rõ nét bằng mã riêng.'});
 render(<PublicSubmissionStatus/>);
 expect(await screen.findByText('Cần nộp lại CV — chưa xếp hạng')).toBeInTheDocument();
 expect(screen.getByText('HS-TEST')).toBeInTheDocument();
 expect(screen.getByText(/Hồ sơ đã được giữ lại/)).toBeInTheDocument();
 expect(screen.queryByText(/Điểm phù hợp/)).not.toBeInTheDocument();
});
