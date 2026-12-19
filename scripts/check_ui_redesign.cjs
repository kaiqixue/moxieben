// Synthetic UI fixture; every write is blocked, no real database or OCR.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[];
 const reviews=Array.from({length:10},(_,i)=>({question_id:i+1,number:i+1,kind:'word',answer:'receive',transcript:i?'receive':'recieve',machine_text:i?'receive':'recieve',score:i?1:0,points:1,graded:true,confirmed:false,uncertain:i===0,matched:i!==0,regions:[],diff:[],auto_result:{transcript:i?'receive':'recieve',uncertain:i===0}}));
 const sub={id:40,task_id:1,task_name:'UI验收',student_code:'001',is_final:true,status:'confirmed',grading_state:'final',score:9,total_points:10,confirmed_count:0,pages:[{id:1,width:640,height:900,url:'/photo.svg',status:'done',blocks:[]}],reviews};
 const task={id:1,name:'UI验收',total_points:10,questions:reviews.map(q=>({...q,id:q.question_id})),submissions:[sub],assignments:[{id:1,class_id:1,class_name:'隔离测试班'}]};
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.hostname!=='redesign.test')return route.abort();if(req.method()!=='GET'){writes.push(p);return route.abort()}let data;
  if(p==='/api/tasks')data={tasks:[{...task,question_count:10,submission_count:1,uploaded_count:1,completed_count:1,attention_count:1,uncertain_questions:1,uncertain_submissions:1,pending_identity_photos:0,failed_count:0}]};
  else if(p==='/api/tasks/1')data=task;
  else if(p==='/api/classes')data={classes:[]};
  else if(p==='/api/assignments/1')data={id:1,class_id:1,task_id:1,class_name:'隔离测试班',students:[],counts:{expected:0,submitted:0}};
  else if(p==='/api/assignments/1/photos')data={photos:[],summary:{pending:0}};
  else if(p.endsWith('/grading-jobs'))data={job:null};
  else if(p.endsWith('/attention'))data={items:[],summary:{}};
  else if(p==='/api/submissions/40')data=sub;
  else if(p==='/api/tasks/1/deletion-preview')data={can_delete:true,name:task.name,task_name:task.name,counts:{submissions:1,pages:1},confirmation_name:task.name};
  else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="900"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const widthOK=()=>page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1);
 try{
  await page.goto('http://redesign.test/tasks');await page.locator('.recognition-stats').waitFor();
  for(const width of [1440,900,390]){await page.setViewportSize({width,height:1000});const counts=await page.locator('.recognition-stats .stat').evaluateAll(els=>{const rows={};for(const el of els){const y=el.getBoundingClientRect().top;rows[y]=(rows[y]||0)+1}return Object.values(rows)});assert(!counts.includes(1),'Six statistics cannot leave a solitary card at '+width);assert(await widthOK());await page.screenshot({path:`outputs/ui-redesign-dashboard-${width}.png`,fullPage:true});}
  const styles=await page.evaluate(()=>{const sheet=[...document.styleSheets].find(s=>s.href?.endsWith('/style.css')),rules=[...sheet.cssRules];return {breakpoints:rules.filter(r=>r.type===CSSRule.MEDIA_RULE).map(r=>r.conditionText.match(/\d+px/g)).flat().filter(Boolean),duplicate:rules.filter(r=>r.type===CSSRule.STYLE_RULE).map(r=>r.selectorText).filter((s,i,a)=>a.indexOf(s)!==i)}});
  assert.deepEqual([...new Set(styles.breakpoints)].sort(),['1050px','1100px','1101px','1500px','600px','680px','681px']);assert.deepEqual(styles.duplicate,[]);
  await page.setViewportSize({width:1440,height:1000});await page.goto('http://redesign.test/tasks/1');await page.locator('#task-class-panel').waitFor();
  assert.equal(await page.locator('.eyebrow').count(),0,'Remove English heading ornaments');
  assert.equal(await page.locator('.page-heading .action-menu').count(),1,'Task exports belong in a disclosure menu');assert.equal(await page.locator('.page-heading a:visible,.page-heading button:visible,.page-heading summary:visible').count(),2);
  const menu=page.locator('.page-heading .action-menu');await menu.locator('summary').click();for(const href of ['/tasks/1/answer-card','/tasks/1/answer-card/download?format=pdf','/tasks/1/answer-card/download?format=docx','/tasks/1/sheet','/tasks/1/grades.csv'])assert(await menu.locator(`a[href="${href}"]`).isVisible());assert(await menu.locator('[data-action=delete-task]').isVisible());
  for(const width of [1440,900,390]){await page.setViewportSize({width,height:1000});assert(await widthOK());assert(await menu.locator('[data-action=delete-task]').isVisible());await page.screenshot({path:`outputs/ui-redesign-task-${width}.png`,fullPage:true});}
  await page.goto('http://redesign.test/assignments/1?tab=upload');
  await page.locator('#batch-photo-input').setInputFiles({name:'测试照片.png',mimeType:'image/png',buffer:Buffer.from('synthetic')});assert.match(await page.locator('#batch-photo-input').locator('..').innerText(),/测试照片.png/);
  assert.equal(await page.locator('#batch-photo-input').getAttribute('aria-label'),'选择学生答卷照片');
  await page.locator('#batch-photo-input').focus();assert(await page.locator('#batch-photo-input').evaluate(el=>document.activeElement===el));
  for(const width of [1440,900,390,599,600,601,680,681,1049,1050,1051,1499,1500,1501]){await page.setViewportSize({width,height:1000});assert(await widthOK(),'Upload overflow at '+width);}
  await page.goto('http://redesign.test/submissions/40?question=1');await page.locator('.review-card').first().waitFor();
  assert.equal(await page.locator('.review-card:not([data-question-id="1"]) [data-review-state].badge:visible').count(),0,'Correct questions should not repeat green badges');assert.equal(await page.locator('.review-card[data-question-id="1"] [data-review-state]').innerText(),'不确定');
  for(const width of [1440,900,390]){await page.setViewportSize({width,height:1000});assert(await widthOK(),'Review overflow at '+width);assert(await page.locator('.score').evaluateAll(els=>els.every(el=>el.scrollWidth<=el.clientWidth+1)));const boxes=await page.locator('.review-head').evaluateAll(els=>els.map(el=>{const s=el.querySelector('.score').getBoundingClientRect(),h=el.getBoundingClientRect();return s.right<=h.right&&s.left>=h.left}));assert(boxes.every(Boolean));await page.screenshot({path:`outputs/ui-redesign-review-${width}.png`,fullPage:true});}
  await page.setViewportSize({width:390,height:844});await page.locator('.review-details summary').click();await page.locator('[data-field=transcript]').fill('receive');assert.equal(await page.locator('[data-review-state]:visible').first().innerText(),'未保存');await page.locator('[data-field=transcript]').fill('recieve');assert.equal(await page.locator('[data-review-state]:visible').first().innerText(),'不确定');assert.equal(await page.evaluate(()=>state.drafts.size),0);
  assert.equal(await page.locator('#page-upload').locator('..').getAttribute('class'),'upload-zone');assert(await page.locator('#page-upload').evaluate(el=>el.labels.length>0));
  assert.deepEqual(errors,[]);assert.deepEqual(writes,[]);
  fs.writeFileSync('outputs/ui-redesign-verification.json',JSON.stringify({passed:true,stats_balanced:true,full_scores:true,quiet_correct_questions:true,task_action_menu:true,upload_file_names:true,draft_restore:true,widths:[1440,900,390],page_errors:errors,cloud_calls:0},null,2));console.log('PASS: UI layout, compact states, menus, upload labels, drafts, desktop/tablet/mobile; zero writes or OCR.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
