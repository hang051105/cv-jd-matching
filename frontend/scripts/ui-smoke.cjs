// Visual smoke test against a local build with synthetic API fixtures only.
// CVJD_PLAYWRIGHT_PATH and CVJD_BROWSER_PATH can point to existing installations.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.CVJD_PLAYWRIGHT_PATH||'playwright');
const ts=require('../node_modules/typescript');
const fixtures={};
const source=ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src/test/fixtures.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
new Function('exports',source)(fixtures);
const base=process.env.CVJD_PREVIEW_URL||'http://127.0.0.1:5174';
const output=path.join(__dirname,'../../artifacts/ui-redesign');fs.mkdirSync(output,{recursive:true});
const companies=[{id:'co1',name:'Công ty Công nghệ An Bình',company_code:'12345678',registration_status:'APPROVED',contact_name:'Nguyễn Thu Hà',contact_email:'ha@example.test',contact_phone:'0901234567',created_at:'2026-09-28T00:00:00Z'},{id:'co2',name:'Minh Việt Software',registration_status:'PENDING',contact_name:'Trần Minh',contact_email:'minh@example.test',created_at:'2026-10-02T00:00:00Z'}];
const jobs=[{...fixtures.job,id:'job1',company_id:'co1',company_name:companies[0].name,job_code:'JD-001',title:'Senior Fullstack Developer'},{...fixtures.job,id:'job2',company_id:'co2',company_name:companies[1].name,job_code:'JD-002',title:'Business Analyst',status:'CLOSED',active_version_id:null}];
const candidates=[{id:'candidate1',full_name:'Nguyễn Minh Anh',email:'anh@example.test',phone:'0907654321',created_at:'2026-10-01T00:00:00Z'},{id:'candidate2',full_name:'Trần Hoàng Nam',email:'nam@example.test',phone:'0912345678',created_at:'2026-09-29T00:00:00Z'}];
const applications=[{id:'app1',candidate_id:'candidate1',job_id:'job1',current_submission_id:'sub1',recruitment_status:'VIEWED',created_at:'2026-10-02T00:00:00Z'},{id:'app2',candidate_id:'candidate2',job_id:'job1',recruitment_status:'NEW',created_at:'2026-10-01T00:00:00Z'}];
const resources={companies,jobs,candidates,applications,recruiters:[]};
const jd={...fixtures.version,mentions:[],requirement_atoms:[],requirement_clauses:[]};
function clause(category,terms,operator='ALL_OF',requiredness='REQUIRED'){
 const id='clause-'+jd.requirement_clauses.length;
 const kinds={technical:'TECHNICAL_SKILL',soft_skill:'SOFT_SKILL',experience:'ROLE',education:'DEGREE',language:'LANGUAGE',certification:'CERTIFICATION'};
 const leaves=terms.map((name,i)=>{const mid=id+'m'+i,aid=id+'a'+i;const evidence={...fixtures.evidence,text:terms.join(', ')};
 jd.mentions.push({id:mid,entity_type:kinds[category],surface:name,canonical_name:name,concept_id:name,normalization_method:'EXACT',evidence});
 jd.requirement_atoms.push({id:aid,category,mention_ids:[mid],qualifier:'NORMAL',numeric_constraint:null,experience_constraint:null,evidence:[evidence]});
 return {type:'ATOM',atom_id:aid,children:[],source_text:null};});
 jd.requirement_clauses.push({id,requiredness,importance:'NORMAL',expression:operator==='ATOM'?leaves[0]:{type:operator,atom_id:null,children:leaves,source_text:terms.join(', ')},evidence:[{...fixtures.evidence,text:terms.join(', ')}]});
}
clause('technical',['System Design','Database Design','Design Patterns']);
clause('technical',['Angular'],'ATOM');
clause('technical',['Oracle Database','Microsoft SQL Server','PostgreSQL'],'ANY_OF');
clause('technical',['Docker','Containerization','Windows','Linux']);
const nested=jd.requirement_clauses.at(-1).expression;
nested.children=[{type:'ANY_OF',atom_id:null,children:nested.children.slice(0,2),source_text:null},...nested.children.slice(2)];
clause('technical',['Đọc hiểu và làm việc được với công nghệ khác ngoài công nghệ sở trường; đối chiếu với yêu cầu dự án cụ thể.'],'ATOM','PREFERRED');
clause('soft_skill',['Giao tiếp','Làm việc độc lập','Giải quyết vấn đề']);
clause('education',['Đại học'],'ATOM');clause('language',['Tiếng Anh'],'ATOM');clause('certification',['AWS Certified Developer'],'ATOM','PREFERRED');
const categoryLabels=['technical','experience','education','soft_skill','language','certification'];
const matching={...fixtures.matching,final_score:43.86,explanation_snapshot:null,gaps:['Kỹ năng chuyên môn: Docker, System Design'],scoring_snapshot:{...fixtures.matching.scoring_snapshot,final_score:43.86,category_scores:categoryLabels.map((category,i)=>({category,score:i===5?null:[.85,.7,.9,.65,.8][i],effective_weight:[.35,.3,.15,.1,.05,0][i]}))}};
const cv={mentions:jd.mentions.map(m=>({...m,assertion:'USED'})),employments:[{id:'e1',position_raw:'Fullstack Developer',company:'An Bình Technology',start_date:{raw:'01/2022'},end_date:{raw:'09/2026'},evidence:[fixtures.evidence]}],educations:[{id:'ed1',school:'Đại học Công nghệ',degree_mention_id:jd.mentions.find(m=>m.entity_type==='DEGREE').id,evidence:[fixtures.evidence]}],certifications:[],languages:[]};
const detail={candidate_profile:{full_name:candidates[0].full_name,email:candidates[0].email,phone:candidates[0].phone,address:'Hà Nội'},current_submission:{version_number:2,processing_status:'PROCESSED',submitted_at:'2026-10-02T00:00:00Z',receipt_code:'HS-2026-0102'},recruitment_status:'VIEWED',matching,cv_extraction:cv,diagnostics:[]};
const screens=[['landing','/'],['dashboard','/admin'],['companies','/admin/companies'],['jobs','/admin/jobs'],['candidates','/admin/candidates'],['applications','/admin/applications'],['builder','/jobs/job1/versions/1'],['candidate-result','/jobs/job1/applications/app1']];
(async()=>{
 const browser=await chromium.launch({headless:true,...(process.env.CVJD_BROWSER_PATH?{executablePath:process.env.CVJD_BROWSER_PATH}:{})});
 const page=await browser.newPage();let role='ADMIN';const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>sessionStorage.setItem('cvjd.accessToken','synthetic-ui-preview'));
 await page.route('**/api/**',async route=>{
  const url=new URL(route.request().url()),p=url.pathname.replace(/^\/api/,'');let body;
  if(p==='/auth/me')body={...fixtures.user,role,name:role==='ADMIN'?'Quản trị viên':'Nguyễn Thu Hà'};
  else if(p==='/admin/dashboard')body={totals:{companies:2,jobs:2,open_jobs:1,recruiters:3,pending_recruiters:1},companies:companies.map((c,i)=>({company_id:c.id,company_name:c.name,company_code:c.company_code||null,registration_status:c.registration_status,jobs:i?0:2,open_jobs:i?0:1,recruiters:i?0:3,pending_recruiters:0}))};
  else if(p.startsWith('/admin/'))body=resources[p.split('/')[2]]||[];
  else if(p.includes('/versions/'))body={...jd,status:p.endsWith('/2')?'PUBLISHED':'NEEDS_REVIEW'};
  else if(p.includes('/applications/'))body=detail;
  else if(p==='/jobs')body=jobs;
  else throw new Error('Unexpected preview API route: '+p);
  await route.fulfill({json:body});
 });
 const checks=[];
 for(const [size,width,height] of [['desktop',1440,1000],['tablet',768,1024],['mobile',390,844]]){
  await page.setViewportSize({width,height});
  for(const [name,url] of screens){
   role=url.startsWith('/admin')?'ADMIN':'RECRUITER';await page.goto(base+url);await page.locator('main h1').waitFor();
   await page.getByText('Đang tải dữ liệu…',{exact:true}).waitFor({state:'hidden'});
   const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1);
   assert.equal(overflow,false,`${name}/${size}: document overflow`);
   if(name==='candidate-result'){
    const fits=await page.locator('.score-donut').evaluate(node=>{const inner=node.querySelector('span').getBoundingClientRect(),number=node.querySelector('strong').getBoundingClientRect();return number.left>=inner.left&&number.right<=inner.right;});
    assert.equal(fits,true,`score text exceeds circle on ${size}`);
   }
   await page.screenshot({path:path.join(output,`${name}-${size}.png`),fullPage:true});
   checks.push(`${name}/${size}`);
  }
 }
 role='ADMIN';await page.goto(base+'/admin/applications');await page.getByRole('button',{name:'Chi tiết',exact:true}).first().click();await page.getByRole('dialog').waitFor();
 assert.equal(await page.getByRole('link',{name:'Công ty · Công ty Công nghệ An Bình'}).count(),1);
 await page.getByRole('button',{name:'Đóng',exact:true}).click();
 role='RECRUITER';await page.goto(base+'/jobs/job1/versions/1');await page.getByRole('button',{name:'Thêm điều kiện'}).first().click();
 await page.getByRole('button',{name:'+ Kết hợp điều kiện',exact:true}).waitFor();
 await page.goto(base+'/jobs/job1/versions/2');await page.locator('.requirement-clause-card').first().waitFor();
 assert.equal(await page.getByRole('button',{name:'Thêm điều kiện'}).count(),0);
 const enabled=await page.locator('.compact-requirements select:not(:disabled)').count();assert.equal(enabled,0);
 assert.deepEqual(errors,[]);
 await browser.close();console.log(JSON.stringify({responsiveChecks:checks.length,flows:3,pageErrors:errors,output},null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
