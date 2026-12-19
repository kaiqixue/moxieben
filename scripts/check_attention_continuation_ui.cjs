// Synthetic exception queues: no production records, OCR, or cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[],allWrites=[];
 let subs={},queueReads=0,failReads=0,rejectSave=false,holdRead=null;
 const q=id=>({question_id:id,number:id,kind:'word',answer:'receive',transcript:'recieve',machine_text:'recieve',score:0,points:1,graded:true,confirmed:false,uncertain:true,matched:false,regions:[],diff:[],auto_result:{transcript:'recieve',uncertain:true}});
 const makeSub=id=>({id,task_id:1,task_name:'连续异常验收',student_code:`00${id}`,identity:{name:'测试学生'+id,student_code:`00${id}`,assignment_id:1,class_name:'测试班'},is_final:true,status:'confirmed',grading_state:'final',score:0,total_points:2,confirmed_count:0,pages:[{id,width:640,height:240,url:'/photo.svg',status:'done',blocks:[]}],reviews:id===1?[q(1),q(2)]:[q(1)]});
 const queue=()=>({summary:{},items:Object.values(subs).flatMap(s=>s.reviews.filter(q=>q.uncertain).map(q=>({id:`question:${s.id}:${q.question_id}`,kind:'question',submission_id:s.id,question_id:q.question_id,number:q.number,reason:'合成异常'})))});
 const gate=()=>{let release;return {entered:false,promise:new Promise(r=>release=r),release:()=>release()}};
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.hostname!=='continuation.test')return route.abort();let data;
  if(req.method()!=='GET'){writes.push(p);allWrites.push(p);}
  if(/^\/api\/submissions\/\d+$/.test(p))data=subs[Number(p.split('/').pop())];
  else if(/^\/api\/(tasks|assignments)\/1\/attention$/.test(p)){
   queueReads++;if(holdRead){const held=holdRead;holdRead=null;held.entered=true;await held.promise}
   if(failReads-- >0)return route.fulfill({status:503,json:{error:'模拟异常列表读取失败'}});data=queue();
  }else if(/^\/api\/submissions\/\d+\/reviews\/\d+$/.test(p)){
   if(rejectSave)return route.fulfill({status:503,json:{error:'模拟成绩保存失败'}});
   const s=subs[Number(p.split('/')[3])],question=s.reviews.find(q=>q.question_id===Number(p.split('/').pop())),body=req.postDataJSON();
   Object.assign(question,body,{uncertain:false,confirmed:true,teacher_edited:true});data=s;
  }else if(p==='/api/classes')data={classes:[]};
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const settled=()=>page.waitForFunction(()=>!state.busy);
 const setup=async(scope='task',fail=0)=>{
  await page.goto('http://continuation.test/classes');await page.locator('#class-list-results').waitFor();subs={1:makeSub(1),2:makeSub(2)};queueReads=0;failReads=fail;rejectSave=false;holdRead=null;writes.length=0;
  await page.goto(`http://continuation.test/submissions/1?attention=1&queue=${scope}&question=1&filter=uncertain&from=%2Ftasks%2F1`);await page.locator('.review-card.active').waitFor();
 };
 const edit=async()=>{await page.locator('.review-details summary').click();await page.locator('[data-field=transcript]').fill('receive')};
 try{
  for(const scope of ['task','assignment']){
   await setup(scope);await edit();queueReads=0;await page.locator('[data-action=save-next-attention]').click();await page.waitForURL(u=>u.pathname!=='/submissions/1'||u.searchParams.get('question')!=='1');await page.locator('.review-card.active').waitFor();await settled();
   assert.equal(new URL(page.url()).pathname,'/submissions/1','Saving question 1 must not skip question 2 on the same paper');
   assert.equal(await page.evaluate(()=>state.activeQuestion),2);assert.equal(new URL(page.url()).searchParams.get('question'),'2');
   assert.equal(queueReads,2,'One updated queue after saving and one on arrival, without a duplicate pre-navigation read');assert.equal(writes.length,1);
  }
  await setup();await page.locator('.review-head[data-id="2"]').click();await edit();await page.evaluate(()=>window.previousVersion=state.routeVersion);
  await page.locator('[data-action=save-next-attention]').click();await page.waitForFunction(()=>state.routeVersion>window.previousVersion&&!!document.querySelector('.review-card.active'));await settled();
  assert.equal(new URL(page.url()).pathname,'/submissions/2','Saving in the middle of the queue proceeds after the saved question before wrapping to earlier deferred questions');assert.equal(subs[1].reviews[0].uncertain,true);
  await setup('task',1);assert(await page.locator('[data-action=retry-attention]').isVisible(),'Initial queue errors need an in-place retry');
  await edit();await page.evaluate(()=>window.retainedField=document.querySelector('[data-field=transcript]'));
  failReads=1;await page.locator('[data-action=retry-attention]').click();await settled();assert.match(await page.locator('.attention-navigation').innerText(),/暂时无法读取/);assert.equal(writes.length,0);
  await page.locator('[data-action=retry-attention]').click();await settled();assert.equal(writes.length,0);assert.equal(queueReads,3);
  assert(await page.evaluate(()=>document.querySelector('[data-field=transcript]')===window.retainedField));assert.equal(await page.locator('[data-field=transcript]').inputValue(),'receive');assert.equal(await page.evaluate(()=>state.drafts.size),1);
  assert.match(await page.locator('.attention-navigation').innerText(),/3 条待处理/);
  await page.evaluate(()=>state.drafts.clear());await setup();failReads=1;
  await page.locator('[data-action=quick-correct]').click();await page.locator('[data-action=retry-attention]').waitFor();await settled();assert.equal(writes.length,1);assert.equal(subs[1].reviews[0].uncertain,false);
  assert.match(await page.locator('.attention-navigation').innerText(),/暂时|无法/);await page.locator('[data-action=retry-attention]').click();await settled();
  assert.equal(writes.length,1,'Retrying the queue never resubmits the saved verdict');assert.match(await page.locator('.attention-navigation').innerText(),/2 条待处理/);assert.equal(await page.evaluate(()=>state.activeQuestion),2);
  await setup();await edit();rejectSave=true;await page.locator('[data-action=save-next-attention]').click();await settled();
  assert.equal(await page.locator('[data-field=transcript]').inputValue(),'receive');assert.equal(await page.evaluate(()=>state.activeQuestion),1);assert.equal(subs[1].reviews[0].uncertain,true);assert.match(await page.locator('#toast').innerText(),/保存失败/);
  await page.evaluate(()=>state.drafts.clear());await setup('task',1);const held=gate();holdRead=held;await page.locator('[data-action=retry-attention]').click();
  await page.waitForFunction(()=>state.busy);for(let i=0;i<30&&!held.entered;i++)await page.waitForTimeout(50);assert(held.entered);assert.equal(await page.locator('[data-action=retry-attention]').innerText(),'正在读取…');const before=queueReads;await page.locator('[data-action=retry-attention]').dispatchEvent('click');assert.equal(queueReads,before,'Repeated clicks do not duplicate reads');
  await page.evaluate(()=>{state.busy=false;return navigate('/classes')});await page.locator('#class-list-results').waitFor();held.release();await page.waitForTimeout(100);assert.equal(await page.locator('.attention-navigation').count(),0);
  await setup('assignment',1);await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));assert(await page.locator('[data-action=retry-attention]').isVisible());assert.deepEqual(errors,[]);assert(allWrites.every(p=>/^\/api\/submissions\/\d+\/reviews\/\d+$/.test(p)),'No OCR, grading, or upload requests');
  const result={passed:true,same_paper_next:true,queue_order_preserved:true,task_and_assignment:true,no_duplicate_queue_reads:true,queue_reads_per_save_and_arrival:2,initial_error_retry:true,repeated_read_failure:true,read_retry_preserves_draft:true,saved_verdict_not_resubmitted:true,save_failure_preserved:true,repeated_click_guard:true,late_response_guard:true,mobile_width:390,page_errors:errors,cloud_calls:0};fs.writeFileSync('outputs/attention-continuation-verification.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
