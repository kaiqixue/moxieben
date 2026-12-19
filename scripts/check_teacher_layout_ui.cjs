// Intercepted synthetic fixtures only. No local server, database or cloud is contacted.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
(async()=>{
 const root=path.resolve(__dirname,'..'),args=process.argv.slice(2),baseline=args.includes('--baseline');
 const sourceArg=args.indexOf('--source-root'),source=sourceArg<0?root:path.resolve(args[sourceArg+1]);
 const out=path.join(root,'outputs');fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}});
 const checks=[],errors=[],writes=[],unexpected=[],reads={assignment:0,home:0,attention:0};
 let scenario='mixed',failAssignment=false,failHome=false,uploadGate=null;
 const configurations={
  mixed:{attention_items:11,attention_submissions:2,failed_submissions:2,uncertain_questions:8,ungraded_submissions:1},
  processing:{attention_items:0,attention_submissions:0,processing_submissions:2},
  identity:{attention_items:2,attention_submissions:0},
  empty:{attention_items:0,attention_submissions:0,submitted:0,completed:0},
  unknown:{attention_submissions:0},normal:{attention_items:0,attention_submissions:0}
 };
 const counts=()=>({expected:32,submitted:2,completed:2,not_submitted:30,failed_submissions:0,uncertain_questions:0,processing_submissions:0,ungraded_submissions:0,...configurations[scenario]});
 const identity={assignment_id:1,class_id:1,class_name:'合成测试班',term:'本学期',name:'学生甲',student_code:'01',student_id:1};
 const question={question_id:1,id:1,number:1,kind:'word',answer:'receive',transcript:'recieve',machine_text:'recieve',score:0,points:1,graded:true,confirmed:false,uncertain:true,matched:false,regions:[],diff:[],auto_result:{transcript:'recieve',uncertain:true,reason:'两个识别结果不同'}};
 const recognition=(i=1)=>({state:scenario==='processing'?'processing':scenario==='mixed'&&i===1?'uncertain':'completed',uncertain_count:scenario==='mixed'&&i===1?8:0,needs_attention:scenario==='mixed'&&i===1,failed:false,first_question_id:1});
 const summary=()=>({id:1,class_id:1,class_name:identity.class_name,task_id:1,task_name:'第一课默写',term:'本学期',created_at:'2026-11-02',expected:32,submitted:counts().submitted,completed:counts().completed,attention_items:counts().attention_items,attention_submissions:counts().attention_submissions,pending_identity_photos:scenario==='identity'?2:0,processing:counts().processing_submissions,failed:counts().failed_submissions,ungraded:counts().ungraded_submissions,status:'ok'});
 const students=()=>Array.from({length:32},(_,i)=>({...identity,id:i+1,student_id:i+1,name:i?'学生'+(i+1):'学生甲',student_code:String(i+1).padStart(2,'0'),submission_id:scenario==='empty'||i>1?null:i+1,task_id:1,state:scenario==='empty'||i>1?'not_submitted':'completed',score:i?1:0,total_points:1,is_final:true,confirmed_count:0,recognition:scenario==='empty'||i>1?{state:'not_uploaded',uncertain_count:0,needs_attention:false}:recognition(i+1)}));
 const assignment=()=>({...summary(),counts:counts(),final_average:0.5,total_points:1,students:students()});
 const submission=()=>({id:1,task_id:1,task_name:'第一课默写',identity,student_code:'01',is_final:true,status:'confirmed',grading_state:'final',score:0,total_points:1,confirmed_count:0,recognition:{...recognition(),state:'uncertain',uncertain_count:1,needs_attention:true},pages:[{id:1,url:'/photo.svg',width:640,height:900,status:'done',blocks:[]}],reviews:[question]});
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const request=route.request(),url=new URL(request.url()),p=url.pathname;
  if(url.origin!=='http://localhost:55431'){unexpected.push(request.url());return route.abort();}
  if(request.method()!=='GET'){
   writes.push(p);
   if(p==='/api/assignments/1/photos'&&uploadGate){await uploadGate;return route.fulfill({status:422,json:{error:'合成上传拒绝，文件保留'}});}
   unexpected.push(request.method()+' '+p);return route.abort();
  }
  let data;
  if(p==='/api/workbench/assignments'){reads.home++;if(failHome)return route.fulfill({status:503,json:{error:'合成状态读取失败'}});data={assignments:[summary()]};}
  else if(p==='/api/assignments/1'){reads.assignment++;if(failAssignment)return route.fulfill({status:503,json:{error:'合成状态读取失败'}});data=assignment();}
  else if(p==='/api/assignments/1/translation')return route.fulfill({status:404,json:{error:'not enabled'}});
  else if(p==='/api/assignments/1/photos')data={photos:[],summary:{pending:scenario==='identity'?2:0,matched:scenario==='empty'?0:2,remaining_students:30,processing_photos:0}};
  else if(p==='/api/assignments/1/grading-jobs')data={job:null};
  else if(p==='/api/assignments/1/attention'){
   reads.attention++;const c=counts();
   data={summary:{attention_count:c.attention_items,identity_photos:scenario==='identity'?2:0,failed_submissions:c.failed_submissions,ungraded_submissions:c.ungraded_submissions,uncertain_questions:c.uncertain_questions,processing_photos:c.processing_submissions},items:scenario==='mixed'?[{id:'question:1:1',kind:'question',assignment_id:1,student_name:'学生甲',student_code:'01',submission_id:1,question_id:1,number:1,reason:'合成识别不确定'}]:[]};
  }else if(p==='/api/submissions/1')data=submission();
  else if(p==='/api/tasks/1')data={id:1,name:'第一课默写',questions:[question],total_points:1,assignments:[summary()],submissions:[submission()]};
  else if(p==='/api/classes')data={classes:[{id:1,name:identity.class_name,student_count:32}]};
  else if(p.startsWith('/api/')){unexpected.push(p);return route.fulfill({status:404,json:{error:'Unexpected '+p}});}
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="900"><rect width="640" height="900" fill="white"/><text x="80" y="120" font-size="30">01 receive</text></svg>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(source,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')(source)});
  return route.fulfill({json:data});
 });
 const ready=async()=>{await page.waitForFunction(()=>!document.querySelector('#main>.loading'));await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));};
 const visit=async url=>{await page.goto('http://localhost:55431'+url);await ready();};
 const check=async(name,fn)=>{try{await fn();checks.push({name,passed:true});console.log('PASS '+name);}catch(e){checks.push({name,passed:false,error:e.message});console.log('FAIL '+name+': '+e.message);}};
 const band=()=>page.locator('#assignment-exceptions');
 const noAttentionAction=async()=>assert.equal(await band().locator('a[href*="tab=attention"]').count(),0,'No action to empty attention queue');
 const geometry=async()=>page.evaluate(()=>Object.fromEntries(['.review-layout','#photo-scroll'].map(s=>{const e=document.querySelector(s),r=e?.getBoundingClientRect();return [s,r?{top:r.top+scrollY,height:r.height}:null]})));
 try{
  // Identical review fixture and viewport for before/after measurements.
  await visit('/submissions/1?question=1');await page.waitForFunction(()=>document.querySelector('#photo-scroll'));
  await page.evaluate(()=>scrollTo(0,0));const layout=await geometry();
  if(baseline){
   fs.writeFileSync(path.join(out,'teacher-layout-baseline.json'),JSON.stringify({source,viewport:{width:1440,height:1000},fixture:'submission 1, one uncertain review, 640x900 SVG',layout},null,2));
   console.log(JSON.stringify({baseline:true,layout}));return;
  }
  await check('review content starts at least 25% higher',()=>{
   // Historical 1440x1000 measurements, teacher-layout-20261103-091319.
   const file=path.join(out,'teacher-layout-baseline.json');
   const before=fs.existsSync(file)?JSON.parse(fs.readFileSync(file,'utf8')).layout:
     {'.review-layout':{top:433.171875},'#photo-scroll':{top:593.953125}};
   for(const selector of ['.review-layout','#photo-scroll'])assert(layout[selector].top<=before[selector].top*.75,`${selector} top ${layout[selector].top}, baseline ${before[selector].top}`);
  });
  const accessibility={};
  for(const width of [1440,900,390]){
   await page.setViewportSize({width,height:1000});await page.evaluate(()=>scrollTo(0,0));
   await check(`review no horizontal overflow ${width}`,async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)));
   accessibility[width]=await page.locator('#main').ariaSnapshot();
   await page.screenshot({path:path.join(out,`teacher-layout-review-${width}.png`),fullPage:true});
  }
  await page.setViewportSize({width:1440,height:1000});
  for(const name of Object.keys(configurations)){
   scenario=name;await visit('/assignments/1?tab=grades');
   await check(`exception semantics ${name}`,async()=>{
    const text=await band().innerText();
    if(name==='mixed'){assert.match(text,/待核对\s*11\s*项/);assert.match(text,/失败\s*2/);assert.match(text,/不确定\s*8/);assert.match(text,/待计分\s*1|待批改\s*1/);}
    if(name==='identity'){assert.match(text,/待核对\s*2\s*项/);assert(!/全部正常/.test(text));}
    if(name==='processing'){assert.match(text,/处理中/);assert(!/待核对\s*[1-9]|需要处理|全部正常/.test(text));await noAttentionAction();assert(await band().evaluate(e=>[e,...e.querySelectorAll('*')].some(n=>{const c=getComputedStyle(n);return /blue|processing/.test(n.className)||/36, 104, 232|37, 99, 235|59, 130, 246/.test(c.color+' '+c.backgroundColor)})),'Processing uses blue status');}
    if(name==='empty'){assert.match(text,/没有照片|还没有照片|尚未上传|无照片/);assert(!/全部正常/.test(text));await noAttentionAction();}
    if(name==='unknown'){assert.match(text,/暂不可用|未知|正在读取|—/);assert(!/全部正常|待核对\s*0|0\s*项/.test(text));}
    if(name==='normal'){assert.match(text,/未发现识别异常[，,]?\s*可按需抽查/);await noAttentionAction();}
   });
  }
  scenario='mixed';await visit('/assignments/1?tab=grades');
  await check('roster and action fonts at least 14px',async()=>{
   const small=await page.locator('#assignment-students td,#assignment-students .btn,#assignment-students .text-button').evaluateAll(es=>es.filter(e=>e.getBoundingClientRect().width&&parseFloat(getComputedStyle(e).fontSize)<14).map(e=>({text:e.textContent.trim(),size:getComputedStyle(e).fontSize})));assert.equal(small.length,0,JSON.stringify({count:small.length,examples:small.slice(0,6)}));
  });
  await check('attention indicator is static',async()=>assert.equal(await page.locator('.exception-dot').evaluate(e=>getComputedStyle(e).animationName),'none'));
  for(const width of [1440,900,390]){
   await page.setViewportSize({width,height:1000});await page.evaluate(()=>scrollTo(0,0));
   await check(`grades no horizontal overflow ${width}`,async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1)));
   await page.screenshot({path:path.join(out,`teacher-layout-grades-${width}.png`),fullPage:true});
   if(width===390){
    await check('mobile input font at least 16px',async()=>assert(await page.locator('[data-recognition-search]').evaluate(e=>parseFloat(getComputedStyle(e).fontSize)>=16)));
    await check('mobile primary controls at least 44px',async()=>{
     const short=await page.locator('#main .btn:visible,#main input[type=search]:visible,#main select:visible').evaluateAll(es=>es.filter(e=>e.getBoundingClientRect().height<43.5).map(e=>({text:e.textContent.trim(),height:e.getBoundingClientRect().height})));assert.equal(short.length,0,JSON.stringify({count:short.length,examples:short.slice(0,6)}));
    });
   }
  }
  await page.setViewportSize({width:1440,height:1000});
  // Real eight-second interval, retaining a live row and focused search field.
  await page.locator('[data-recognition-search]').fill('学生');await page.locator('[data-recognition-search]').focus();
  await page.evaluate(()=>{window.__layoutRow=document.querySelector('[data-class-assignment-row="1"]');window.__layoutFocus=document.activeElement;scrollTo(0,240);window.__layoutScroll=scrollY;window.__layoutPageEnter=0;window.__layoutListener=e=>{if(e.animationName==='page-enter')window.__layoutPageEnter++};document.addEventListener('animationstart',window.__layoutListener)});
  const priorReads=reads.assignment;await page.waitForTimeout(8100);
  await check('eight-second polling preserves row focus scroll and no entrance replay',async()=>{
   const result=await page.evaluate(()=>({row:window.__layoutRow===document.querySelector('[data-class-assignment-row="1"]'),focus:window.__layoutFocus===document.activeElement,scroll:Math.abs(scrollY-window.__layoutScroll)<=1,pageEnter:window.__layoutPageEnter}));
   assert(result.row,'Row identity retained');assert(result.focus,'Focus retained');assert(result.scroll,'Scroll retained');assert.equal(result.pageEnter,0);assert(reads.assignment>=priorReads,'Read-only polling or interaction deferral');
  });
  await page.locator('[data-recognition-search]').blur();failAssignment=true;await page.waitForTimeout(4200);
  await check('assignment read failure becomes unknown',async()=>assert.match(await band().innerText(),/暂不可用|未知|—/));failAssignment=false;
  // Wrapper calls use a controllable promise: no business callback is executed.
  for(const wrapper of ['busyAction','classAction']){
   await visit('/assignments/1?tab=upload');
   await page.evaluate(name=>{
    const form=document.createElement('form');form.id='class-layout-check';form.innerHTML='<input aria-label="保留输入" value="尚未保存"><button type="submit" data-class-action="layout-check">验证操作</button>';document.querySelector('#main').append(form);
    window.__layoutBusyButton=form.querySelector('button');window.__layoutBusyRun=window[name](window.__layoutBusyButton,()=>new Promise((resolve,reject)=>{window.__layoutReject=reject}));
   },wrapper);
   await check(`${wrapper} pending accessible state`,async()=>{const b=page.locator('#class-layout-check button');assert.equal(await b.getAttribute('aria-busy'),'true');assert.match(await b.innerText(),/验证操作/);assert(await b.isDisabled());});
   await page.evaluate(async()=>{window.__layoutReject(Error('合成操作失败'));await window.__layoutBusyRun});await page.waitForTimeout(4300);
   await check(`${wrapper} failure remains visible and preserves input`,async()=>{assert.match(await page.locator('#main [role=alert],#action-error').allInnerTexts().then(a=>a.join(' ')),/合成操作失败/);assert.equal(await page.locator('#class-layout-check input').inputValue(),'尚未保存');assert(!await page.locator('#class-layout-check button').isDisabled());assert.equal(await page.evaluate(()=>state.busy),false);assert.notEqual(await page.locator('#class-layout-check button').getAttribute('aria-busy'),'true');});
  }
  await check('rerendered action failure remains on current page',async()=>{
   await page.evaluate(async()=>{const host=document.createElement('div');host.className='grading-status';const button=document.createElement('button');host.append(button);document.querySelector('#main').append(host);await busyAction(button,async()=>{host.remove();throw Error('合成重新渲染失败')});});
   assert.match(await page.locator('#main [data-action-error]').innerText(),/合成重新渲染失败/);
  });
  await visit('/assignments/1?tab=upload');let releaseUpload;uploadGate=new Promise(r=>releaseUpload=r);
  await page.locator('#batch-photo-input').setInputFiles({name:'合成.png',mimeType:'image/png',buffer:Buffer.from('synthetic')});
  const upload=page.locator('[data-workspace-upload]'),label=await upload.innerText();await upload.click();await page.waitForFunction(()=>state.busy);
  await check('upload pending accessible state',async()=>{assert.equal(await upload.getAttribute('aria-busy'),'true');assert.equal(await upload.innerText(),label);assert(await upload.isDisabled());});
  releaseUpload();await page.waitForFunction(()=>!state.busy);uploadGate=null;
  await check('upload rejection preserves files and releases busy',async()=>{assert.equal(await page.locator('#batch-photo-input').evaluate(e=>e.files.length),1);assert.match(await page.locator('#batch-progress').innerText(),/失败/);assert(!await upload.isDisabled());assert.notEqual(await upload.getAttribute('aria-busy'),'true');});
  await page.locator('[data-upload-remove]').click();
  scenario='mixed';await visit('/assignments');
  await check('workbench card hover does not move',async()=>{const card=page.locator('[data-workbench-row]');await card.hover();await page.waitForTimeout(250);assert.equal(await card.evaluate(e=>getComputedStyle(e).transform),'none');});
  await check('generic content card hover does not move',async()=>{await page.evaluate(()=>{const e=document.createElement('section');e.className='card';e.id='layout-hover-probe';e.textContent='合成内容卡片';document.querySelector('#main').append(e)});const card=page.locator('#layout-hover-probe');await card.hover();await page.waitForTimeout(250);assert.equal(await card.evaluate(e=>getComputedStyle(e).transform),'none');});
  await visit('/');await page.mouse.move(0,0);await page.locator('h1').click();failHome=true;await page.waitForTimeout(3600);
  await check('workbench read failure becomes unknown',async()=>assert.match(await page.locator('#workbench-todos').innerText(),/状态暂不可用/));failHome=false;
  await page.emulateMedia({reducedMotion:'reduce'});await visit('/');await page.evaluate(()=>toast('减少动态效果验收'));await page.waitForTimeout(120);
  await check('reduced motion disables animations and transitions',async()=>{assert.equal(await page.evaluate(()=>document.getAnimations().length),0);const b=page.locator('.workbench-quick .btn').first();await b.hover();await page.mouse.down();assert.equal(await b.evaluate(e=>getComputedStyle(e).transform),'none');await page.mouse.up();});
  await check('accessible review controls at all sizes',async()=>{for(const [width,snapshot] of Object.entries(accessibility)){assert.match(snapshot,/逐题复核/);assert.match(snapshot,/原始答卷/);assert.match(snapshot,/判为正确|判对并下一项/);assert.match(snapshot,/题目排序/);assert.match(snapshot,/筛选题目/);}});
  await check('no page errors or unhandled services',()=>{assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);assert.deepEqual(writes,['/api/assignments/1/photos']);});
  const passed=checks.every(c=>c.passed),report={passed,source,layout,checks,reads,synthetic_rejected_writes:writes,cloud_calls:0,errors,unexpected,accessibility};
  fs.writeFileSync(path.join(out,source===root?'teacher-layout-ui-verification.json':'teacher-layout-baseline-failures.json'),JSON.stringify(report,null,2));
  console.log(`${passed?'PASS':'FAIL'}: ${checks.filter(c=>c.passed).length}/${checks.length} teacher layout checks; intercepted fixtures only.`);if(!passed)process.exitCode=1;
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});

