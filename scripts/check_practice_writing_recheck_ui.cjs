'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),assert=require('node:assert/strict'),path=require('node:path');
const base=process.env.PRACTICE_TEST_URL||'http://127.0.0.1:5058';
assert.equal(new URL(base).hostname,'127.0.0.1');assert(!['5000','5045'].includes(new URL(base).port));
const c=JSON.parse(fs.readFileSync('tests/fixtures/practice_writing_live_receipt_20261204.json','utf8'));
const out=path.resolve('outputs/practice-workspace-20261203/writing-recheck-ui');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1050}});
 const calls={grade:0,rules:0,recheck:0},errors=[];page.on('pageerror',e=>errors.push(e.message));
 page.on('dialog',d=>d.dismiss());
 page.on('request',r=>{if(r.method()==='POST'){if(r.url().endsWith('/grade'))calls.grade++;if(r.url().endsWith('/standard-requests'))calls.rules++;if(r.url().endsWith('/recheck-writing-result'))calls.recheck++;}});
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 const idle=()=>page.waitForFunction(()=>!state.busy),record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id')));
 try{
  await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');await page.locator('[name=email]').fill('test-practice@example.test');await page.locator('[name=password]').fill('SyntheticPractice123');await page.locator('button[type=submit]').click();await page.waitForURL(base+'/practice?single=1');await page.locator('#practice-create').waitFor();
  assert(await page.locator('meta[name=practice-mock]').count());
  await page.locator('#practice-create [name=kind]').selectOption('essay');await page.locator('#practice-question-fields > summary').click();
  const config=c.question.writing_config;
  for(const [k,v]of Object.entries({points:'25',requirements:config.requirements,key_points:config.key_points.map(p=>p.text).join('\n')}))await page.locator('#practice-create [name='+k+']').fill(v);
  await page.locator('#practice-create [type=submit]').click();await idle();await page.locator('#practice-answer').fill(c.student_answer);
  await page.locator('[data-practice=grade]').click();await idle();await page.waitForFunction(()=>document.querySelector('#practice-result').getAttribute('aria-busy')==='false');
  const failed=await record();assert.equal(failed.projection.execution_state,'failed');assert.equal(failed.history[0].receipts[0].raw_response,c.raw_response);
  assert.deepEqual(calls,{grade:1,rules:1,recheck:0});
  await page.locator('[data-practice=recheck-writing]').click();await idle();const p=await record();
  assert.deepEqual(calls,{grade:1,rules:1,recheck:1});assert.equal(p.projection.execution_state,'succeeded');assert.equal(p.projection.suggested_score_cents,null);
  assert.deepEqual(p.native.ai_result.components,{content:8.2,language:7.2,organization:4.1});assert.equal(p.native.ai_result.evidence_anchor_corrections.length,14);
  assert.equal(p.history[0].state,'failed');assert.equal(p.history[0].receipts[0].raw_response,c.raw_response);assert.equal(p.projection.teacher_final_score_cents,null);
  const text=await page.locator('#practice-result').innerText();assert(text.includes('We were'));assert(text.includes('待教师复核'));assert(text.includes('8.2'));assert.equal(await page.locator('.practice-score').count(),0);
  await page.reload();await page.locator('#practice-answer').waitFor();await idle();assert.deepEqual(calls,{grade:1,rules:1,recheck:1});assert.equal((await record()).projection.suggested_score_cents,null);assert.deepEqual(errors,[]);
  await page.screenshot({path:path.join(out,'local-recheck.png'),fullPage:true});fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({status:'passed',mode:'actual synthetic cached receipt, no live model',calls,corrections:14,components:p.native.ai_result.components,total:null,uncertainty_preserved:true,original_attempt_failed:true,teacher_final:null,errors},null,2));console.log('PASS: writing local receipt recheck, 14 exact anchors, preserved uncertainty/history, zero extra provider requests.');
 }catch(e){await page.screenshot({path:path.join(out,'failure.png'),fullPage:true}).catch(()=>{});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
