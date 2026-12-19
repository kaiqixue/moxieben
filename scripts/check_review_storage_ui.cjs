// Synthetic decisions only. Browser storage failure must not invalidate a saved grade.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
(async()=>{
 const root=path.resolve(__dirname,'..'),browser=await chromium.launch({channel:'msedge',headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[],writes=[];
 let subs={},version=0,failSave=false;
 const initial=id=>({id,task_id:1,task_name:'临时存储异常验收',student_code:`00${id}`,is_final:true,status:'confirmed',grading_state:'final',score:0,total_points:1,confirmed_count:0,
  pages:[{id,width:640,height:240,url:'/photo.svg',status:'done',blocks:[]}],reviews:[{question_id:1,number:1,kind:'word',answer:'receive',transcript:'recieve',machine_text:'recieve',score:0,points:1,graded:true,confirmed:false,uncertain:true,matched:false,regions:[],diff:[],auto_result:{transcript:'recieve',uncertain:true}}]});
 const queue=()=>({summary:{uncertain_questions:Object.values(subs).filter(s=>s.reviews[0].uncertain).length},items:Object.values(subs).filter(s=>s.reviews[0].uncertain).map(s=>({id:`question:${s.id}:1`,kind:'question',submission_id:s.id,question_id:1,number:1,reason:'合成异常'}))});
 await page.addInitScript(()=>{
  const original={getItem:Storage.prototype.getItem,setItem:Storage.prototype.setItem,removeItem:Storage.prototype.removeItem};
  for(const name of Object.keys(original))Storage.prototype[name]=function(...args){
   if(window.storageFailure==='all'||window.storageFailure===name)throw new DOMException('Synthetic unavailable browser storage',name==='setItem'?'QuotaExceededError':'SecurityError');
   return original[name].apply(this,args);
  };
 });
 page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url()),p=u.pathname;if(u.hostname!=='storage.test')return route.abort();
  if(req.method()!=='GET')writes.push(p);let data;
  if(/^\/api\/submissions\/\d+$/.test(p))data=subs[Number(p.split('/').pop())];
  else if(p==='/api/tasks/1/attention')data=queue();
  else if(p==='/api/classes')data={classes:[]};
  else if(/^\/api\/submissions\/\d+\/reviews\/1$/.test(p)){
   if(failSave)return route.fulfill({status:503,json:{error:'模拟服务端保存失败'}});
   const id=Number(p.split('/')[3]),s=subs[id];version++;s.score=1;s.reviews[0]={...s.reviews[0],confirmed:true,uncertain:false,teacher_decision:'correct',score:1};
   data={...s,undo:{event_id:version,question_id:1,number:1}};
  }else if(/^\/api\/submissions\/\d+\/reviews\/1\/undo$/.test(p)){
   const id=Number(p.split('/')[3]);subs[id]=initial(id);data=subs[id];
  }else if(p.startsWith('/api/'))return route.fulfill({status:404,json:{error:'Unexpected '+p}});
  else if(p==='/photo.svg')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240"/>'});
  else if(p.startsWith('/static/'))return route.fulfill({path:path.join(root,p),contentType:p.endsWith('.js')?'text/javascript':'text/css'});
  else return route.fulfill({contentType:'text/html',body:require('./render_index.cjs')()});
  return route.fulfill({json:data});
 });
 const settled=()=>page.waitForFunction(()=>!state.busy);
 const setup=async failure=>{
  await page.goto('http://storage.test/classes');await page.locator('#class-list-results').waitFor();
  subs={1:initial(1),2:initial(2)};version=0;writes.length=0;failSave=false;
  await page.evaluate(mode=>{sessionStorage.clear();window.storageFailure=mode},failure);
  await page.evaluate(()=>navigate('/submissions/1?attention=1&queue=task&question=1&filter=uncertain&from=%2Ftasks%2F1'));
  await page.locator('[data-action=quick-correct]').waitFor();
 };
 try{
  for(const failure of ['setItem','all']){
   await setup(failure);await page.locator('[data-action=quick-correct]').click();await page.locator('#toast').filter({hasText:'已保存'}).waitFor();await settled();
   assert.equal(subs[1].score,1);assert.equal(new URL(page.url()).pathname,'/submissions/2','A saved decision still moves to the next anomaly if browser storage is unavailable');
   assert.equal(writes.length,1);assert(await page.locator('#review-undo').isVisible());assert.match(await page.locator('#toast').innerText(),/已保存/);
   await page.evaluate(()=>window.storageFailure='removeItem');await page.locator('[data-action=undo-review]').click();await settled();
   assert.equal(new URL(page.url()).pathname,'/submissions/1');assert.equal(subs[1].score,0);assert(await page.locator('#review-undo').evaluate(el=>el.hidden));await page.locator('#review-undo').waitFor({state:'hidden'});assert.deepEqual(writes,['/api/submissions/1/reviews/1','/api/submissions/1/reviews/1/undo']);
  }
  await setup('all');failSave=true;await page.locator('[data-action=quick-correct]').click();await settled();assert.equal(subs[1].score,0);assert.equal(new URL(page.url()).pathname,'/submissions/1');assert.match(await page.locator('#toast').innerText(),/保存失败/);
  failSave=false;await page.locator('[data-action=quick-correct]').click();await settled();const before=writes.length;await page.locator('[data-action=dismiss-undo]').click();
  assert(await page.locator('#review-undo').evaluate(el=>el.hidden));await page.locator('#review-undo').waitFor({state:'hidden'});assert.equal(writes.length,before,'Dismissing an undo notice does not alter the saved grade');assert.equal(subs[1].score,1);
  await page.evaluate(()=>window.storageFailure=null);await page.reload();await page.locator('.review-card.active').waitFor();assert.equal(subs[1].score,1);
  await page.setViewportSize({width:390,height:844});assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));assert.deepEqual(errors,[]);
  const result={passed:true,storage_set_failure:true,storage_remove_failure:true,saved_decision_continues:true,in_memory_undo:true,server_failure_preserved:true,no_repeated_posts:true,mobile_width:390,page_errors:errors,cloud_calls:0};fs.writeFileSync('outputs/review-storage-verification.json',JSON.stringify(result,null,2));console.log(JSON.stringify(result));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
