// Self-contained synthetic browser fixture. No database, credentials or cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}});
 const root=path.resolve(__dirname,'..'),errors=[],writes=[];
 let job,started=false,legacy=false,failJobReads=0,failSubReads=0;
 let reads={jobs:0,photos:0,photo:0,sub:0};
 const reset=()=>{job={id:1,state:'queued',stage:'identifying',completed:0,total:1,message:'等待处理',errors:[],updated_at:'now'};reads={jobs:0,photos:0,photo:0,sub:0}};
 reset();
 const student={id:1,student_id:1,name:'测试同学',student_code:'001'};
 const assignment={id:1,task_id:1,class_id:1,class_name:'测试班',task_name:'进度验收',students:[student],counts:{expected:1,submitted:0}};
 const task={id:1,name:'进度验收',questions:[],submissions:[],assignments:[{id:1,class_id:1,class_name:'测试班'}]};
 let photo={id:1,url:'/photo.png',status:'identified',identified_text:'姓名：测试同学',candidates:[],blocks:[],match_details:{method:'pending'},submission_id:null};
 const sub=()=>({id:1,task_id:1,task_name:'进度验收',student_code:'001',identity:{...student,assignment_id:1,class_name:'测试班'},
  score:job.state==='done'?1:0,total_points:1,question_count:1,confirmed_count:0,is_final:job.state==='done',grading_state:job.state==='done'?'final':'running',processing_job:legacy?null:job,
  pages:[{id:1,url:'/photo.png',width:640,height:240,status:'done',blocks:[]}],reviews:[{question_id:1,number:1,kind:'word',answer:'receive',transcript:'receive',points:1,score:1,confirmed:false,graded:true,uncertain:false,regions:[],diff:[]}]});
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;
  if(url.hostname!=='progress.test')return route.abort();
  if(req.method()!=='GET')writes.push(p);
  let data;
  if(p==='/api/tasks/1')data=task;
  else if(p==='/api/classes')data={classes:[]};
  else if(p==='/api/assignments/1')data=assignment;
  else if(p==='/api/assignments/1/photos'){reads.photos++;data={photos:[photo]};}
  else if(p==='/api/batch-photos/1'){reads.photo++;data={...photo,evidence_loaded:true};}
  else if(p==='/api/assignments/1/attention')data={summary:{},items:[]};
  else if(p==='/api/assignments/1/grading-jobs'&&!started)data={job:null};
  else if(p==='/api/batch-photos/1/process'){started=true;data={job};}
  else if(p==='/api/grading-jobs/1'||p==='/api/assignments/1/grading-jobs'){reads.jobs++;if(failJobReads-- >0)return route.fulfill({status:503,json:{error:'模拟状态读取失败'}});data={job};}
  else if(p==='/api/submissions/1'){reads.sub++;if(failSubReads-- >0)return route.fulfill({status:503,json:{error:'模拟成绩读取失败'}});data=sub();}
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected request '+p}});
  else if(p==='/photo.png')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else {
   const html=require('./render_index.cjs')();
   return route.fulfill({contentType:'text/html',body:html});
  }
  return route.fulfill({json:data});
 });
 const wait=async fn=>{for(let i=0;i<120;i++){if(await fn())return;await page.waitForTimeout(100)}throw new Error('Expected polling condition did not occur: '+JSON.stringify(reads))};
 try{
  await page.goto('http://progress.test/assignments/1?tab=upload');await page.waitForFunction(()=>!!classUI.attention);
  await page.locator('#assignment-photo-archive>summary').click();
  const initial=reads.photos;
  await page.locator('[data-class-action=batch-identify]').click();await page.waitForFunction(()=>!state.busy);
  assert(await page.locator('#batch-photo-input').isDisabled(),'A processing photo cannot accept a duplicate upload');
  assert(await page.locator('[data-class-action=batch-identify]').isDisabled());
  await wait(()=>reads.jobs>=3);
  assert.equal(reads.photos,initial,'Unchanged job polls never reload the class photo collection');assert.equal(reads.photo,0);
  failJobReads=1;await page.waitForFunction(()=>document.querySelector('#batch-job-status').innerText.includes('状态暂时无法获取'));
  assert(await page.locator('#batch-photo-input').isDisabled());
  await page.waitForFunction(()=>!document.querySelector('#batch-job-status').innerText.includes('状态暂时无法获取'),{},{timeout:10000});
  job={...job,state:'running',message:'识别学生',updated_at:'next'};
  await wait(()=>reads.photo===1);const unchanged=reads.jobs;await wait(()=>reads.jobs>unchanged);
  assert.equal(reads.photo,1,'Stable progress does not reread selected OCR evidence');assert.equal(reads.photos,initial);
  photo={...photo,status:'confirmed',submission_id:1};job={...job,state:'done',stage:'grading',completed:1,message:'批改完成'};
  await page.locator('[data-batch-photo="1"] a[href="/submissions/1"]').click();
  await page.waitForURL('http://progress.test/submissions/1');await page.locator('#review-list').waitFor();
  assert.equal(reads.photos,initial+1,'Finish refreshes the class once');assert.equal(await page.evaluate(()=>state.submission.score),1);
  assert.deepEqual(writes,['/api/batch-photos/1/process']);

  reset();job={...job,state:'running',stage:'grading'};
  await page.goto('http://progress.test/submissions/1');await page.locator('#photo-stage').waitFor();
  await page.evaluate(()=>window.savedPhotoNode=document.querySelector('#photo-stage'));
  await wait(()=>reads.jobs>=2);
  assert.equal(reads.sub,1,'Waiting fetches job state rather than full answer data');
  assert(await page.evaluate(()=>window.savedPhotoNode===document.querySelector('#photo-stage')),'Waiting does not rebuild the photo preview');
  failSubReads=1;job={...job,state:'done',completed:1};
  await wait(()=>reads.sub>=2);assert.equal(await page.evaluate(()=>isGrading(state.submission)),true,'Failed final read keeps the previous processing state');
  await page.waitForFunction(()=>state.submission.is_final,{},{timeout:10000});
  assert.equal(reads.sub,3,'Final answer read retries without resubmitting grading');

  reset();legacy=true;job={...job,state:'running',stage:'grading'};
  await page.goto('http://progress.test/submissions/1');await wait(()=>reads.sub>=2);assert.equal(reads.jobs,0);
  job={...job,state:'done'};await page.waitForFunction(()=>state.submission.is_final,{},{timeout:10000});

  reset();legacy=false;job={...job,state:'running',stage:'grading'};
  await page.goto('http://progress.test/submissions/1');await wait(()=>reads.jobs>=1);
  await page.goto('http://progress.test/classes');await page.locator('#class-list-results').waitFor();const left=reads.jobs;
  await page.waitForTimeout(2500);assert.equal(reads.jobs,left,'Leaving stops progress polling');
  assert.equal(new URL(page.url()).pathname,'/classes');assert.deepEqual(errors,[]);
  assert.deepEqual(writes,['/api/batch-photos/1/process']);
  console.log('PASS: lightweight job polling, no repeated class/OCR downloads, selected-photo refresh, final retry, legacy fallback, no preview redraw, upload guard, route cancellation, one background submission.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
