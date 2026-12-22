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
  document:{addEventListener(){},querySelector:key=>elements.get(key),activeElement:null,hidden:false},
  window:{addEventListener(){}},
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
    question_number:n,student_name:'学生'+sid,student_code:'0'+sid,answer:'until',points:1.5,crop_kind:n===10?'page':'large',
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
  assert.match(panel.innerHTML,/<button type="button" class="quick-crop"/);
  assert.match(panel.innerHTML,/区域较大，点击图片放大核对/);
  assert.match(panel.innerHTML,/未定位，显示整页/);
  assert.match(panel.innerHTML,/打开完整答卷 ↗/);
  const css=fs.readFileSync('static/style.css','utf8');
  assert.match(css,/\.quick-grid\{[^}]*420px/);
  assert.match(css,/\.quick-crop img\{[^}]*height:216px/);
  const template=context.document.createElement;
  const img={naturalWidth:800,naturalHeight:200,parentElement:{style:{}},style:{}};
  const dialog={tagName:'DIALOG',dataset:{},children:[],setAttribute(){},append(node){this.children.push(node);},
    showModal(){this.open=true;},close(){this.open=false;this.onclose();},remove(){this.removed=true;}};
  context.document.createElement=tag=>tag==='dialog'?dialog:template();
  context.ResizeObserver=class{observe(){}disconnect(){}};
  elements.set('#assignment-attention',{append(node){assert.equal(node,dialog);}});
  elements.set('.quick-scroll',{clientWidth:600,clientHeight:400});
  elements.set('img',img);
  elements.set('[role="alert"]',{});
  elements.set('[data-tool="page"]',{});
  for(const selector of ['.quick-actions','.quick-paper'])elements.set(selector,{cloneNode:()=>selector});
  const trigger={closest:()=>({dataset:{attentionItem:'question:1:2'}})};
  click({target:{closest:s=>s==='.quick-crop'?trigger:null}});
  assert.equal(dialog.open,true);
  assert.deepEqual(dialog.children,['.quick-actions','.quick-paper']);
  const tool=tool=>dialog.onclick({target:{dataset:{tool},closest:()=>null}});
  img.onload();
  assert.equal(img.style.width,'600px');
  tool('in');
  assert.equal(img.style.width,'900px');
  tool('out');
  tool('turn');
  assert.match(img.style.transform,/rotate\(90deg\)/);
  assert.equal(img.parentElement.style.height,'400px');
  tool('page');
  assert.equal(img.src,'/api/submissions/1/questions/2/crop?full=1');
  tool('page');
  assert.equal(img.src,'/api/submissions/1/questions/2/crop');
  assert.match(context.location.search,/parallel/);
  console.log('PASS: quick card hints, modal controls, full page and rotation');
  const posts=[];
  context.toast=message=>assert.equal(message,'保存失败');
  context.setButtonBusy=()=>{};
  context.api=async(path,opts)=>{
    posts.push([path,opts]);
    if(posts.length===1)throw Error('保存失败');
    return {recognition:{state:'completed'}};
  };
  const verdict={dataset:{quickReview:'blank'},closest:()=>dialog};
  const save=()=>click({target:{closest:s=>s==='[data-quick-review]'?verdict:null}});
  await save();
  assert.equal(dialog.open,true);
  assert.equal(elements.get('[role="alert"]').textContent,'保存失败');
  assert.equal(context.queue.summary.attention_count,4);
  await Promise.all([save(),save()]);
  assert.equal(dialog.removed,true);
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

async function checkVariant(result, expected) {
  const source=appSource.slice(appSource.indexOf("if (action === 'add-variant')"),appSource.indexOf("if (action === 'visual-adopt')"));
  let message;
  await vm.runInNewContext(`(async()=>{${source}})()`, {
    action:'add-variant',id:1,button:{dataset:{variant:'color'}},state:{submission:{identity:{assignment_id:8}}},
    confirm:text=>{assert.match(text,/其他班级/);return true;},busyAction:(_,fn)=>fn(),
    api:(_,options)=>{assert.equal(options.body.assignment_id,8);return {class_count:2,assignment_count:2,unassigned_count:0,...result};},
    toast:text=>{message=text;}
  });
  assert.match(message,/2 个班/);
  assert.match(message,expected);
}
Promise.all([checkVariant({already_exists:true,affected_count:0},/已在可接受答案中/),
  checkVariant({already_exists:false,affected_count:0},/当前无新增改分项/),
  checkVariant({affected_count:3,current_assignment_count:1,other_assignments_count:2},/当前作业 1 份，其他班级作业 2 份/)])
  .catch(error=>{console.error(error);process.exitCode=1;});

