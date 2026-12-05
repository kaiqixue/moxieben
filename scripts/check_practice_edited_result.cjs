'use strict';
// UI replay only: text-save responses and the next result are local fixtures.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE);
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const home=path.resolve(__dirname,'../..'),base='http://127.0.0.1:54920';
const login=JSON.parse(fs.readFileSync(path.join(home,'../continuity-candidate/synthetic-login.json'),'utf8'));
(async()=>{
  fs.rmSync(path.join(home,'edit-browser-results.json'),{force:true});
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1050}});
  let saved=null,replaySaves=0,blockedWrites=0;const errors=[],checks=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
  await page.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url());
    if(url.origin!==base)return route.abort();
    if(url.pathname==='/api/practice/1/text'&&req.method()==='POST'){
      replaySaves++;const body=req.postDataJSON();
      saved=structuredClone(await (await page.request.get(base+'/api/practice/1')).json());
      saved.transcript=body.transcript;saved.transcript_verified=true;saved.revision++;
      saved.native.current_input_hash='local-replay-replacement-input';
      saved.projection.applicability='stale';saved.projection.suggested_score_cents=null;
      saved.projection.component_scores_cents=null;saved.projection.reason_codes=['input_changed'];
      return route.fulfill({status:200,json:saved});
    }
    if(req.method()!=='GET'&&url.pathname.startsWith('/api/')){blockedWrites++;return route.abort();}
    if(url.pathname==='/api/practice/1'&&saved)return route.fulfill({status:200,json:saved});
    return route.continue();
  });
  async function loaded(){await page.locator('#practice-answer').waitFor();await page.locator('#practice-result[aria-busy=false]').waitFor();}
  async function currentScore(score){assert.match(await page.locator('.practice-score').innerText(),new RegExp('AI 建议 '+score));assert.equal(await page.locator('.practice-radar svg').count(),1);}
  async function noCurrentScore(){assert.equal(await page.locator('.practice-score').count(),0);assert.equal(await page.locator('.practice-radar svg').count(),0);}
  const draftReason='教师未保存的对照理由：先核对原因表达。';
  async function writeComparison(){const form=page.locator('#practice-comparison');await form.locator('..').evaluate(el=>el.open=true);await form.locator('[name=score]').fill('19');await form.locator('[name=reason]').fill(draftReason);}
  async function keptComparison(open=true){const form=page.locator('#practice-comparison');assert.equal(await form.locator('[name=score]').inputValue(),'19');assert.equal(await form.locator('[name=reason]').inputValue(),draftReason);assert.equal(await form.locator('..').evaluate(el=>el.open),open);}
  try{
    await page.goto(base+'/teacher/login?next=/practice%3Fid%3D1');
    await page.locator('[name=email]').fill(login.email);await page.locator('[name=password]').fill(login.password);await page.locator('[type=submit]').click();await page.waitForURL(base+'/practice?id=1');await loaded();
    const dto=await (await page.request.get(base+'/api/practice/1')).json();
    const original=dto.transcript,changed=original.replace('I enjoy it.','I enjoy it because discussing books helps me discover new authors.');assert.notEqual(original,changed);
    await currentScore(22);checks.push('Saved answer has 22/25 and its radar');await writeComparison();
    await page.locator('#practice-answer').fill(changed);await noCurrentScore();
    await keptComparison();assert(await page.locator('#practice-comparison [type=submit]').isDisabled());checks.push('Editing preserves comparison score, reason and open state, without rebinding');
    assert.match(await page.locator('#practice-result').innerText(),/新作答尚未评分/);
    await page.locator('#practice-result').screenshot({path:path.join(home,'edited-result.png')});checks.push('Editing immediately hides old score, radar and old feedback');
    assert(!await page.locator('#practice-result').evaluate((el,feedback)=>el.querySelector('.practice-result')?.textContent===feedback,dto.native.ai_result.overall_feedback||dto.native.ai_result.feedback));
    assert.equal(await page.locator('.practice-steps button').last().getAttribute('class'),'');
    await page.locator('#practice-comparison').locator('..').evaluate(el=>el.open=false);
    await page.locator('#practice-answer').fill(original);await currentScore(22);await keptComparison(false);assert(await page.locator('#practice-comparison [type=submit]').isEnabled());checks.push('Undoing edit restores matching saved result and preserves closed comparison draft');
    await page.locator('#practice-answer').fill('');await noCurrentScore();await page.locator('[data-practice=grade]').click();
    assert.match(await page.locator('#practice-message').innerText(),/输入或上传学生作答/);assert.equal(blockedWrites,0);checks.push('Empty edited answer does not request scoring or show old result');
    await page.locator('#practice-answer').fill(original);await currentScore(22);
    await page.locator('#practice-answer').fill(changed);await noCurrentScore();await page.reload();await loaded();await currentScore(22);assert.equal(await page.locator('#practice-answer').inputValue(),original);checks.push('Refresh discards unsaved draft without rescoring');
    await writeComparison();await page.locator('#practice-answer').fill(changed);
    await page.locator('#practice-input details').filter({has:page.locator('summary', {hasText:'仅保存答案'})}).locator('summary').click();
    await page.locator('[data-practice=save-text]').click();await page.waitForFunction(()=>document.querySelector('#practice-message')?.textContent.includes('已保存'));
    await noCurrentScore();assert.equal(saved.transcript,changed);assert.equal(replaySaves,1);checks.push('Saved replacement stays unscored, old suggestion is not shown as current');
    await keptComparison();assert(await page.locator('#practice-comparison [type=submit]').isDisabled());
    await page.locator('#practice-comparison').evaluate(f=>f.dispatchEvent(new Event('submit',{bubbles:true,cancelable:true})));
    assert.equal(blockedWrites,0);assert.match(await page.locator('#practice-message').innerText(),/对照.*作答/);checks.push('Saved-input change preserves old draft but blocks saving it onto new input');
    await page.reload();await loaded();await noCurrentScore();assert.equal(await page.locator('#practice-answer').inputValue(),changed);checks.push('Reload of saved replacement keeps stale-result state');
    const next=await (await page.request.get(base+'/api/practice/2')).json();
    saved={...saved,transcript:next.transcript,native:next.native,projection:next.projection,history:[...next.history,...dto.history],comparison:{score_cents:1900,reason:draftReason,input_hash:dto.native.current_input_hash}};
    await page.reload();await loaded();await currentScore(25);checks.push('Next persisted result replaces old score and radar');
    const comparison=page.locator('#practice-comparison');await comparison.locator('..').evaluate(el=>el.open=true);
    assert(await comparison.locator('[type=submit]').isDisabled());assert.match(await comparison.innerText(),/修改前的作答/);
    await comparison.locator('[data-practice=new-comparison]').click();assert.equal(await comparison.locator('[name=score]').inputValue(),'');assert.equal(await comparison.locator('[name=reason]').inputValue(),'');assert(await comparison.locator('[type=submit]').isEnabled());assert.equal(blockedWrites,0);checks.push('Explicit new comparison clears old fields and binds new draft without a write');
    await page.reload();await loaded();await currentScore(25);checks.push('Refreshed new result remains visible without a model request');
    await writeComparison();await page.locator('#practice-history [data-practice=open][data-id="2"]').click();await page.waitForURL(base+'/practice?id=2');await page.waitForFunction(()=>document.querySelector('#practice-comparison')?.dataset.practiceId==='2');await loaded();
    assert.notEqual(await page.locator('#practice-comparison [name=reason]').inputValue(),draftReason);checks.push('Switching to another answer does not carry the comparison draft');
    assert.equal(saved.projection.teacher_final_score_cents,dto.projection.teacher_final_score_cents);
    assert.equal(blockedWrites,0);assert.deepEqual(errors,[]);checks.push('Teacher final unchanged; zero provider calls/API writes; no JS errors');
    fs.writeFileSync(path.join(home,'edit-browser-results.json'),JSON.stringify({passed:true,checks,replayed_text_saves:replaySaves,unexpected_api_writes:blockedWrites,real_model_requests:0,errors},null,2));console.log(JSON.stringify({passed:true,checks:checks.length,replaySaves,blockedWrites,errors}));
  }catch(e){await page.screenshot({path:path.join(home,'edit-failure.png'),fullPage:true});throw e;}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
