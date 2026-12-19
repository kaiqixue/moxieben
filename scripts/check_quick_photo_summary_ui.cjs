// Synthetic long OCR text and mock job responses; no real data, database or cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[];
 const students=['张同学','李同学','王同学'].map((name,i)=>({id:i+1,student_id:i+1,name,student_code:`00${i+1}`,...(i!==1?{submission_id:21+i}:{})}));
 const assignment={id:1,task_id:1,class_id:1,class_name:'摘要验收班',task_name:'单图入口',students,counts:{expected:3,submitted:2}};
 const task={id:1,name:'单图入口',questions:[],submissions:[],assignments:[{id:1,class_id:1,class_name:assignment.class_name}]};
 const photo=id=>({id,url:'/photo.svg',status:id===2?'identified':'confirmed',submission_id:id===2?null:20+id,suggested_student_id:id,identity_source:id===2?'':id===1?'machine':'teacher',identified_text:`姓名：${students[id-1].name}\n${'Synthetic OCR evidence. '.repeat(3000)}`,identity_names:[students[id-1].name],blocks:[],candidates:[],match_details:{method:id===1?'inferred':id===2?'pending':'manual',reason:'合成匹配依据'}});
 let photos=[],listQueries=[],detailReads=[],failDetail=false,holdDetail=null,job=null,sourceChanged=false;
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.hostname!=='quick-summary.test')return route.abort();if(req.method()!=='GET')writes.push(p);let data;
  if(p==='/api/tasks/1')data=task;
  else if(p==='/api/classes')data={classes:[]};
  else if(p==='/api/assignments/1')data=assignment;
  else if(p==='/api/assignments/1/attention')data={summary:{},items:[]};
  else if(p==='/api/assignments/1/grading-jobs')data={job};
  else if(p==='/api/assignments/1/photos'){
   listQueries.push(u.search);data={photos:photos.map(p=>{const value={...p};if(u.searchParams.get('summary')==='1'&&value.submission_id){for(const k of ['identified_text','identity_names','blocks','candidates'])delete value[k];value.evidence_loaded=false}return value})};
  }else if(/^\/api\/batch-photos\/\d+$/.test(p)){
   const id=Number(p.split('/').pop());detailReads.push(id);if(holdDetail){const current=holdDetail;holdDetail=null;current.entered=true;await current.promise}
   if(failDetail)return route.fulfill({status:503,json:{error:'模拟已保存原文读取失败'}});
   data={...photos.find(p=>p.id===id),evidence_loaded:true};if(sourceChanged)data.identity_source='teacher';
  }else if(p==='/api/batch-photos/2/process'){
   photos[1]={...photos[1],status:'confirmed',submission_id:22};job={id:99,state:'done',stage:'grading',message:'批改完成'};data={job};
  }else if(p==='/api/grading-jobs/99')data={job};
  else if(p==='/api/submissions/22')data={id:22,task_id:1,task_name:'摘要验收',student_code:'002',is_final:true,status:'confirmed',grading_state:'final',score:1,total_points:1,confirmed_count:0,pages:[],reviews:[]};
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const settled=()=>page.waitForFunction(()=>!state.busy);
 const setup=async()=>{
  await page.goto('http://quick-summary.test/classes');await page.locator('#class-list-results').waitFor();photos=[1,2,3].map(photo);listQueries=[];detailReads=[];writes.length=0;failDetail=false;sourceChanged=false;job=null;
  await page.goto('http://quick-summary.test/assignments/1?tab=upload');await page.locator('#assignment-photo-archive>summary').click();await page.waitForFunction(()=>!!classUI.attention);
 };
 const select=async id=>{await page.locator(`[data-batch-photo="${id}"]`).scrollIntoViewIfNeeded();await settled()};
 try{
  await setup();assert.deepEqual(listQueries,['?summary=1'],'Opening the quick entry must use the existing light photo list');assert.equal(detailReads.length,0);
  await select(3);assert.equal(detailReads.length,0);assert(await page.locator('[data-batch-photo="3"] a[href="/submissions/23"]').isVisible());
  await select(2);assert.match(await page.locator('[data-batch-photo="2"] .identity-evidence').innerText(),/李同学/);assert.equal(detailReads.length,0,'Unassigned photos already contain the identity evidence in summary responses');
  await select(1);assert.equal(detailReads.length,0);assert.equal(await page.locator('#class-batch-reassign').count(),0);
  await page.locator('[data-class-action=batch-reassign]').click();await settled();assert.deepEqual(detailReads,[1]);assert.match(await page.locator('#class-batch-reassign .batch-text').innerText(),/张同学/);
  await page.locator('[data-class-action=dialog-close]').click();await page.locator('[data-class-action=batch-reassign]').click();await settled();assert.deepEqual(detailReads,[1],'Reopening uses the already loaded selected photo');
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));

  await setup();await select(1);failDetail=true;await page.locator('[data-class-action=batch-reassign]').click();await settled();
  assert.equal(await page.locator('#class-batch-reassign').count(),0);assert.match(await page.locator('#toast').innerText(),/读取失败/);assert.equal(writes.length,0);
  failDetail=false;await page.locator('[data-class-action=batch-reassign]').click();await settled();assert.deepEqual(detailReads,[1,1]);assert.equal(await page.locator('#class-batch-reassign').count(),1);

  await setup();await select(1);sourceChanged=true;await page.locator('[data-class-action=batch-reassign]').click();await settled();assert.equal(await page.locator('#class-batch-reassign').count(),0,'Refetched teacher assignments cannot use the machine reassignment entry');assert.equal(writes.length,0);

  await setup();await select(1);const gate={entered:false};gate.promise=new Promise(resolve=>gate.release=resolve);holdDetail=gate;
  await page.locator('[data-class-action=batch-reassign]').click();await page.waitForFunction(()=>state.busy);assert(await page.locator('[data-class-action=batch-identify]').isDisabled());
  await page.evaluate(()=>{history.pushState({},'','/classes');route()});await page.locator('#class-list-results').waitFor();gate.release();await settled();assert.equal(await page.locator('#class-batch-reassign').count(),0);

  await setup();await select(2);await page.locator('[data-class-action=batch-identify]').click();await settled();await page.locator('[data-batch-photo="2"] a[href="/submissions/22"]').click();await page.waitForURL('**/submissions/22');
  assert.deepEqual(listQueries,['?summary=1','?summary=1'],'The final job refresh must remain light');assert.deepEqual(writes,['/api/batch-photos/2/process']);assert.deepEqual(errors,[]);
  const result={passed:true,initial_and_final_summary:true,selected_photo_lazy_detail:true,cached_detail:true,pending_evidence_preserved:true,read_failure_retry:true,changed_identity_guard:true,late_response_guard:true,mobile_width:390,page_errors:errors,cloud_calls:0};fs.writeFileSync('outputs/quick-photo-summary-verification.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
