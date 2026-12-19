// Synthetic browser regression for overlapping progress reads and teacher input.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage(),errors=[],writes=[];
 const student={id:1,student_id:1,name:'张同学',student_code:'001'},other={id:2,student_id:2,name:'王同学',student_code:'002',submission_id:2};
 const processing={...other,score:0,total_points:1,is_final:false,question_count:1,confirmed_count:0,recognition:{state:'processing',needs_attention:false,uncertain_count:0}};
 let uploadGate=null,uploadHeld=false,uploadJob=null,quickJob={id:1,state:'running',stage:'identifying',completed:0,total:1,message:'识别中',errors:[]};
 let classJob={id:2,state:'running',stage:'grading',completed:0,total:1,message:'批改中',errors:[]};
 const photo={id:1,url:'/photo.svg',status:'identified',submission_id:null,identified_text:'姓名：张同学',candidates:[],match_details:{method:'pending',observed_names:['张同学']}};
 let task={id:1,name:'并行操作验收',total_points:1,questions:[{id:1,number:1,kind:'word',answer:'receive',points:1}],
  submissions:[structuredClone(processing)],assignments:[{id:1,class_id:1,class_name:'测试班'}],background_jobs:1};
 let assignment={id:1,task_id:1,class_id:1,class_name:'测试班',task_name:task.name,total_points:1,students:[student,structuredClone(processing)],counts:{expected:2,submitted:1,completed:0}};
 const attention={summary:{identity_photos:1,failed_submissions:0,ungraded_submissions:0,uncertain_questions:0,uncertain_submissions:0,attention_count:1},
  items:[{kind:'identity',photo_id:1,reason:'请核对姓名'}]};
 let taskReads=0,taskReplies=0,classReads=0,jobReads=0,assignmentHeld=false,taskHeld=false,holdTask=null,holdAssignment=null,extraReads=0;
 const gate=()=>{let release;return {promise:new Promise(r=>release=r),release:()=>release()}};
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
 await page.context().route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;
  if(u.hostname!=='interaction.test')return route.abort();
  if(req.method()!=='GET')writes.push(p);
  let data;
  if(p==='/api/tasks/1'){
   taskReads++;data=structuredClone(task);if(holdTask){const current=holdTask;holdTask=null;taskHeld=true;await current.promise}taskReplies++;
  }else if(p==='/api/classes')data={classes:[]};
  else if(p==='/api/assignments/1'){
   classReads++;data=structuredClone(assignment);if(holdAssignment){const current=holdAssignment;holdAssignment=null;assignmentHeld=true;await current.promise}
  }else if(p==='/api/assignments/1/photos'){extraReads++;data={photos:[photo],summary:{matched:1,pending:1}};}
  else if(p==='/api/batch-photos/1/process'){uploadJob=quickJob;data={job:quickJob};}
  else if(p==='/api/batch-photos/1')data=photo;
  else if(p==='/api/grading-jobs/1')data={job:quickJob};
  else if(p==='/api/assignments/1/grading-jobs'){jobReads++;
   const uploading=req.frame().url().includes('tab=upload');
   if(uploading&&uploadGate){uploadHeld=true;await uploadGate.promise}
   data={job:uploading?uploadJob:classJob};}
  else if(p==='/api/assignments/1/attention')data=attention;
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const wait=async fn=>{for(let i=0;i<150;i++){if(await fn())return;await page.waitForTimeout(100)}throw new Error('Condition timed out: '+JSON.stringify({taskReads,taskReplies,classReads,jobReads,taskHeld,assignmentHeld}))};
 const blur=()=>page.evaluate(()=>document.activeElement?.blur());
 const finished=()=>({...structuredClone(processing),score:1,is_final:true,recognition:{state:'completed',needs_attention:false,uncertain_count:0}});
 const ready=async()=>{await page.waitForFunction(()=>!!classUI.taskLink);};
 try{
  await page.goto('http://interaction.test/tasks/1');await ready();
  // The task and upload views now live on separate routes. Exercise both concurrently.
  const upload=await page.context().newPage();
  upload.on('pageerror',e=>errors.push(e.message));
  const openUpload=async()=>{
    await upload.goto('http://interaction.test/assignments/1?tab=upload');
    await upload.waitForFunction(()=>!!classUI.attention);
  };
  await openUpload();
  await upload.locator('#batch-answer-layout').selectOption('separate');
  await upload.locator('#assignment-photo-archive>summary').click();
  await upload.locator('[data-class-action=batch-identify]').click();await upload.waitForFunction(()=>!state.busy);
  await upload.evaluate(()=>{window.quickRef=classUI.batchPhotos[0];window.quickCard=document.querySelector('#assignment-photo-archive')});
  await page.evaluate(()=>{window.listNode=document.querySelector('#task-submissions');window.answers=[...document.querySelectorAll('#main>details')].at(-1);window.answers.open=true});
  const initialExtra=extraReads,initialTaskReads=taskReads;
  await wait(()=>taskReplies>initialTaskReads);await page.waitForTimeout(150);
  assert(await upload.evaluate(()=>classUI.batchPhotos[0]===window.quickRef&&window.quickRef.id===1),'Task refresh must not forget the photo while single-photo processing is active');
  assert(await upload.evaluate(()=>document.querySelector('#assignment-photo-archive')===window.quickCard));
  assert(await upload.locator('#batch-photo-input').isDisabled());assert.equal(await upload.locator('#batch-answer-layout').inputValue(),'separate');
  assert(await page.evaluate(()=>document.querySelector('#task-submissions')===window.listNode),'Unchanged task data must not rebuild the list');
  assert.equal(extraReads,initialExtra,'Task polling does not reread photo/class evidence');
  task.submissions=[finished()];task.pending_identity_photos=1;
  await page.waitForFunction(()=>recognitionList.rows[0].score===1);
  assert.equal(await page.locator('#task-pending-photos').count(),1);assert(await page.evaluate(()=>window.answers.isConnected&&window.answers.open));
  assert(await upload.evaluate(()=>classUI.batchPhotos[0]===window.quickRef&&document.querySelector('#assignment-photo-archive')===window.quickCard));
  task.pending_identity_photos=0;await page.locator('#task-pending-photos').waitFor({state:'detached'});

  // Teacher starts entering a search after a progress request has already left.
  const paused=gate();holdTask=paused;taskHeld=false;task.submissions[0].score=.5;
  await wait(()=>taskHeld);const previousReplies=taskReplies;
  await page.locator('[data-recognition-search=task]').fill('王');
  await page.evaluate(()=>window.searchNode=document.querySelector('[data-recognition-search=task]'));
  paused.release();await wait(()=>taskReplies>previousReplies);await page.waitForTimeout(200);
  assert(await page.evaluate(()=>document.querySelector('[data-recognition-search=task]')===window.searchNode&&document.activeElement===window.searchNode),'Late response must not replace the focused search');
  assert.equal(await page.evaluate(()=>recognitionList.rows[0].score),1);
  assert.match(await page.locator('#task-status-message').innerText(),/结束当前操作后/);
  await blur();await page.waitForFunction(()=>recognitionList.rows[0].score===.5);

  // A chosen file is protected even if it was selected during the network wait.
  await page.goto('http://interaction.test/tasks/1');await ready();
  uploadJob=null;uploadGate=gate();
  await upload.goto('http://interaction.test/assignments/1?tab=upload');
  await wait(()=>uploadHeld);
  const fileGate=gate();holdTask=fileGate;taskHeld=false;task.submissions[0].score=.25;
  await wait(()=>taskHeld);const fileReplies=taskReplies;
  await upload.locator('#batch-photo-input').setInputFiles({name:'teacher.png',mimeType:'image/png',buffer:Buffer.from('synthetic local selection')});
  await page.locator('[data-recognition-search=task]').focus();
  uploadGate.release();await upload.waitForFunction(()=>!!classUI.attention);
  fileGate.release();await wait(()=>taskReplies>fileReplies);await page.waitForTimeout(200);
  assert.equal(await upload.locator('#batch-photo-input').evaluate(el=>el.files.length),1,'In-flight read cannot clear a selected upload');
  assert.equal(await page.evaluate(()=>recognitionList.rows[0].score),.5);
  await upload.locator('#batch-photo-input').setInputFiles([]);await upload.close();await blur();await page.waitForFunction(()=>recognitionList.rows[0].score===.25);
  // Final result removes the busy flag and still updates the result list once.
  task.background_jobs=0;task.submissions[0].score=1;await page.waitForFunction(()=>recognitionList.rows[0].score===1);
  const endedReads=taskReads;await page.waitForTimeout(2800);assert.equal(taskReads,endedReads);

  await page.goto('http://interaction.test/assignments/1?tab=attention');await page.waitForFunction(()=>classUI.job?.state==='running');
  await page.locator('#attention-results [data-class-action=batch-confirm]').click();await page.locator('#class-dialog').waitFor();
  assert.equal(await page.evaluate(()=>state.newTaskDirty),false,'Opening a window without editing is still an interaction');
  classJob={...classJob,state:'done',completed:1};assignment.students[1]=finished();assignment.counts.completed=1;
  await page.waitForFunction(()=>classUI.job?.state==='done');assert.equal(await page.locator('#class-dialog').count(),1,'Completing a batch must not dismiss an untouched confirmation window');
  assert.match(await page.locator('#batch-job-status').innerText(),/结束当前操作后/);
  await page.locator('#class-dialog [name=assignment_student_id]').selectOption('1');
  await page.locator('#class-dialog [name=observed_name]').fill('错名证据');await page.waitForTimeout(1800);
  assert.equal(await page.locator('#class-dialog [name=observed_name]').inputValue(),'错名证据');
  assert.equal(await page.evaluate(()=>classUI.data.students[1].recognition.state),'processing');
  await page.locator('#class-dialog [data-class-action=dialog-close]').click();
  await page.waitForFunction(()=>classUI.data.students[1].recognition.state==='completed');

  // Protect input that begins while the final full class read is in flight.
  classJob={...classJob,state:'running',completed:0};assignment.students[1]=structuredClone(processing);assignment.counts.completed=0;
  await page.goto('http://interaction.test/assignments/1?tab=attention');await page.waitForFunction(()=>classUI.job?.state==='running');
  const classGate=gate();holdAssignment=classGate;assignmentHeld=false;
  classJob={...classJob,state:'done',completed:1};assignment.students[1]=finished();assignment.counts.completed=1;
  await wait(()=>assignmentHeld);await page.locator('#attention-results [data-class-action=batch-confirm]').click();await page.locator('#class-dialog').waitFor();
  classGate.release();await page.waitForTimeout(300);assert.equal(await page.locator('#class-dialog').count(),1,'Final class response checks interaction again before rendering');
  await page.locator('#class-dialog [data-class-action=dialog-close]').click();await page.waitForFunction(()=>classUI.data.students[1].recognition.state==='completed');

  // A late task read cannot restore the old page after navigation.
  task.background_jobs=1;await page.goto('http://interaction.test/tasks/1');await ready();
  const leave=gate();holdTask=leave;taskHeld=false;await wait(()=>taskHeld);
  await page.locator('a[data-nav][href="/classes"]').first().click();await page.locator('#class-list-results').waitFor();leave.release();await page.waitForTimeout(300);
  assert.equal(new URL(page.url()).pathname,'/classes');assert.equal(await page.locator('#task-class-panel').count(),0);
  assert.deepEqual(errors,[]);assert.deepEqual(writes,['/api/batch-photos/1/process']);
  fs.writeFileSync('outputs/background-interaction-verification.json',JSON.stringify({passed:true,task_reads:taskReads,class_reads:classReads,photo_reads:extraReads,writes,page_errors:errors,cloud_calls:0,overlapping_progress:true,teacher_input_preserved:true,late_response_protection:true},null,2));
  console.log('PASS: simultaneous task/photo polling, stable upload and evidence DOM, changed-only results, pending identity counts, in-flight search/file protection, final refresh, untouched/dirty dialogs, late class response, navigation guard, GET-only background.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
