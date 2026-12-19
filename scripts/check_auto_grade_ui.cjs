// Fully intercepted synthetic browser data: no server, database, tokens or cloud requests.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
(async () => {
  const root = path.resolve(__dirname,'..');
  const browser = await chromium.launch({channel:'msedge',headless:true});
  const page = await browser.newPage({viewport:{width:1440,height:1000}});
  const calls = [], errors = [], gradeBodies = [];
  page.on('pageerror',e => errors.push(e.message));
  const reviews = [
    {question_id:1,number:1,kind:'word',answer:'receive',transcript:'recieve',machine_text:'recieve',score:0,points:1,matched:false,uncertain:false},
    {question_id:2,number:2,kind:'word',answer:'apple',transcript:'apple',machine_text:'apple',score:1,points:1,matched:true,uncertain:true}
  ].map(q => ({...q,confirmed:false,regions:[],variants:[],diff:[],graded:true,auto_result:{transcript:q.transcript,uncertain:q.uncertain,reason:q.uncertain?'笔迹不清':'明确题号',source:'OCR'}}));
  let sub = {id:1,task_id:1,task_name:'自动批改验收',student_code:'001',question_count:2,total_points:2,score:1,status:'confirmed',is_final:true,grading_state:'final',grading_source:'机器自动批改',machine_graded_count:2,teacher_reviewed_count:0,uncertain_count:1,correct_count:1,wrong_count:1,confirmed_count:0,pages:[{id:1,width:640,height:240,status:'done',blocks:[],url:'/photo.png'}],reviews};
  let runningReads = 0, failGrade = false, failSave = false;
  await page.route('**/*', async route => {
    const req = route.request(), url = new URL(req.url()), p = url.pathname;
    if (url.hostname !== 'auto-grade.test') return route.abort();
    if (p.startsWith('/api/')) {
      calls.push([req.method(),p]);
      let data;
      if (p === '/api/submissions/1' && req.method() === 'GET') {
        if (sub.grading_state === 'running' && ++runningReads > 1) sub = {...sub,grading_state:'final',status:'confirmed',is_final:true};
        data = sub;
      } else if (p.endsWith('/grading-jobs')) {
        gradeBodies.push(req.postDataJSON());
        if (failGrade) return route.fulfill({status:503,json:{error:'验收：识别失败，请重试'}});
        sub = {...sub,grading_state:'final',status:'confirmed',is_final:true}; data = {job:{id:1,state:'done'}};
      } else if (p.match(/\/reviews\/\d+$/)) {
        if (failSave) return route.fulfill({status:503,json:{error:'验收：保存失败'}});
        const id = Number(p.split('/').pop()), body = req.postDataJSON();
        sub.reviews = sub.reviews.map(q => q.question_id === id ? {...q,...body,confirmed:true,teacher_edited:true,uncertain:false,score:body.transcript===q.answer?1:0,matched:body.transcript===q.answer} : q);
        sub = {...sub,score:2,teacher_reviewed_count:1,grading_source:'机器批改／教师改判',correct_count:2,wrong_count:0}; data = sub;
      } else if (p === '/api/submissions/1/pages') data = {id:1};
      else return route.fulfill({status:500,json:{error:'Unexpected API '+p}});
      return route.fulfill({json:data});
    }
    if (p.startsWith('/static/')) return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
    if (p === '/photo.png') return route.fulfill({status:200,contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"><text x="20" y="80">1. recieve 2. apple</text></svg>'});
    const html = require('./render_index.cjs')();
    return route.fulfill({contentType:'text/html',body:html});
  });
  try {
    await page.goto('http://auto-grade.test/submissions/1');
    await page.locator('#review-list .review-card').first().waitFor();
    assert.match(await page.locator('.review-summary-strip').innerText(),/机器自动批改/);
    assert.equal(await page.locator('[data-field=transcript]').count(),0,'Final results should open as an overview');
    assert.equal(calls.filter(([m]) => m === 'POST').length,0,'Reload must not auto grade historical submissions');
    await page.locator('.page-heading .action-menu > summary').first().click();await page.locator('[data-action=reextract-answers]').click();await page.waitForFunction(()=>!state.busy);
    assert.deepEqual(gradeBodies.at(-1),{reextract:true},'Local re-extraction must explicitly prevent OCR calls');
    await page.locator('#review-filter').selectOption('wrong');
    assert.equal(await page.locator('.review-card').count(),1);
    await page.locator('#review-filter').selectOption('uncertain');
    assert.equal(await page.locator('.review-card').count(),1);
    await page.locator('#review-filter').selectOption('all');
    await page.locator('[data-action=focus-question][data-id="1"]').first().click();
    await page.locator('.review-details summary').click();
    const field = page.locator('[data-field=transcript]');
    await field.fill('receive'); await field.press('n'); assert.equal(await field.inputValue(),'receiven'); await field.fill('receive');
    await page.locator('a[data-nav][href="/"]').first().click(); await page.locator('[data-leave=stay]').click();assert.match(page.url(),/submissions\/1$/);
    failSave = true; await page.locator('[data-action=save-review]').click(); await page.waitForFunction(() => !state.busy);
    assert.equal(await field.inputValue(),'receive'); assert.equal(await page.evaluate(() => state.drafts.size),1);
    failSave = false; await page.locator('[data-action=save-review]').click(); await page.waitForFunction(() => !state.busy);
    assert.match(await page.locator('.review-summary-strip').innerText(),/机器批改／教师改判/);
    assert.equal(await page.evaluate(() => state.drafts.size),0);
    sub = {...sub,grading_state:'running',status:'pending',is_final:false};
    const before = calls.length; await page.reload();
    await page.waitForFunction(() => state.submission?.grading_state === 'final',{},{timeout:10000});
    assert(calls.slice(before).every(([m]) => m === 'GET'),'Running refresh polls GET only');
    sub = {...sub,grading_state:'failed',grading_error:'验收：超时',is_final:false,status:'pending'};
    await page.reload(); await page.locator('[data-action=auto-grade]').waitFor();
    failGrade=true; await page.locator('[data-action=auto-grade]').click(); await page.waitForFunction(() => !state.busy);
    assert.equal(sub.reviews[0].transcript,'receive');
    failGrade=false; await page.locator('[data-action=auto-grade]').click(); await page.waitForFunction(() => !state.busy);
    assert.match(await page.locator('.review-summary-strip').innerText(),/最终成绩/);
    await page.locator('[data-action=toggle-evidence]').click();
    await page.locator('#page-upload').setInputFiles({name:'synthetic.png',mimeType:'image/png',buffer:Buffer.from('synthetic')});
    await page.waitForFunction(() => !state.busy);
    assert(calls.some(([m,p])=>m==='POST'&&p==='/api/submissions/1/grading-jobs'),'New upload uses background grading');
    await page.setViewportSize({width:390,height:844});
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1));
    sub = {...sub,grading_state:'idle',is_final:false,status:'pending',machine_graded_count:0,teacher_reviewed_count:0,confirmed_count:0,grading_source:'未批改',score:0,
      reviews:sub.reviews.map(q => ({...q,transcript:'',machine_text:'',auto_result:null,graded:false,confirmed:false,teacher_edited:false,uncertain:false,score:0}))};
    await page.reload(); await page.locator('#review-list .review-card').first().waitFor();
    assert.match(await page.locator('#review-list').innerText(),/待识别/);
    assert.match(await page.locator('[data-review-state]').first().getAttribute('title'),/待识别 \/ 待提取/);
    assert.doesNotMatch(await page.locator('#review-list').innerText(),/机器自动批改 · 答错/);
    await page.locator('#review-filter').selectOption('wrong');assert.equal(await page.locator('.review-card').count(),0,'Ungraded questions must not appear as wrong');
    sub = {...sub,is_final:true,status:'confirmed',grading_state:'final',reviews:sub.reviews.map((q,i)=>({...q,transcript:i===0?'':q.transcript,graded:true,auto_result:{transcript:i===0?'':q.transcript,diagnostic:i===0?'ocr_no_answer':'answer_not_located',reason:i===0?'识别结果未返回作答文字':'未能可靠关联本题'},uncertain:i===0}))};
    await page.reload();await page.locator('.page-heading .action-menu > summary').click();await page.locator('[data-action=repair-recognition]').waitFor();
    assert.match(await page.locator('#review-list').innerText(),/未返回作答文字/);
    await page.locator('[data-action=repair-recognition]').click();await page.waitForFunction(()=>!state.busy);
    assert(gradeBodies.some(body=>body.rerun===true),'Repair must prioritize a fresh cloud OCR pass');
    await page.locator('.page-heading .action-menu > summary').first().click();await page.locator('[data-action=retry-missing]').click();await page.waitForFunction(()=>!state.busy);
    assert.deepEqual(gradeBodies.at(-1),{retry_missing:true},'Missing-answer retry must not rerun all OCR');
    assert.deepEqual(errors,[]);
    console.log('PASS: final overview, wrong/uncertain filters, evidence edit, immediate correction, failure preserves drafts, dirty guard, input keys, read-only refresh/polling, retry, upload grading, mobile layout.');
  } finally {await browser.close()}
})().catch(error => {console.error(error);process.exitCode=1});
