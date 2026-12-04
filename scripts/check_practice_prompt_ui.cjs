'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.PRACTICE_TEST_URL||'http://127.0.0.1:5046';
assert.equal(new URL(base).hostname,'127.0.0.1');assert(!['5000','5045'].includes(new URL(base).port));
const out=path.resolve('outputs/practice-workspace-20261203/prompt-ui');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1050}}),errors=[],calls={rules:0,grade:0,prompt:0};
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
 page.on('request',r=>{if(r.method()!=='POST')return;for(const [field,tail] of Object.entries({rules:'/standard-requests',grade:'/grade',prompt:'/prompt'}))if(r.url().endsWith(tail))calls[field]++;});
 await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 const action=a=>page.locator(`[data-practice="${a}"]`),idle=()=>page.waitForFunction(()=>!state.busy);
 const record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id')));
 try{
  await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');
  await page.locator('[name=email]').fill('test-practice@example.test');await page.locator('[name=password]').fill('SyntheticPractice123');
  await page.locator('button[type=submit]').click();await page.waitForURL(base+'/practice?single=1');await page.locator('#practice-create').waitFor();
  assert(await page.locator('meta[name=practice-mock]').count());
  await action('example').click();await page.locator('#practice-create [type=submit]').click();await idle();
  await page.locator('#practice-prompt-form').waitFor();
  assert.equal(await page.locator('.practice-existing-standard').getAttribute('open'),null);
  assert.equal(await page.locator('[name=teacher_prompt]').inputValue(),'');
  assert((await page.locator('[name=teacher_prompt]').getAttribute('placeholder')).includes('合理改写'));
  await action('grade').click();await idle();
  await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor({timeout:20000});
  let p=await record();assert.equal(p.projection.execution_state,'succeeded');assert.equal(p.projection.teacher_final_score_cents,null);assert.equal(calls.rules,0);assert.equal(calls.grade,1);assert(p.binding.standard.review_note.includes('未人工'));
  await page.reload();await page.locator('#practice-prompt-form').waitFor();await idle();assert.equal(calls.rules,0);assert.equal(calls.grade,1);
  assert(await page.locator('#practice-verified').isChecked(),'saved verification survives reload');
  const original=p.id,custom='接受同义表达；原句未限定时间，不要求唯一过去时。<img src=x onerror=alert(1)>';
  await page.locator('[name=teacher_prompt]').fill(custom);await page.locator('#practice-prompt-form details > summary').click();await page.locator('#practice-prompt-form [type=submit]').click();await idle();
  p=await record();assert.equal(p.prompt_settings.teacher_prompt,custom);assert.equal(p.binding.standard,null);assert.equal(p.projection.applicability,'stale');assert.equal(p.history.length,1);
  assert.equal(await page.locator('img[src=x]').count(),0);assert.equal(calls.grade,1);assert.equal(calls.rules,0);
  await action('grade').click();await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor({timeout:20000});
  p=await record();assert.equal(p.history.length,2);assert(p.binding.standard.definition.policy.requirements.includes(custom));assert.equal(calls.rules,0);assert.equal(calls.grade,2);
  for(const width of [390,900,1440]){await page.setViewportSize({width,height:1050});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+width);await page.screenshot({path:path.join(out,'prompt-'+width+'.png'),fullPage:true});}
  await action('reuse').filter({hasText:'同题批改'}).click();await idle();
  p=await record();assert.notEqual(p.id,original);assert.equal(p.prompt_settings.teacher_prompt,custom);assert.equal(p.transcript,'');assert.equal(p.history.length,0);assert(p.binding.standard);
  await page.locator('#practice-answer').fill('Although it is very cold, he decides to walk to school.');
  await action('grade').click();await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor({timeout:20000});assert.equal(calls.rules,0);assert.equal(calls.grade,3);
  await page.reload();await page.locator('#practice-prompt-form').waitFor();assert.equal(await page.locator('[name=teacher_prompt]').inputValue(),custom);assert.equal(calls.grade,3);
  assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({status:'passed',mode:'Mock',calls,errors,checks:['blank default prompt','collapsed advanced form','one-click automatic trial attribution','refresh no resend','prompt change stales history','custom prompt in bound rules','HTML escaping','same-question reuse','390/900/1440 layouts']},null,2));
  console.log('PASS: editable/default prompts, automatic trial attribution, existing queue scoring, stale history, reuse and responsive layouts.');
 }catch(e){await page.screenshot({path:path.join(out,'failure.png'),fullPage:true}).catch(()=>{});fs.writeFileSync(path.join(out,'failure.json'),JSON.stringify({error:e.message,errors,calls,url:page.url()},null,2));throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
