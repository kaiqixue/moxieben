// Synthetic file saves and job responses. No real students, DB, or cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 let pages=[],job=null,reads=0,jobReads=0,postNames=[],layouts=[],autoFlags=[],starts=0,rejectNames=[],failReads=0,failFinalReads=0,failStarts=0,acceptThenFail=false,ambiguousName='';
 const originalReview={question_id:1,number:1,kind:'word',answer:'receive',transcript:'receive',machine_text:'recieve',score:1,points:1,confirmed:true,teacher_edited:true,graded:true,uncertain:false,matched:true,regions:[{page_id:10,box:[10,10,150,50],block_ids:[]}],diff:[],reason:'已有教师核对'};
 const dto=()=>({id:1,task_id:1,task_name:'追加照片验收',student_code:'001',score:1,total_points:1,confirmed_count:1,question_count:1,
  is_final:job?.state==='done'||(!postNames.length&&!job),status:job?.state==='done'||!postNames.length?'confirmed':'pending',grading_state:job?.state==='done'?'final':job?.state==='failed'?'failed':job?'running':'idle',processing_job:job?.state==='failed'?null:job,
  pages,reviews:[originalReview]});
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.hostname!=='pages.test')return route.abort();let data;
  if(p==='/api/submissions/1'){
   reads++;if(postNames.length&&failReads-- >0)return route.fulfill({status:503,json:{error:'模拟答卷读取失败'}});
   if(job&&failFinalReads-- >0)return route.fulfill({status:503,json:{error:'模拟受理后详情读取失败'}});data=dto();
  }else if(p==='/api/submissions/1/pages'){
   const body=req.postDataBuffer().toString('latin1'),name=/filename="([^"]+)"/.exec(body)?.[1];postNames.push(name);
   layouts.push(/name="answer_layout"\r\n\r\n([^\r]+)/.exec(body)?.[1]);autoFlags.push(/name="auto_grade"\r\n\r\ntrue/.test(body));
   if(rejectNames.includes(name))return route.fulfill({status:400,json:{error:'模拟无效图片'}});
   data={id:10+pages.length,url:'/photo.svg',width:640,height:240,status:'uploaded',blocks:[],answer_layout:layouts.at(-1)};pages.push(data);
   if(name===ambiguousName)return route.fulfill({status:503,json:{error:'模拟文件已保存但响应丢失'}});
  }else if(p==='/api/submissions/1/grading-jobs'&&req.method()==='POST'){
   starts++;if(failStarts-- >0)return route.fulfill({status:503,json:{error:'模拟后台受理失败'}});
   job={id:1,state:'queued',stage:'grading',completed:0,total:1,message:'已交给后台'};
   if(acceptThenFail){acceptThenFail=false;return route.fulfill({status:503,json:{error:'模拟后台已受理但响应丢失'}})}data={job};
  }else if(p==='/api/grading-jobs/1'){jobReads++;data={job};}
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const stop=()=>page.evaluate(()=>clearTimeout(gradingPollTimer));
 const setup=async()=>{
  await page.goto('http://pages.test/tasks/new');await page.locator('#new-task-form').waitFor();
  pages=[{id:10,url:'/photo.svg',width:640,height:240,status:'done',blocks:[]}];job=null;reads=0;jobReads=0;postNames=[];layouts=[];autoFlags=[];starts=0;rejectNames=[];failReads=0;failFinalReads=0;failStarts=0;acceptThenFail=false;ambiguousName='';
  await page.goto('http://pages.test/submissions/1');await page.locator('[data-action=toggle-evidence]').click();await page.locator('#page-upload').waitFor();
 };
 const upload=async names=>{await page.locator('#page-upload').setInputFiles(names.map(name=>({name,mimeType:'image/png',buffer:Buffer.from('synthetic '+name)})));await page.waitForFunction(()=>!state.busy)};
 const status=()=>page.locator('#page-upload-status').innerText();
 try{
  await setup();failReads=1;await upload(['one.png','two.png','three.png']);await stop();
  assert.equal(postNames.length,3,'A detail-list read failure cannot abort saving subsequent pages');assert.equal(pages.length,4);
  assert.match(await status(),/3/);assert.match(await status(),/已保存/);assert.match(await status(),/未确认|未完成|暂时/);
  await page.locator('[data-action=auto-grade]').click();await page.waitForFunction(()=>!state.busy);await stop();assert.equal(postNames.length,3);assert.equal(starts,1);

  await setup();const initial=reads;await page.locator('#page-answer-layout').selectOption('separate');
  const ten=Array.from({length:10},(_,i)=>`page-${i+1}.png`);await upload(ten);await stop();
  assert.deepEqual(postNames,ten);assert.equal(starts,1);assert.equal(reads-initial,2,'Read the full submission only before/after one background submission, never per page');
  assert.deepEqual(layouts,ten.map(()=>'separate'));assert(autoFlags.every(v=>!v),'File saving never independently enqueues a second task');
  assert.equal(await page.locator('#page-upload').isDisabled(),true);assert.equal(await page.locator('#page-answer-layout').isDisabled(),true);
  assert.doesNotMatch(await page.locator('#toast').innerText(),/完成自动批改/);assert.match(await status(),/10/);
  const normal={files:10,full_submission_reads:reads-initial,background_posts:starts,upload_posts:postNames.length};
  job={...job,state:'done'};await page.evaluate(()=>pollGrading(1,state.routeVersion));await page.waitForFunction(()=>state.submission.is_final);
  await page.locator('[data-action=toggle-evidence]').click();assert.equal(await page.locator('#page-upload').isDisabled(),false);
  assert.equal(await page.evaluate(()=>state.submission.reviews[0].reason),'已有教师核对');

  await setup();rejectNames=['bad.png'];await upload(['one.png','bad.png','three.png']);await stop();
  assert.equal(postNames.length,3);assert.equal(pages.length,3);assert.equal(starts,1);assert.match(await status(),/2/);assert.match(await status(),/1/);assert.match(await status(),/bad\.png/);
  await setup();ambiguousName='two.png';await upload(['one.png','two.png','three.png']);await stop();assert.equal(postNames.length,3);assert.equal(pages.length,4);assert.equal(starts,1);
  assert.match(await status(),/核对.*照片|照片.*核对/,'Ambiguous file response must advise checking saved photos before reupload');
  await setup();ambiguousName='one.png';await upload(['one.png']);await stop();
  assert.equal(starts,0,'An unacknowledged file alone must not automatically trigger OCR');assert.equal(pages.length,2);
  assert.equal(await page.evaluate(()=>state.submission.pages.length),2,'All-ambiguous uploads still reread saved pages before asking the teacher to check');
  await page.locator('[data-action=auto-grade]').click();await page.waitForFunction(()=>!state.busy);await stop();assert.equal(starts,1);assert.equal(postNames.length,1);
  job={...job,state:'failed'};await page.evaluate(()=>pollGrading(1,state.routeVersion));await page.waitForFunction(()=>state.submission.grading_state==='failed');
  assert.match(await status(),/批改失败/);assert.doesNotMatch(await status(),/准备后台|本轮批改已完成/);

  await setup();failFinalReads=1;await upload(['one.png','two.png']);
  await page.waitForFunction(()=>isGrading(state.submission));assert.equal(await page.locator('#page-upload').isDisabled(),true);
  await page.waitForFunction(()=>!!state.submission.processing_job);assert.equal(starts,1);assert.equal(postNames.length,2);
  const readBefore=reads;job={...job,state:'done'};await page.waitForFunction(()=>state.submission.is_final,{},{timeout:10000});assert(reads>readBefore,'Accepted task keeps polling after a failed full read');await stop();

  await setup();failStarts=1;await upload(['one.png','two.png']);await stop();assert.equal(starts,1);assert.equal(pages.length,3);assert.match(await status(),/未确认|未完成/);
  await page.locator('[data-action=auto-grade]').click();await page.waitForFunction(()=>!state.busy);await stop();assert.equal(starts,2);assert.equal(postNames.length,2);
  await setup();acceptThenFail=true;await upload(['one.png','two.png']);await page.waitForFunction(()=>!!state.submission.processing_job,{},{timeout:10000});await stop();assert.equal(starts,1);assert.equal(postNames.length,2);

  await setup();rejectNames=['bad.png'];await upload(['bad.png']);await stop();assert.equal(starts,0);assert.equal(pages.length,1);
  await setup();await upload(['wrong.txt']);await stop();assert.equal(starts,0);assert.equal(postNames.length,0);
  await page.locator('#page-upload').setInputFiles([]);await page.waitForFunction(()=>!state.busy);assert.equal(starts,0);assert.equal(postNames.length,0);
  await page.locator('#page-upload').setInputFiles({name:'oversize.png',mimeType:'image/png',buffer:Buffer.alloc(10*1024*1024+1)});await page.waitForFunction(()=>!state.busy);await stop();assert.equal(starts,0);assert.equal(postNames.length,0);assert.match(await status(),/10 MB/);
  await page.locator('.review-details summary').click();await page.locator('[data-field=transcript]').fill('unsaved');await upload(['one.png']);await stop();assert.equal(postNames.length,0);assert.equal(await page.locator('[data-field=transcript]').inputValue(),'unsaved');
  await page.evaluate(()=>state.drafts.clear());await setup();job={id:1,state:'queued',stage:'grading',message:'后台排队',total:1};await page.reload();await page.locator('#page-upload').waitFor({state:'attached'});
  assert.equal(await page.locator('#page-upload').isDisabled(),true);await stop();
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));assert.deepEqual(errors,[]);
  fs.writeFileSync('outputs/submission-upload-verification.json',JSON.stringify({passed:true,normal,partial_save:true,ambiguous_response:true,accepted_read_recovery:true,start_retry:true,dirty_guard:true,processing_guard:true,mobile:true,page_errors:errors,cloud_calls:0},null,2));
  console.log('PASS: multi-page upload survives detail read failure; two full reads, one queue submission, partial/ambiguous saves, accepted-job recovery, retry without reupload, honest status, dirty/running guards/mobile. '+JSON.stringify(normal));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
