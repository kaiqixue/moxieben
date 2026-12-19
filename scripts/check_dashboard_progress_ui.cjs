// Synthetic dashboard progress. No grading, student photos, database, or cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[];
 let tasks=[],reads=0,failReads=0,holdRead=null,holdPreview=null;
 const active=()=>({id:1,name:'首页进度验收',question_count:10,total_points:10,submission_count:2,uploaded_count:2,attention_count:0,pending_identity_photos:0,uncertain_questions:0,failed_count:0,processing_count:1,completed_count:1,background_jobs:1,created_at:'2026-10-30'});
 const done=()=>({...active(),processing_count:0,completed_count:2,background_jobs:0});
 const gate=()=>{let release;return {entered:false,promise:new Promise(r=>release=r),release:()=>release()}};
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;if(url.hostname!=='dashboard.test')return route.abort();if(req.method()!=='GET')writes.push(p);let data;
  if(p==='/api/tasks'){
   reads++;if(holdRead){const current=holdRead;holdRead=null;current.entered=true;await current.promise}
   if(failReads-- >0)return route.fulfill({status:503,json:{error:'模拟首页状态读取失败'}});data={tasks};
  }else if(p==='/api/tasks/1/deletion-preview'){
   if(holdPreview){const current=holdPreview;holdPreview=null;current.entered=true;await current.promise}data={can_delete:false,blocked_reason:'合成测试：任务处理期间不能删除'};
  }else if(p==='/api/classes')data={classes:[]};
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const wait=async fn=>{for(let i=0;i<130;i++){if(await fn())return;await page.waitForTimeout(100)}throw new Error('Dashboard condition was not reached')};
 const setup=async(values=[active()])=>{
  await page.goto('http://dashboard.test/classes');await page.locator('#class-list-results').waitFor();tasks=values;reads=0;failReads=0;holdRead=null;
  await page.goto('http://dashboard.test/tasks');await page.locator('.recognition-stats').waitFor();
  await page.evaluate(()=>{window.originalRow=document.querySelector('#main tbody tr');window.originalVersion=state.routeVersion});
 };
 try{
  await setup();await wait(()=>reads>=2);await page.waitForTimeout(100);
  assert(await page.evaluate(()=>document.querySelector('#main tbody tr')===window.originalRow),'Unchanged progress must not rebuild the teacher task list');
  assert(await page.evaluate(()=>state.routeVersion===window.originalVersion),'A status read cannot reopen the whole route');
  failReads=1;await page.waitForFunction(()=>document.querySelector('#dashboard-status')?.textContent.includes('暂时无法获取'));
  assert(await page.locator('#main tbody tr').count());assert.equal(await page.locator('#main .recognition-status .badge.green').count(),0);assert.match(await page.locator('#main tbody tr').innerText(),/状态暂时无法获取/);
  await page.waitForFunction(()=>document.querySelector('#dashboard-status')?.hidden&&document.querySelector('#main tbody tr')?.textContent.includes('处理中'));
  tasks=[done()];await page.waitForFunction(()=>document.querySelector('#main tbody tr')?.textContent.includes('已计分 2 份'));
  const finalReads=reads;await page.waitForTimeout(2800);assert.equal(reads,finalReads,'The dashboard stops polling once all known processing is done');

  await setup();const preview=gate();holdPreview=preview;await page.locator('[data-action=delete-task]').click();await wait(()=>preview.entered);
  const busyReads=reads;tasks=[done()];await page.waitForTimeout(2800);assert.equal(reads,busyReads,'Background updates do not race a teacher operation');assert(await page.evaluate(()=>document.querySelector('#main tbody tr')===window.originalRow));
  preview.release();await page.waitForFunction(()=>!state.busy);await page.waitForFunction(()=>document.querySelector('#main tbody tr')?.textContent.includes('已计分 2 份'));

  await setup();await page.locator('#main a[data-nav]').first().focus();await page.keyboard.press('Tab');
  assert(await page.evaluate(()=>!!document.activeElement?.matches('#main a:focus-visible,#main button:focus-visible')));
  tasks=[done()];await page.waitForFunction(()=>document.querySelector('#dashboard-status')?.textContent.includes('当前操作'));
  assert(await page.evaluate(()=>document.querySelector('#main tbody tr')===window.originalRow),'An updated list cannot discard keyboard focus');
  await page.evaluate(()=>document.activeElement.blur());await page.waitForFunction(()=>document.querySelector('#main tbody tr')?.textContent.includes('已计分 2 份'));

  await setup([{...active(),attention_count:1,uncertain_questions:1,uncertain_submissions:1}]);
  await page.keyboard.press('Tab');await page.locator('.recognition-status a').focus();
  await page.evaluate(()=>window.focusedStatus=document.activeElement);failReads=1;
  await page.waitForFunction(()=>!!document.querySelector('[data-dashboard-unavailable]'));
  assert(await page.evaluate(()=>document.activeElement===window.focusedStatus&&window.focusedStatus.isConnected),'A failed read keeps the teacher focused on the original status link');
  assert.match(await page.locator('[data-dashboard-recognition]').innerText(),/上次读取/);
  await page.evaluate(()=>document.activeElement.blur());await page.waitForFunction(()=>document.querySelector('#dashboard-status')?.hidden);

  await setup();await page.evaluate(()=>Object.defineProperty(document,'hidden',{configurable:true,get:()=>true}));
  const hiddenReads=reads;await page.waitForTimeout(2800);assert.equal(reads,hiddenReads,'Hidden pages defer status reads');
  await page.evaluate(()=>delete document.hidden);await wait(()=>reads>hiddenReads);

  await setup();const late=gate();holdRead=late;await wait(()=>late.entered);await page.locator('a[href="/classes"][data-nav]').first().click();await page.locator('#class-list-results').waitFor();late.release();await page.waitForTimeout(150);
  assert.equal(new URL(page.url()).pathname,'/classes');assert.equal(await page.locator('.recognition-stats').count(),0);
  await setup([]);const emptyReads=reads;await page.waitForTimeout(2800);assert.equal(reads,emptyReads);assert.match(await page.locator('#main').innerText(),/还没有默写任务/);
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  const result={passed:true,unchanged_dom:true,read_error_recovery:true,unknown_status_on_error:true,stops_when_done:true,teacher_action_guard:true,keyboard_focus_guard:true,error_preserves_status_link:true,hidden_page_defers:true,late_response_guard:true,empty_dashboard:true,mobile_width:390,page_errors:errors,writes,cloud_calls:0};fs.writeFileSync('outputs/dashboard-progress-verification.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
