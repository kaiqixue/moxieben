// Self-contained student lookup and return-context regression; no real data/cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[],reads=[];
 const rows=[
  {id:1,student_code:'001',name:'沈铂豪',class_name:'一班',state:'completed'},
  {id:2,student_code:'001',name:'沈铂豪',class_name:'二班',state:'uncertain'},
  {id:3,student_code:'002',name:'周思成',class_name:'一班',state:'failed'},
  {id:4,student_code:'003',name:'张小明',class_name:'一班',state:'not_uploaded'},
  {id:5,student_code:'TEMP-005',name:'',class_name:'',state:'completed'},
  {id:6,student_code:'006',name:'<img src=x onerror=alert(1)>',class_name:'一班',state:'completed'}
 ].map(r=>({...r,student_id:r.id,submission_id:r.id,is_final:['completed','uncertain'].includes(r.state),
  score:1,total_points:1,confirmed_count:0,question_count:1,identity:r.id===5?null:{name:r.name,class_name:r.class_name,assignment_id:1},
  recognition:{state:r.state,uncertain_count:r.state==='uncertain'?1:0,first_question_id:r.state==='uncertain'?1:null,needs_attention:['uncertain','failed'].includes(r.state),failed:r.state==='failed'}}));
 const task={id:1,name:'搜索验收',questions:[],submissions:rows.map(({name,class_name,...r})=>r),assignments:[],total_points:1};
 const assignment={id:1,task_id:1,class_id:1,class_name:'一班',task_name:task.name,students:rows.filter(r=>r.id!==5).map(({identity,class_name,...r})=>r),counts:{expected:5,submitted:4,completed:3},total_points:1};
 const attention={summary:{identity_photos:0,failed_submissions:1,ungraded_submissions:0,uncertain_questions:1,uncertain_submissions:1,attention_count:2},items:[]};
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;
  if(u.hostname!=='lookup.test')return route.abort();
  if(req.method()!=='GET'){writes.push(p);return route.abort()}
  if(p.startsWith('/api/'))reads.push(p);
  let data;
  if(p==='/api/tasks/1')data=task;
  else if(p==='/api/classes')data={classes:[]};
  else if(p==='/api/assignments/1')data=assignment;
  else if(p==='/api/assignments/1/photos')data={photos:[],summary:{matched:4,pending:0}};
  else if(p.endsWith('/attention'))data=attention;
  else if(p.endsWith('/grading-jobs'))data={job:null};
  else if(/^\/api\/submissions\/\d+$/.test(p)){
   const r=rows.find(r=>r.id===Number(p.split('/').pop()));
   data={...r,task_id:1,task_name:task.name,grading_state:'final',pages:[],reviews:[{question_id:1,number:1,kind:'word',answer:'receive',transcript:'receive',points:1,score:1,confirmed:false,graded:true,uncertain:r.id===2,regions:[],diff:[]}]};
  }else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected read '+p}});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const visible=()=>page.locator('[data-recognition-id]:visible').evaluateAll(els=>els.map(el=>Number(el.dataset.recognitionId)));
 const input=scope=>page.locator(`[data-recognition-search="${scope}"]`);
 const count=scope=>page.locator(`#${scope}-recognition-count`);
 const ready=async scope=>{await input(scope).waitFor();if(scope==='task')await page.waitForFunction(()=>document.querySelector('#task-class-panel')?.innerText.includes('班级')&&!document.querySelector('#task-class-panel').innerText.includes('正在加载'));else await page.locator('#assignment-students').waitFor()};
 try{
  await page.goto('http://lookup.test/tasks/1');await page.locator('#task-recognition-filter').waitFor();
  assert.equal(await input('task').count(),1,'Task overview needs student lookup');
  assert.match(await input('task').getAttribute('placeholder'),/班级/);
  await ready('task');
  await input('task').fill('沈');assert.deepEqual(await visible(),[2,1]);assert.match(await count('task').innerText(),/2.*6/);
  await input('task').fill('沈 001 二班');assert.deepEqual(await visible(),[2]);
  assert.equal(new URL(page.url()).searchParams.get('q'),'沈 001 二班');
  assert.equal(await input('task').evaluate(el=>document.activeElement===el),true,'Filtering preserves keyboard focus');
  await page.locator('#task-recognition-filter').selectOption('uncertain');await page.locator('#task-recognition-order').selectOption('number');
  const savedURL=page.url();
  await page.locator('[data-recognition-id="2"] a.btn').click();await page.locator('[data-action=return-context]').click();await ready('task');
  assert.equal(page.url(),savedURL);assert.equal(await input('task').inputValue(),'沈 001 二班');assert.deepEqual(await visible(),[2]);
  await page.reload();await ready('task');assert.equal(page.url(),savedURL);assert.deepEqual(await visible(),[2]);
  await page.locator('[data-action=clear-recognition-search]').click();assert.equal(new URL(page.url()).searchParams.has('q'),false);
  assert.equal(await page.locator('#task-recognition-filter').inputValue(),'uncertain');assert.deepEqual(await visible(),[2]);
  await input('task').fill('不存在');assert.deepEqual(await visible(),[]);assert.match(await count('task').innerText(),/0.*6/);
  await page.locator('[data-action=reset-recognition-list]').click();assert.equal(await input('task').inputValue(),'');
  assert.equal(await page.locator('#task-recognition-filter').inputValue(),'all');assert.equal(await page.locator('#task-recognition-order').inputValue(),'number');
  await input('task').fill('temp-005');assert.deepEqual(await visible(),[5],'Temporary papers are searchable without inventing a name');
  await input('task').fill('<img');assert.deepEqual(await visible(),[6]);assert.equal(await page.locator('.recognition-table img').count(),0);
  await page.reload();await ready('task');assert.equal(await input('task').inputValue(),'<img');
  await page.locator('[data-action=clear-recognition-search]').click();
  // Chinese input composition must not hide/reorder rows before the word is committed.
  await input('task').evaluate(el=>{el.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));el.value='周';el.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true}))});
  assert.equal((await visible()).length,6);assert.equal(new URL(page.url()).searchParams.has('q'),false);
  await input('task').evaluate(el=>el.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true,data:'周'})));
  assert.deepEqual(await visible(),[3]);assert.equal(new URL(page.url()).searchParams.get('q'),'周');
  // Refreshed list data must restore the query from URL as background completion does.
  await page.evaluate(()=>renderTask({id:1,name:'搜索验收',questions:[],submissions:recognitionList.rows,assignments:[]}));
  assert.equal(await input('task').inputValue(),'周');assert.deepEqual(await visible(),[3]);

  await page.goto('http://lookup.test/assignments/1');await ready('assignment');
  assert.equal(await page.locator('#class-assignment-search').count(),1,'Keep the existing entry without duplicate controls');
  assert.doesNotMatch(await input('assignment').getAttribute('placeholder'),/班级/,'Single-class roster searches names/codes; class lookup belongs to task overview');
  const stableReads=reads.length;
  await input('assignment').fill('沈');assert.deepEqual(await visible(),[2,1]);assert.match(await count('assignment').innerText(),/2.*5/);
  await page.locator('#assignment-recognition-filter').selectOption('completed');assert.deepEqual(await visible(),[1]);
  assert.equal(reads.length,stableReads,'Local lookup never fetches or calls OCR');
  const before=page.url();await page.locator('[data-recognition-id="1"] a.btn').click();await page.locator('[data-action=return-context]').click();await ready('assignment');
  assert.equal(page.url(),before);assert.equal(await input('assignment').inputValue(),'沈');assert.deepEqual(await visible(),[1]);
  await page.reload();await ready('assignment');assert.equal(page.url(),before);assert.deepEqual(await visible(),[1]);
  // Navigation restores saved scroll in rAF. Measure the final box after the entry transition.
  await page.locator('#assignment-students').evaluate(async el=>{
   await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
   await Promise.all(el.getAnimations().map(animation=>animation.finished));
  });
  assert(await page.locator('#assignment-students').evaluate(el=>{
   const r=el.getBoundingClientRect(),expected=Math.min(r.top+scrollY-20,document.documentElement.scrollHeight-innerHeight);
   return Math.abs(scrollY-expected)<2 && r.top<innerHeight;
  }),'Return aligns the list, or reaches the bottom when there is not enough content to align it at the top');
  await input('assignment').fill('002');assert.deepEqual(await visible(),[],'Search intersects status rather than overriding it');
  await page.locator('[data-action=reset-recognition-list]').click();assert.equal((await visible()).length,5);
  await page.locator('#assignment-recognition-filter').selectOption('failed');await input('assignment').fill('周');assert.deepEqual(await visible(),[3]);
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await page.screenshot({path:'outputs/student-search-mobile.png',fullPage:true});
  await page.setViewportSize({width:1440,height:1000});await page.screenshot({path:'outputs/student-search-desktop.png',fullPage:true});
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  console.log('PASS: shared task/class lookup, names/codes/classes, AND search, homonyms, anonymous papers, status intersection, result count, clear/reset, IME, focus, text escaping, refresh/repaint/return context, GET-only, mobile.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
