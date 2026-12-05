'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE),fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.ACCEPT_URL||'http://127.0.0.1:55040',out=path.resolve(__dirname,'../..');
const c=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../tests/fixtures/essay_public_v3_selected.json'),'utf8'))[0];
const full="Hi friend,\nI'm happy about the visit too.\nThe concert sounds fun, so count me in.\nClimbing isn't for me because heights frighten me.\nPlease tell me how your family is doing.\nSee you,\nA";
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),page=await browser.newPage({viewport:{width:1440,height:1100}});const results=[],errors=[];let rules=0;
 page.on('pageerror',e=>errors.push(e.message));page.on('dialog',d=>d.accept());await page.route('**/*',r=>{const q=r.request(),u=new URL(q.url());if(u.origin!==base)return r.abort();if(q.method()==='POST'&&u.pathname.endsWith('/standard-requests')){rules++;return r.abort();}return r.continue();});
 const idle=()=>page.waitForFunction(()=>typeof state!=='undefined'&&!state.busy),record=()=>page.evaluate(()=>api('/api/practice/'+new URLSearchParams(location.search).get('id'))),stats=()=>page.evaluate(()=>fetch('/_qa/stats').then(r=>r.json()));
 try{
  await page.goto(base+'/teacher/login?next=/practice%3Fsingle%3D1');await page.locator('[name=email]').fill('accept@example.test');await page.locator('[name=password]').fill('Synthetic123');await page.locator('[type=submit]').click();await page.waitForURL(base+'/practice?single=1');await idle();
  await page.locator('#practice-create [name=kind]').selectOption('essay');await page.locator('#practice-question-fields > summary').click();await page.locator('#practice-create [name=points]').fill('25');await page.locator('#practice-create [name=requirements]').fill(c.question.context);await page.locator('#practice-create [type=submit]').click();await idle();let standard;
  for(const [mode,total] of [['atomic_full',2500],['atomic_missing',2300],['atomic_grammar',2300],['atomic_fragments',2400],['atomic_bad_fragment',null],['atomic_context',2500],['atomic_no_context',2500],['atomic_illegal',null]]){
   if(standard){await page.locator('#practice-reuse-current').click();await idle();assert.equal((await record()).binding.standard.scoring_standard_id,standard);}
   else{const before=await stats();await page.locator('[data-practice=grade]').click();await idle();assert.equal((await stats()).model_requests,before.model_requests);}
   let text=mode==='atomic_missing'?full.replace('Please tell me how your family is doing.','Please write back soon.'):mode==='atomic_grammar'?full.replace('heights frighten','heights frightens'):mode.includes('fragment')?full.replace("Climbing isn't for me because heights frighten me.","I can't join the climb. I'd rather stay on level ground."):full;
   await page.locator('#practice-answer').fill(text);await page.evaluate(m=>api('/_qa/mode',{method:'POST',body:{mode:m}}),mode);const before=await stats();await page.locator('[data-practice=grade]').click();await idle();
   let p;for(let i=0;i<150;i++){p=await record();if(p.history.length&&!['pending','requesting'].includes(p.history[0].state))break;await page.waitForTimeout(100);}
   assert.equal(p.projection.suggested_score_cents,total,JSON.stringify({mode,failure:p.validation_failure}));assert.equal(p.projection.teacher_final_score_cents,null);assert.equal(p.standard_request,null);assert.equal(p.history.length,1);assert.equal((await stats()).model_requests,before.model_requests+1);
   if(!standard){standard=p.binding.standard.scoring_standard_id;assert.equal(p.binding.standard.definition.policy.subcriteria.filter(p=>p.scoring_dimension==='content').length,4);}
   if(mode==='atomic_bad_fragment'){assert.equal(p.native.ai_result.partial_result,true);assert.equal(p.native.ai_result.components.content,null);assert.equal(p.native.ai_result.components.language,10);}
   if(mode==='atomic_illegal')assert.equal(p.history[0].state,'failed');
   await page.reload();await page.locator('#practice-answer').waitFor();await idle();assert.equal((await record()).projection.suggested_score_cents,total);assert.equal((await stats()).model_requests,before.model_requests+1);assert.equal((await stats()).worker_alive,true);
   results.push({mode,suggested_score_cents:total,mock_calls:1,rubric_calls:0,refresh_calls:0,teacher_final_score_cents:null});
  }
  assert.equal(rules,0);assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'browser-results.json'),JSON.stringify({passed:true,results,page_errors:errors,real_provider_calls:0},null,2));console.log(JSON.stringify({passed:true,cases:results.length,real_provider_calls:0}));
 }catch(e){await page.screenshot({path:path.join(out,'browser-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
