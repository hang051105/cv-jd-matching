import {it,expect} from 'vitest';
import {buildInterviewQuestions,OPENING_QUESTION,type QuestionItem} from '../lib/interviewQuestions';
const item=(name:string,kind:QuestionItem['kind']='RELATED',category='technical',required=true):QuestionItem=>({name,kind,category,required});

it('starts with the opening question and caps the list at five',()=>{
  const items=['A','B','C','D','E','F','G','H','I','J','K','L','M','N','O','P','Q','R','S','T','U'].map(n=>item(n));
  const out=buildInterviewQuestions(items);
  expect(out).toHaveLength(5);
  expect(out[0]).toBe(OPENING_QUESTION);
});
it('groups at most four requirements per question and lists the rest in the next question',()=>{
  const out=buildInterviewQuestions(['component','props','state','hooks','HTTP'].map(n=>item(n)));
  expect(out[1]).toBe('CV chưa nêu rõ component, props, state, hooks. Bạn đã trực tiếp làm việc với các nội dung này chưa, trong dự án nào và ở mức độ nào?');
  expect(out[2]).toContain('CV chưa nêu rõ HTTP.');
});
it('asks each requirement once even when backend and gaps repeat it',()=>{
  const out=buildInterviewQuestions([item('REST API','STATED_NOT_USED'),item('REST API','STATED_NOT_USED'),item('rest api','UNCERTAIN')]);
  expect(out.filter(q=>/REST API/i.test(q))).toHaveLength(1);
  expect(out[1]).toMatch(/làm rõ kinh nghiệm hoặc minh chứng liên quan đến rest api/i);
});
it('orders required before preferred and missing before stated-but-unused',()=>{
  const out=buildInterviewQuestions([item('Docker','MISSING','technical',false),item('HTML','STATED_NOT_USED'),item('React','MISSING')]);
  expect(out[1]).toContain('Vị trí này cần React.');
  expect(out[2]).toContain('đã sử dụng HTML');
  expect(out[3]).toContain('Vị trí này cần Docker.');
});
it('uses category specific wording for soft skills, experience, learning and other requirements',()=>{
  const out=buildInterviewQuestions([item('làm việc nhóm','RELATED','soft_skill'),item('tự học','MISSING','soft_skill'),item('2 năm · Frontend','MISSING','experience'),item('IELTS 6.5','MISSING','language'),item('Kubernetes','LEARNING')],[],10);
  expect(out).toContain('Hãy kể một tình huống cụ thể cho thấy bạn có tự học, làm việc nhóm: bối cảnh, bạn đã làm gì và kết quả ra sao.');
  expect(out).toContain('Hãy mô tả kinh nghiệm làm việc liên quan đến 2 năm · Frontend mà CV chưa thể hiện rõ.');
  expect(out).toContain('Vị trí này có yêu cầu về ngoại ngữ: IELTS 6.5. Bạn có thể bổ sung thông tin hoặc minh chứng liên quan không?');
  expect(out).toContain('Bạn đang học Kubernetes qua hoạt động nào và đã thực hành được những gì?');
});
it('quotes long requirement sentences in a question of their own',()=>{
  const sentence='Có kinh nghiệm xây dựng và vận hành hệ thống thanh toán trực tuyến quy mô lớn';
  expect(buildInterviewQuestions([item(sentence,'MISSING','other')])[1]).toBe(`JD yêu cầu: “${sentence}”. Bạn có thể chia sẻ kinh nghiệm hoặc minh chứng liên quan không?`);
});
it('falls back to general questions when no requirement needs clarifying',()=>{
  expect(buildInterviewQuestions([],['Câu chung 1','Câu chung 2'])).toEqual([OPENING_QUESTION,'Câu chung 1','Câu chung 2']);
  expect(buildInterviewQuestions([])).toEqual([OPENING_QUESTION]);
});
it('keeps soft skills to one lower-cased question so technical gaps still fit in five',()=>{
  const soft=['Làm việc nhóm','Tư duy logic','Giao tiếp','Chủ động học hỏi','đặt câu hỏi','IELTS'].map(n=>item(n,'MISSING','soft_skill'));
  const out=buildInterviewQuestions([...soft,item('LLM','RELATED'),item('RAG','MISSING','technical',false)]);
  expect(out.filter(q=>q.startsWith('Hãy kể một tình huống'))).toHaveLength(1);
  expect(out).toContain('Hãy kể một tình huống cụ thể cho thấy bạn có làm việc nhóm, tư duy logic, giao tiếp, chủ động học hỏi: bối cảnh, bạn đã làm gì và kết quả ra sao.');
  expect(out.some(q=>q.includes('LLM'))).toBe(true);
  expect(out.some(q=>q.includes('RAG'))).toBe(true);
});
it('never joins alternatives with "và"',()=>{
  const out=buildInterviewQuestions([item('Cao đẳng','MISSING','education'),item('Đại học','MISSING','education'),item('HTML','STATED_NOT_USED'),item('CSS','STATED_NOT_USED')]);
  expect(out).toContain('Vị trí này có yêu cầu về học vấn: Cao đẳng, Đại học. Bạn có thể bổ sung thông tin hoặc minh chứng liên quan không?');
  expect(out).toContain('Bạn có thể mô tả tình huống thực tế đã sử dụng HTML, CSS, kèm phần việc bạn trực tiếp thực hiện không?');
});
it('separates requirements with semicolons when a requirement name contains a comma',()=>{
  const out=buildInterviewQuestions([item('giao tiếp','MISSING','soft_skill'),item('identify trends, risks, opportunities, and business impacts','MISSING','soft_skill'),item('stakeholder management','MISSING','soft_skill')]);
  expect(out[1]).toBe('Hãy kể một tình huống cụ thể cho thấy bạn có giao tiếp; identify trends, risks, opportunities, and business impacts; stakeholder management: bối cảnh, bạn đã làm gì và kết quả ra sao.');
  expect(buildInterviewQuestions([item('SQL'),item('Python')])[1]).toContain('CV chưa nêu rõ SQL, Python.');
});
