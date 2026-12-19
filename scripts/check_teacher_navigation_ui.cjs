// Synthetic teacher navigation. Intercepted services only; never touches production/cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}});
 let writes=[],errors=[],failSave=false,workbenchReads=0,archived=false,pendingStudent=false,removedGroup=false,extraAssignments=[];
 const q={question_id:1,number:1,kind:'word',answer:'receive',transcript:'recieve',machine_text:'recieve',score:0,points:1,graded:true,confirmed:false,uncertain:true,matched:false,regions:[],diff:[],auto_result:{transcript:'recieve',uncertain:true,reason:'两个识别结果不同'}};
 const identity={assignment_id:1,class_id:1,class_name:'测试班',name:'学生甲',student_code:'01',student_id:1};
 const sub=()=>({id:1,task_id:1,task_name:'第一课默写',identity,student_code:'01',is_final:true,status:'confirmed',grading_state:'final',score:q.score,total_points:1,confirmed_count:q.confirmed?1:0,recognition:{state:q.uncertain?'uncertain':'completed',uncertain_count:q.uncertain?1:0,needs_attention:q.uncertain,failed:false,first_question_id:q.uncertain?1:null},pages:[{id:1,url:'/photo.svg',width:640,height:900,status:'done',blocks:[]}],reviews:[q]});
 const summary=()=>({id:1,class_id:1,class_name:'测试班',class_archived:archived,task_id:1,task_name:'第一课默写',term:'本学期',created_at:'2026-11-02',expected:2,submitted:1,completed:1,attention_items:q.uncertain?1:0,attention_submissions:q.uncertain?1:0,pending_identity_photos:0,processing:0,failed:0,ungraded:0,status:'ok'});
 const assignment=()=>({...summary(),total_points:1,counts:{expected:2,submitted:1,completed:1,not_submitted:1,uncertain_questions:q.uncertain?1:0,attention_items:q.uncertain?1:0},students:[{...identity,id:1,submission_id:1,task_id:1,state:'completed',score:q.score,total_points:1,is_final:true,recognition:sub().recognition},{id:2,student_id:2,name:'学生乙',student_code:'02',exempt:false,state:'not_submitted',submission_id:null,recognition:{state:'not_uploaded',uncertain_count:0,needs_attention:false}}]});
 const task=()=>({id:1,name:'第一课默写',questions:[{...q,id:1}],total_points:1,assignments:[summary()],submissions:[sub()]});
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{const r=route.request(),u=new URL(r.url()),p=u.pathname;if(u.hostname!=='workflow.test')return route.abort();let data;
  if(r.method()!=='GET')writes.push({path:p,body:r.postDataJSON()});
  if(p==='/api/workbench/assignments'){workbenchReads++;data={assignments:[summary(),...extraAssignments]};}
  else if(p==='/api/assignments/1')data=assignment();
  else if(p==='/api/assignments/1/photos')data={photos:[],summary:{pending:0,matched:1,remaining_students:1}};
  else if(p==='/api/assignments/1/grading-jobs')data={job:null};
  else if(p==='/api/assignments/1/attention')data={summary:{attention_count:q.uncertain?1:0,identity_photos:0,uncertain_questions:q.uncertain?1:0,failed_submissions:0,ungraded_submissions:0},items:q.uncertain?[{id:'question:1:1',kind:'question',assignment_id:1,student_name:'学生甲',student_code:'01',submission_id:1,question_id:1,number:1,reason:'两个识别结果不同'}]:[]};
  else if(p==='/api/submissions/1')data=sub();
  else if(p==='/api/submissions/1/reviews/1'){
   if(failSave)return route.fulfill({status:503,json:{error:'模拟保存失败'}});
   const b=r.postDataJSON();q.transcript=b.transcript??q.transcript;q.score=b.quick_decision==='correct'||q.transcript==='receive'?1:0;q.uncertain=false;q.confirmed=true;data=sub();
  }else if(p==='/api/classes')data={classes:[{id:1,name:'测试班',student_count:2}]};
  else if(p==='/api/tasks/1')data=task();
  else if(p==='/api/tasks')data={tasks:[task()]};
  else if(p==='/api/assignments/1/analysis')data={assignment:summary(),counts:{expected:2,final:1,wrong_students:1,wrong_answers:1,pending_questions:pendingStudent?1:0},questions:[{id:1,number:1,kind:'word',answer:'receive',variants:[],wrong_count:1,valid_count:1,wrong_rate:100,pending_count:pendingStudent?1:0,common_answers:removedGroup?[]:[{id:0,answer_status:'text',text:'recieve',count:1}],mistakes:[{submission_id:1,question_id:1,student_code:'01',student_name:'学生甲',answer_group:0}]}],students:pendingStudent?[{id:2,submission_id:1,student_code:'02',name:'学生乙',pending:[{question_id:1}]}]:[],generated_at:'2026-11-02'};
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="900"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 // Nav.restore commits focus/scroll on the next frame. Typing before that frame
 // races the focus restoration and can send the synthetic clear to <main>.
 const ready=async()=>{await page.waitForFunction(()=>!document.querySelector('#main>.loading')&&!document.querySelector('#attention-count')?.textContent.includes('正在读取'));await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));};
 try{
  await page.goto('http://workflow.test/');await ready();assert.match(await page.locator('h1').innerText(),/教师工作台/);
  await page.locator('#recent-grades-1').click();await ready();assert.match(page.url(),/tab=grades/);assert.equal(await page.locator('[data-workspace-nav] a').count(),4);
  await page.locator('[data-recognition-search]').fill('学生甲');await page.locator('#assignment-recognition-order').selectOption('number');assert.match(page.url(),/g.q=/);
  const historyLength=await page.evaluate(()=>history.length);await page.locator('[data-class-assignment-row="1"] [data-student-answer]').click();await ready();
  assert.equal(await page.locator('[data-action="return-context"]').count(),1);assert.match(await page.locator('[data-action="return-context"]').innerText(),/返回成绩名单/);
  await page.locator('[data-action="return-context"]').click();await page.waitForURL(/tab=grades/);await ready();assert.equal(await page.locator('[data-recognition-search]').inputValue(),'学生甲');assert.equal(await page.locator('#assignment-recognition-order').inputValue(),'number');assert.equal(await page.evaluate(()=>history.length),historyLength+1);
  await page.locator('[data-workspace-nav] a[href*="tab=attention"]').click();await ready();assert.equal(await page.locator('#attention-search').inputValue(),'');
  await page.locator('[data-attention-item] a[data-nav]').click();await ready();assert.match(await page.locator('[data-action="quick-correct"]').innerText(),/下一项/);
  await page.locator('.review-details summary').click();await page.locator('[data-field="transcript"]').fill('receive');await page.locator('[data-action="return-context"]').click();await page.locator('#leave-dialog').waitFor({state:'visible'});
  await page.getByRole('button',{name:'继续编辑',exact:true}).click();assert.equal(await page.locator('[data-field="transcript"]').inputValue(),'receive');
  const reviewUrl=page.url(),reviewHistory=await page.evaluate(()=>history.length);
  await page.evaluate(()=>history.back());await page.locator('#leave-dialog').waitFor({state:'visible'});await page.keyboard.press('Escape');await page.waitForTimeout(100);
  assert.equal(page.url(),reviewUrl);assert.equal(await page.evaluate(()=>history.length),reviewHistory);assert.equal(await page.locator('[data-field="transcript"]').inputValue(),'receive');
  failSave=true;await page.locator('[data-action="return-context"]').click();await page.getByRole('button',{name:'保存并离开',exact:true}).click();await page.waitForFunction(()=>!state.busy);assert.match(page.url(),/submissions\/1/);assert.equal(await page.locator('[data-field="transcript"]').inputValue(),'receive');
  failSave=false;await page.getByRole('button',{name:'保存并离开',exact:true}).click();await ready();await page.waitForURL(/tab=attention/);assert.equal(writes.length,2);
  await page.locator('[data-workspace-nav] a[href*="/analysis"]').click();await ready();await page.locator('[data-answer-filter="0"]').click();await page.locator('.student-links a').click();await ready();await page.reload();await ready();assert.match(page.url(),/submissions\/1/);await page.locator('[data-action="return-context"]').click();await page.waitForURL(/\/analysis/);await ready();assert.equal(await page.locator('[data-answer-filter="0"]').getAttribute('aria-pressed'),'true');
  await page.locator('[data-workspace-nav] a[href*="tab=grades"]').click();await ready();await page.locator('[data-recognition-search]').fill('');await page.locator('[data-upload-student="2"]').click();await ready();assert.match(page.url(),/student=2/);assert.match(await page.locator('#upload-target').innerText(),/学生乙/);assert.equal(writes.length,2);
  await page.locator('#batch-photo-input').setInputFiles({name:'合成.png',mimeType:'image/png',buffer:Buffer.from('synthetic')});assert.match(await page.locator('#upload-file-list').innerText(),/合成.png/);await page.locator('[data-workspace-nav] a[href*="tab=grades"]').click();await page.locator('#leave-dialog').waitFor({state:'visible'});await page.keyboard.press('Escape');assert.equal(await page.locator('#batch-photo-input').evaluate(el=>el.files.length),1);
  await page.locator('[data-upload-remove]').click();await page.locator('[data-workspace-nav] a[href*="tab=grades"]').click();await ready();
  // Skipping a dirty last exception needs a single leave decision, with no extra history.
  q.uncertain=true;await page.goto('http://workflow.test/assignments/1?tab=attention&a.kind=question');await ready();await page.locator('[data-attention-item] a[data-nav]').click();await ready();await page.locator('.review-details summary').click();await page.locator('[data-field="transcript"]').fill('discard this');
  await page.locator('[data-action="next-attention"]').click();await page.getByRole('button',{name:'放弃修改',exact:true}).click();await page.waitForURL(/tab=attention/);await ready();assert.equal(await page.locator('#leave-dialog').count(),0);assert.equal(writes.length,2);
  // Storage is an optional backup; disabling it cannot break the return contract.
  await page.evaluate(()=>{Storage.prototype.setItem=()=>{throw Error('disabled')};Storage.prototype.getItem=()=>{throw Error('disabled')}});
  await page.locator('[data-attention-item] a[data-nav]').click();await ready();await page.locator('[data-action="return-context"]').click();await page.waitForURL(/tab=attention/);await ready();
  await page.goto('http://workflow.test/assignments/1?view=uncertain');await ready();assert.match(page.url(),/a.kind=question/);assert.equal(await page.locator('#attention-kind').inputValue(),'question');assert.equal(await page.locator('#attention-search').inputValue(),'');
  await page.locator('[data-attention-item] a[data-nav]').focus();assert(await page.evaluate(async()=>{const focused=document.activeElement;await loadAssignmentWorkbench(1);return focused===document.activeElement}),'Polling retains focused exception link');
  pendingStudent=true;await page.goto('http://workflow.test/assignments/1/analysis?g.q=甲&a.kind=question');await ready();await page.locator('[data-answer-filter="0"]').click();assert(await page.locator('.notice .student-links a').isVisible(),'Answer filtering never hides the pending student');
  await page.emulateMedia({media:'print'});assert(!await page.locator('.sidebar').isVisible());assert(!await page.locator('.analysis-tools').isVisible());await page.emulateMedia({media:'screen'});
  await page.locator('.student-links a[data-answer-group]').click();await ready();removedGroup=true;await page.locator('[data-action="return-context"]').click();await page.waitForURL(/\/analysis/);await ready();assert.match(await page.locator('#toast').innerText(),/分组已更新/);assert.equal(await page.locator('[data-answer-filter="0"]').count(),0);
  archived=true;identity.class_archived=true;await page.goto('http://workflow.test/assignments/1?tab=upload');await ready();assert.match(page.url(),/tab=grades/);assert.equal(await page.locator('[data-workspace-nav] a').count(),2);assert.equal(await page.locator('#batch-photo-input').count(),0);
  await page.goto('http://workflow.test/submissions/1?question=1');await ready();assert(await page.locator('[data-action="quick-correct"]').isDisabled());assert.equal(await page.locator('#page-upload').count(),0);assert.equal(writes.length,2);
  archived=false;identity.class_archived=false;extraAssignments=Array.from({length:24},(_,i)=>({...summary(),id:i+2,task_name:'较早作业'+i,attention_items:0,created_at:'2025-01-01'}));await page.goto('http://workflow.test/assignments');await ready();assert.equal(await page.locator('[data-workbench-row]').count(),20);await page.locator('#workbench-search').fill('较早作业23');assert.equal(await page.locator('[data-workbench-row]').count(),1,'Search runs on the full dataset before the twenty-item limit');
  for(const width of [1440,900,390]){await page.setViewportSize({width,height:1000});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await page.screenshot({path:`outputs/teacher-navigation-${width}.png`,fullPage:true});}
  assert.deepEqual(errors,[]);fs.writeFileSync('outputs/teacher-navigation-ui-verification.json',JSON.stringify({passed:true,workbenchReads,return_context:true,unsaved_three_way:true,save_failure_preserves:true,analysis_restore:true,upload_selection:true,widths:[1440,900,390],writes:writes.length,cloud_calls:0,page_errors:errors},null,2));console.log('PASS: teacher workbench, namespaces, return/history, three-way save, failure recovery, analysis restoration, upload target/files and responsive layout.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
