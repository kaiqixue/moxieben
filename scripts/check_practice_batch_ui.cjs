'use strict';
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.PRACTICE_TEST_URL||'http://127.0.0.1:5077';assert.equal(new URL(base).hostname,'127.0.0.1');assert(!['5000','5045'].includes(new URL(base).port));
const out=path.resolve('outputs/practice-workspace-20261203/batch-ui');fs.mkdirSync(out,{recursive:true});
const questions=Array.from({length:5},(_,i)=>`${i+1}. 他喜欢阅读第${i+1}本书。`).join('\n');
const refs=Array.from({length:5},(_,i)=>`${i+1}. He enjoys reading book ${i+1}.`).join('\n');
const answers=Array.from({length:5},(_,i)=>`${i+1}. He likes to read book ${i+1}.`).join('\n');
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true}),context=await browser.newContext({viewport:{width:1440,height:1050}});let page=await context.newPage();const errors=[],counts={grade:0,ocr:0};
 const attach=p=>{p.on('pageerror',e=>errors.push(e.message));p.on('dialog',d=>d.accept());p.on('request',r=>{if(r.method()==='POST'){if(/\/batches\/\d+\/grade$/.test(r.url()))counts.grade++;if(r.url().endsWith('/import-image'))counts.ocr++;}});};attach(page);
 await context.route('**/*',r=>new URL(r.request().url()).origin===base?r.continue():r.abort());
 const action=a=>page.locator('[data-batch='+a+']'),idle=()=>page.waitForFunction(()=>!state.busy),record=()=>page.evaluate(()=>api('/api/practice/batches/'+new URLSearchParams(location.search).get('batch')));
 async function parse(){await action('parse').click();await idle();}
 async function waitDone(){for(let i=0;i<300;i++){const d=await record();if(d.job?.state==='done'&&d.job.completed===d.job.total&&d.results.length===d.job.total){await page.reload();await page.locator('#batch-results .batch-result-row').first().waitFor();return;}await page.waitForTimeout(200);}throw Error('Batch did not complete all frozen units');}
 try{
  await page.goto(base+'/teacher/login?next=/practice');await page.locator('[name=email]').fill('test-practice@example.test');await page.locator('[name=password]').fill('SyntheticPractice123');await page.locator('button[type=submit]').click();await page.waitForURL(base+'/practice');await page.locator('#batch-material').waitFor();
  assert.equal(await page.locator('.batch-source').count(),3);assert(await page.locator('meta[name=practice-mock]').count());
  await page.locator('#batch-material').fill(questions);await page.locator('.batch-reference > summary').first().click();await page.locator('#batch-reference').fill(refs);await parse();
  assert.equal((await record()).rows.length,5);assert.equal((await record()).rows.filter(r=>r.ready).length,0);
  await page.locator('[data-batch=mode][data-mode=answers]').click();await page.locator('#batch-material').fill(answers);await parse();
  let d=await record();assert.equal(d.rows.filter(r=>r.ready).length,5);assert(d.rows[0].question.reference.includes('enjoys'));assert(d.rows[0].student_answer.includes('likes'));
  const url=page.url();await action('grade').click();await idle();assert.equal(counts.grade,1);
  await page.close();page=await context.newPage();attach(page);await page.goto(url);await page.locator('#batch-material').waitFor();await waitDone();
  d=await record();assert.equal(d.job.total,5);assert.equal(d.job.completed,5);assert(d.results.every(x=>x.projection.suggested_score_cents===500&&x.projection.teacher_final_score_cents===null));assert.equal(counts.grade,1);
  await page.screenshot({path:path.join(out,'batch-results.png'),fullPage:true});
  await action('new').click();await page.locator('[data-batch=mode][data-mode=combined]').click();
  const missing=answers.replace('3. He likes to read book 3.','He likes to read book 3.');
  await page.locator('#batch-material').fill('题目\n'+questions+'\n参考答案\n'+refs+'\n学生作答\n'+missing);await parse();d=await record();assert.equal(d.rows.filter(r=>r.ready).length,4);
  await page.locator('[data-batch=filter][data-filter=pending]').click();const candidate=d.answers.find(a=>a.number===null);await page.locator('#batch-answer-choice').selectOption(candidate.answer_id);await action('confirm').click();await idle();assert.equal((await record()).rows.filter(r=>r.ready).length,5);
  await page.screenshot({path:path.join(out,'batch-matching.png'),fullPage:true});
  const groupUrl=page.url();await action('detail').click();await page.locator('#practice-answer').waitFor();assert(page.url().includes('&batch='));await page.reload();await page.locator('#practice-answer').waitFor();
  await page.getByRole('link',{name:'返回整组材料与结果'}).click();await page.locator('#batch-material').waitFor();assert.equal(page.url(),groupUrl);assert.equal((await record()).rows.filter(r=>r.ready).length,5);
  // Changed raw work cannot be graded through an old mapping.
  await page.locator('#batch-material').fill('题目\n1. 他喜欢阅读。');await action('save').click();await idle();assert.equal((await record()).rows.filter(r=>r.ready).length,0);assert(await action('grade').isDisabled());
  // Writing follows the same real HTTP surface and original two-stage engine path.
  await action('new').click();await page.locator('#batch-kind').selectOption('essay');await page.locator('#batch-points').fill('25');
  await page.locator('#batch-material').fill('题目要求：Write an email about a school activity.\n内容要点：Describe the activity\n内容要点：Explain why you enjoyed it');await parse();
  await page.locator('[data-batch=mode][data-mode=answers]').click();await page.locator('#batch-material').fill('Dear Sam, I enjoyed our school fair because we worked together to help others. It taught me teamwork. Best, Alex');await parse();
  await action('grade').click();await idle();await waitDone();assert.equal((await record()).results[0].projection.suggested_score_cents,2500);
  // Image imports use the existing OCR endpoint and explicit verification.
  await action('new').click();await page.locator('#batch-material').fill(questions);await page.locator('.batch-reference > summary').first().click();await page.locator('#batch-reference').fill(refs);await parse();
  await page.locator('[data-batch=mode][data-mode=answers]').click();await page.locator('#batch-material').fill(answers);await parse();await action('image').click();
  const png=require('node:child_process').execFileSync(process.env.PRACTICE_PYTHON||'E:/工作项目/ai批改/.venv/Scripts/python.exe',['-c','import io,sys; from PIL import Image; b=io.BytesIO(); Image.new("RGB",(100,60),"white").save(b,"PNG"); sys.stdout.buffer.write(b.getvalue())']);
  await page.locator('#batch-image').setInputFiles({name:'synthetic.png',mimeType:'image/png',buffer:png});await action('ocr').click();await idle();
  assert.equal(counts.ocr,1);assert.equal(await page.locator('#batch-image-verified').isChecked(),false);await parse();assert.equal((await record()).rows.filter(r=>r.ready).length,0);
  await page.locator('#batch-image-verified').check();await parse();assert.equal((await record()).rows.filter(r=>r.ready).length,5);
  await action('new').click();await page.locator('#batch-material').fill('1. <img src=x onerror="window.injected=true"> 他喜欢阅读。\n参考译文：He enjoys reading.');await parse();assert.equal(await page.locator('#batch-pair-content img').count(),0);assert.equal(await page.evaluate(()=>window.injected),undefined);
  for(const width of [390,900,1440]){await page.setViewportSize({width,height:1050});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'overflow '+width);await page.screenshot({path:path.join(out,'layout-'+width+'.png'),fullPage:true});}
  assert.deepEqual(errors,[]);fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({status:'passed',mode:'Mock only',counts,checks:['three material sources','whole-set references separate from student work','five grades saved through existing queue','background continues after closing page','refresh no regrade','unnumbered answer manually confirmed','changed raw materials block stale pairing','writing prepare then score','image OCR and explicit verification','HTML escaped','responsive layouts'],errors},null,2));console.log('PASS: whole-material pairing, durable five-unit batch, writing, OCR verification and layouts.');
 }catch(e){await page.screenshot({path:path.join(out,'failure.png'),fullPage:true}).catch(()=>{});fs.writeFileSync(path.join(out,'failure.json'),JSON.stringify({error:e.message,url:page.url(),counts,errors},null,2));throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
