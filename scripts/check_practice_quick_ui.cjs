'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.PRACTICE_TEST_URL||'http://127.0.0.1:5046';
assert.equal(new URL(base).hostname,'127.0.0.1');assert(!['5000','5045'].includes(new URL(base).port));
const out=path.resolve('outputs/practice-workspace-20261203/quick-ui');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1050}});
 const calls={grade:0,rules:0},errors=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
 page.on('request',r=>{if(r.method()==='POST'){if(r.url().endsWith('/grade'))calls.grade++;if(r.url().endsWith('/standard-requests'))calls.rules++;}});
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 const action=a=>page.locator('[data-practice="'+a+'"]'),idle=()=>page.waitForFunction(()=>!state.busy);
 const record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id')));
 const scored=async()=>{await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor();await page.waitForFunction(()=>document.querySelector('#practice-result').getAttribute('aria-busy')==='false');};
 try{
  await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');await page.locator('[name=email]').fill('test-practice@example.test');await page.locator('[name=password]').fill('SyntheticPractice123');await page.locator('button[type=submit]').click();await page.waitForURL(base+'/practice?single=1');await page.locator('#practice-create').waitFor();
  assert(await page.locator('meta[name=practice-mock]').count());
  await action('example').click();await page.locator('#practice-create [type=submit]').click();await idle();
  await page.locator('[name=teacher_prompt]').fill('接受合理改写，核对主体和否定。');
  await action('grade').click();await scored();assert.deepEqual(calls,{grade:1,rules:0});
  let p=await record();const first=p,standard=p.binding.standard;
  assert.equal(p.projection.execution_state,'succeeded');assert.equal(p.projection.teacher_final_score_cents,null);assert.equal(p.history.length,1);assert.equal(p.standard_request,null);assert.equal(standard.definition.source_metadata.source_version,'practice-translation-quick-v1');assert(standard.definition.policy.requirements.includes('接受合理改写'));
  await page.screenshot({path:path.join(out,'quick-success.png'),fullPage:true});
  await page.reload();await page.locator('#practice-answer').waitFor();assert.deepEqual(calls,{grade:1,rules:0});
  await page.locator('#practice-answer').fill('Although the weather was cold, he chose to walk to school.');
  await action('grade').click();await scored();p=await record();assert.deepEqual(calls,{grade:2,rules:0});assert.equal(p.history.length,2);assert.notEqual(p.projection.attempt_id,first.projection.attempt_id);assert.notEqual(p.projection.input_hash,first.projection.input_hash);assert.equal(p.binding.standard.scoring_standard_id,standard.scoring_standard_id);
  await action('reuse').filter({hasText:'同题批改'}).click();await idle();p=await record();assert.equal(p.history.length,0);assert.equal(p.transcript,'');assert.equal(p.projection.suggested_score_cents,null);
  await page.locator('#practice-answer').fill('Despite the cold weather, he decided to go to school on foot.');await action('grade').click();await scored();assert.deepEqual(calls,{grade:3,rules:0});
  await page.locator('[name=teacher_prompt]').fill('语义4分，语法2分。');await action('grade').click();await idle();assert((await page.locator('#practice-message').innerText()).includes('分项预算'));assert.equal(calls.rules,0);assert.equal((await record()).history.length,1);
  const afterConflict={...calls};await page.reload();await page.locator('#practice-answer').waitFor();assert.deepEqual(calls,afterConflict);
  // Transport failure of an explicit click does not start a retry loop.
  await page.locator('[name=teacher_prompt]').fill('接受合理改写。');await page.route('**/grade',r=>r.abort('failed'));await action('grade').click();await idle();assert.equal(calls.grade,afterConflict.grade+1);assert.equal(calls.rules,0);assert.equal((await record()).history.length,1);await page.unroute('**/grade');
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({status:'passed',mode:'Mock',initial:{grade:1,rules:0},calls,checks:['one default model request, zero generation requests','requirements in persisted standard','same question new input and new attempt','same question another answer has no old score','history retained','teacher score remains null','budget conflict before attempt','reload and transport failure do not retry'],errors},null,2));
  console.log('PASS: quick translation defaults to one scoring request, zero rubric requests; reuse, input hashes, history, conflicts and transport guards.');
 }catch(e){await page.screenshot({path:path.join(out,'failure.png'),fullPage:true}).catch(()=>{});fs.writeFileSync(path.join(out,'failure.json'),JSON.stringify({error:e.message,calls,errors},null,2));throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
