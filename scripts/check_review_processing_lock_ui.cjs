// Synthetic processing snapshots. No cloud, production records, or real photos.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[];
 let sub,job,failReads=false;
 const question=(id,blank=false)=>({question_id:id,number:id,kind:'word',answer:'receive',transcript:blank?'':'recieve',machine_text:blank?'':'recieve',score:0,points:1,graded:true,confirmed:false,confirmed_blank:blank,uncertain:true,matched:false,regions:[],diff:[],auto_result:{transcript:blank?'':'recieve',uncertain:true}});
 const base=()=>({id:1,task_id:1,task_name:'处理期间只读核对验收',student_code:'001',status:'confirmed',is_final:true,grading_state:'final',score:0,total_points:2,confirmed_count:0,pages:[{id:1,width:640,height:240,url:'/photo.svg',status:'done',blocks:[{id:1,text:'receive',box:[10,10,100,50]}],needs_review:true}],reviews:[question(1),question(2,true)]});
 const writesBefore=()=>writes.length;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.hostname!=='processing-lock.test')return route.abort();if(req.method()!=='GET')writes.push(p);let data;
  if(p==='/api/submissions/1'){if(failReads)return route.fulfill({status:503,json:{error:'模拟状态读取失败'}});data=sub;}
  else if(p==='/api/grading-jobs/1')data={job};
  else if(p==='/api/classes')data={classes:[]};
  else if(p==='/photo.svg'||p.startsWith('/api/pages/1/preview'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  else if(p.startsWith('/api/'))return route.fulfill({status:409,json:{error:'后端保护：处理中不接受修改'}});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const setup=async mode=>{
  await page.goto('http://processing-lock.test/classes');await page.locator('#class-list-results').waitFor();sub=base();job=null;failReads=false;writes.length=0;
  if(mode==='page')sub.pages[0].status='running';
  else {job={id:1,state:mode,stage:'grading',message:mode==='queued'?'等待后台批改':'正在批改'};sub.processing_job=job;if(mode==='running')sub.grading_state='running';}
  await page.goto('http://processing-lock.test/submissions/1?question=1');await page.locator('.review-card.active').waitFor();await page.locator('.review-details summary').click();
  await page.evaluate(()=>setReviewUndo({submission_id:1,question_id:1,event_id:1,number:1,name:'合成学生',origin:'/submissions/1?question=1'}));
 };
 const locked=async()=>{
  assert(await page.locator('[data-field=transcript]').isDisabled(),'Processing must disable transcription, including queued jobs');
  for(const selector of ['[data-field=confirmed_blank]','[data-field=score_override]','[data-field=reason]','[data-action=save-review]','[data-action=confirm-review]','[data-action=clear-regions]','[data-action=quick-correct]','[data-action=associate]','[data-action=toggle-draw]','[data-action=ack-page]'])assert(await page.locator(selector).first().isDisabled(),selector);
  assert(await page.locator('[data-action=undo-review]').isDisabled(),'Undo for the current processing paper is locked as well');
 };
 try{
  for(const mode of ['queued','running','page']){
   await setup(mode);await locked();assert.match(await page.locator('.grading-status').innerText(),/结束后.*修改|完成后.*修改/);
   await page.evaluate(()=>busyAction(null,async()=>{}));await locked();
   const before=writesBefore();await page.evaluate(async()=>{for(const action of [()=>saveReview(1,true),()=>quickDecision(1,'correct'),()=>associate([currentPage().blocks[0]]),()=>undoReview()]){try{await action()}catch{}}});
   assert.equal(writes.length,before,'Known processing states must reject saves locally, without futile backend writes');assert.equal(await page.evaluate(()=>state.drafts.size),0);
   await page.locator('[data-action=rotate-photo]').click();await page.locator('#image-zoom').fill('150');await page.locator('#review-order').selectOption('number');await page.locator('.review-head[data-id="2"]').click();assert.equal(await page.evaluate(()=>state.activeQuestion),2);
   assert(await page.locator('#page-select').isEnabled());assert(await page.locator('#review-filter').isEnabled());assert(await page.locator('.review-card.active [data-field=transcript]').isDisabled());
  }
  await setup('queued');await page.evaluate(()=>{state.drafts.set(1,{transcript:'teacher draft',confirmed_blank:false,regions:[],score_override:null,reason:''});renderSubmission()});
  await page.waitForFunction(()=>document.querySelector('[data-field=transcript]')?.value==='teacher draft');await locked();
  job={...job,state:'done'};sub={...sub,processing_job:job};
  await page.waitForFunction(()=>state.submission?.processing_job?.state==='done');assert.equal(await page.locator('[data-field=transcript]').inputValue(),'teacher draft');assert.equal(await page.evaluate(()=>state.drafts.size),1);
  assert(await page.locator('[data-field=transcript]').isEnabled(),'Completed work must release the edit lock without losing a retained draft');
  assert(await page.locator('[data-action=undo-review]').isEnabled());
  assert.match(await page.locator('.grading-status').innerText(),/已结束|已完成/,'A retained draft must not leave the old queued progress on screen');
  await page.evaluate(()=>state.drafts.clear());await page.locator('.review-head[data-id="2"]').click();await page.locator('.review-details summary').click();assert(await page.locator('[data-field=transcript]').isDisabled(),'A teacher-confirmed blank remains disabled');assert(await page.locator('[data-field=score_override]').isEnabled());
  await setup('queued');failReads=true;job={...job,state:'done'};await page.waitForFunction(()=>document.querySelector('#toast')?.textContent.includes('读取批改进度失败'));await locked();failReads=false;sub={...sub,processing_job:job};await page.waitForFunction(()=>!isGrading(state.submission));
  for(const phase of ['failed','interrupted']){await page.evaluate(phase=>{state.submission.processing_job={id:1,state:phase};state.submission.grading_state=phase==='failed'?'failed':'idle';renderSubmission()},phase);if(!await page.locator('.review-details').getAttribute('open'))await page.locator('.review-details summary').click();assert(await page.locator('[data-field=transcript]').isEnabled());}
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  const result={passed:true,queued_running_page_locked:true,busy_action_preserves_lock:true,no_futile_writes:true,read_only_controls_available:true,completion_releases_lock:true,draft_retained:true,confirmed_blank_retained:true,failed_final_read_keeps_lock:true,failed_interrupted_editable:true,mobile_width:390,page_errors:errors,cloud_calls:0};fs.writeFileSync('outputs/review-processing-lock-verification.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
