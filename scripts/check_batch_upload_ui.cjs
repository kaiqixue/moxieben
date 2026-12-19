// Upload failures and progress recovery use synthetic responses, never real photos/OCR.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
 let photos=[],job=null,reads=0,jobReads=0,postNames=[],layouts=[],starts=0,failLists=0,failStarts=0,failJobReads=0,acceptThenFail=false,loseUploadResponse=false,rejectNames=[],events=[];
 const assignment={id:1,task_id:1,class_id:1,class_name:'测试班',task_name:'批量上传验收',students:[],counts:{expected:10,submitted:0,completed:0},total_points:1};
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;
  if(u.origin!=='http://localhost:55431')return route.abort();
  if(req.method()!=='GET')events.push(req.method()+' '+p);
  let data;
  if(p==='/api/classes')data={classes:[]};
  else if(p==='/api/assignments/1')data=assignment;
  else if(p==='/api/assignments/1/attention')data={summary:{identity_photos:job?0:photos.length,processing_photos:job?photos.length:0,failed_submissions:0,ungraded_submissions:0,uncertain_questions:0,attention_count:0},items:[]};
  else if(p==='/api/assignments/1/photos' && req.method()==='POST'){
   const body=req.postDataBuffer().toString('latin1'),name=/filename="([^"]+)"/.exec(body)?.[1];postNames.push(name);
   layouts.push(/name="answer_layout"\r\n\r\n([^\r]+)/.exec(body)?.[1]);
   if(rejectNames.includes(name))return route.fulfill({status:400,json:{error:'模拟文件不合格'}});
   const upload_id=/name="upload_id"\r\n\r\n([^\r]+)/.exec(body)?.[1];
   data={id:photos.length+1,upload_id,url:'/photo.svg',status:'uploaded',answer_layout:layouts.at(-1),submission_id:null};photos.push(data);
   if(loseUploadResponse){loseUploadResponse=false;failLists++;return route.fulfill({status:503,json:{error:'响应丢失，实际已保存'}});}
  }else if(p==='/api/assignments/1/photos'){
   reads++;if(photos.length && failLists-- >0)return route.fulfill({status:503,json:{error:'模拟照片列表读取失败'}});
   data={photos:photos.map(p=>({...p,processing_identity:!!job})),summary:{matched:0,pending:photos.length,processing_photos:job?photos.length:0}};
  }else if(p==='/api/assignments/1/grading-jobs'){
   if(req.method()==='POST'){
    starts++;if(failStarts-- >0)return route.fulfill({status:503,json:{error:'模拟后台受理失败'}});
    job={id:1,state:'queued',stage:'identifying',completed:0,total:photos.length,message:'等待后台处理',errors:[]};
    if(acceptThenFail){acceptThenFail=false;return route.fulfill({status:503,json:{error:'模拟受理成功但响应丢失'}})}
   }else {jobReads++;if(job && failJobReads-- >0)return route.fulfill({status:503,json:{error:'模拟进度读取失败'}});}
   data={job};
  }else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const wait=async fn=>{for(let i=0;i<120;i++){if(await fn())return;await page.waitForTimeout(100)}throw new Error('Condition timed out: '+JSON.stringify({reads,starts,jobReads,postNames}))};
 const setup=async options=>{
  await page.goto('http://localhost:55431/classes');await page.locator('#class-list-results').waitFor();await page.evaluate(()=>sessionStorage.clear());
  photos=[];job=null;reads=0;jobReads=0;postNames=[];layouts=[];starts=0;failLists=0;failStarts=0;failJobReads=0;acceptThenFail=false;rejectNames=[];events=[];
  if(options?.rejectNames)rejectNames=options.rejectNames;if(options?.failLists)failLists=options.failLists;if(options?.failStarts)failStarts=options.failStarts;
  await page.goto('http://localhost:55431/assignments/1?tab=upload');await page.locator('#batch-job-status p').waitFor({state:'attached'});
 };
 const files=names=>names.map(name=>({name,mimeType:'image/png',buffer:Buffer.from('synthetic local fixture '+name)}));
 const upload=async names=>{await page.locator('#batch-photo-input').setInputFiles(files(names));await page.locator('[data-workspace-upload]').click();await page.waitForFunction(()=>!state.busy)};
 const stop=()=>page.evaluate(()=>clearTimeout(classJobTimer));
 try{
  await setup({rejectNames:['first.png']});
  await page.route('**/api/assignments/1/photos',async route=>{
    const req=route.request();
    if(req.method()==='POST'&&req.postDataBuffer().includes(Buffer.from('filename="second.png"')))loseUploadResponse=true;
    return route.fallback();
  });
  await upload(['first.png','second.png','third.png']);
  const selection=()=>page.locator('#batch-photo-input').evaluate(el=>[...el.files].map(f=>f.name));
  assert.deepEqual(postNames,['first.png','second.png']);
  assert.deepEqual(await selection(),['first.png','third.png']);
  rejectNames=[];
  await page.locator('[data-upload-retry]').click();
  await page.waitForFunction(()=>!state.busy);
  await stop();
  assert.deepEqual(postNames,['first.png','second.png','first.png']);
  assert.equal(photos.length,2);
  console.log(JSON.stringify({postNames,saved:photos.length,selection:await selection()}));
  assert.deepEqual(await selection(),['third.png'],'Retry must keep the unsubmitted third file');
  assert.match(await page.locator('[data-upload-state=pending]').innerText(),/third\.png.*未提交/);
  await page.unroute('**/api/assignments/1/photos');
  await setup({failLists:1});const beforeFailure=reads;await upload(['one.png','two.png','three.png']);
  assert.equal(postNames.length,3,'Reading the photo list must not abort the remaining uploads');
  assert.equal(photos.length,3);assert.equal(starts,1);assert.equal(await page.locator('#batch-photo-input').evaluate(el=>el.files.length),0);
  assert.match(await page.locator('#batch-job-status').innerText(),/列表.*重新读取|列表.*重试/);
  await wait(()=>reads>=beforeFailure+2);assert.equal(reads-beforeFailure,2,'One failed list read and one retry');await page.waitForFunction(()=>classUI.batchPhotos.length===3);
  assert.doesNotMatch(await page.locator('#batch-job-status').innerText(),/列表.*重新读取|列表.*重试/);
  assert.equal(starts,1);assert.equal(postNames.length,3,'List recovery never reuploads photos');
  failJobReads=1;await page.waitForFunction(()=>document.querySelector('#batch-job-status').textContent.includes('状态暂时无法获取'));
  await page.waitForFunction(()=>!document.querySelector('#batch-job-status').textContent.includes('状态暂时无法获取'),{},{timeout:10000});
  assert.equal(starts,1,'Progress retry is GET-only');await stop();

  // A failed final list read must recover even after the background job finishes.
  job={...job,state:'done',stage:'grading',completed:3};failLists=1;
  await page.evaluate(()=>loadAssignmentWorkbench(1));
  assert.match(await page.locator('#batch-job-status').innerText(),/列表.*重新读取|列表.*重试/);
  await page.waitForFunction(()=>classUI.job?.state==='done'&&!classUI.photoReadError&&!classUI.refreshPending);
  assert.equal(starts,1);assert.equal(postNames.length,3);await stop();

  await setup();const initial=reads;
  const ten=Array.from({length:10},(_,i)=>`student-${i+1}.png`);
  await page.locator('#batch-answer-layout').selectOption('separate');await upload(ten);await stop();
  assert.equal(reads-initial,1,'Normal upload refreshes the whole photo list once after all files');
  assert.deepEqual(postNames,ten);assert.equal(starts,1);assert.deepEqual(layouts,ten.map(()=>'separate'));
  const normal={files:10,whole_list_reads:reads-initial,upload_posts:postNames.length,background_posts:starts};

  await setup({rejectNames:['bad.png']});await upload(['one.png','bad.png','three.png']);await stop();
  assert.equal(postNames.length,3);assert.equal(photos.length,2);assert.equal(starts,1);
  const partial=await page.locator('#batch-progress').innerText();assert.match(partial,/2/);assert.match(partial,/1/);assert.match(await page.locator('[data-upload-state=failed]').innerText(),/bad\.png/);
  assert.deepEqual(await page.locator('#batch-photo-input').evaluate(el=>[...el.files].map(f=>f.name)),['bad.png']);
  rejectNames=[];job={...job,state:'done'};await page.evaluate(()=>loadAssignmentWorkbench(1));await page.locator('[data-upload-retry]').click();await page.waitForFunction(()=>!state.busy);await stop();assert.deepEqual(postNames,['one.png','bad.png','three.png','bad.png'],'Only the explicitly failed photo is retried');assert.equal(photos.length,3);

  await setup({failStarts:1});await upload(['one.png','two.png']);await stop();
  assert.equal(photos.length,2);assert.equal(starts,1);assert.equal(await page.locator('#batch-photo-input').evaluate(el=>el.files.length),0);
  assert.match(await page.locator('#batch-job-status').innerText(),/未确认|未成功/);assert.match(await page.locator('#batch-job-status').innerText(),/处理已上传照片/);
  await page.locator('[data-class-action=batch-start]').click();await page.waitForFunction(()=>!state.busy);await stop();
  assert.equal(postNames.length,2,'Continue starts saved photos, never uploads again');assert.equal(starts,2);
  assert.doesNotMatch(await page.locator('#batch-job-status').innerText(),/未确认|未成功/);assert.match(await page.locator('#batch-progress').innerText(),/2/);

  await setup();acceptThenFail=true;await upload(['one.png','two.png']);
  await page.waitForFunction(()=>classUI.job?.state==='queued'&&!classUI.startError);await stop();
  assert.equal(starts,1,'A lost submission response is recovered by reading the accepted job');assert.equal(postNames.length,2);

  await setup();loseUploadResponse=true;await upload(['accepted.png','not-yet.png']);await stop();assert.deepEqual(postNames,['accepted.png']);assert.equal(photos.length,1);assert.equal(starts,0);assert.equal(await page.locator('[data-upload-retry]').count(),0,'Unknown upload response is never offered automatic retry');assert.match(await page.locator('#batch-progress').innerText(),/未确认/);assert.deepEqual(await page.locator('#batch-photo-input').evaluate(el=>[...el.files].map(f=>f.name)),['not-yet.png'],'Files not attempted remain selected');assert(await page.locator('#assignment-photo-archive').getAttribute('open')!==null);

  await setup({rejectNames:['bad.png']});await upload(['bad.png']);await stop();assert.equal(starts,0);assert.equal(photos.length,0);
  await setup();await page.locator('[data-workspace-upload]').click();await page.waitForFunction(()=>!state.busy);assert.equal(starts,0);assert.equal(postNames.length,0);
  await upload(['not-an-image.txt']);await stop();assert.equal(starts,0);assert.equal(postNames.length,0);
  await upload(Array.from({length:101},(_,i)=>i+'.png'));await stop();assert.equal(starts,0);assert.equal(postNames.length,0);
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  assert.deepEqual(errors,[]);
  fs.writeFileSync('outputs/batch-upload-verification.json',JSON.stringify({passed:true,normal,partial_failure:true,list_failure_recovery:true,progress_read_recovery:true,start_failure_recovery:true,limits:true,page_errors:errors,cloud_calls:0},null,2));
  console.log('PASS: one final list read, upload/list separation, GET-only list/progress recovery, partial failure, saved-photo start retry, layout, limits and mobile. '+JSON.stringify(normal));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});





