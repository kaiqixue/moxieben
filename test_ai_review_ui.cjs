// Node stdlib only: reproduce active -> done without a real browser, database or API.
const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const reviewContext=vm.createContext({state:{routeVersion:1,busy:false,draw:false,submission:{visual_suggestions:{}}},
  attentionContext:null,isGrading:()=>false,escapeHTML:String,numberText:String});
const appSource=fs.readFileSync('static/app.js','utf8');
vm.runInContext(appSource.slice(appSource.indexOf('let visualFrame ='),appSource.indexOf('function renderVisualReview()')),reviewContext);
const reviewHTML=vm.runInContext(`visualReviewHTML({question_id:2,uncertain:true,kind:'word'})`,reviewContext);
assert.match(reviewHTML,/aria-label="AI 核对建议"/);
assert.match(reviewHTML,/<details class="visual-retry"[ ]*>/,'retry tools start collapsed');
vm.runInContext(`state.submission.visual_suggestions[2]={status:'readable',transcript:'book',suggested_score:1,max_score:1,can_adopt:true,preview_url:'/photo'};`,reviewContext);
const suggestionHTML=vm.runInContext(`visualReviewHTML({question_id:2,uncertain:true,kind:'word'})`,reviewContext);
assert.match(suggestionHTML,/采纳 AI 建议/);
assert.doesNotMatch(suggestionHTML,/<img/,'do not duplicate the answer image');
vm.runInContext(`state.submission.visual_suggestions[2].error_code='provider';`,reviewContext);
assert.doesNotMatch(vm.runInContext(`visualReviewHTML({question_id:2,uncertain:true,kind:'word'})`,reviewContext),/data-action="visual-adopt"/);
const elements=new Map();
for(const id of ['attention-results','attention-search','attention-kind','attention-order','attention-count','attention-views','ai-review-remaining','identity-review-remaining','batch-job-status'])
  elements.set('#'+id,{value:'',disabled:false,textContent:'',innerHTML:'',insertAdjacentHTML(){}});
