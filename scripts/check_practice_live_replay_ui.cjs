'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.PRACTICE_TEST_URL||'http://127.0.0.1:5050';
assert.equal(new URL(base).hostname,'127.0.0.1');assert(!['5000','5045'].includes(new URL(base).port));
const second=process.env.PRACTICE_SECOND_ROUND==='1';
const cases=JSON.parse(fs.readFileSync(second?'tests/fixtures/practice_live_retest_20261204.json':'tests/fixtures/practice_live_regressions_20261204.json','utf8')).cases;
const out=path.resolve('outputs/practice-workspace-20261203/live-fix-ui'+(second?'2':''));fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1050}});
 let consent=true;const calls={grade:0,rules:0},errors=[],records=[];let confirms=0;
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>{if(d.type()==='confirm'){confirms++;return consent?d.accept():d.dismiss();}return d.dismiss();});
 page.on('request',r=>{if(r.method()==='POST'){if(r.url().endsWith('/grade'))calls.grade++;if(r.url().endsWith('/standard-requests'))calls.rules++;}});
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 const action=a=>page.locator('[data-practice="'+a+'"]'),idle=()=>page.waitForFunction(()=>!state.busy);
 const record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id')));
 async function create(c){
  if(records.length){await action('new').click();await idle();}
  const q=c.question,config=JSON.parse(q.writing_config||'{}');
  await page.locator('#practice-create [name=kind]').selectOption(c.kind);await page.locator('#practice-question-fields > summary').click();
  for(const [k,v]of Object.entries({points:String(q.points),source_text:q.source_text||'',reference:q.answer||'',requirements:q.translation_requirements||config.requirements||'',key_points:(config.key_points||[]).map(p=>p.text).join('\n')})){
   const field=page.locator('#practice-create [name="'+k+'"]');if(await field.isVisible())await field.fill(v);
  }
  await page.locator('#practice-create [type=submit]').click();await idle();await page.locator('#practice-answer').fill(c.student_answer);
 }
 async function ended(){await idle();await page.waitForFunction(()=>document.querySelector('#practice-result').getAttribute('aria-busy')==='false');}
 try{
  await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');await page.locator('[name=email]').fill('test-practice@example.test');await page.locator('[name=password]').fill('SyntheticPractice123');await page.locator('button[type=submit]').click();await page.waitForURL(base+'/practice?single=1');await page.locator('#practice-create').waitFor();assert(await page.locator('meta[name=practice-mock]').count());
  for(const c of cases){
   await create(c);await action('grade').click();await ended();const p=await record();
   records.push({case_id:c.case_id,id:p.id,state:p.projection.execution_state,score:p.projection.suggested_score_cents});
   if(c.case_id==='live_omission_context_span'){
    assert.equal(p.projection.execution_state,'failed');assert.equal(p.validation_failure.code,'omission_location_invalid');assert.equal(p.projection.suggested_score_cents,null);
    assert((await page.locator('#practice-result').innerText()).includes('插入位置'));assert((await action('grade').innerText()).includes('可能计费'));
    const count={...calls};consent=false;const n=confirms;await action('grade').click();await idle();assert(confirms>n);assert.deepEqual(calls,count);consent=true;
   }else if(c.case_id==='live2_reversal_partial_conflict'){
    assert.equal(p.projection.suggested_score_cents,null);assert.equal(p.native.ai_result.can_adopt,false);
    assert((await page.locator('#practice-result').innerText()).includes('暂不建议分数'));assert.equal(await page.locator('.practice-score').count(),0);
    const count={...calls};consent=false;const n=confirms;await action('grade').click();await idle();assert(confirms>n);assert.deepEqual(calls,count);consent=true;
   }else{
    assert.equal(p.projection.execution_state,'succeeded');assert.equal(p.projection.suggested_score_cents,c.kind==='essay'?2400:c.case_id==='live_reversal_source_offset'?0:c.case_id==='live2_omission'?250:500);
    if(c.kind==='essay'){assert((await page.locator('#practice-result').innerText()).includes('We were'));assert(await page.locator('[data-evidence] mark').count()>0);if(second){const def=p.binding.standard.definition;assert.equal(def.policy.requirements,JSON.parse(c.raw_response).definition.policy.requirements);for(const bands of Object.values(def.score_bands))assert.equal(new Set(bands.map(b=>b.id)).size,bands.length);}}
   }
   assert.equal(p.projection.teacher_final_score_cents,null);const before={...calls};await page.reload();await page.locator('#practice-answer').waitFor();await idle();assert.deepEqual(calls,before);assert.equal((await record()).history.length,1);
  }
  assert.deepEqual(calls,{grade:cases.length,rules:1});
  if(!second){
  const essay=cases.find(c=>c.kind==='essay');await create(essay);await page.locator('[name=teacher_prompt]').fill('合成：模拟规则准备冲突');await action('grade').click();await ended();
  assert.equal((await record()).standard_request.state,'needs_review');const before={...calls};await action('grade').click();await idle();assert.deepEqual(calls,before);assert((await page.locator('#practice-message').innerText()).includes('不会重复发送'));
  }
  await page.screenshot({path:path.join(out,'failure-guidance.png'),fullPage:true});assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({status:'passed',round:second?2:1,mode:'offline cached synthetic receipts + Mock essay scoring',records,calls,checks:second?['valid omission is half score','contradictory major mistranslation has no numeric score','regrade cancelled without request','actual cached essay bands normalized with policy preserved','email stores We were correction','refresh never resends']:['literal source correction supports saved 0 score','omission remains rejected with explicit reason','failure retry needs consent and cancels without request','email prepares and stores We were correction','refresh never repeats provider requests','rule needs_review does not resubmit unchanged input'],errors},null,2));
  console.log('PASS: offline live-receipt translation and email page flows; exact failure guidance and paid-retry guards.');
 }catch(e){await page.screenshot({path:path.join(out,'failure.png'),fullPage:true}).catch(()=>{});fs.writeFileSync(path.join(out,'failure.json'),JSON.stringify({error:e.message,calls,errors},null,2));throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
