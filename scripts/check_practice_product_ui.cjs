'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.PRACTICE_TEST_URL||'http://127.0.0.1:5046';
assert.equal(new URL(base).hostname,'127.0.0.1');assert(!['5000','5045'].includes(new URL(base).port));
const out=path.resolve('outputs/practice-workspace-20261203/product-ui');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1050}}),errors=[],records=[],counts={rules:0,grade:0};
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept(d.type()==='prompt'?'语义优先模板':undefined));
 page.on('requestfailed',r=>console.error('NETWORK',r.method(),r.url(),r.failure()));
 page.on('request',r=>{if(r.method()==='POST'){if(r.url().endsWith('/standard-requests'))counts.rules++;if(r.url().endsWith('/grade'))counts.grade++;}});
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 const action=a=>page.locator(`[data-practice="${a}"]`),idle=()=>page.waitForFunction(()=>!state.busy);
 const record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id')));
 try{
  await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');await page.locator('[name=email]').fill('test-practice@example.test');await page.locator('[name=password]').fill('SyntheticPractice123');await page.locator('button[type=submit]').click();await page.waitForURL(base+'/practice?single=1');
  assert(await page.locator('meta[name=practice-mock]').count());
  for(const kind of ['translation','summary','essay','summary_cloze']){
   if(records.length){await action('new').click();await idle();}
   await page.locator('#practice-create [name=kind]').selectOption(kind);await action('example').click();await page.locator('#practice-create [type=submit]').click();await idle();
   assert.equal(await page.locator('#practice-rules').getAttribute('open'),null);assert.equal(await page.locator('#practice-standard-form').isVisible(),false);
   if(kind==='summary_cloze')await page.locator('[data-slot-answer=s1]').fill('worked');
   if(kind==='translation'){await page.locator('[name=teacher_prompt]').fill('接受合理改写；无时间状语不限定唯一时态。');await action('save-template').click();await page.locator('[name=teacher_prompt]').fill('');await page.locator('#practice-template').selectOption({label:'语义优先模板'});}
   // No manual save, checkbox, standard editor, or summary confirmation.
   await action('grade').click();await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor({timeout:20000});
   let p=await record();assert.equal(p.projection.execution_state,'succeeded');assert.equal(p.projection.teacher_final_score_cents,null);assert.equal(p.history.length,1);assert.equal(p.transcript_verified,true);assert(p.binding.standard.review_note.includes('未人工'));
   await page.waitForFunction(()=>document.querySelector('#practice-result').getAttribute('aria-busy')==='false');
   const visible=await page.locator('#practice-result').innerText();assert(!visible.includes('reason_codes'));assert(!visible.includes('legacy_'));assert(!visible.includes('blocked'));
   records.push({kind,id:p.id,score:p.projection.suggested_score_cents});
   await page.reload();await page.locator('#practice-answer').waitFor();await idle();assert.equal((await record()).history.length,1);
  }
  assert.deepEqual(counts,{rules:3,grade:4});
  await page.setViewportSize({width:1440,height:1050});await page.screenshot({path:path.join(out,'success-1440.png'),fullPage:true});
  await action('open').filter({hasText:'中译英 #'+records[0].id}).click();await idle();
  await action('same-kind').click();await idle();assert.equal(await page.locator('#practice-create [name=kind]').inputValue(),'translation');await action('example').click();await page.locator('#practice-create [type=submit]').click();await idle();assert((await page.locator('[name=teacher_prompt]').inputValue()).includes('接受合理改写'));
  await action('previous-prompt').click();assert((await page.locator('[name=teacher_prompt]').inputValue()).includes('接受合理改写'));
  await action('grade').click();await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor();
  await page.locator('#practice-rules > summary').click();await page.locator('#practice-adjustment').fill('重点检查语义反转；不得重复扣分。');await action('adjust-rules').click();await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor();
  let p=await record();assert.equal(p.history.length,2);assert(p.prompt_settings.teacher_prompt.includes('重点检查语义反转'));
  // Render a legacy validation failure over an already persisted rules receipt.
  await action('new').click();await idle();await action('example').click();await page.locator('#practice-create [type=submit]').click();await idle();
  await page.evaluate(async()=>{const id=new URLSearchParams(location.search).get('id'),root='/api/practice/'+id;let p=await api(root);p=await api(root+'/text',{method:'POST',body:{transcript:document.querySelector('#practice-answer').value,verified:true,revision:p.revision}});await api(root+'/standard-requests',{method:'POST',body:{request_key:'cached-ui-'+id,revision:p.revision}});});
  await page.waitForFunction(async()=>{const p=await api('/api/practice/'+new URLSearchParams(location.search).get('id'));return p.standard_request?.state==='succeeded';});
  const cached=await record(),cacheURL=base+'/api/practice/'+cached.id;
  await page.route(cacheURL,async route=>{const response=await route.fetch(),p=await response.json();p.standard_request.state='failed';p.standard_request.error_code='invalid_generated_rules';await route.fulfill({response,json:p});});
  await page.reload();await page.locator('#practice-answer').waitFor();await idle();await page.unroute(cacheURL);
  assert((await page.locator('#practice-result').innerText()).includes('细则准备未完成'));
  const cachedCounts={...counts},rechecked=page.waitForResponse(r=>r.url().endsWith('/recheck-standard')&&r.status()===200);
  await action('grade').click();await rechecked;await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor();assert.equal(counts.rules,cachedCounts.rules);assert.equal(counts.grade,cachedCounts.grade+1);
  // Hold only delivery of the persisted rules response, then reload mid-pipeline.
  await action('new').click();await idle();await action('example').click();await page.locator('#practice-create [type=submit]').click();await idle();
  await page.locator('#practice-rules > summary').click();await page.locator('#practice-standard-mode').selectOption('generated');
  let release,received;const held=new Promise(r=>release=r),ready=new Promise(r=>received=r);
  await page.route('**/standard-requests',async route=>{try{const response=await route.fetch();received();await held;await route.fulfill({response});}catch{}});
  const checkpoint={...counts};await action('grade').click();await ready;await page.reload();release();await page.unroute('**/standard-requests');
  await page.locator('#practice-answer').waitFor();await idle();
  await page.waitForFunction(()=>document.querySelector('.practice-grade')?.disabled===false);
  assert.equal(counts.rules,checkpoint.rules+1);assert.equal(counts.grade,checkpoint.grade);assert.equal((await record()).history.length,0);
  await action('grade').click();await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor();
  assert.equal(counts.rules,checkpoint.rules+1);assert.equal(counts.grade,checkpoint.grade+1);
  await page.waitForFunction(()=>document.querySelector('#practice-result').getAttribute('aria-busy')==='false');assert(!(await page.locator('#practice-message').innerText()).includes('正在批改中'));
  await page.setViewportSize({width:390,height:1050});await page.screenshot({path:path.join(out,'success-390.png'),fullPage:true});
  await page.locator('[name=teacher_prompt]').fill('<img src=x onerror=alert(1)>');await page.locator('#practice-prompt-form details > summary').click();await page.locator('#practice-prompt-form [type=submit]').click();await idle();assert.equal(await page.locator('img[src=x]').count(),0);assert.equal((await record()).projection.applicability,'stale');
  // Simulated OCR provenance requires explicit review before auto-saving.
  await page.evaluate(()=>{document.querySelector('#practice-input').dataset.ocrReview='true';document.querySelector('#practice-verified').checked=false;document.querySelector('#practice-verify-row').hidden=false;});
  const before={...counts};await action('grade').click();await idle();assert.deepEqual(counts,before);assert((await page.locator('#practice-message').innerText()).includes('核对'));
  for(const width of [390,900,1440,1920]){await page.setViewportSize({width,height:1050});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+width);await page.screenshot({path:path.join(out,'practice-'+width+'.png'),fullPage:true});}
  await page.emulateMedia({reducedMotion:'reduce'});await page.locator('.practice-steps [data-target="#practice-answer"]').click();assert.equal(await page.locator('#practice-answer').evaluate(el=>el===document.activeElement),true);
  // Same browser storage, different authenticated teacher: templates stay isolated.
  await page.evaluate(async()=>{await fetch('/teacher/logout',{method:'POST',body:new URLSearchParams({csrf_token:document.querySelector('meta[name=csrf-token]').content})});});
  await page.goto(base+'/teacher/register');await page.locator('[name=name]').fill('模板隔离合成教师');await page.locator('[name=email]').fill('template-'+Date.now()+'@example.test');await page.locator('[name=password]').fill('SyntheticPractice123');await page.locator('[name=confirm_password]').fill('SyntheticPractice123');await page.locator('button[type=submit]').click();await page.waitForURL(base+'/');
  await page.goto(base+'/practice?single=1');await action('example').click();await page.locator('#practice-create [type=submit]').click();await idle();assert.equal(await page.locator('#practice-template option').count(),1);await action('previous-prompt').click();assert((await page.locator('#practice-message').innerText()).includes('还没有'));
  assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({status:'passed',mode:'Mock',records,counts,errors,checks:['four types one click','automatic trial attribution','manual text auto snapshot','OCR explicit review','template and previous prompt','same kind prompt inheritance','natural language regenerate','no visible codes JSON','history retained','reload no resend','reload during rules and resume without new generation','responsive and reduced motion']},null,2));console.log('PASS: product workbench one-click four types, templates, adjustment, guided states and layouts.');
 }catch(e){await page.screenshot({path:path.join(out,'failure.png'),fullPage:true}).catch(()=>{});fs.writeFileSync(path.join(out,'failure.json'),JSON.stringify({error:e.message,errors,counts,url:page.url()},null,2));throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
