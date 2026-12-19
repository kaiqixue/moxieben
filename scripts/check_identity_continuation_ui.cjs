// Synthetic photos and responses only; no database, real photos, or cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[];
 let photos=[],students=[],confirmed=[],failConfirm=false,failList=false,failNext=false,holdDetail=null;
 const roster=()=>['张同学','李同学','王同学','赵同学','陈同学'].map((name,i)=>({id:i+1,student_id:i+1,student_code:`00${i+1}`,name}));
 const photo=id=>({id,url:'/photo.svg',status:'identified',submission_id:null,evidence_loaded:false,identity_names:[`姓名错字${id}`],match_details:{method:'pending',reason:'请核对姓名',candidates:[]}});
 const pending=()=>photos.filter(p=>!p.submission_id&&!p.excluded&&!p.processing_identity&&p.status!=='identifying'&&!students.find(s=>s.id===p.suggested_student_id)?.exempt);
 const attention=()=>({summary:{identity_photos:pending().length,attention_count:pending().length,failed_submissions:0,ungraded_submissions:0,uncertain_questions:0},items:pending().map(p=>({kind:'identity',photo_id:p.id,reason:'请核对姓名'}))});
 const assignment=()=>({id:1,class_id:1,task_id:1,class_name:'连续核对验收班',task_name:'姓名核对',students,counts:{expected:5,submitted:confirmed.length,not_submitted:5-confirmed.length},total_points:1});
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;
  if(url.hostname!=='identity.test')return route.abort();let data;
  if(req.method()!=='GET')writes.push(p);
  if(p==='/api/assignments/1'){
   if(failList&&confirmed.length)return route.fulfill({status:503,json:{error:'模拟名单读取失败'}});data=assignment();
  }else if(p==='/api/assignments/1/photos')data={photos,summary:{pending:pending().length,matched:confirmed.length}};
  else if(p==='/api/assignments/1/attention')data=attention();
  else if(p==='/api/assignments/1/grading-jobs')data={job:null};
  else if(p==='/api/classes')data={classes:[]};
  else if(/^\/api\/batch-photos\/\d+$/.test(p)){
   const id=Number(p.split('/').pop());
   if(holdDetail){const gate=holdDetail;holdDetail=null;gate.entered=true;await gate.promise}
   if(id===2&&failNext&&confirmed.length)return route.fulfill({status:503,json:{error:'模拟下一张读取失败'}});
   data={...photos.find(x=>x.id===id),evidence_loaded:true,identified_text:`姓名：姓名错字${id} <img src=x onerror=alert(1)>`};
  }else if(/\/api\/batch-photos\/\d+\/(confirm|reassign)$/.test(p)){
   const id=Number(p.split('/')[3]),body=req.postDataJSON();
   if(failConfirm)return route.fulfill({status:409,json:{error:'目标已有教师记录，不能覆盖'}});
   const current=photos.find(x=>x.id===id);Object.assign(current,{submission_id:id+20,status:'confirmed',identity_source:'teacher'});
   students.find(s=>s.id===body.assignment_student_id).submission_id=id+20;confirmed.push({id,body});
   data={photo:current,submission_id:id+20,job:{id:100+id,state:'queued'}};
  }else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="700" height="400"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const settled=()=>page.waitForFunction(()=>!state.busy);
 const form=()=>page.locator('#class-batch-confirm');
 const submit=()=>page.locator('#class-dialog button[type=submit]');
 const setup=async(n=3)=>{
  await page.goto('http://identity.test/classes');await page.locator('#class-list-results').waitFor();
  photos=Array.from({length:n},(_,i)=>photo(i+1));students=roster();confirmed=[];writes.length=0;failConfirm=false;failList=false;failNext=false;holdDetail=null;
  await page.goto('http://identity.test/assignments/1?q=张&view=attention');await page.locator('#assignment-attention .attention-item').first().waitFor();
 };
 const open=async id=>{await page.locator(`#assignment-attention [data-class-action=batch-confirm][data-id="${id}"]`).click();await settled();};
 const choose=async id=>{await form().locator('[name=assignment_student_id]').selectOption(String(id));await form().locator('[name=observed_name]').fill('张错名');await form().locator('[name=confirmed]').check();};
 try{
  await setup();await open(1);
  assert.match(await submit().innerText(),/确认并下一张/,'A teacher can confirm and continue without reopening the exception list');
  assert.equal(await form().locator('[name=assignment_student_id]').inputValue(),'');
  assert.equal(await form().locator('img[src=x]').count(),0);
  await choose(1);await form().locator('[name=remember_identity]').uncheck();await submit().click();await settled();
  assert.equal(await form().getAttribute('data-photo-id'),'2');assert.equal(confirmed.length,1);assert.equal(confirmed[0].body.remember_identity,false);
  assert.equal(await form().locator('[name=assignment_student_id]').inputValue(),'');assert.equal(await form().locator('[name=confirmed]').isChecked(),false);assert.equal(await form().locator('[name=remember_identity]').isChecked(),true);
  assert.notEqual(await form().locator('[name=observed_name]').inputValue(),'张错名','Teacher edits cannot leak into the next photo');
  assert.match(await submit().innerText(),/确认并下一张/);
  await choose(2);await submit().click();await settled();assert.equal(await form().getAttribute('data-photo-id'),'3');assert.doesNotMatch(await submit().innerText(),/下一张/);
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await choose(3);await submit().click();await settled();assert.equal(await page.locator('#class-dialog').count(),0);assert.equal(confirmed.length,3);assert.equal(writes.length,3);
  assert.equal(new URL(page.url()).searchParams.get('g.q'),'张');assert.equal(new URL(page.url()).searchParams.get('tab'),'attention');assert.equal(await page.evaluate(()=>state.newTaskDirty),false);

  await setup(2);await open(1);await choose(1);failConfirm=true;await submit().click();await settled();
  assert.equal(await form().getAttribute('data-photo-id'),'1');assert.equal(await form().locator('[name=assignment_student_id]').inputValue(),'1');assert.equal(confirmed.length,0);assert.match(await page.locator('#toast').innerText(),/不能覆盖/);
  failConfirm=false;await submit().click();await settled();assert.equal(await form().getAttribute('data-photo-id'),'2');assert.equal(confirmed.length,1);

  await setup(2);await open(1);await choose(1);failList=true;await submit().click();await settled();
  assert.equal(confirmed.length,1);assert.equal(await page.locator('#class-dialog').count(),0);assert.match(await page.locator('#identity-save-status').innerText(),/已保存/);assert.match(await page.locator('#identity-save-status').innerText(),/读取/);
  failList=false;await page.locator('#identity-save-status a[data-nav]').click();await settled();await open(2);assert.equal(confirmed.length,1);assert.equal(writes.length,1,'Refreshing saved results never repeats confirmation');

  await setup(2);await open(1);await choose(1);failNext=true;await submit().click();await settled();
  assert.equal(confirmed.length,1);assert.equal(await page.locator('#class-dialog').count(),0);assert.match(await page.locator('#identity-save-status').innerText(),/已保存/);assert.match(await page.locator('#identity-save-status').innerText(),/下一张/);

  await setup(1);photos.push({...photo(2),processing_identity:true},{...photo(3),excluded:true},{...photo(4),suggested_student_id:5});students[4].exempt=true;
  await page.reload();await page.locator('#assignment-attention .attention-item').waitFor();await open(1);assert.doesNotMatch(await submit().innerText(),/下一张/);await choose(1);await submit().click();await settled();assert.equal(await page.locator('#class-dialog').count(),0);assert.equal(confirmed.length,1);

  await setup(2);await open(1);await choose(1);photos[1].submission_id=22;await submit().click();await settled();
  assert.equal(await page.locator('#class-dialog').count(),0,'A photo linked while the teacher edits must not be reopened as the next photo');assert.equal(confirmed.length,1);

  await setup(2);await open(1);await choose(1);await submit().click();await settled();
  await form().locator('[name=assignment_student_id]').selectOption('2');await page.locator('#class-dialog [data-class-action=dialog-close]').click();await settled();
  assert.equal(await page.locator('#class-dialog').count(),0);assert.equal(confirmed.length,1,'Closing the next draft does not submit it');

  await setup(2);photos[0]={...photos[0],submission_id:21,identity_source:'machine',match_details:{method:'inferred',reason:'推断关联'}};
  students[0].submission_id=21;await page.reload();await page.locator('#assignment-photo-archive > summary').click();await page.locator('[data-class-action=batch-reassign][data-id="1"]').click();await settled();
  assert.doesNotMatch(await submit().innerText(),/下一张/);await page.locator('#class-batch-reassign [name=assignment_student_id]').selectOption('2');await page.locator('#class-batch-reassign [name=observed_name]').fill('错姓名');await page.locator('#class-batch-reassign [name=confirmed]').check();await submit().click();await settled();assert.equal(await page.locator('#class-dialog').count(),0);assert.deepEqual(writes,['/api/batch-photos/1/reassign']);

  await setup(2);const gate={entered:false};gate.promise=new Promise(resolve=>gate.release=resolve);holdDetail=gate;
  await page.locator('#assignment-attention [data-class-action=batch-confirm][data-id="1"]').click();await page.waitForFunction(()=>state.busy);
  await page.evaluate(()=>{history.pushState({},'','/classes');route()});await page.locator('#class-list-results').waitFor();gate.release();await settled();assert.equal(await page.locator('#class-dialog').count(),0,'A late photo read cannot open an old dialog after navigation');
  assert.deepEqual(errors,[]);
  const result={passed:true,consecutive_confirmations:3,reset_inputs:true,save_failure_preserves_form:true,saved_read_failure:true,queue_filtering:true,reassignment_separate:true,late_response_guard:true,mobile_width:390,page_errors:errors,cloud_calls:0};
  fs.writeFileSync('outputs/identity-continuation-verification.json',JSON.stringify(result,null,2));console.log('PASS: '+JSON.stringify(result));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
