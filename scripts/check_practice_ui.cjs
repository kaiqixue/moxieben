'use strict';
// Actual Flask APIs and browser; only provider responses are mocked by practice_server.py.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.PRACTICE_TEST_URL||'http://127.0.0.1:5045';
assert.equal(new URL(base).hostname,'127.0.0.1');assert.notEqual(new URL(base).port,'5000');
const out=path.resolve('outputs/practice-workspace-20261203');
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],records=[];
  page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());
  await page.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
  const action=name=>page.locator(`[data-practice="${name}"]`);
  const idle=()=>page.waitForFunction(()=>!state.busy);
  const apiGet=url=>page.evaluate(url=>api(url),url);
  try{
    await page.goto(base+'/teacher/login');
    await page.locator('[name=email]').fill('test-practice@example.test');
    await page.locator('[name=password]').fill('SyntheticPractice123');
    await page.locator('button[type=submit]').click();await page.waitForURL(base+'/');
    await page.locator('nav a[href="/practice"]').click();await page.locator('#practice-create').waitFor();
    assert(await page.locator('meta[name=practice-mock]').count());
    await page.screenshot({path:path.join(out,'practice-start-1440.png'),fullPage:true});
    for(const kind of ['translation','summary','summary_cloze','essay']){
      if(records.length){await action('new').click();await page.locator('#practice-create:visible').waitFor();}
      await page.locator('#practice-create [name=kind]').selectOption(kind);
      await action('example').click();
      await page.locator('#practice-create [type=submit]').click();
      await page.locator('#practice-standard-form').waitFor({state:'attached'});await idle();
      assert((await page.locator('#practice-answer').inputValue()).length>0,'sample answer is populated');
      const form=page.locator('#practice-standard-form');
      await page.locator('#practice-rules > summary').click();await page.locator('.practice-existing-standard > summary').click();
      for(const field of await form.locator('[data-band]').all())await field.fill('本题自定义课堂试批：准确、完整且有原文依据给满分，部分满足按程度给分，缺失或错误为零；不确定交教师判断。');
      if(kind==='translation'){
        await form.locator('[data-source]').fill('尽管天气很冷，他还是决定步行去学校。');
        await form.locator('[data-description]').fill('完整表达让步、决定及步行去学校，允许合理同义改写。');
        await form.locator('[data-maximum]').fill('5');
      }
      if(kind==='summary_cloze'){
        await form.locator('[data-expected]').fill('worked');
        await form.locator('[data-slot-budget=content]').fill('1');
        await form.locator('[data-slot-budget=language]').fill('1');
        await page.locator('[data-slot-answer=s1]').fill('worked');
      }
      await form.locator('[name=review_note]').fill('合成界面验收操作者核对，不代表真实教师审核评分效度。');
      await form.locator('[name=acknowledged]').check();
      await form.locator('[type=submit]').click();await idle();
      await page.locator('#practice-message').filter({hasText:'已审核发布'}).waitFor();
      await page.locator('#practice-input details').filter({hasText:'仅保存答案'}).locator('summary').click();
      await action('save-text').click();await idle();
      await page.locator('#practice-message').filter({hasText:'核对文字已保存'}).waitFor();
      await action('grade').click();await idle();
      await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor({timeout:20000});
      const id=Number(new URL(page.url()).searchParams.get('id')),record=await apiGet('/api/practice/'+id);
      assert.equal(record.projection.execution_state,'succeeded');assert.equal(record.history.length,1);
      assert.equal(record.projection.teacher_final_score_cents,null);
      records.push({kind,id,score:record.projection.suggested_score_cents});
      assert(await page.locator('[data-evidence] mark').count()>0||kind==='summary_cloze');
      await page.reload();await page.locator('#practice-answer').waitFor();await idle();
      assert.equal((await apiGet('/api/practice/'+id)).history.length,1,'reload must not resend');
    }
    // Image path: upload does not OCR, OCR text never silently becomes verified student text.
    await action('image-mode').click();
    await page.locator('#practice-file').setInputFiles({name:'synthetic-answer.png',mimeType:'image/png',buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAMgAAABQCAIAAADTD63nAAAA50lEQVR4nO3UsREAIAwDMWD/ncMS+U4awNWf78wc2PbWF0FYVDwWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFglhkRAWCWGREBYJYZEQFqfwAce6A53I0QCoAAAAAElFTkSuQmCC','base64')});
    await action('upload').click();await idle();await page.locator('#practice-image-preview img').waitFor();
    let id=records.at(-1).id,p=await apiGet('/api/practice/'+id);assert.equal(p.ocr_state,'not_requested');
    await action('ocr').click();await idle();
    await page.locator('#practice-message').filter({hasText:'已识别'}).waitFor();
    p=await apiGet('/api/practice/'+id);assert.equal(p.ocr_history.length,1);assert(p.ocr_result.text.includes('HEADER'));
    assert.equal(await page.locator('#practice-answer').inputValue(),p.ocr_result.text,'new OCR is offered for editing; saved transcript remains historical until verification');
    assert.equal(await page.locator('#practice-verified').isChecked(),false);
    await page.locator('#practice-answer').fill('I enjoyed our school fair because we worked together to help others. <img src=x onerror=alert(1)>');
    await page.locator('#practice-verified').check();await page.locator('#practice-input details').filter({hasText:'仅保存答案'}).locator('summary').click();await action('save-text').click();await idle();
    p=await apiGet('/api/practice/'+id);assert.equal(p.projection.applicability,'stale');assert.equal(p.projection.suggested_score_cents,null);
    await action('grade').click();await idle();await page.locator('#practice-result > p > strong').filter({hasText:'建议已保存'}).waitFor({timeout:20000});
    assert.equal(await page.locator('img[src=x]').count(),0);
    const compare=page.locator('#practice-comparison');await compare.locator('..').locator('summary').click();
    await compare.locator('[name=score]').fill('20');await compare.locator('[name=reason]').fill('合成教师对照：还可增加活动细节。');
    await compare.locator('[type=submit]').click();await idle();
    assert.equal((await apiGet('/api/practice/'+id)).comparison.score_cents,2000);
    assert.equal((await apiGet('/api/practice/'+id)).projection.teacher_final_score_cents,null);
    for(const width of [390,900,1440,1920]){
      await page.setViewportSize({width,height:1000});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'practice overflow at '+width);
      await page.screenshot({path:path.join(out,'practice-result-'+width+'.png'),fullPage:true});
    }
    // Real photo archive renderer/CSS with synthetic DTOs; no identity or student data requests.
    await page.evaluate(imageUrl=>{
      document.querySelector('#main').innerHTML='<h1>照片档案 · 合成排版验收</h1><div id="batch-match-summary"></div><div id="batch-photo-queue"></div>';
      classUI.data={students:[]};classUI.batchSummary={matched:0,pending:3,processing_photos:0,remaining_students:3,exact:0,inferred:0,duplicate:0,excluded:0};
      classUI.batchPhotos=[1,2,3].map(id=>({id,status:id===3?'error':'identified',url:imageUrl,identified_text:'姓名待核对：合成同学。学号：SYNTHETIC-01。',identity_evidence:{},match_details:{reason:'合成示例：身份信息不足，请对照原图确认。'}}));
      renderBatchPhotos();
    },p.image_url);
    for(const width of [390,900,1440,1920]){
      await page.setViewportSize({width,height:1000});
      assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'photo archive overflow at '+width);
      assert(await page.locator('.identity-evidence-body').first().evaluate(el=>el.getBoundingClientRect().width>200),'OCR text must have a readable full row');
      await page.screenshot({path:path.join(out,'photo-archive-'+width+'.png'),fullPage:true});
    }
    await page.locator('[data-photo-filter=error]').click();assert.equal(await page.locator('[data-batch-photo]').count(),1);
    await page.locator('[data-photo-filter=all]').click();assert.equal(await page.locator('[data-batch-photo]').count(),3);
    assert.deepEqual(errors,[]);assert.equal((await apiGet('/api/tasks')).tasks.length,0);
    fs.writeFileSync(path.join(out,'browser-results.json'),JSON.stringify({status:'passed',mode:'isolated Mock',records,errors,viewports:[390,900,1440,1920],checks:['four actual scoring routes','standard review/binding forms','text and image paths','explicit OCR','Unicode evidence','refresh without resend','input stale preservation','teacher comparison separate','HTML escaping','archive filters/layout']},null,2));
    console.log('PASS: four task types, real API/queue persistence, image/text, evidence, history, separation, responsive archive.');
  }catch(error){await page.screenshot({path:path.join(out,'browser-failure.png'),fullPage:true}).catch(()=>{});fs.writeFileSync(path.join(out,'browser-failure.json'),JSON.stringify({error:error.message,errors,url:page.url()},null,2));throw error;}
  finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
