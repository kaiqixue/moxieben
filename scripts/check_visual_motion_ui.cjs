// Synthetic visual acceptance: all responses are local fixtures; no student data or cloud calls.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
(async()=>{
 const batch=Number(process.env.VISUAL_BATCH||4),root=path.resolve(__dirname,'..');
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}});
 let submitted=1,attention=1,processing=0,unavailable=false,fail=false,delay=0,reads=0,writes=[],errors=[];
 const summary=()=>({id:1,class_id:1,class_name:'高三测试班',task_id:1,task_name:'第一单元英语默写',term:'本学期',created_at:'2026-11-02',expected:2,submitted,completed:1,attention_items:attention,uncertain_questions:attention,processing,status:unavailable?'unavailable':'ok'});
 const student=(id,score,uncertain=false)=>({id,name:'学生'+id,student_code:'00'+id,submission_id:id,is_final:true,score,total_points:10,confirmed_count:0,grading_source:'机器自动批改',recognition:{state:uncertain?'uncertain':'completed',uncertain_count:uncertain?1:0,needs_attention:uncertain}});
 const assignment=()=>({...summary(),counts:{submitted,expected:2,completed:2,attention_items:attention},final_average:6,total_points:10,students:[student(1,4,true),student(2,8)]});
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const r=route.request(),u=new URL(r.url()),p=u.pathname;
  if(u.hostname!=='visual.test')return route.abort();if(r.method()!=='GET'){writes.push(p);return route.abort();}
  if(p==='/api/workbench/assignments'){reads++;if(delay)await new Promise(r=>setTimeout(r,delay));if(fail)return route.fulfill({status:503,json:{error:'模拟不可用'}});return route.fulfill({json:{assignments:[summary()]}});}
  if(p==='/api/assignments/1')return route.fulfill({json:assignment()});
  if(p==='/api/assignments/1/photos')return route.fulfill({json:{photos:[],summary:{pending:0,matched:2,remaining_students:0}}});
  if(p==='/api/assignments/1/grading-jobs')return route.fulfill({json:{job:null}});
  if(p==='/api/assignments/1/attention')return route.fulfill({json:{summary:{attention_count:attention},items:[]}});
  if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:p}});
  if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
 });
 const ready=async()=>{await page.waitForFunction(()=>!document.querySelector('#main>.loading'));await page.evaluate(()=>Promise.all(document.getAnimations().filter(a=>a.effect?.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{}))));};
 try{
  await page.goto('http://visual.test/');await ready();
  const theme=await page.evaluate(()=>{
   const css=getComputedStyle(document.body);
   const primary=getComputedStyle(document.querySelector('.workbench-quick .btn.primary'));
   return {brand:css.getPropertyValue('--brand-primary').trim().toLowerCase(),surface:css.backgroundColor,button:primary.backgroundColor,text:primary.color};
  });
  assert.deepEqual(theme,{brand:'#1e4d8c',surface:'rgb(243, 245, 248)',button:'rgb(22, 62, 122)',text:'rgb(255, 255, 255)'});
  assert.match(await page.locator('.topbar').evaluate(e=>getComputedStyle(e).backgroundColor),/255, 255, 255/);
  for(const width of [1440,900,390]){await page.setViewportSize({width,height:1000});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'No page overflow '+width);}
  if(batch>=2){
   assert.equal(await page.locator('.workbench-assignment').count(),0,'Home keeps the full list in management');
   assert.match(await page.locator('[data-todo-kind=question]').innerText(),/1\s*题/);
   await page.goto('http://visual.test/assignments');await ready();
   assert.equal(await page.locator('[data-workbench-title]').getAttribute('href'),'/assignments/1?tab=grades');
   const card=await page.locator('[data-workbench-row]').elementHandle();submitted=2;attention=2;
   await page.waitForFunction(()=>document.querySelector('[data-workbench-submitted]')?.textContent.includes('2 / 2'),null,{timeout:6500});
   assert(await card.evaluate(e=>e===document.querySelector('[data-workbench-row]')),'Polling preserves the card');
   await page.goto('http://visual.test/');await ready();
   assert.match(await page.locator('[data-todo-kind=question]').innerText(),/2\s*题/);
   await page.goto('http://visual.test/assignments');await ready();
   assert.equal(await page.locator('.workbench-progress-fill').evaluate(e=>e.style.getPropertyValue('--progress')),'100%');
   await page.goto('http://visual.test/');await ready();
   unavailable=true;await page.reload();await ready();assert.match(await page.locator('#workbench-todos').innerText(),/暂不可用/,'Unavailable is not false zero');
   unavailable=false;await page.reload();await ready();fail=true;await page.waitForFunction(()=>document.querySelector('#workbench-update')?.textContent.includes('状态暂不可用'),null,{timeout:6500});
   assert.match(await page.locator('#workbench-todos').innerText(),/暂不可用/,'Failed reads cannot show a healthy summary');
   if(batch>=4)assert.match(await page.locator('#workbench-overview').innerText(),/暂不可用/);
   fail=false;
  }
  if(batch>=3){
   await page.goto('http://visual.test/assignments/1?tab=grades');await ready();
   assert.equal(await page.locator('#assignment-summary .grade-kpi').count(),3);
   assert.equal(await page.locator('.grade-score').first().innerText(),'4 / 10');
   assert.equal(await page.locator('.grade-score').first().evaluate(e=>parseFloat(getComputedStyle(e).fontSize)>=17),true);
   assert.equal(await page.locator('.grade-progress.low').count(),1);
   assert.equal(await page.locator('[data-workspace-nav] [aria-current="page"]').innerText(),'成绩');
   const normal=page.locator('[data-class-assignment-row="2"] .badge.green');
   if(await normal.count())assert.equal(await normal.evaluate(e=>getComputedStyle(e).backgroundColor),'rgba(0, 0, 0, 0)');
   for(const width of [1440,900,390]){await page.setViewportSize({width,height:1000});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await page.screenshot({path:`outputs/visual-motion-grades-${width}.png`,fullPage:true});}
  }
  if(batch>=4){
   delay=700;await page.goto('http://visual.test/');await page.locator('.loading .skeleton-line').first().waitFor();assert.equal(await page.locator('.loading').getAttribute('role'),'status');await ready();delay=0;
   await page.waitForTimeout(800);assert.equal(await page.evaluate(()=>document.getAnimations().filter(a=>a.animationName==='page-enter').length),0);
   submitted=1;await page.waitForFunction(()=>document.querySelector('#workbench-recent')?.textContent.includes('1 / 2'),null,{timeout:6500});
   assert.equal(await page.evaluate(()=>document.getAnimations().filter(a=>a.animationName==='page-enter').length),0,'No entrance replay on poll');
   await page.evaluate(()=>{toast('视觉反馈测试');setReviewUndo({name:'学生甲',number:1})});
   assert(await page.locator('#toast').isVisible());assert(await page.locator('#review-undo').isVisible());
   await page.evaluate(()=>setReviewUndo(null));await page.waitForTimeout(500);assert(!await page.locator('#review-undo').isVisible());
   processing=1;await page.reload();await ready();assert.match(await page.locator('#workbench-todos').innerText(),/题/);assert.equal(await page.locator('.privacy-dot').first().evaluate(e=>getComputedStyle(e).animationName),'none');
   await page.locator('#workbench-upload').focus();await page.keyboard.press('Tab');assert.equal(await page.locator('.workbench-quick a').last().evaluate(e=>getComputedStyle(e).outlineStyle),'solid');
  }
  await page.emulateMedia({reducedMotion:'reduce'});
  await page.reload();await ready();await page.waitForTimeout(100);
  assert.equal(await page.evaluate(()=>document.getAnimations().length),0,'Reduced motion disables all effects');
  const pressTarget=await page.locator('.workbench-quick .btn').first().boundingBox();
  if(pressTarget){await page.mouse.move(pressTarget.x+8,pressTarget.y+8);await page.mouse.down();assert.equal(await page.locator('.workbench-quick .btn').first().evaluate(e=>getComputedStyle(e).transform),'none');await page.mouse.move(0,0);await page.mouse.up();}
  for(const width of [1440,900,390]){await page.setViewportSize({width,height:1000});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await page.screenshot({path:`outputs/visual-motion-batch${batch}-${width}.png`,fullPage:true});}
  await page.emulateMedia({media:'print'});assert(!await page.locator('.sidebar').isVisible());
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  fs.writeFileSync(`outputs/visual-motion-batch${batch}.json`,JSON.stringify({passed:true,batch,reads,widths:[390,900,1440],reduced_motion:true,writes,cloud_calls:0,errors},null,2));console.log(`PASS visual batch ${batch}: layout, navigation, status, motion and read-only safety.`);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
