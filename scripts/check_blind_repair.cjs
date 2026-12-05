'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.ACCEPT_URL||'http://127.0.0.1:55034',out=path.resolve(__dirname,'../..');
const cases=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../tests/fixtures/blind_v1_selected.json'),'utf8'));
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1100}});let rules=0;const results=[],errors=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());await page.route('**/*',r=>{const q=r.request(),u=new URL(q.url());if(u.origin!==base)return r.abort();if(q.method()==='POST'&&u.pathname.endsWith('/standard-requests')){rules++;return r.abort();}return r.continue();});
 const idle=()=>page.waitForFunction(()=>typeof state!=='undefined'&&!state.busy),record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id'))),stats=()=>page.evaluate(()=>fetch('/_qa/stats').then(r=>r.json()));
 try{
  await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');await page.locator('[name=email]').fill('accept@example.test');await page.locator('[name=password]').fill('Synthetic123');await page.locator('[type=submit]').click();await page.waitForURL(base+'/practice?single=1');await idle();
  let standard=null;
  for(const [mode,index,total] of [['blind_partial',0,2250],['blind_uncertain',1,null],['blind_salutation',1,2400],['blind_full',2,500],['blind_reversal',2,400],['blind_all_wrong',2,200],['blind_grammar',2,480],['blind_both',2,380]]){
   const c=cases[index],translation=index===2;
   if(translation&&standard){await page.locator('#practice-reuse-current').click();await idle();assert.equal((await record()).binding.standard.scoring_standard_id,standard);}
   else{await page.goto(base+'/practice?single=1');await idle();await page.locator('#practice-create [name=kind]').selectOption(translation?'translation':'essay');await page.locator('#practice-question-fields > summary').click();await page.locator('#practice-create [name=points]').fill(translation?'5':'25');await page.locator('#practice-create [name='+(translation?'source_text':'requirements')+']').fill(translation?c.question.source_text:c.question.context);await page.locator('#practice-create [type=submit]').click();await idle();}
   // Missing answer is rejected without a provider call before proceeding normally.
   if(mode==='blind_partial'){const before=await stats();await page.locator('[data-practice=grade]').click();await idle();assert.equal((await stats()).model_requests,before.model_requests);}
   const answer=mode==='blind_full'?'Even though the bus was late, she kept her appointment with her supervisor.':mode==='blind_grammar'?'Even though the bus was late, she did not cancels her appointment with her supervisor.':c.student_answer;
   await page.locator('#practice-answer').fill(answer);await page.evaluate(m=>api('/_qa/mode',{method:'POST',body:{mode:m}}),mode);const before=await stats();await page.locator('[data-practice=grade]').click();await idle();
   let p;for(let i=0;i<150;i++){p=await record();if(p.history.length&&!['pending','requesting'].includes(p.history[0].state))break;await page.waitForTimeout(100);}
   assert.equal(p.projection.suggested_score_cents,total,JSON.stringify({mode,failure:p.validation_failure}));assert.equal(p.projection.teacher_final_score_cents,null);assert.equal(p.standard_request,null);assert.equal(p.history.length,1);assert.equal((await stats()).model_requests,before.model_requests+1);
   await page.reload();await page.locator('#practice-answer').waitFor();await idle();assert.equal((await record()).projection.suggested_score_cents,total);assert.equal((await stats()).model_requests,before.model_requests+1);assert.equal((await stats()).worker_alive,true);
   if(mode==='blind_partial'){assert.doesNotMatch(await page.locator('#practice-result').innerText(),/Room 201/);await page.screenshot({path:path.join(out,'partial-scored.png'),fullPage:true});}
   if(translation&&!standard)standard=p.binding.standard.scoring_standard_id;
   results.push({mode,suggested_score_cents:total,one_mock_request:1,rubric_requests:0,refresh_requests:0,teacher_final_score_cents:null});
  }
  assert.equal(rules,0);assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'browser-results.json'),JSON.stringify({passed:true,results,rules,page_errors:errors,real_provider_calls:0},null,2));console.log(JSON.stringify({passed:true,cases:results.length,real_provider_calls:0}));
 }catch(e){await page.screenshot({path:path.join(out,'browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
