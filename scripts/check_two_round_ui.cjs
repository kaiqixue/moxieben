// Self-contained browser fixture: no database, cloud OCR, or production port.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const root = path.resolve(__dirname,'..');
const roster = ['王明','王朋','李华','李花','陈华'].map((name,i)=>({id:i+1,student_id:i+1,name,student_code:'00'+(i+1)}));
const calls = [], photos = [];
let job=null;
let reassignAttempts = 0, failCorrectedGrade = false;
const details = (method,reason,observed_name,candidates=[]) => ({method,reason,observed_name,candidates});
const candidate = (id,observed_name) => ({...roster[id-1],observed_name,differences:[{index:1,observed:'化',expected:roster[id-1].name[1]}]});
const summary = () => ({matched:photos.filter(p=>p.submission_id).length,remaining_students:3,pending:photos.filter(p=>!p.submission_id).length,exact:1,inferred:1,duplicate:0});
const assignment = () => ({id:1,class_id:1,task_id:1,class_name:'隔离验收班',task_name:'两轮匹配',students:roster,counts:{expected:5},total_points:1});
const submission = id => ({id,is_final:true,status:'confirmed',grading_state:'completed',pages:[],reviews:[],score:1,total_points:1,confirmed_count:0,question_count:0});
const server = http.createServer(async (req,res)=>{
  const url = new URL(req.url,'http://fixture'), p=url.pathname;
  let raw='';for await (const chunk of req) raw+=chunk;
  const body = req.headers['content-type']?.includes('application/json') ? JSON.parse(raw||'{}') : {};
  if(p.startsWith('/api/')) calls.push({method:req.method,path:p,body});
  const json = (data,status=200)=>{res.writeHead(status,{'Content-Type':'application/json'});res.end(JSON.stringify(data));};
  if(p==='/api/assignments/1/attention')return json({summary:{identity_photos:0,failed_submissions:0,ungraded_submissions:0,uncertain_questions:0},items:[]});
  if(p==='/api/assignments/1/grading-jobs') {
    if(req.method==='POST'&&!job) {
      job={id:1,state:'running',stage:'identifying',completed:0,total:3};
      setImmediate(async()=>{try {
        const base='http://127.0.0.1:'+server.address().port;
        for(const photo of photos)await fetch(base+`/api/batch-photos/${photo.id}/identify`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({defer_link:true})});
        const result=await (await fetch(base+'/api/assignments/1/photos/match',{method:'POST'})).json();
        for(const sid of result.linked_submission_ids)await fetch(base+`/api/submissions/${sid}/auto-grade`,{method:'POST'});
        job={...job,state:'done',stage:'grading',completed:2,total:2};
      }catch{job={...job,state:'failed'}}});
    }return json({job});
  }
  if(p==='/api/assignments/1') return json(assignment());
  if(p==='/api/classes') return json({classes:[]});
  if(p==='/api/tasks/1') return json({id:1,name:'两轮匹配',questions:[],submissions:[],assignments:[{id:1,class_id:1,class_name:'隔离验收班'}]});
  if(p==='/api/assignments/1/photos' && req.method==='GET') return json({photos,summary:summary()});
  if(p==='/api/assignments/1/photos' && req.method==='POST') {const photo={upload_id:raw.match(/name="upload_id"\r?\n\r?\n([a-f0-9]+)/)?.[1],id:photos.length+1,url:'/photo.png',status:'uploaded'};photos.push(photo);return json(photo);}
  const identify=p.match(/^\/api\/batch-photos\/(\d+)\/identify$/);
  if(identify) {const photo=photos[Number(identify[1])-1];Object.assign(photo,{status:'identified',identified_text:['姓名：王月','姓名：王朋','姓名：李化 <img src=x onerror=alert(1)>'][photo.id-1]});return json(photo);}
  if(p==='/api/batch-photos/3/process')return json({job:{id:2,state:'running',stage:'identifying'}});
  if(p==='/api/assignments/1/photos/match') {
    photos.forEach(photo=>{
      if(photo.submission_id) return;
      if(photo.id===1) Object.assign(photo,{status:'confirmed',submission_id:11,page_id:21,suggested_student_id:1,identity_source:'machine',match_details:details('inferred','排除精确匹配学生后，仅剩王明符合一字差异。','王月',[candidate(1,'王月')])});
      else if(photo.id===2) Object.assign(photo,{status:'confirmed',submission_id:12,page_id:22,suggested_student_id:2,identity_source:'machine',match_details:details('exact','姓名与名单完全一致。','王朋')});
      else Object.assign(photo,{suggested_student_id:null,candidates:[candidate(3,'李化'),candidate(4,'李化')],match_details:details('pending','李华、李花均有一个字不同，需人工确认。','李化',[candidate(3,'李化'),candidate(4,'李化')])});
    });return json({photos,summary:summary(),linked_submission_ids:[11,12]});
  }
  if(p==='/api/batch-photos/1/reassign') {
    reassignAttempts++;
    if(reassignAttempts===1) return json({error:'目标答卷已有教师修改，请重新核对。'},409);
    if(failCorrectedGrade)job={...job,state:'failed',errors:[{message:'Synthetic enqueue503'}]};
    Object.assign(photos[0],{submission_id:15,suggested_student_id:5,identity_source:'teacher',match_details:details('corrected','教师更正归属。','王月')});
    return json({photo:photos[0],submission_id:15,page_id:21,submission:submission(15)});
  }
  if(/^\/api\/submissions\/\d+\/grading-jobs$/.test(p))return failCorrectedGrade?json({error:'Synthetic enqueue503'},503):json({job:{id:2,state:'done'}});
  const sub=p.match(/^\/api\/submissions\/(\d+)(?:\/auto-grade)?$/);
  if(sub && p.endsWith('/auto-grade')) for(const photo of photos.filter(photo=>photo.submission_id===Number(sub[1]))) Object.assign(photo,{score:photo.id===1?7:0,total_points:10,is_final:true,grading_state:'final',grading_source:'机器自动批改',uncertain_count:photo.id===1?3:0});
  if(sub) return json(submission(Number(sub[1])));
  if(p.startsWith('/api/')) return json({error:'Unexpected fixture request '+p},404);
  if(p==='/photo.png') {res.writeHead(200,{'Content-Type':'image/png'});return res.end(Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j5HkAAAAASUVORK5CYII=','base64'));}
  const content=p.startsWith('/static/')?fs.readFileSync(path.join(root,p)):require('./render_index.cjs')(root);
  res.writeHead(200,{'Content-Type':p.endsWith('.js')?'text/javascript':p.endsWith('.css')?'text/css':'text/html'});res.end(content);
});
(async()=>{
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const base='http://127.0.0.1:'+server.address().port;
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
  let dismissNext = false;
  page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>{if(dismissNext){dismissNext=false;d.dismiss();}else d.accept();});
  const settled=()=>page.waitForFunction(()=>!state.busy);
  try {
    await page.goto(base+'/assignments/1?tab=upload');
    await page.locator('#batch-photo-input').setInputFiles([1,2,3].map(id=>({name:id+'.png',mimeType:'image/png',buffer:Buffer.from('synthetic')})));
    await page.locator('[data-workspace-upload]').click();await settled();await page.waitForFunction(()=>classUI.job?.state==='done'&&classUI.batchPhotos.some(p=>p.submission_id));
    const identifies=calls.filter(c=>c.path.endsWith('/identify'));
    assert.equal(identifies.length,3);assert(identifies.every(c=>c.body.defer_link===true),'Batch OCR must defer association until all photos are recognized');
    const matching=calls.findIndex(c=>c.path.endsWith('/photos/match'));
    assert(matching>calls.findLastIndex(c=>c.path.endsWith('/identify')),'Match only after all OCR');
    assert(calls.findIndex(c=>c.path.endsWith('/auto-grade'))>matching,'Grade only after matching');
    await page.locator('#assignment-photo-archive>summary').click();
    assert.match(await page.locator('#batch-photo-queue').innerText(),/推断关联/);
    assert.match(await page.locator('[data-batch-photo="1"] .batch-photo-score').innerText(),/最终成绩 7 \/ 10/);
    assert.match(await page.locator('[data-batch-photo="1"] .batch-photo-score').innerText(),/识别不确定 3 题/);
    assert.match(await page.locator('[data-batch-photo="2"] .batch-photo-score').innerText(),/最终成绩 0 \/ 10/,'A graded zero is a real score');
    const graded = {...photos[0]};
    Object.assign(photos[0],{score:null,is_final:false,grading_source:'未批改',uncertain_count:0});
    await page.reload(); await page.locator('#assignment-photo-archive>summary').click();await page.locator('[data-batch-photo="1"] .batch-photo-score').waitFor();
    assert.match(await page.locator('[data-batch-photo="1"] .batch-photo-score').innerText(),/尚未出成绩/);
    assert.doesNotMatch(await page.locator('[data-batch-photo="1"] .batch-photo-score').innerText(),/0 \/ 10/);
    Object.assign(photos[0],graded);
    await page.reload(); await page.locator('#assignment-photo-archive>summary').click();await page.locator('[data-batch-photo="1"] .batch-photo-score').waitFor();
    await page.locator('#batch-match-summary summary').click();
    assert.match(await page.locator('#batch-match-summary').innerText(),/未匹配学生 3 人/);
    const before=calls.filter(c=>c.path.endsWith('/identify')).length;
    await page.locator('.more-operations summary').first().click();await page.locator('[data-class-action=batch-match]').click();await settled();
    assert.equal(calls.filter(c=>c.path.endsWith('/identify')).length,before,'Rematch saved text without OCR');
    await page.locator('[data-class-action=batch-confirm][data-id="3"]').last().click();
    assert.equal(await page.locator('#class-batch-confirm [name=assignment_student_id]').inputValue(),'','Ambiguous fuzzy candidate must never be preselected');
    assert.match(await page.locator('#class-batch-confirm').innerText(),/候选.*李华/s);
    assert.match(await page.locator('#class-batch-confirm').innerText(),/化.*华/s);
    assert.equal(await page.locator('#class-batch-confirm img[src=x]').count(),0,'OCR HTML stays escaped');
    await page.locator('[data-class-action=dialog-close]').click();
    await page.locator('[data-class-action=batch-reassign][data-id="1"]').click();
    const form=page.locator('#class-batch-reassign');
    assert.equal(await form.locator('[name=assignment_student_id]').inputValue(),'');
    await form.locator('[name=assignment_student_id]').selectOption('5');await form.locator('[name=confirmed]').check();
    await form.locator('button[type=submit]').click();await settled();
    assert.equal(await form.locator('[name=assignment_student_id]').inputValue(),'5','409 keeps selection');
    assert(await form.locator('[name=confirmed]').isChecked(),'409 keeps explicit confirmation');
    assert.match(await page.locator('#toast').innerText(),/已有教师修改/);
    await form.locator('button[type=submit]').click();await settled();
    assert(!calls.some(c=>c.path==='/api/submissions/15/auto-grade'),'Reassignment relies on server-side scheduling');
    assert.equal(await page.locator('#class-batch-reassign').count(),0);
    // The saved-photo entry uses the same candidate information and correction flow.
    Object.assign(photos[0],{submission_id:11,suggested_student_id:1,identity_source:'machine',match_details:details('inferred','排除精确匹配后，剩余唯一候选。','王月')});
    await page.reload();await page.locator('#assignment-photo-archive > summary').click();await page.locator('[data-batch-photo="1"]').waitFor();
    assert.match(await page.locator('[data-batch-photo="1"]').innerText(),/推断关联/);
    await page.locator('[data-class-action=batch-reassign]').click();
    assert.equal(await page.locator('#class-batch-reassign [name=assignment_student_id]').inputValue(),'');
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Narrow screen has no page overflow');
    await page.locator('#class-batch-reassign [name=assignment_student_id]').selectOption('5');await page.locator('#class-batch-reassign [name=confirmed]').check();
    await page.locator('#class-batch-reassign [name=observed_name]').fill('王玥');
    await page.locator('#class-batch-reassign [name=remember_identity]').uncheck();
    reassignAttempts=0;
    await page.locator('#class-batch-reassign button[type=submit]').click();await settled();
    assert.equal(await page.locator('#class-batch-reassign [name=assignment_student_id]').inputValue(),'5');
    assert(await page.locator('#class-batch-reassign [name=confirmed]').isChecked());
    assert.equal(await page.locator('#class-batch-reassign [name=observed_name]').inputValue(),'王玥','409 retains edited OCR name');
    assert.equal(await page.locator('#class-batch-reassign [name=remember_identity]').isChecked(),false,'409 retains memory opt-out');
    assert.match(await page.locator('#toast').innerText(),/已有教师修改/);
    dismissNext=true;
    await page.locator('[data-class-action=dialog-close]').click();await settled();
    assert.equal(new URL(page.url()).pathname,'/assignments/1','Declining assignment switch keeps unsaved correction');
    assert.equal(await page.locator('#class-batch-reassign [name=assignment_student_id]').inputValue(),'5');
    failCorrectedGrade=true;
    await page.locator('#class-batch-reassign button[type=submit]').click();await settled();
    assert.equal(await page.locator('#class-batch-reassign').count(),0);
    await page.locator('[data-batch-photo="3"]').scrollIntoViewIfNeeded();
    await page.reload();await page.locator('#assignment-photo-archive > summary').click();await page.locator('[data-batch-photo="1"]').waitFor();
    assert.equal(await page.evaluate(()=>classUI.batchPhotos.find(p=>p.id===1).submission_id),15,'Failed grading must not restore old identity when reselecting saved photo');
    assert.equal(await page.locator('[data-class-action=batch-reassign]').count(),0,'Corrected identity remains teacher-owned even if grading fails');
    assert.equal(await page.evaluate(()=>classUI.job.state),'failed');
    failCorrectedGrade=false;job={...job,state:'done',errors:[]};
    await page.locator('[data-batch-photo="3"]').scrollIntoViewIfNeeded();
    const quickBefore=calls.filter(c=>c.path.endsWith('/identify')).length;
    await page.locator('.more-operations summary').first().click();await page.locator('[data-class-action=batch-match]').click();await settled();
    assert.equal(calls.filter(c=>c.path.endsWith('/identify')).length,quickBefore);
    const singleBefore=calls.length;
    await page.locator('[data-class-action=batch-identify]').click();await settled();
    assert(calls.slice(singleBefore).some(c=>c.path==='/api/batch-photos/3/process'),'Single retry submits persisted background work');
    assert(!calls.slice(singleBefore).some(c=>c.path.endsWith('/identify')),'The browser does not call OCR directly');
    assert.deepEqual(errors,[]);
    console.log('PASS: isolated browser, deferred batch OCR → two-round match → grades; saved-text rematch; candidate differences and escaping; batch/quick reassignment, 409 form retention, grading; 390px layout.');
  } finally {await browser.close();await new Promise(resolve=>server.close(resolve));}
})().catch(e=>{console.error(e);server.close();process.exitCode=1});
