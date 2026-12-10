const {chromium}=require(process.env.CVJD_PLAYWRIGHT_PATH);
const fs=require('fs');const path=require('path');
const job={title:'Business Analyst - AI & Automation',slug:'demo',company_name:'An Bình Technology',description:'Nội dung JD gốc được giữ nguyên.',metadata:[{label:'Kinh nghiệm',value:'Từ 2 năm · Business Analyst'}],sections:[
 {kind:'overview',items:[{text:'Tham gia xây dựng các giải pháp AI và tự động hóa để tối ưu quy trình vận hành doanh nghiệp.'}]},
 {kind:'description',items:Array.from({length:8},(_,i)=>({text:['Khảo sát, phân tích nhu cầu và quy trình làm việc của các bộ phận.','Thiết kế công cụ và workflow AI phục vụ công việc thực tế.','Xây dựng giải pháp tự động hóa và kết nối dữ liệu.','Kết nối Google Sheets, Excel và các hệ thống nội bộ.','Kiểm thử, tối ưu và đưa công cụ vào sử dụng.','Phối hợp với đội ngũ kỹ thuật để triển khai giải pháp.','Đánh giá hiệu quả và cải tiến liên tục.','Hướng dẫn người dùng sử dụng công cụ.'][i]}))},
 {kind:'requirements',items:[{text:'Có kinh nghiệm phân tích nghiệp vụ và giao tiếp với các bên liên quan.',requiredness:'REQUIRED'},{text:'Tư duy logic, làm việc độc lập và giải quyết vấn đề tốt.',requiredness:'REQUIRED'},{text:'Đã sử dụng ChatGPT, Claude, n8n hoặc các công cụ tự động hóa tương đương.',requiredness:'PREFERRED'}]},
 {kind:'benefits',items:[{text:'Được chủ động nghiên cứu và thử nghiệm giải pháp mới.'},{text:'Bảo hiểm và chế độ nghỉ phép theo chính sách công ty.'}]},
 {kind:'information',items:[{text:'Địa điểm: Cầu Giấy, Hà Nội'},{text:'Thời gian làm việc: Thứ 2 - Thứ 6, 08:00 - 17:30'}]}
]};
(async()=>{const browser=await chromium.launch({headless:true,executablePath:process.env.CVJD_BROWSER_PATH});const page=await browser.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/**',async route=>{const url=new URL(route.request().url());if(url.pathname.endsWith('/public/jobs/demo'))return route.fulfill({json:job});if(url.pathname.endsWith('/apply'))return route.fulfill({status:202,json:{status:'SUBMITTED',receipt:'HS-DEMO'}});return route.fulfill({status:401,json:{detail:'unauthenticated'}});});
 const out=path.resolve('../artifacts/public-job');fs.mkdirSync(out,{recursive:true});
 for(const [name,width,height] of [['desktop',1440,1000],['tablet',768,1024],['mobile',390,844]]){
  await page.setViewportSize({width,height});await page.goto('http://127.0.0.1:5173/apply/demo');await page.getByRole('heading',{name:job.title}).waitFor();
  if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1))throw Error('Horizontal overflow '+name);
  await page.screenshot({path:path.join(out,name+'.png'),fullPage:true});
  await page.getByRole('button',{name:'Xem thêm (2)'}).click();if(!await page.getByText('Hướng dẫn người dùng sử dụng công cụ.').isVisible())throw Error('Expansion failed');
 }
 await page.getByRole('button',{name:'Ứng tuyển ngay'}).last().click();
 await page.getByLabel('Họ tên',{exact:true}).fill('Ứng viên');await page.getByLabel('Email',{exact:true}).fill('candidate@example.test');await page.getByLabel('Số điện thoại',{exact:true}).fill('0901234567');await page.getByLabel('Địa chỉ',{exact:true}).fill('Hà Nội');
 await page.getByLabel('File CV (PDF)',{exact:true}).setInputFiles({name:'cv.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF demo')});await page.getByRole('button',{name:'Xóa tệp'}).click();
 await page.getByLabel('File CV (PDF)',{exact:true}).setInputFiles({name:'cv.pdf',mimeType:'application/pdf',buffer:Buffer.from('%PDF demo')});await page.getByRole('button',{name:'Gửi hồ sơ'}).click();await page.getByText('HS-DEMO',{exact:true}).waitFor();
 if(errors.length)throw Error(errors.join('\n'));console.log('PASS: 3 responsive sizes, section expansion, file remove/reselect, multipart submission and receipt.');await browser.close();
})().catch(e=>{console.error(e);process.exit(1);});
