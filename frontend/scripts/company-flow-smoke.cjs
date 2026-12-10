// Isolated browser validation: all API responses are synthetic; no real registration or email is sent.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.CVJD_PLAYWRIGHT_PATH||'playwright');
const ts=require('../node_modules/typescript');
const fixtures={};new Function('exports',ts.transpileModule(fs.readFileSync(path.join(__dirname,'../src/test/fixtures.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText)(fixtures);
const base=process.env.CVJD_PREVIEW_URL||'http://127.0.0.1:5174';
const output=path.join(__dirname,'../../artifacts/company-registration');fs.mkdirSync(output,{recursive:true});
const company={id:'0123456789abcdef01234567',name:'Công ty Công nghệ An Bình',tax_number:'0012345678',address:'123 Nguyễn Trãi, Hà Nội',industry:'Công nghệ và dịch vụ phần mềm',website:'https://anbinh.example.test',company_size:'51-200',contact_name:'Nguyễn Thu Hà',contact_position:'HR Manager',contact_email:'ha@example.test',contact_phone:'0901234567',registration_note:'Tuyển dụng kỹ sư phần mềm cho đội ngũ phát triển sản phẩm.',registration_status:'PENDING',company_code:null,created_at:'2026-10-03T00:00:00Z'};
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.CVJD_BROWSER_PATH});
 try{
  const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>sessionStorage.setItem('cvjd.accessToken','synthetic-company-preview'));
  await page.route('**/api/**',async route=>{
   const p=new URL(route.request().url()).pathname.replace(/^\/api/,'');let body;
   if(p==='/auth/me')body={...fixtures.user,role:'ADMIN'};
   else if(p.endsWith('/approve')){company.registration_status='APPROVED';company.company_code='48273165';body=company;}
   else if(p==='/admin/companies')body=[company];
   else if(p.startsWith('/admin/'))body=[];
   else if(p==='/public/company-registrations/status')body={status:'APPROVED',company_code:'48273165'};
   else throw new Error('Unexpected synthetic route: '+p);
   await route.fulfill({json:body});
  });
  let checks=0;
  async function snapshot(name){assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false,name+' overflow');await page.screenshot({path:path.join(output,name+'.png'),fullPage:true});checks++;}
  for(const [size,width,height] of [['desktop',1440,1000],['tablet',768,1024],['mobile',390,844]]){
   await page.setViewportSize({width,height});await page.goto(base+'/company-registration');await page.getByRole('button',{name:'Gửi yêu cầu đăng ký'}).waitFor();
   assert.equal(await page.getByLabel('Địa chỉ công ty',{exact:true}).getAttribute('required'),'');
   assert.equal(await page.locator('select[name=company_size] option').count(),7);
   await snapshot('registration-'+size);
   await page.goto(base+'/admin/companies');await page.getByRole('button',{name:'Xem chi tiết '+company.name}).click();await page.getByRole('dialog').waitFor();await snapshot('company-detail-'+size);await page.getByRole('button',{name:'Đóng',exact:true}).click();
   if(!company.company_code){await page.getByRole('button',{name:'Duyệt công ty'}).click();await page.getByRole('button',{name:'Xác nhận thao tác'}).click();}
   else {company.company_code=null;company.registration_status='PENDING';await page.reload();await page.getByRole('button',{name:'Duyệt công ty'}).click();await page.getByRole('button',{name:'Xác nhận thao tác'}).click();}
   const modal=page.getByRole('dialog',{name:'Đã phê duyệt công ty'});await modal.waitFor();assert.equal(await modal.getByText('48273165',{exact:true}).count(),1);
   const email=modal.getByRole('link',{name:'Gửi email cho '+company.name});assert.equal(await email.getAttribute('title'),'Gửi email phê duyệt');
   const uri=new URL(await email.getAttribute('href'));assert.ok(uri.searchParams.get('body').includes(base+'/register'));assert.ok(!uri.searchParams.get('body').includes(company.id));assert.equal(await page.locator('a[href^="sms:"]').count(),0);
   await snapshot('approval-success-'+size);await page.getByRole('button',{name:'Đóng',exact:true}).click();
   await page.goto(base+'/company-registration#'+'a'.repeat(43));await page.getByText('48273165',{exact:true}).waitFor();await snapshot('approved-receipt-'+size);
  }
  assert.deepEqual(errors,[]);console.log(JSON.stringify({responsiveChecks:checks,flows:4,pageErrors:errors,output},null,2));
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
