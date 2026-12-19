'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.ACCEPT_URL||'http://127.0.0.1:55038',out=path.resolve(__dirname,'../..');
const cases=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../tests/fixtures/public_v2_failed.json'),'utf8'));
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1100}});const results=[],errors=[];let rules=0;
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());await page.route('**/*',r=>{const q=r.request(),u=new URL(q.url());if(u.origin!==base)return r.abort();if(q.method()==='POST'&&u.pathname.endsWith('/standard-requests')){rules++;return r.abort();}return r.continue();});
 const idle=()=>page.waitForFunction(()=>typeof state!=='undefined'&&!state.busy),record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id'))),stats=()=>page.evaluate(()=>fetch('/_qa/stats').then(r=>r.json()));
 try{
  await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');await page.locator('[name=email]').fill('accept@example.test');await page.locator('[name=password]').fill('Synthetic123');await page.locator('[type=submit]').click();await page.waitForURL(base+'/practice?single=1');await idle();
  for(const [mode,index,total,partial] of [['public_5',0,null,true],['public_6',1,500,false],['public_7',2,null,true],['public_8',3,490,false],['public_tail_good',1,500,false],['public_illegal',1,null,false],['public_6',1,500,false]]){
   const c=cases[index],type=index===0?'essay':'translation';await page.goto(base+'/practice?single=1');await idle();await page.locator('#practice-create [name=kind]').selectOption(type);await page.locator('#practice-question-fields > summary').click();await page.locator('#practice-create [name=points]').fill(type==='essay'?'25':'5');await page.locator('#practice-create [name='+(type==='essay'?'requirements':'source_text')+']').fill(type==='essay'?c.question.context:c.question.source_text);await page.locator('#practice-create [type=submit]').click();await idle();
   await page.locator('#practice-answer').fill(c.student_answer);await page.evaluate(m=>api('/_qa/mode',{method:'POST',body:{mode:m}}),mode);const before=await stats();await page.locator('[data-practice=grade]').click();await idle();
   let p;for(let i=0;i<150;i++){p=await record();if(p.history.length&&!['pending','requesting'].includes(p.history[0].state))break;await page.waitForTimeout(100);}
   assert.equal(p.projection.suggested_score_cents,total,JSON.stringify({mode,failure:p.validation_failure}));assert.equal(p.projection.teacher_final_score_cents,null);assert.equal(p.standard_request,null);assert.equal(p.history.length,1);assert.equal((await stats()).model_requests,before.model_requests+1);
   if(partial){assert.equal(p.native.ai_result.partial_result,true);assert.equal(p.native.ai_result.can_adopt,false);assert.equal(await page.locator('.practice-score').count(),0);await page.waitForFunction(()=>document.querySelector('#practice-result > p > strong')?.textContent.includes('部分评价'));
    const section=page.locator('#practice-result .practice-point-scores');await section.waitFor();assert.match(await section.innerText(),index===0?/语言 4.5/:/语法 1/);
    await page.screenshot({path:path.join(out,'partial-'+c.case_id+'.png'),fullPage:true});
   }
   if(mode==='public_illegal')assert.equal(p.history[0].state,'failed');
   await page.reload();await page.locator('#practice-answer').waitFor();await idle();assert.equal((await record()).projection.suggested_score_cents,total);assert.equal((await stats()).model_requests,before.model_requests+1);assert.equal((await stats()).worker_alive,true);
   results.push({mode,case_id:c.case_id,suggested_score_cents:total,partial,mock_calls:1,rubric_calls:0,refresh_calls:0,teacher_final_score_cents:null});
  }
  assert.equal(rules,0);assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'browser-results.json'),JSON.stringify({passed:true,results,page_errors:errors,real_provider_calls:0},null,2));console.log(JSON.stringify({passed:true,cases:results.length,real_provider_calls:0}));
 }catch(e){await page.screenshot({path:path.join(out,'browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
