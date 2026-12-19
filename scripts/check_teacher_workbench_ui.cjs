const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],posts=[];
 const root=path.resolve(__dirname,'..');let activeJob=null,evidenceReads=0;
 const review={question_id:4,number:4,kind:'grammar',answer:'why',context:'This is probably (4) ____ Western societies are here.',transcript:'',machine_text:'',score:0,points:1,confirmed:false,teacher_edited:false,graded:true,uncertain:true,regions:[{page_id:1,box:[100,50,400,130],block_ids:[1]}],diff:[],auto_result:{source:'no_valid_answer',transcript:'',reason:'缺失作答',uncertain:true}};
 const sub={id:1,task_id:1,task_name:'省时验收',student_code:'001',identity:{name:'张同学',student_code:'001',assignment_id:1,class_name:'测试班'},is_final:true,status:'confirmed',grading_state:'final',score:0,total_points:1,question_count:1,confirmed_count:0,pages:[{id:1,width:640,height:240,url:'/photo.png',status:'done',display_rotation:270,blocks:[{id:1,text:'(4)',box:[100,50,400,130],approximate:true}]}],reviews:[review]};
 const assignment={id:1,class_id:1,class_name:'测试班',task_id:1,task_name:'省时验收',students:[{id:1,student_id:1,name:'张同学',student_code:'001',submission_id:1,state:'completed',uncertain_count:1,question_count:1}],counts:{expected:1,submitted:1,completed:1,attention_submissions:1,uncertain_questions:1},total_points:1};
 const attention={summary:{identity_photos:0,failed_submissions:0,ungraded_submissions:0,uncertain_questions:1,uncertain_submissions:1,attention_count:1},items:[{id:'question:1:4',kind:'question',student_name:'张同学',student_code:'001',submission_id:1,question_id:4,number:4,reason:'缺失作答'}]};
 const sub2=structuredClone(sub);sub2.id=2;sub2.identity.name='李同学';
 attention.items.push({...attention.items[0],id:'question:2:4',submission_id:2,student_name:'李同学'});
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;
  if(u.hostname!=='teacher.test')return route.abort();
  let data;
  if(p.startsWith('/api/')){
   if(req.method()!=='GET')posts.push({p,body:req.postDataJSON()});
   if(p==='/api/assignments/1')data=assignment;
   else if(p.endsWith('/attention'))data=attention;
   else if(p==='/api/assignments/1/photos')data={photos:[{id:1,url:'/photo.png',status:'confirmed',submission_id:1,evidence_loaded:false,identity_source:'machine',match_details:{method:'exact'}}],summary:{matched:1,pending:0}};
   else if(p==='/api/batch-photos/1'){evidenceReads++;data={id:1,identified_text:'long OCR saved text',evidence_loaded:true};}
   else if(p.endsWith('/grading-jobs')){if(req.method()==='POST')activeJob={id:1,state:'running',stage:'identifying',completed:0,total:1,message:'后台处理中'};data={job:activeJob};}
   else if(p==='/api/submissions/1')data=sub;
   else if(p==='/api/submissions/2')data=sub2;
   else if(p==='/api/submissions/1/reviews/4') {await new Promise(r=>setTimeout(r,300));Object.assign(sub.reviews[0],req.postDataJSON(),{uncertain:false,teacher_edited:true});attention.items=attention.items.filter(i=>i.submission_id!==1);data=sub;}
   else if(p.endsWith('/auto-grade')){data=sub;}
   else if(p.endsWith('/preview'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="240" height="640"/>'});
   else return route.fulfill({status:404,json:{error:'unexpected '+p}});
   return route.fulfill({json:data});
  }
  if(p==='/photo.png')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  const html=require('./render_index.cjs')();
  return route.fulfill({contentType:'text/html',body:html});
 });
 try{
  await page.goto('http://teacher.test/assignments/1');
  await page.locator('.recognition-table').waitFor();
  assert.equal(await page.locator('#class-assignment-filter').count(),0,'One status filter is sufficient');
  assert.equal(await page.locator('#assignment-recognition-filter').count(),1);
  assert.equal(await page.locator('#assignment-photo-archive').count(),0,'Grades precede the separate photo archive');
  await page.locator('.workspace-nav a[href*="tab=upload"]').click();
  await page.locator('#assignment-photo-archive').waitFor({state:'attached'});
  assert.equal(await page.locator('#assignment-photo-archive').evaluate(e=>e.open),false);
  assert.equal(await page.locator('#batch-photo-queue').count(),1);

  assert.equal(evidenceReads,0,'Initial list does not read OCR text');
  await page.locator('#assignment-photo-archive>summary').click();
  await page.route('**/api/batch-photos/1',route=>route.fulfill({status:503,json:{error:'测试读取失败'}}),{times:1});
  const evidence=page.locator('.batch-photo details');
  await evidence.locator('summary').click();
  await page.waitForFunction(()=>document.querySelector('.batch-text')?.textContent.includes('收起后可重试'));
  await evidence.locator('summary').click();await evidence.locator('summary').click();
  await page.waitForFunction(()=>document.querySelector('.batch-text')?.textContent==='long OCR saved text');
  await evidence.locator('summary').click();await evidence.locator('summary').click();
  assert.equal(evidenceReads,1,'Saved text is fetched only once after successful read');
  assert.equal(posts.length,0,'Reading and retrying saved text never calls OCR');
  await page.locator('.workspace-nav a[href*="tab=attention"]').click();
  await page.locator('#attention-results .attention-item').first().waitFor();
  assert.match(await page.locator('#attention-results').innerText(),/缺失作答/);
  await page.locator('#attention-results a[data-nav]').first().click();
  await page.locator('.review-card.active').waitFor();
  assert.equal(await page.evaluate(()=>state.activeQuestion),4,'Main action opens the first exception directly');
  await page.goto('http://teacher.test/assignments/1?tab=upload');
  await page.locator('.more-operations summary').first().click();
  await page.locator('[data-class-action=batch-identify-all]').click();await page.waitForFunction(()=>!state.busy);
  assert.equal(posts.filter(p=>p.p.endsWith('/grading-jobs')).length,1);
  assert.match(await page.locator('#batch-job-status').innerText(),/离开|后台/);
  await page.reload();await page.locator('.workspace-nav a[href*="tab=attention"]').click();await page.locator('#attention-results .attention-item').first().waitFor();
  assert.equal(posts.length,1,'Reload only reads persisted job');
  await page.locator('#attention-results a[data-nav]').first().click();
  await page.locator('.review-card.active').waitFor();
  assert.equal(await page.evaluate(()=>state.activeQuestion),4,'Exception deep-link opens the question');
  assert.equal(await page.locator('#photo-stage img').getAttribute('src'),'/api/pages/1/preview?rotation=270');
  const geometry=await page.evaluate(()=>{const p=state.submission.pages[0],b=[100,50,400,130];const shown=displayBox(b,p);return {shown,original:originalBox(shown,p)}});
  assert.deepEqual(geometry.shown,[110,100,190,400]);assert.deepEqual(geometry.original,[100,50,400,130]);
  await page.locator('[data-action=rotate-photo]').first().click();
  assert(await page.locator('#photo-stage img').getAttribute('src'));
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await page.locator('.review-details summary').click();
  await page.locator('[data-field=transcript]').fill('why');
  await page.locator('[data-field=transcript]').press('n');
  assert.equal(await page.evaluate(()=>state.activeQuestion),4,'Typing never triggers navigation');
  await page.locator('[data-field=transcript]').fill('why');
  await page.locator('[data-action=save-next-attention]').click();
  await page.waitForFunction(()=>document.querySelector('[data-field=transcript]')?.disabled===true);
  await page.locator('#review-order').selectOption('number');
  assert(await page.locator('[data-field=transcript]').isDisabled(),'Sorting cannot bypass save lock');
  await page.waitForURL(url=>url.pathname==='/submissions/2'&&url.searchParams.get('question')==='4'&&url.searchParams.get('attention')==='1');
  await page.locator('.review-card.active').waitFor();
  assert.equal(await page.evaluate(()=>state.submission.identity.name),'李同学','Save navigates across students');
  activeJob={...activeJob,state:'interrupted'};
  await page.goto('http://teacher.test/assignments/1?tab=upload');
  await page.waitForFunction(()=>document.querySelector('[data-class-action=batch-start]')?.textContent.includes('继续'));
  assert(await page.locator('#batch-photo-input').isDisabled(),'Resume snapshot before new uploads');
  assert(await page.locator('[data-workspace-upload]').isDisabled());
  activeJob={...activeJob,state:'done',stage:'grading',completed:0,total:0};
  attention.items=[];
  await page.goto('http://teacher.test/assignments/1?tab=upload');
  await page.waitForFunction(()=>document.querySelector('#batch-job-status')?.textContent.includes('没有新增'));
  assert(!/0\s*\/\s*0/.test(await page.locator('#batch-job-status').innerText()),'An empty completed batch never suggests class progress is 0/0');
  assert.equal(await page.locator('.workspace-nav a[href*="tab=grades"]').innerText(),'成绩');
  await page.locator('.workspace-nav a[href*="tab=grades"]').click();await page.locator('#assignment-students').waitFor();assert.equal(await page.locator('#batch-photo-input').count(),0);
  assert.deepEqual(errors,[]);
  console.log('PASS: grades first, collapsed archive, lazy evidence/retry without OCR, direct exception action, clear batch progress, GET-only reload, coordinate mapping, mobile.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
