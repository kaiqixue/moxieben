const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const {createHash}=require('node:crypto');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),base='http://localhost:55431';
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}});
 const errors=[],writes=[];
 let fail=false,rows=[];
 let uploadCount=0;
 const firstFile=Buffer.from('first fixture'),secondFile=Buffer.from('second fixture');
 const digest=file=>createHash('sha256').update(file).digest('hex');
 const attach=(name,buffer)=>page.locator('#batch-photo-input').setInputFiles({name,buffer,mimeType:'image/png'});
 const row=(id=1,over={})=>({id,class_id:id%2?1:2,class_name:id%2?'测试一班':'测试二班',
  task_id:id,task_name:'第一课 '+id,term:'测试学期',created_at:'2026-11-13',expected:5,submitted:5,completed:5,
  attention_items:0,attention_submissions:0,pending_identity_photos:0,uncertain_questions:0,first_uncertain:null,
  processing:0,failed:0,ungraded:0,status:'ok',...over});
 const mixed=row(1,{submitted:3,completed:2,attention_items:7,pending_identity_photos:2,uncertain_questions:4,
  first_uncertain:{submission_id:9,question_id:17},failed:1});
 await page.route('**/*',r=>{
  const q=r.request(),u=new URL(q.url());
  if(u.origin!==base)return r.abort();
  if(u.pathname==='/api/assignments/1/photos'&&q.method()==='POST'){
   const id=/name="upload_id"\r\n\r\n([0-9a-f]{32})/.exec(q.postDataBuffer().toString('latin1'))[1];
   return r.fulfill({status:201,json:{id:++uploadCount,upload_id:id,submission_id:9}});
  }
  if(q.method()!=='GET'){writes.push(u.pathname);return r.abort();}
  if(u.pathname==='/api/workbench/assignments')return r.fulfill(fail?{status:503,json:{error:'测试读取失败'}}:{json:{assignments:rows}});
  if(u.pathname==='/api/assignments/1')return r.fulfill({json:{...mixed,counts:{expected:5,submitted:3},students:[
   {id:1,name:'测试已交',student_code:'01',submission_id:9,recognition:{state:'completed'}},
   {id:2,name:'测试未交',student_code:'02',recognition:{state:'not_uploaded'}}]}});
  if(u.pathname==='/api/assignments/1/photos')return r.fulfill({json:{photos:[],summary:{pending:0}}});
  if(u.pathname==='/api/assignments/1/grading-jobs')return r.fulfill({json:{job:null}});
  if(u.pathname==='/api/assignments/1/attention')return r.fulfill({json:{summary:{attention_count:7,uncertain_questions:4},items:[]}});
  if(u.pathname.startsWith('/api/'))return r.fulfill({status:404,json:{error:'fixture'}});
  if(u.pathname.startsWith('/static/'))return r.fulfill({path:path.join(root,u.pathname),contentType:u.pathname.endsWith('.js')?'text/javascript':'text/css'});
  const body=require('./render_index.cjs')();
  return r.fulfill({contentType:'text/html',body});
 });
 page.on('pageerror',e=>errors.push(e.message));
 const ready=()=>page.waitForFunction(()=>!document.querySelector('#main>.loading'));
 const open=async(query='')=>{await page.goto(base+'/'+query);await ready();};
 const todo=()=>page.locator('#workbench-todos');
 try{
  await open();
  assert.match(await todo().innerText(),/还没有班级作业/);
  const upload=()=>page.getByRole('button',{name:'上传班级答卷',exact:true});
  await upload().click();
  await page.locator('#choose-upload').getByRole('link',{name:/新建/}).waitFor();
  await page.keyboard.press('Escape');
  await page.locator('#choose-upload').waitFor({state:'detached'});
  rows=[row()];await open();assert.match(await todo().innerText(),/当前没有待处理事项/);
  rows=[row(1,{processing:2})];await open();assert.match(await todo().innerText(),/正在后台处理/);
  rows=[mixed];await open();
  assert.match(await page.locator('#workbench-overview').innerText(),/识别不确定\s+4 题.*待确认归属\s+2 张/s);
  assert.equal(await page.locator('[data-workbench-row]').count(),0);
  await upload().click();await page.waitForURL(/tab=upload/);await ready();
  await page.getByRole('button',{name:'返回工作台'}).click();
  await page.waitForURL(base+'/');await ready();
  await page.waitForFunction(()=>document.activeElement.id==='workbench-upload');
  rows=[mixed,row(2),row(3,{archived:true}),row(4,{class_archived:true}),row(5,{status:'unavailable'})];await open();
  await upload().click();const options=page.locator('#choose-upload-id option');await options.first().waitFor({state:'attached'});
  assert.deepEqual(await options.evaluateAll(els=>els.map(e=>e.value)),['1','2']);
  await page.locator('#choose-upload-id').selectOption('1');
  await page.getByRole('button',{name:'前往上传'}).click();
  await page.waitForURL(/assignments\/1\?tab=upload/);
  rows=[mixed];await open();
  assert.match(await todo().innerText(),/4\s*题/);assert.match(await todo().innerText(),/2\s*人/);
  assert.match(await todo().innerText(),/2\s*张/);assert.match(await todo().innerText(),/1\s*份/);
  const link=async type=>todo().locator('[data-todo-kind="'+type+'"] a').getAttribute('href');
  assert.match(await link('question'),/^\/submissions\/9\?.*question=17/);
  assert.match(await link('identity'),/tab=attention.*a.kind=identity/);
  await todo().locator('[data-todo-kind=missing] a').click();
  await page.waitForURL(/g.view=not_uploaded/);await ready();
  assert.equal(await page.locator('#assignment-recognition-filter').inputValue(),'not_uploaded');
  assert.equal(await page.locator('[data-class-assignment-row]:visible').count(),1);
  await page.goBack();await ready();
  await page.evaluate(([first,second])=>{
   sessionStorage.setItem('batch-upload-failures:1',JSON.stringify([{id:'b'.repeat(32),name:'first.png',digest:first},{id:'c'.repeat(32),name:'second.png',digest:second}]));
   sessionStorage.setItem('batch-upload-receipts:1',JSON.stringify([{id:'a'.repeat(32),name:'synthetic.png'}]));
  },[digest(firstFile),digest(secondFile)]);
  await page.reload();await ready();
  assert.match(await todo().locator('[data-todo-kind=upload-failed]').innerText(),/2\s*张/);
  assert.match(await todo().locator('[data-todo-kind=upload-unknown]').innerText(),/1\s*张/);
  await todo().locator('[data-todo-kind=upload-unknown] a').click();await page.waitForURL(/tab=upload/);await ready();
  assert.match(await page.locator('[data-upload-state=unknown]').innerText(),/synthetic.png/);
  assert.equal(await page.locator('[data-upload-check]').count(),1);
  await page.evaluate(()=>sessionStorage.removeItem('batch-upload-receipts:1'));
  await page.goto(base);await ready();
  await todo().locator('[data-todo-kind=upload-failed] a').click();await page.waitForURL(/tab=upload/);await ready();
  assert.match(await page.locator('#batch-progress').innerText(),/明确失败 2 张/);
  await page.waitForFunction(()=>document.activeElement.id==='batch-progress');
  assert.match(await page.locator('[data-upload-state=failed]').first().innerText(),/first.png/);
  await attach('unrelated.png',Buffer.from('unrelated fixture'));
  await page.locator('[data-workspace-upload]').click();
  await page.locator('[data-upload-state=confirmed]').waitFor();
  assert.equal(await page.locator('[data-upload-state=failed]').count(),2);
  await attach('renamed-first.png',firstFile);
  await page.locator('[data-upload-retry]').click();
  await page.waitForFunction(()=>document.querySelectorAll('[data-upload-state=confirmed]').length===2);
  assert.match(await page.locator('#batch-progress').innerText(),/明确失败 1 张/);
  assert.match(await page.locator('[data-upload-state=failed]').innerText(),/second.png/);
  await page.locator('[data-upload-state=failed] button').click();
  assert.equal(await page.locator('[data-upload-state=failed]').count(),0);
  assert.equal(uploadCount,2);
  await page.evaluate(()=>sessionStorage.clear());
  rows=[row(1,{submitted:0,completed:0})];await open();
  const quick=page.getByRole('navigation',{name:'快捷操作'});
  assert.equal(await quick.getByRole('link',{name:'新建作业'}).getAttribute('href'),'/tasks/new?workflow=1');
  assert.equal(await quick.getByRole('link',{name:'管理班级'}).getAttribute('href'),'/classes');
  await page.getByRole('link',{name:'查看全部作业'}).click();await ready();
  assert.match(await page.locator('[data-workbench-status]').innerText(),/尚未收到答卷/);
  rows=Array.from({length:36},(_,i)=>row(i+1,{attention_items:1,uncertain_questions:1}));
  await open();
  assert.equal(await todo().locator('[data-todo-kind]').count(),4);
  await todo().getByRole('button',{name:'查看全部待办'}).click();
  assert.equal(await todo().locator('[data-todo-kind]').count(),36);
  await todo().getByRole('button',{name:'收起待办'}).click();
  assert.equal(await todo().locator('[data-todo-kind]').count(),4);
  await page.getByRole('link',{name:'查看全部作业'}).click();await ready();
  assert.equal(await page.locator('[data-workbench-row]').count(),20);
  await page.locator('#workbench-search').fill('36');
  await page.locator('#workbench-class').selectOption('1');assert.match(await page.locator('#workbench-results').innerText(),/没有符合条件/);
  await page.locator('#workbench-class').selectOption('2');assert.equal(await page.locator('[data-workbench-row]').count(),1);
  await page.reload();await ready();assert.equal(await page.locator('#workbench-search').inputValue(),'36');
  assert.equal(await page.locator('#workbench-class').inputValue(),'2');
  assert.equal(await page.locator('[data-workbench-row]').count(),1);
  // Start from the last filter and enter the first result using real keyboard focus.
  await page.locator('[data-home-param=archived]').focus();
  await page.keyboard.press('Tab');
  assert(await page.locator('[data-workbench-title]').evaluate(e=>document.activeElement===e));
  assert.equal(await page.locator('[data-workbench-title]').evaluate(e=>getComputedStyle(e).outlineStyle),'solid');
  await page.evaluate(()=>document.activeElement.blur());
  fail=true;await page.waitForFunction(()=>document.querySelector('#workbench-update')?.textContent.includes('暂不可用'));
  assert.match(await page.locator('[data-workbench-status]').innerText(),/状态暂不可用/);
  await open();assert.match(await page.locator('#main').innerText(),/状态暂不可用/);fail=false;
  await page.locator('[data-workbench-retry]').click();await page.locator('#workbench-recent li').first().waitFor();
  await open('?q=36&class=2&all=1');
  assert.match(page.url(),/assignments\?q=36&class=2&all=1/);
  assert.equal(await page.locator('[data-workbench-row]').count(),1);
  assert.equal(await page.locator('#workbench-search').inputValue(),'36');
  rows=Array.from({length:15},(_,i)=>row(i+1,{task_name:'同组练习 '+(i+1)}));
  await open('?q=同组练习&class=1');
  const card=page.locator('#assignment-title-1');
  await card.scrollIntoViewIfNeeded();await card.focus();
  const scroll=await page.evaluate(()=>scrollY);
  assert(scroll>0);
  await card.click();await page.waitForURL(/tab=grades/);await ready();
  await page.getByRole('button',{name:'返回作业管理'}).click();
  await page.waitForURL(/assignments\?/);await ready();
  assert.equal(await page.locator('#workbench-search').inputValue(),'同组练习');
  assert.equal(await page.locator('#workbench-class').inputValue(),'1');
  await page.waitForFunction(()=>document.activeElement.id==='assignment-title-1');
  assert(Math.abs((await page.evaluate(()=>scrollY))-scroll)<80);
  rows=[{...mixed,task_name:'<img src=x onerror=alert(1)>',class_name:'"一班"'}];await open();
  assert.match(await page.locator('#workbench-recent').innerText(),/<img src=x/);
  assert.equal(await page.locator('#workbench-recent img').count(),0);
  rows=[mixed];await open();
  for(const width of [1440,900,390]){
    await page.setViewportSize({width,height:1000});
    assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    if(width===390)assert((await todo().locator('a').first().boundingBox()).height>=44);
  }
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  console.log('PASS: workbench empty/normal/processing, mixed units and routes, browser receipts, 36 assignments, search/filter, reload/back, request failure, keyboard and 1440/900/390px');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});