const context=vm.createContext({console,URLSearchParams,URL,setTimeout(){return 1;},clearTimeout(){},
  document:{addEventListener(){},activeElement:null,hidden:false},
  location:{pathname:'/assignments/9',search:'?tab=attention'},
  state:{routeVersion:1,busy:false},$:key=>elements.get(key),$$:()=>[],
  escapeHTML:String,numberText:String,updateVisualNumber(){},recognitionFor(){return {};},
  api:async path=>path.endsWith('/attention')?{summary:{attention_count:0,uncertain_questions:0},items:[]}:
    {job:{id:1,state:'done',stage:'ai_review',total:40,completed:40,message:'未调用 AI：裁图过大。',errors:[]}}
});
vm.runInContext(fs.readFileSync('static/classes.js','utf8'),context);
let click;
context.document.addEventListener=(name,handler)=>{if(name==='click')click=handler;};
vm.runInContext(fs.readFileSync('static/workspace.js','utf8'),context);
vm.runInContext(`
  loadBatchPhotos=async()=>{};
  hasListInteraction=()=>false;
  classUI.data={id:9,students:[]};classUI.job={id:1,state:'running',stage:'ai_review'};
`,context);
(async()=>{
  await vm.runInContext('loadAssignmentWorkbench(9)',context);
  assert.equal(elements.get('#ai-review-remaining').disabled,false,'finished job must release button');
  assert.match(elements.get('#batch-job-status').innerHTML,/未调用 AI/,'attention tab must show outcome');
  vm.runInContext(`classUI.job={id:1,state:'running',stage:'ai_review'};Workspace.attention({summary:{attention_count:0,uncertain_questions:0},items:[]})`,context);
  assert.equal(elements.get('#ai-review-remaining').disabled,true);
  assert.match(elements.get('#attention-results').innerHTML,/正在后台/,'processing is not a clean bill of health');
  assert.doesNotMatch(elements.get('#attention-results').innerHTML,/未发现识别异常/);
  console.log('PASS: finished button, visible outcome, processing empty state');
  const views=elements.get('#attention-views'),panel=elements.get('#attention-results');
  assert.match(views.innerHTML,/data-attention-view="parallel"[^>]*disabled/);
  context.Nav={patchURL:p=>context.location.search='?'+p};
  context.document.createElement=()=>({set innerHTML(html){this.content=html;}});
  panel.replaceChildren=html=>panel.innerHTML=html;
  const question=(sid,n)=>({kind:'question',id:`question:${sid}:${n}`,submission_id:sid,question_id:n,
    question_number:n,student_name:'学生'+sid,student_code:'0'+sid,answer:'until',points:1.5,
    transcript:'unti',ai_transcript:'until',ai_suggested_score:1.5,crop_url:`/api/submissions/${sid}/questions/${n}/crop`});
  context.queue={items:[question(1,10),question(1,2),question(2,2),{kind:'ungraded',student_name:'待批学生'}],
    summary:{attention_count:4,uncertain_questions:3,uncertain_submissions:2,ungraded_submissions:1,failed_submissions:0,identity_photos:0}};
  vm.runInContext('classUI.job=null;Workspace.attention(queue)',context);
  assert.match(panel.innerHTML,/attention-list/);
  click({target:{closest:s=>s==='[data-attention-view]'?{dataset:{attentionView:'parallel'}}:null}});
  assert.match(panel.innerHTML,/第 2 题.*until.*2 人待核对[\s\S]*第 10 题/);
  assert.doesNotMatch(panel.innerHTML,/待批学生/);
  assert.match(panel.innerHTML,/判对 · 1.5 分/);
  assert.match(panel.innerHTML,/AI 复读/);
  assert.equal((panel.innerHTML.match(/data-quick-review=/g)||[]).length,9);
  const posts=[];
  context.toast=message=>assert.equal(message,'保存失败');
  context.setButtonBusy=()=>{};
  context.api=async(path,opts)=>{
    posts.push([path,opts]);
    if(posts.length===1)throw Error('保存失败');
    return {recognition:{state:'completed'}};
  };
  const verdict={dataset:{quickReview:'blank'},closest:()=>({dataset:{attentionItem:'question:1:2'}})};
  const save=()=>click({target:{closest:s=>s==='[data-quick-review]'?verdict:null}});
  await save();
  assert.equal(context.queue.summary.attention_count,4);
  await Promise.all([save(),save()]);
  assert.equal(posts.length,2);
  assert.equal(posts[1][0],'/api/submissions/1/reviews/2');
  assert.deepEqual({...posts[1][1].body},{quick_decision:'blank',confirmed:true,confirmed_blank:true,score_override:0});
  assert.doesNotMatch(panel.innerHTML,/question:1:2/);
  assert.match(views.innerHTML,/按题并排快审 · 2 题/);
  assert.equal(context.queue.summary.attention_count,3);
  verdict.dataset.quickReview='incorrect';
  verdict.closest=()=>({dataset:{attentionItem:'question:2:2'}});
  await save();
  assert.equal(posts[2][1].body.score_override,0,'AI full marks must not override teacher choice');
  assert.equal(posts[2][1].body.confirmed_blank,false);
  verdict.dataset.quickReview='correct';
  verdict.closest=()=>({dataset:{attentionItem:'question:1:10'}});
  await save();
  assert.equal(posts[3][1].body.score_override,1.5);
  assert.equal(context.queue.summary.attention_count,1);
  assert.match(views.innerHTML,/data-attention-view="parallel"[^>]*disabled/);
  assert.match(panel.innerHTML,/待批学生/);
  console.log('PASS: grouped quick review, retry, duplicate click, three verdicts and counts');
})().catch(error=>{console.error(error);process.exitCode=1;});