(async function checkQuickCreateClassImport() {
  const wbSource=fs.readFileSync('static/workbench.js','utf8');
  const fnSource=wbSource.slice(wbSource.indexOf('function openQuickCreateClass()'),wbSource.indexOf('async function mountCreation'));
  class StubFormData { constructor(){this.fields=[];} append(k,v){this.fields.push([k,v]);} }
  const makeEl=()=>({
    hidden:false,disabled:false,value:'',textContent:'',_html:'',dataset:{},style:{},listeners:{},files:[],checked:false,
    attributes:{},
    set innerHTML(v){this._html=v;},get innerHTML(){return this._html;},
    setAttribute(k,v){this.attributes[k]=v;if(k==='aria-pressed')this.ariaPressed=v;},
    addEventListener(n,fn){(this.listeners[n] ||= []).push(fn);},
    closest(){return null;},
    showModal(){this.open=true;},
    close(){this.open=false;},
    reset(){},
    querySelector(sel){
      if(sel==='#quick-create-class-form')return dlg._form;
      if(sel==='#qcc-status')return dlg._status;
      if(sel==='#qcc-file-box')return dlg._fileBox;
      if(sel==='#qcc-paste-box')return dlg._pasteBox;
      if(sel==='#qcc-sheet-wrap')return dlg._sheetWrap;
      if(sel==='[data-qcc-sample]')return dlg._sampleBtn;
      if(sel==='[type=submit]')return dlg._submitBtn;
      return makeEl();
    },
    querySelectorAll(sel){return sel==='[data-qcc-mode]'?dlg._modeBtns:[];}
  });
  const dlg=makeEl();
  dlg._status=makeEl();dlg._fileBox=makeEl();dlg._pasteBox=makeEl();dlg._sheetWrap=makeEl();dlg._sampleBtn=makeEl();dlg._submitBtn=makeEl();
  dlg._modeBtns=[Object.assign(makeEl(),{dataset:{qccMode:'file'}}),Object.assign(makeEl(),{dataset:{qccMode:'paste'}})];
  dlg._form=Object.assign(makeEl(),{
    elements:{
      name:{value:'高三(5)班'},term:{value:'2026秋'},
      file:{files:[{name:'roster.xlsx',size:512}],addEventListener(){}},
      roster:{value:''},
      sheet_name:Object.assign(makeEl(),{disabled:true,value:''}),
      mapping:{checked:false},code_column:{value:'1'},name_column:{value:'2'},has_header:{value:'auto'}
    }
  });
  const calls=[],toasts=[],mounted=[];
  let createdCount=0,previewPass=false;
  const ctx=vm.createContext({
    FormData:StubFormData,escapeHTML:String,
    $:(s)=>s==='#quick-create-class-dialog'?(ctx._appended?dlg:null):null,
    document:{createElement:()=>dlg,body:{append(el){ctx._appended=el;}}},
    toast:msg=>toasts.push(msg),
    mountCreation:id=>mounted.push(id),
    api:async(url,opts)=>{
      calls.push([url,opts]);
      if(url==='/api/classes'){createdCount++;return {id:88};}
      if(url==='/api/classes/88/import'){
        const commit=opts.body.fields.find(([k])=>k==='commit')[1];
        if(commit==='false'&&!previewPass){
          return {sheet_names:['Sheet1','Sheet2'],sheet_name:'Sheet1',errors:['第 2 行：需要编号、姓名两列'],new_count:0};
        }
        return commit==='false'?{sheet_names:['Sheet1','Sheet2'],sheet_name:'Sheet1',errors:[],new_count:3}:{new_count:3};
      }
      throw new Error('unexpected '+url);
    }
  });
  vm.runInContext(fnSource,ctx);
  ctx.openQuickCreateClass();
  assert.match(dlg._html,/type="file" name="file" accept="\.xlsx,\.csv/);
  await dlg._form.listeners.submit[0]({preventDefault(){}});
  assert.equal(createdCount,1);
  assert.match(dlg._status.textContent,/第 2 行：需要编号、姓名两列/);
  assert.equal(dlg._sheetWrap.hidden,false,'multi-sheet selector must become visible');
  previewPass=true;
  dlg._form.elements.mapping.checked=true;
  await dlg._form.listeners.submit[0]({preventDefault(){}});
  assert.equal(createdCount,1,'retry must reuse pendingClass instead of creating duplicate');
  assert.equal(calls.filter(([u])=>u==='/api/classes/88/import').length,3);
  assert.deepEqual(mounted,['88']);
  assert.match(toasts[0],/导入 3 名学生/);
  console.log('PASS: quick-create class excel/csv preview, retry reuse, and import');
})().catch(error=>{console.error(error);process.exitCode=1;});

// Exercise the actual keyboard handler with a pending queue item, without saving a real grade.
{
  let keydown, dirty=false, modal=false;
  const clicks=[];
  const ctx=vm.createContext({
    document:{addEventListener:(_,fn)=>{keydown=fn;}},
    state:{submission:{id:8},activeQuestion:9},attentionContext:{},attentionLoadError:'',
    attentionQueue:{items:[{submission_id:8,question_id:9}]},
    isGrading:()=>false,hasDirty:()=>dirty,
    $:s=>s.startsWith('dialog')?modal:{closest:()=>true,click:()=>clicks.push(s)}
  });
  const start=appSource.indexOf("document.addEventListener('keydown', event =>");
  vm.runInContext(appSource.slice(start,appSource.indexOf('let drag = null',start)),ctx);
  const press=(key,props={})=>keydown({key,preventDefault(){},target:{closest:()=>false},...props});
  for(const key of ['1','2','3'])press(key);
  assert.deepEqual(clicks.map(x=>x.match(/data-action="([^"]+)"/)[1]),['quick-correct','quick-incorrect','defer-review']);
  press('1',{repeat:true});press('1',{target:{closest:()=>true}});
  dirty=true;press('2');dirty=false;modal=true;press('1');modal=false;
  ctx.state.busy=true;press('1');ctx.state.busy=false;ctx.attentionQueue.items=[];press('2');
  assert.equal(clicks.length,3);
  console.log('PASS: queue shortcuts and blocked edits');
}
{
  const src=fs.readFileSync('static/classes.js','utf8');
  const hint=vm.runInNewContext('('+src.slice(src.indexOf('function identityNameHint('),src.indexOf('function identityDifferenceHTML('))+')');
  assert.ok(hint({name:'林小川',observed_name:'木木小川'}));
  assert.equal(hint({name:'林小川',observed_name:'林小川'}),'');
  assert.equal(hint({name:'林小川',observed_name:'李大川'}),'');
}
