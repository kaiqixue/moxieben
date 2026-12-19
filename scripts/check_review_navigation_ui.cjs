// Synthetic multi-page review navigation. Real grading and cloud are never called.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],posts=[];
 const makeQuestion=(id,uncertain,correct=false)=>({question_id:id,number:id,kind:'word',answer:'receive',transcript:correct?'receive':id===3?'':'recieve',machine_text:correct?'receive':id===3?'':'recieve',score:correct?1:0,points:1,graded:true,confirmed:false,uncertain,matched:correct,regions:[{page_id:id,box:[10,10,150,50],block_ids:[1]}],diff:[],auto_result:{transcript:correct?'receive':id===3?'':'recieve',uncertain,reason:uncertain?'模拟转录冲突':'严格评分'}});
 const initial={id:1,task_id:1,task_name:'多页导航验收',student_code:'001',is_final:true,status:'confirmed',grading_state:'final',score:1,total_points:3,confirmed_count:0,
  pages:[1,2,3].map(id=>({id,width:640,height:240,url:`/photo-${id}.svg`,status:'done',blocks:[{id:1,text:'(1) answer',box:[10,10,150,50]}]})),
  reviews:[makeQuestion(1,true),makeQuestion(2,false,true),makeQuestion(3,true)]};
 let sub=structuredClone(initial),rejectSave=false;
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.hostname!=='navigation.test')return route.abort();
  if(req.method()!=='GET')posts.push({p,body:req.postDataJSON()});
  let data;
  if(p==='/api/submissions/1')data=sub;
  else if(/^\/api\/submissions\/1\/reviews\/\d+$/.test(p)){
   if(rejectSave){rejectSave=false;return route.fulfill({status:503,json:{error:'模拟保存失败'}})}
   const q=sub.reviews.find(q=>q.question_id===Number(p.split('/').pop())),body=req.postDataJSON();
   if(body.quick_decision){Object.assign(q,{confirmed:true,uncertain:false,teacher_edited:true,teacher_decision:body.quick_decision,score:body.quick_decision==='correct'?1:0})}
   else Object.assign(q,body,{uncertain:false,teacher_edited:true,graded:true});data=sub;
  }else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p.startsWith('/photo-'))return route.fulfill({contentType:'image/svg+xml',body:`<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"><text x="20" y="40">Synthetic page ${p}</text></svg>`});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const reset=async()=>{sub=structuredClone(initial);await page.goto('http://navigation.test/submissions/1?question=1&filter=uncertain');await page.locator('.review-card.active').waitFor()};
 const active=()=>page.locator('.review-card.active').getAttribute('data-question-id');
 const imagePage=()=>page.locator('#page-select').inputValue();
 const bodyKey=async key=>{await page.locator('body').click({position:{x:5,y:5}});await page.keyboard.press(key)};
 const openDetails=()=>page.locator('.review-card.active .review-details summary').click();
 try{
  await reset();await page.locator('.review-head[data-id="3"]').focus();await page.keyboard.press('Enter');assert.equal(await active(),'3');
  await page.locator('.review-head[data-id="1"]').focus();await page.keyboard.press('Space');assert.equal(await active(),'1');
  await openDetails();const beforeNativeKeys=posts.length;
  const summary=page.locator('.review-card.active .review-details summary');await summary.focus();
  await page.keyboard.press('Enter');await page.waitForFunction(()=>!state.busy);
  assert.equal(posts.length,beforeNativeKeys,'Enter on a disclosure title must only toggle details, never confirm a grade');
  assert.equal(await page.locator('.review-card.active .review-details').getAttribute('open'),null);
  await page.keyboard.press('Enter');assert.notEqual(await page.locator('.review-card.active .review-details').getAttribute('open'),null);
  await page.keyboard.press('ArrowRight');await page.keyboard.press('n');assert.equal(await active(),'1','Disclosure keyboard operations must not switch questions');
  const report=page.locator('a[href="/submissions/1/report"]');
  await page.locator('.page-heading .action-menu summary').click();
  await report.evaluate(link=>link.addEventListener('click',event=>{event.preventDefault();link.dataset.nativeActivated='true'}));
  await report.focus();await page.keyboard.press('ArrowRight');await page.keyboard.press('n');assert.equal(await active(),'1','A focused link owns its keys');
  await page.keyboard.press('Enter');await page.waitForFunction(()=>!state.busy);
  assert.equal(await report.getAttribute('data-native-activated'),'true','Enter must activate the link');assert.equal(posts.length,beforeNativeKeys);
  await page.locator('.page-heading .action-menu summary').click();
  await bodyKey('Enter');await page.waitForFunction(()=>!state.busy);assert.equal(posts.length,beforeNativeKeys+1,'The existing body Enter confirmation remains available');
  await reset();assert.equal(await active(),'1');assert.equal(await imagePage(),'1');
  await bodyKey('ArrowRight');assert.equal(await active(),'3','Right arrow must skip the filtered-out correct question');assert.equal(await imagePage(),'3');
  await bodyKey('ArrowLeft');assert.equal(await active(),'1');assert.equal(await imagePage(),'1');
  await page.evaluate(()=>{
   for(const options of [{ctrlKey:true},{metaKey:true},{altKey:true},{shiftKey:true},{isComposing:true}])document.body.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true,...options}));
  });assert.equal(await active(),'1','Modifiers and IME composition cannot change review selection');
  await bodyKey('n');assert.equal(await active(),'3');assert.equal(await imagePage(),'3');
  await page.locator('#page-select').selectOption('2');assert.equal(await imagePage(),'2','Manual page choice remains available for multi-page answers');
  await page.locator('#review-order').selectOption('number');assert.equal(await imagePage(),'2','Sorting alone must not reset a manually chosen page');
  await bodyKey('ArrowLeft');assert.equal(await active(),'1');assert.equal(await imagePage(),'1');await bodyKey('ArrowRight');
  await bodyKey('ArrowRight');assert.equal(await active(),'3','End boundary stays on the current visible question');
  await page.locator('[data-action=toggle-evidence]').click();await page.locator('[data-action=toggle-evidence]').click();
  assert.notEqual(await active(),'2');assert.equal(await imagePage(),await active(),'Reopening evidence obeys the filter');
  await page.locator('#review-order').selectOption('number');await bodyKey('ArrowLeft');
  await openDetails();const field=page.locator('.review-card.active [data-field=transcript]');await field.fill('teacher draft');
  await page.keyboard.press('ArrowRight');assert.equal(await active(),'1','Text navigation must not change questions');
  await bodyKey('ArrowRight');assert.equal(await active(),'3');assert.equal(await imagePage(),'3');
  await bodyKey('ArrowLeft');assert.equal(await active(),'1');assert.equal(await field.inputValue(),'teacher draft');
  assert.equal(await page.evaluate(()=>state.drafts.size),1,'Local drafts survive switching questions');
  await page.evaluate(()=>state.drafts.clear());await reset();
  await page.locator('#review-filter').selectOption('all');await page.locator('#review-order').selectOption('priority');
  await page.locator('.review-head[data-id="1"]').click();
  const ordered=await page.locator('.review-card').evaluateAll(els=>els.map(el=>Number(el.dataset.questionId)));
  await bodyKey('ArrowRight');assert.equal(Number(await active()),ordered[1],'Arrows follow the displayed priority order');assert.equal(await imagePage(),await active());
  await reset();await openDetails();await page.locator('[data-action=defer-review][data-id="1"]').click();assert.equal(await active(),'3');assert.equal(await imagePage(),'3');
  await reset();await openDetails();await page.locator('[data-action=confirm-review][data-id="1"]').click();await page.waitForFunction(()=>!state.busy);
  assert.equal(await active(),'1','Saving outside the exception queue stays on the same question');assert.equal(await imagePage(),'1');await page.locator('.review-head[data-id="3"]').click();
  await page.locator('.review-card.active .review-details summary').click();await page.locator('.review-card.active [data-field=transcript]').fill('receive');
  rejectSave=true;await page.locator('[data-action=confirm-review][data-id="3"]').click();await page.waitForFunction(()=>!state.busy);
  assert.equal(await active(),'3');assert.equal(await imagePage(),'3');assert.equal(await page.locator('.review-card.active [data-field=transcript]').inputValue(),'receive');
  await page.locator('[data-action=confirm-review][data-id="3"]').click();await page.waitForFunction(()=>!state.busy);
  assert.equal(await active(),'3','Saving stays on the same question after uncertainty is resolved');
  await page.evaluate(()=>state.drafts.clear());await reset();await page.locator('#review-filter').selectOption('wrong');
  await page.locator('.review-head[data-id="1"]').click();await page.locator('[data-action=quick-correct][data-id="1"]').click();await page.waitForFunction(()=>!state.busy);
  assert.equal(await active(),'1');assert.equal(await imagePage(),'1');assert.equal(await page.locator('#review-filter').inputValue(),'all','The saved question stays visible when it leaves the old filter');
  await page.evaluate(()=>state.drafts.clear());await reset();await page.locator('#review-filter').selectOption('pending');
  await page.locator('#review-order').selectOption('number');await page.locator('.review-head[data-id="1"]').click();await openDetails();
  await page.locator('[data-action=confirm-review][data-id="1"]').click();await page.waitForFunction(()=>!state.busy);
  assert.equal(await active(),'1');assert.equal(await imagePage(),'1','Ordinary confirmation stays on the selected question');
  await page.locator('#review-filter').selectOption('confirmed');await page.locator('.review-head[data-id="1"]').click();await bodyKey('n');assert.equal(await active(),'1','No unconfirmed target means no hidden jump');
  await page.evaluate(()=>state.drafts.clear());await reset();await page.locator('#review-filter').selectOption('all');await page.locator('#review-order').selectOption('number');
  await page.locator('.review-head[data-id="1"]').click();await openDetails();await page.locator('[data-action=confirm-review][data-id="1"]').click();await page.waitForFunction(()=>!state.busy);
  assert.equal(await active(),'1');assert.equal(await imagePage(),'1','All-questions confirmation preserves the saved question');
  await page.goto('http://navigation.test/submissions/1?question=2&filter=uncertain');await page.locator('.review-card.active').waitFor();
  assert.equal(await active(),'3');assert.equal(await imagePage(),'3','A stale filtered deep link chooses a remaining question and its actual photo');
  await page.evaluate(()=>state.drafts.clear());await reset();await page.locator('[data-action=quick-correct][data-id="1"]').click();await page.waitForFunction(()=>!state.busy);
  assert.equal(await active(),'1');assert.equal(await imagePage(),'1','Ordinary direct verdict preserves the question and image');
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  assert.deepEqual(errors,[]);assert(posts.every(p=>/^\/api\/submissions\/1\/reviews\/[13]$/.test(p.p)),'Only explicitly clicked review saves are submitted');
  fs.writeFileSync('outputs/review-navigation-verification.json',JSON.stringify({passed:true,native_disclosure_keys:true,native_link_keys:true,body_confirmation_preserved:true,filtered_arrows:true,display_order:true,next_actions:true,photo_alignment:true,drafts_preserved:true,failed_save_preserved:true,mobile:true,page_errors:errors,cloud_calls:0},null,2));
  console.log('PASS: filtered keyboard/order/skip/confirm/verdict navigation, correct page and region, retained draft/save failure, empty filter, overview toggle, mobile; no OCR.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
