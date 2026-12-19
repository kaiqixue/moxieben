// Tall synthetic answer sheet; no student photos, DB, or cloud.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[];
 const questions=[1,2].map(id=>({question_id:id,number:id,kind:'word',answer:'receive',transcript:'recieve',machine_text:'recieve',score:0,points:1,graded:true,confirmed:false,uncertain:true,matched:false,regions:[{page_id:1,box:[250,id===1?2600:500,450,id===1?2680:580],block_ids:[id]}],diff:[],auto_result:{transcript:'recieve',uncertain:true}}));
 const sub={id:1,task_id:1,task_name:'原图位置验收',student_code:'001',is_final:true,status:'confirmed',grading_state:'final',score:0,total_points:2,confirmed_count:0,
  pages:[{id:1,width:800,height:3400,url:'/photo.svg',status:'done',blocks:questions.map(q=>({id:q.question_id,text:'recieve',box:q.regions[0].box}))}],reviews:questions};
 let holdImage=null;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),url=new URL(req.url()),p=url.pathname;if(url.hostname!=='viewport.test')return route.abort();
  if(req.method()!=='GET')writes.push(p);
  if(p==='/api/submissions/1')return route.fulfill({json:sub});
  if(p.startsWith('/api/')&&!p.includes('/preview'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  if(p==='/photo.svg'||p.includes('/preview')){
   if(holdImage)await holdImage.promise;
   const rotated=url.searchParams.get('rotation')==='90';
   return route.fulfill({contentType:'image/svg+xml',body:`<svg xmlns="http://www.w3.org/2000/svg" width="${rotated?3400:800}" height="${rotated?800:3400}"><rect width="100%" height="100%" fill="white"/><text x="250" y="2650">recieve</text></svg>`});
  }
  if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
 });
 const position=()=>page.locator('#photo-scroll').evaluate(el=>({top:el.scrollTop,left:el.scrollLeft}));
 const regionVisible=()=>page.evaluate(()=>{const s=document.querySelector('#photo-scroll').getBoundingClientRect(),r=document.querySelector('.region-box').getBoundingClientRect();return r.top>=s.top-1&&r.bottom<=s.bottom+1&&r.left>=s.left-1&&r.right<=s.right+1});
 const zoom=async value=>page.locator('#image-zoom').evaluate((el,v)=>{el.value=String(v);el.dispatchEvent(new Event('input',{bubbles:true}))},value);
 try{
  await page.goto('http://viewport.test/submissions/1?question=1&filter=uncertain');await page.locator('.region-box').waitFor();
  await page.locator('#photo-stage img').evaluate(img=>img.complete||new Promise(resolve=>img.addEventListener('load',resolve,{once:true})));
  assert(await regionVisible(),'Opening an uncertain question near the bottom should show its existing reference region');
  await zoom(200);await page.locator('#photo-scroll').evaluate(el=>{el.scrollTop=1800;el.scrollLeft=100});
  const before=await position();await page.locator('[data-action=toggle-draw]').click();assert.deepEqual(await position(),before,'Toggling drawing preserves the inspected area');
  await page.locator('[data-action=toggle-draw]').click();assert.deepEqual(await position(),before);
  await page.locator('[data-action=clear-selection]').click();assert.deepEqual(await position(),before,'Clearing selected blocks must not jump to the page header');
  await page.locator('.review-card.active .review-details summary').click();await page.locator('.review-card.active [data-field=transcript]').fill('teacher draft');
  await page.evaluate(()=>renderSubmission());assert.deepEqual(await position(),before,'Full rerenders retain the area and teacher draft');assert.equal(await page.locator('.review-card.active [data-field=transcript]').inputValue(),'teacher draft');
  await page.locator('[data-action=locate-region]').click();assert(await regionVisible(),'Locate current question is a read-only way back from manual panning');
  const documentY=await page.evaluate(()=>scrollY);await page.evaluate(()=>focusQuestion(2));assert(await regionVisible());
  assert.equal(await page.evaluate(()=>scrollY),documentY,'Automatic region alignment must scroll the photo panel, not the whole document');
  await page.evaluate(()=>focusQuestion(1));assert(await regionVisible());
  await page.locator('[data-action=rotate-photo]').click();assert(await regionVisible());
  await page.locator('#photo-scroll').evaluate(el=>{el.scrollTop=10;el.scrollLeft=200});const rotated=await position();await page.locator('[data-action=clear-selection]').click();assert.deepEqual(await position(),rotated);
  await page.setViewportSize({width:390,height:844});await page.evaluate(()=>focusQuestion(1));assert(await regionVisible());assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await page.screenshot({path:'outputs/photo-viewport-mobile.png',fullPage:true});
  await page.evaluate(()=>{state.drafts.clear();state.activeQuestion=null});await page.goto('http://viewport.test/tasks/new');await page.locator('#new-task-form').waitFor();
  holdImage={};holdImage.promise=new Promise(resolve=>holdImage.release=resolve);
  await page.goto('http://viewport.test/submissions/1?question=1',{waitUntil:'domcontentloaded'});await page.locator('.region-box').waitFor();
  assert(await regionVisible(),'Known page dimensions reserve layout before the image finishes loading');holdImage.release();holdImage=null;
  await page.locator('#photo-stage img').evaluate(img=>img.complete||new Promise(resolve=>img.addEventListener('load',resolve,{once:true})));assert(await regionVisible());
  sub.reviews[0].regions=[];await page.reload();await page.locator('.review-card.active').waitFor();assert.equal(await page.locator('[data-action=locate-region]').count(),0,'Do not invent a location when no region exists');
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  const result={passed:true,deep_link_region:true,retained_viewport:true,local_scroll_only:true,rotation:true,slow_image:true,no_region:true,draft_preserved:true,mobile_width:390,page_errors:errors,writes,cloud_calls:0};fs.writeFileSync('outputs/photo-viewport-verification.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
