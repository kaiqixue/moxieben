'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base='http://127.0.0.1:55031',home=path.resolve(__dirname,'../..');
const prefix='Write an email to your friend Tom naming your favourite school activity and stating when the club meets. ';
const answer='Dear Tom, My favourite school activity is our reading club. It meets in the library. Best, Alex';
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1000}});const results=[],errors=[];let rules=0;
  page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());await page.route('**/*',r=>{const q=r.request(),u=new URL(q.url());if(u.origin!==base)return r.abort();if(q.method()==='POST'&&u.pathname.endsWith('/standard-requests')){rules++;return r.abort();}return r.continue();});
  const idle=()=>page.waitForFunction(()=>typeof state!=='undefined'&&!state.busy),stats=()=>page.evaluate(()=>fetch('/_qa/stats').then(r=>r.json())),record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id')));
  try{
    await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');await page.locator('[name=email]').fill('accept@example.test');await page.locator('[name=password]').fill('Synthetic123');await page.locator('[type=submit]').click();await page.waitForURL(base+'/practice?single=1');await idle();
    for(const [suffix,valid] of [['If you like, you can also explain why you enjoy the activity.',true],['You may also mention why you like it.',true],["You don't have to explain why you like it.",true],['Do not include personal contact details.',true],['You can explain why if needed.',false]]){
      await page.goto(base+'/practice?single=1');await idle();await page.locator('#practice-create [name=kind]').selectOption('essay');await page.locator('#practice-question-fields > summary').click();await page.locator('#practice-create [name=points]').fill('25');await page.locator('#practice-create [name=requirements]').fill(prefix+suffix);await page.locator('#practice-create [type=submit]').click();await idle();await page.locator('#practice-answer').fill(answer);
      await page.evaluate(()=>api('/_qa/mode',{method:'POST',body:{mode:'natural_time'}}));const before=await stats();
      await page.locator('[data-practice=grade]').click();await idle();
      if(valid){
        let p;for(let n=0;n<100;n++){p=await record();if(p.history.length&&p.history[0].state==='succeeded')break;await page.waitForTimeout(100);}assert.equal(p.projection.suggested_score_cents,2200,JSON.stringify(p.validation_failure));assert.equal((await stats()).model_requests,before.model_requests+1);assert.equal(p.standard_request,null);assert.equal(p.projection.teacher_final_score_cents,null);
        await page.reload();await page.locator('#practice-answer').waitFor();await idle();assert.equal((await stats()).model_requests,before.model_requests+1);assert.equal((await record()).projection.suggested_score_cents,2200);results.push({suffix,score_cents:2200,model_mock_calls:1,refresh_calls:0});
      }else{
        const notice=page.locator('[data-practice-grade-error]');await notice.waitFor();assert.match(await notice.innerText(),/拆成/);assert.match(await notice.innerText(),/未发送模型/);assert.equal((await stats()).model_requests,before.model_requests);assert.equal((await record()).history.length,0);assert.equal(await page.locator('.practice-score').count(),0);assert.match(await page.locator('#practice-result > p > strong').innerText(),/查看原因/);await page.locator('#practice-result').screenshot({path:path.join(home,'ambiguous-error.png')});results.push({suffix,score_cents:null,model_mock_calls:0,actionable_error:true});
      }
    }
    assert.equal(rules,0);assert.deepEqual(errors,[]);fs.writeFileSync(path.join(home,'browser-results.json'),JSON.stringify({passed:true,results,errors,rules,real_model_calls:0},null,2));console.log(JSON.stringify({passed:true,cases:results.length,real_calls:0,errors}));
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
