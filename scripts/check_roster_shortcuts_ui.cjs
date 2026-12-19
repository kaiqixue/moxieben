// Synthetic class roster and an isolated clipboard stub; no real students/cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[],reads=[];
 const rows=[
  {id:1,student_code:'001',name:'张同学',state:'completed'},
  {id:2,student_code:'010',name:'陈小明',state:'not_submitted'},
  {id:3,student_code:'002',name:'陈小红',state:'not_submitted'},
  {id:4,student_code:'003',name:'王同学',state:'exempt',exempt:true},
  {id:5,student_code:'004',name:'李同学',state:'failed'},
  {id:6,student_code:'005',name:'周同学',state:'processing'},
  {id:7,student_code:'006',name:'吴同学',state:'uncertain'},
  {id:8,student_code:'007',name:'赵同学',state:'ungraded'}
 ].map(r=>({...r,student_id:r.id,submission_id:['not_submitted','exempt'].includes(r.state)?null:r.id,
  is_final:['completed','uncertain'].includes(r.state),score:1,total_points:1,confirmed_count:0,
  recognition:r.state==='not_submitted'?null:{state:r.state,uncertain_count:r.state==='uncertain'?1:0,needs_attention:['failed','uncertain','ungraded'].includes(r.state),failed:r.state==='failed'}}));
 let assignment={id:1,class_id:1,class_name:'测试二班',task_id:1,task_name:'Unit 2 默写',students:rows,
  counts:{expected:7,submitted:5,not_submitted:2,completed:2,attention_submissions:3,uncertain_questions:1,uncertain_submissions:1,failed_submissions:1,processing_submissions:1,exempt:1},total_points:1};
 let pending=0,failPhotoLists=0;
 page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{
  window.copied=[];window.rejectCopy=false;window.holdCopy=false;
  Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{if(window.holdCopy)await new Promise(resolve=>window.releaseCopy=resolve);if(window.rejectCopy)throw new Error('permission denied');window.copied.push(text)}}});
 });
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.hostname!=='roster.test')return route.abort();
  if(req.method()!=='GET'){writes.push(p);return route.abort()}
  let data;
  if(p.startsWith('/api/'))reads.push(p);
  if(p==='/api/assignments/1')data={...assignment,counts:{...assignment.counts,identity_photos:failPhotoLists?undefined:pending}};
  else if(p==='/api/assignments/1/photos'){
   if(failPhotoLists-- >0)return route.fulfill({status:503,json:{error:'模拟列表读取失败'}});
   data={photos:[],summary:{pending,matched:5}};
  }
  else if(p==='/api/assignments/1/attention')data={summary:{identity_photos:pending,attention_count:3+pending,uncertain_questions:1,failed_submissions:1,ungraded_submissions:1},items:rows.filter(r=>r.recognition?.needs_attention).map(r=>({id:`question:${r.id}`,kind:'question',student_name:r.name,student_code:r.student_code,submission_id:r.submission_id,number:1,reason:r.state==='uncertain'?'作答转录冲突，需核对':r.state==='failed'?'识别服务超时':'尚未完成计分'})).concat(Array.from({length:pending},(_,i)=>({id:`photo:${101+i}`,kind:'identity',photo_id:101+i,reason:'待确认学生归属'})))};
  else if(p==='/api/assignments/1/grading-jobs')data={job:null};
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const visible=()=>page.locator('[data-recognition-id]:visible').evaluateAll(els=>els.map(el=>Number(el.dataset.recognitionId)));
 const ready=async()=>{
  await page.locator('.roster-counts summary').click();

 };
 const shortcut=view=>page.locator(`.class-counts [data-action=filter-recognition][data-view="${view}"]`);
 const copyMissing=async()=>{
  const menu=page.locator('#assignment-students .action-menu');
  await menu.locator('summary').click();
  await copy().click();
  if(await menu.evaluate(e=>e.open)&&!await page.locator('#class-dialog').count())await menu.locator('summary').click();
 };
 const copy=()=>page.locator('[data-class-action=copy-unsubmitted]');
 try{
  await page.goto('http://roster.test/assignments/1');await ready();
  await page.evaluate(()=>{window.readOnlyBusyCalls=0;const original=busyAction;busyAction=async(...args)=>{window.readOnlyBusyCalls++;return original(...args)}});
  assert.equal(await shortcut('not_uploaded').count(),1,'The missing-student summary must directly open its roster');
  await page.locator('#class-assignment-search').fill('张');await page.locator('#assignment-recognition-order').selectOption('number');
  const readCount=reads.length;
  await shortcut('not_uploaded').click();assert.deepEqual(await visible(),[3,2]);
  assert.equal(await page.locator('#class-assignment-search').inputValue(),'');
  assert.equal(await page.locator('#class-assignment-search').evaluate(el=>document.activeElement===el),true);
  assert.equal(await page.locator('#assignment-recognition-order').inputValue(),'number');assert.equal(reads.length,readCount);
  assert.equal(await page.evaluate(()=>readOnlyBusyCalls),0,'A local list filter must not enter the save/upload action handler');
  assert.equal(new URL(page.url()).searchParams.get('g.view'),'not_uploaded');
  assert.equal(await shortcut('not_uploaded').getAttribute('aria-pressed'),'true');
  await page.reload();await ready();assert.deepEqual(await visible(),[3,2]);
  await page.locator('#class-assignment-search').fill('陈小明');assert.deepEqual(await visible(),[2]);
  await copyMissing();await page.waitForFunction(()=>copied.length===1);
  const text=await page.evaluate(()=>copied[0]);assert.match(text,/测试二班/);assert.match(text,/Unit 2 默写/);assert.match(text,/2\s*人/);
  assert(text.indexOf('002 陈小红')<text.indexOf('010 陈小明'),'Copy all missing students in student-number order, including hidden search results');
  assert(!text.includes('王同学')&&!text.includes('张同学'),'Exempt and submitted students never enter the missing roster');
  for(const [view,ids] of [['attention',[5,7,8]],['uncertain',[7]],['failed',[5]],['processing',[6]]]){
   await shortcut(view).click();assert.deepEqual(await visible(),ids);
  }
  assert.equal(await page.locator('.class-counts button').count(),5,'Only summaries with an equivalent roster filter are clickable');
  await page.locator('#assignment-recognition-filter').selectOption('all');assert.deepEqual(await visible(),[1,3,4,5,6,7,8,2]);
  const noExtraReads=reads.length;await copyMissing();await page.waitForFunction(()=>copied.length===2);assert.equal(reads.length,noExtraReads);
  pending=2;await page.reload();await ready();await copyMissing();await page.waitForFunction(()=>copied.length===1);
  assert.match(await page.evaluate(()=>copied[0]),/2\s*张.*(?:归属|关联)/);
  await page.evaluate(()=>rejectCopy=true);await page.locator('#assignment-students .action-menu summary').click();await copy().click();await page.locator('#class-dialog textarea[readonly]').waitFor();
  assert.match(await page.locator('#class-dialog textarea').inputValue(),/002 陈小红/);
  assert.equal(await page.locator('#class-dialog textarea').evaluate(el=>el.selectionEnd-el.selectionStart===el.value.length),true);
  assert.equal(await page.evaluate(()=>hasDirty()),false,'Copy fallback is not an unsaved edit');
  await page.locator('#class-dialog [data-class-action=dialog-close]').click();
  await page.evaluate(()=>holdCopy=true);await copy().click();
  await page.waitForFunction(()=>!!window.releaseCopy);
  await page.evaluate(()=>{state.routeVersion++;classDialog('正在填写的窗口','<input value="保留内容">');window.releaseCopy()});
  await page.waitForFunction(()=>!state.busy);
  assert.equal(await page.locator('#class-dialog h2').innerText(),'正在填写的窗口','Late clipboard denial never replaces a new page/dialog');
  await page.locator('#class-dialog [data-class-action=dialog-close]').click();
  failPhotoLists=10;await page.reload();await ready();await page.evaluate(()=>clearTimeout(classJobTimer));
  await copyMissing();await page.waitForFunction(()=>copied.length===1);
  assert.match(await page.evaluate(()=>copied[0]),/未核实|暂时无法/,'An unavailable photo list must not imply there are no unmatched photos');
  failPhotoLists=0;await page.reload();await ready();
  await page.setViewportSize({width:390,height:844});await shortcut('not_uploaded').focus();await page.keyboard.press('Enter');assert.deepEqual(await visible(),[3,2]);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await page.screenshot({path:'outputs/roster-shortcuts-mobile.png',fullPage:true});
  assignment={...assignment,students:rows.filter(r=>r.state!=='not_submitted'),counts:{...assignment.counts,expected:5,not_submitted:0}};
  await page.reload();await ready();assert.equal(await copy().isDisabled(),true);
  await shortcut('not_uploaded').click();assert.deepEqual(await visible(),[]);assert.equal(await copy().isDisabled(),true);
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  fs.writeFileSync('outputs/roster-shortcuts-verification.json',JSON.stringify({passed:true,shortcuts:true,copy_all_missing:true,clipboard_fallback:true,exempt_excluded:true,pending_photos_disclosed:true,zero_missing:true,local_only:true,mobile:true,page_errors:errors,cloud_calls:0},null,2));
  console.log('PASS: direct roster summaries, cleared search/preserved order, refresh, complete missing roster clipboard/fallback, exempt/empty protection, pending-photo notice, keyboard/mobile, GET-only.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
