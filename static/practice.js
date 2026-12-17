'use strict';
const Practice=(()=>{
  let current=null,poll=null,version=0,pendingAnswer='',waiting=false,jobId=null,pipeline=false,nextPrompt=null;
  const dirty=new Set();
  let gradeError=null,imageBusy=false;
  const labels={translation:'中译英（整句）',summary:'概要写作',essay:'高中英语写作',summary_cloze:'概要填空'};
  const dims={semantic:'语义',completeness:'完整性',grammar:'语法',expression:'概括与表达',content:'内容',language:'语言',organization:'组织'};
  const dimensionLabel=d=>['teacher-translation-percent-v1','teacher-translation-percent-v2'].includes(current?.binding?.standard?.definition?.source_metadata?.source_version)?({semantic:'语义完整性与准确性',grammar:'语法与语言规范性',completeness:'指定词汇运用',expression:'表达地道性与适配性'}[d]||dims[d]||d):(dims[d]||d);
  const key=()=>globalThis.crypto?.randomUUID?.()||`${Date.now()}-${Math.random()}`,money=n=>n==null?'—':numberText(n/100);
  function identifyOrdinaryTask(text){
    if(/(?:英译中|翻译成中文|译成中文|译为中文|翻成中文|translate[\s\S]{0,30}into\s+chinese|选择(?:题|正确|答案)|单项选择|multiple.choice|summary|概要|填空)/i.test(text))return 'unsupported';
    if(/(?:然后|并且|接着|再)\s*(?:写|撰写)[\s\S]{0,35}(?:邮件|作文|演讲稿|发言稿)/.test(text)&&/(?:翻译|中译英|翻成英文)/.test(text))return '';
    const translation=/(?:中译英|译成英文|译为英文|翻成英文|翻译成英文|翻译为英文|翻译下列|翻译下面|^\s*请?翻译\s*[:：]|translate[\s\S]{0,30}into\s+english)/i.test(text);
    if(translation)return 'translation';
    const essay=/\b(?:write|compose|draft)\b[\s\S]{0,180}\b(?:email|e-mail|letter|essay|article|speech|presentation)\b/i.test(text)||/(?:写|撰写|回复|写作)[\s\S]{0,45}(?:邮件|信件|书信|作文|短文|文章|演讲稿|发言稿)/.test(text);
    if(/(?:翻译|中译英|translate\b)/i.test(text)&&essay)return '';
    if(essay)return 'essay';
    return '';
  }
  let createKey=key(),ocrKey=key(),gradeKey=key(),standardKey=key(),reuseKey=key(),questionImageKey=key(),questionImport=null,importQuestions=[];
  const sample={translation:{points:5,source_text:'尽管天气很冷，他还是决定步行去学校。',reference:'Although it was very cold, he decided to walk to school.',requirements:'允许合理同义表达；原句没有明确时间状语，不机械要求唯一时态。',answer:'Despite the cold weather, he chose to go to school on foot.'},
    essay:{points:25,requirements:'Write an email to your friend about a school activity you enjoyed and explain why.',key_points:'介绍活动\n解释喜欢的原因',answer:'Dear Sam, I enjoyed our school fair because we worked together to help others. It taught me the value of teamwork. Best, Alex'},
    summary:{points:10,source_passage:'Students improved their school garden together. They learned that small actions could improve their community. The project also helped them become more confident.',requirements:'Summarize the passage in no more than 60 words.',key_points:'改善学校花园\n通过团队合作完成\n小行动改善社区\n建立自信',answer:'Working together on their school garden, students learned that small actions benefit the community and gained confidence.'},
    summary_cloze:{points:2,source_passage:'Students worked together to improve their school garden.',template:'The students {{s1}} together to improve the garden.',requirements:'Complete the summary. Each blank is scored independently.',answer:'The students worked together to improve the garden.'}};
  const taskKind=()=>current.question.scoring_mode==='translation'?'translation':current.question.kind;
  const storeKey=()=>`practice-prompts-v1:${current.owner_id}:${taskKind()}`;
  function savedPrompts(){try{const s=JSON.parse(localStorage.getItem(storeKey())||'{}');return {previous:typeof s.previous==='string'?s.previous:'',templates:Array.isArray(s.templates)?s.templates.filter(t=>typeof t.name==='string'&&typeof t.text==='string').slice(0,30):[]};}catch{return {previous:'',templates:[]};}}
  function storePrompts(value){try{localStorage.setItem(storeKey(),JSON.stringify(value));}catch{throw Error('浏览器未能保存模板；请检查本机存储权限。当前要求仍可正常用于评分。');}}
  function templateOptions(){return '<option value="">选择常用模板</option>'+savedPrompts().templates.map((t,i)=>`<option value="${i}">${escapeHTML(t.name)}</option>`).join('');}
  function focusArea(selector){const el=$(selector);if(!el)return;for(let p=el.parentElement;p;p=p.parentElement)if(p.tagName==='DETAILS')p.open=true;el.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'center'});el.focus({preventScroll:true});}
  function fields(){return Object.entries({source_text:'中文原题（翻译必填）',source_passage:'原文材料（概要写作必填）',template:'概要填空模板（如 {{s1}}）',requirements:'题目 / 写作要求',reference:'参考译文 / 范文',key_points:'核心内容要点（选填，留空由AI从原文提炼）'}).map(([name,label])=>`<label class="field" data-question-field="${name}">${label}<textarea name="${name}" rows="3" maxlength="4000"></textarea></label>`).join('');}
  function importPanel(){return `<section class="practice-import" aria-label="题目导入"><div class="button-row" role="group" aria-label="题目来源">${[['text','粘贴题目文字'],['image','上传题目图片'],['reuse','复用已有题目'],['manual','手动填写']].map(([mode,label])=>`<button class="btn" type="button" data-practice="import-mode" data-mode="${mode}" aria-pressed="${mode==='text'}">${label}</button>`).join('')}</div><div data-import-panel="text"><label class="field">完整题目材料<textarea id="practice-material" rows="5" maxlength="200000" placeholder="粘贴一道或多道同题型题目；可用“参考译文：”“阅读材料：”“写作要求：”标注。"></textarea></label><button class="btn" type="button" data-practice="parse-material">解析并预览（不调用 AI）</button></div><div data-import-panel="image" hidden><label class="field">题目图片（JPG / PNG，10MB 以内）<input id="practice-question-file" type="file" accept="image/jpeg,image/png"></label><button class="btn" type="button" data-practice="question-ocr">识别题目图片（可能计费）</button><p class="tiny muted">选择文件不会发送；请确认是题图。题干与学生答案同图时，识别后分别核对，不能整张图直接计分。</p><div id="practice-question-image"></div><p id="practice-question-status" role="status" aria-live="polite"></p><label class="field">题图识别文字（可编辑）<textarea id="practice-question-text" rows="6" maxlength="200000"></textarea></label><div class="button-row"><button class="btn" type="button" data-practice="parse-image">按所选题型解析</button><label class="field">或把核对文字填入<select id="practice-import-target">${Object.entries({source_text:'中文原题',source_passage:'原文材料',requirements:'题目 / 写作要求',reference:'参考译文 / 范文',key_points:'内容要点',template:'概要填空模板',student:'学生答案（先暂存）'}).map(([v,l])=>`<option value="${v}">${l}</option>`).join('')}</select></label><button class="btn" type="button" data-practice="apply-image-text">填入所选位置</button></div><details><summary>最近题图识别记录（刷新不重发）</summary><div id="practice-import-history"></div></details></div><div data-import-panel="reuse" hidden><p>选择之前的同一道题，沿用已审核标准，开始一份新答案。原答案、AI 建议和成绩不会复制。</p><div id="practice-reuse-list">正在读取…</div></div><p id="practice-import-message" role="status" aria-live="polite"></p><div id="practice-import-preview"></div></section>`;}
  function emptyInput(){return '<section class="card"><div class="card-content"><h2>2. 学生答案</h2><p>支持粘贴文字或上传答案图片。</p><div class="button-row"><button class="btn" disabled>粘贴答案文字</button><button class="btn" disabled>上传答案图片</button></div><p class="tiny muted">先导入并保存上方题目，随后在这里录入答案。图片会先识别、再由你核对，不会上传后直接计分。</p></div></section>';}
  async function parseMaterial(text){
    const form=$('#practice-create').elements,points=Number(form.points.value);if(!Number.isFinite(points)||points<=0||points>1000||Math.abs(points*100-Math.round(points*100))>1e-7)throw Error('请先填写有效的每题满分（0.01—1000，最多两位小数）。');
    const draft=await api('/api/tasks/import-text',{method:'POST',body:{task_type:form.kind.value,text,default_points:points}});
    if(version!==state.routeVersion)return;importQuestions=draft.questions;
    $('#practice-import-preview').innerHTML=`<p>${importQuestions.length} 道候选题，请选择一题填入后核对。${escapeHTML((draft.warnings||[]).join(' '))}</p>${importQuestions.map((q,i)=>`<article class="practice-import-candidate"><p><strong>题目 ${i+1}</strong> · ${numberText(q.points)} 分</p>${q.source_text?'<p class="practice-result"><strong>中文原题：</strong>'+escapeHTML(q.source_text)+'</p>':''}${q.context&&q.context!==q.source_text?'<p class="practice-result"><strong>题目 / 材料：</strong>'+escapeHTML(q.context)+'</p>':''}${q.translation_requirements?'<p class="practice-result"><strong>批改要求：</strong>'+escapeHTML(q.translation_requirements)+'</p>':''}<p class="practice-result"><strong>参考答案：</strong>${escapeHTML(q.answer||(q.scoring_mode==='translation'?'尚未提供；教师参考译文选填，学生答案在下一步单独填写。':'尚未提供'))}</p><button class="btn" type="button" data-practice="apply-import" data-index="${i}">选用第 ${i+1} 题</button></article>`).join('')}`;
    if(importQuestions.length>1)$('#practice-import-message').textContent='已按题号拆分；上方满分用于没有标分的每一道题，不是整组总分。选用只填入一题，不会开始批改。';
    else $('#practice-import-message').textContent='解析完成，尚未创建题目或评分。';
  }
  function applyImported(q){
    const f=$('#practice-create').elements,c=typeof q.writing_config==='string'?JSON.parse(q.writing_config||'{}'):q.writing_config||{};
    for(const name of ['source_text','source_passage','template','requirements','reference','key_points'])f[name].value='';
    f.points.value=q.points;f.source_text.value=q.source_text||'';f.reference.value=q.answer||'';f.source_passage.value=c.source_passage||'';f.requirements.value=q.translation_requirements||c.requirements||(q.context!==q.source_text?q.context:'')||'';
    if(f.kind.value==='summary_cloze')f.template.value=q.context||'';
    f.key_points.value=(c.key_points||[]).map(k=>typeof k==='string'?k:k.text).join(String.fromCharCode(10));
    pendingAnswer='';$('#practice-question-fields').open=true;dirty.add('practice-create');
    $('#practice-import-message').textContent='已填入下方题目字段。请核对满分、参考答案和内容要点后保存；解析不会编造缺失内容。';
  }
  function showQuestionImport(record){
    questionImport=record;$('#practice-question-text').value=record.text||'';
    $('#practice-question-image').innerHTML=`<a target="_blank" rel="noopener" href="${escapeHTML(record.image_url)}"><img alt="导入题目原图" src="${escapeHTML(record.image_url)}"></a>`;
    $('#practice-question-status').textContent=record.error||({succeeded:'题图已识别，尚未创建题目；请核对并解析或填入字段。',requesting:'请求处理中或尚未收到结果，请先核查，不自动重发。',unknown:'请求结果未知，请先核查。保留原图，明确重试可能重复计费。'})[record.state]||'识别未完成，请核查。';
  }
  async function importHistory(){const r=await api('/api/practice/import-images');if(version!==state.routeVersion)return;$('#practice-import-history').innerHTML=r.imports.map(i=>`<p><button class="btn" type="button" data-practice="open-import" data-id="${i.id}">题图 #${i.id} · ${escapeHTML(({succeeded:'已识别',failed:'失败',unknown:'未知',requesting:'处理中'})[i.state]||i.state)}</button></p>`).join('')||'暂无题图记录。';return r.imports;}
  function kindFields(){
    const form=$('#practice-create');if(!form)return;const kind=form.elements.kind.value,old=form.dataset.kind;
    if(old&&Number(form.elements.points.value)===sample[old].points)form.elements.points.value=sample[kind].points;form.dataset.kind=kind;
    const core={translation:['source_text'],essay:['requirements'],summary:['source_passage','requirements','key_points'],summary_cloze:['source_passage','template','requirements']}[kind];
    const allowed={translation:['source_text','reference','requirements'],essay:['requirements','reference','key_points'],summary:['source_passage','requirements','key_points','reference'],summary_cloze:['source_passage','template','requirements','reference']}[kind];
    const required={translation:['source_text'],essay:['requirements'],summary:['source_passage'],summary_cloze:['template']}[kind];
    for(const el of $$('[data-question-field]',form)){const name=el.dataset.questionField;el.hidden=!allowed.includes(name);form.elements[name].required=required.includes(name);$(core.includes(name)?'#practice-core-fields':'#practice-optional-fields').append(el);}
  }
  function workbenchTabs(active){
    const tabs=[['essay','作文批改','/practice'],['translation','中译英批改','/practice?kind=translation'],['summary','概要写作','/practice?kind=summary'],['batch','综合作业','/practice?view=batch'],['samples','批量样本批改','/practice?view=samples']];
    return '<nav class="practice-modes" aria-label="批改题型">'+tabs.map(([kind,label,url])=>
      '<a data-nav href="'+url+'" data-workbench-kind="'+kind+'"'+(active===kind?' aria-current="page"':'')+'>'+label+'</a>').join('')+'</nav>';
  }
  async function render(){
    const params=new URLSearchParams(location.search);
    if($('meta[name=practice-enabled]')&&!params.has('id')&&(params.has('batch')||params.get('view')==='batch')&&typeof PracticeBatch!=='undefined'){clearTimeout(poll);dirty.clear();current=null;return PracticeBatch.render();}
    clearTimeout(poll);version=state.routeVersion;current=null;createKey=key();reuseKey=key();questionImageKey=key();questionImport=null;importQuestions=[];pendingAnswer='';waiting=false;jobId=null;imageBusy=false;dirty.clear();
    $('#breadcrumb').textContent='工作台 / 单独批改';
    $('#main').innerHTML=`<div class="practice-shell"><header class="practice-header"><div><h1>批改工作台</h1></div><a class="btn" href="/practice?view=batch" data-nav>批量导入</a></header>${workbenchTabs(params.get('kind')||'essay')}<div id="practice-environment"></div><ol class="practice-steps" aria-label="批改步骤"><li><button data-practice="step" data-target="#practice-create"><span>1</span> 准备题目</button></li><li><button data-practice="step" data-target="#practice-answer"><span>2</span> 放入作答</button></li><li><button data-practice="step" data-target="#practice-result"><span>3</span> 查看建议</button></li></ol><div class="practice-grid"><div class="practice-editor"><form id="practice-create" class="card"><div class="card-content form-grid"><h2>1. 准备题目</h2><div class="practice-row"><label class="field">题型<select name="kind"><optgroup label="常用文字批改"><option value="translation">中译英（整句）</option><option value="essay">应用文写作</option></optgroup><optgroup label="其他已有题型，需相应材料"><option value="summary">概要写作</option><option value="summary_cloze">概要填空（逐空）</option></optgroup></select></label><label class="field">满分<input name="points" type="number" min="0.01" max="1000" step="0.01" value="5" required></label></div><div id="practice-core-fields" class="form-grid"></div><details id="practice-question-fields"><summary>参考答案与补充材料（选填）</summary><div id="practice-optional-fields" class="form-grid">${fields()}</div></details><details class="practice-import-more"><summary>从图片、多题文字或已有题目导入</summary>${importPanel()}</details><div class="button-row"><button class="btn primary" type="submit">下一步：录入作答</button><button class="btn" type="button" data-practice="example">填入合成示例</button></div><p class="tiny muted">普通中译英和应用文无需先填评分表。概要与填空请补齐各自材料，不混用评分方式。</p></div></form><section id="practice-input"><p class="practice-next-note">题目准备好后，在这里粘贴作答或上传单题图片。</p></section><section id="practice-standard"></section></div><aside class="practice-review"><section class="card practice-result-card"><div class="card-content"><h2>批改结果</h2><div id="practice-result" tabindex="-1" aria-live="polite"><p class="muted">准备好题目和作答后，这里会显示建议分、具体问题和优先改法。</p></div><p id="practice-message" role="status" aria-live="polite"></p></div></section><div class="practice-continue"><button class="btn" data-practice="reuse" id="practice-reuse-current" hidden>同题批改另一份答案</button></div><details class="practice-recent"><summary>最近试批与继续批改</summary><div id="practice-history" class="practice-history"></div><div class="button-row"><button class="btn" data-practice="new">新题目</button><button class="btn" data-practice="same-kind">同类题继续试批</button></div></details><details class="practice-recent" id="practice-feedback-panel"><summary>我的反馈记录</summary><div id="practice-feedback-list" class="practice-feedback-list"><p class="tiny muted">暂无反馈记录。</p></div></details></aside></div></div>`;
    if(!params.has('id'))$('#practice-create').insertAdjacentHTML('beforebegin',`<form id="practice-text-quick" class="card"><div class="card-content form-grid"><h2>文字一键试批</h2><p>输入一道中译英或应用文题目与学生作答，系统会识别题型。试批不计入正式成绩。</p><label class="field">题目<textarea name="question" rows="3" maxlength="4000" required></textarea></label><label class="field">学生作答<textarea name="answer" rows="5" maxlength="8000" required></textarea></label><label class="field">满分（留空时翻译 5 分、作文 25 分）<input name="points" type="number" min="0.01" max="1000" step="0.01"></label><details><summary>参考答案与补充要求（选填）</summary><label class="field">参考答案<textarea name="reference" rows="3" maxlength="4000"></textarea></label><label class="field">补充批改要求<textarea name="instructions" rows="2" maxlength="2000"></textarea></label></details><button class="btn primary" type="submit">开始批改</button><p id="practice-quick-status" role="status" aria-live="polite"></p></div></form>`);
    if(!params.has('id')){const q=$('#practice-text-quick'),status=$('#practice-quick-status');status.insertAdjacentHTML('beforebegin','<label class="field" id="practice-quick-kind-row" hidden>请选择题型<select name="kind"><option value="">请选择</option><option value="translation">中译英</option><option value="essay">应用文</option></select></label>');const advanced=document.createElement('details');advanced.className='practice-import-more';advanced.innerHTML='<summary>其他题型与手动导入</summary>';$('#practice-create').before(advanced);advanced.append($('#practice-create'));q.elements.question.addEventListener('input',()=>{q.elements.kind.value='';$('#practice-quick-kind-row').hidden=true;status.textContent='';});}
    if(params.has('batch'))$('.practice-header').insertAdjacentHTML('afterend',`<p><a href="/practice?batch=${Number(params.get('batch'))}" data-nav>返回整组材料与结果</a></p>`);
    if(!$('meta[name=practice-enabled]')){$('#practice-environment').innerHTML='<p class="notice">当前环境未启用单独批改，请使用已验证的隔离试批入口。</p>';return;}
    $('#practice-environment').innerHTML=localOcrPreview()?'<p class="practice-demo">隔离试验：本地CPU识别，评分为模拟。仅上传自制单题样例；不发送云端，不自动评分。首次识别启动可能较慢。</p>':$('meta[name=practice-mock]')?'<p class="practice-demo">合成演示：识别与评分均为模拟，不产生API费用，不代表真实批改质量。</p>':'<details class="practice-service"><summary>服务与调用说明</summary><p><span id="practice-service-status">正在读取配置…</span> 识别和评分按需调用，可能计费。<a href="/ai-settings" data-nav>AI服务设置</a> · <a href="/settings" data-nav>图片识别设置</a></p></details>';
    if(!document.querySelector('a.nav-item[href="/settings"]')){
      if($('#practice-service-status'))$('#practice-service-status').parentElement.textContent='图片识别和批改服务由平台统一管理，使用时可能计费。';
    }else if($('#practice-service-status'))Promise.all([api('/api/settings/ai-review'),api('/api/settings')]).then(([ai,ocr])=>{if(version!==state.routeVersion)return;$('#practice-service-status').textContent=`AI${ai.api_key_configured&&ai.base_url&&ai.model?'已配置（'+ai.model+'）':'未配置完整'}；图片识别${ocrConfigured(ocr)?'已配置':'未配置云端服务'}。`;}).catch(()=>{if(version===state.routeVersion)$('#practice-service-status').textContent='暂时无法读取配置，请在服务设置中核对。';});
    const initialKind=params.get('kind')||'essay';
    const quick=$('#practice-text-quick');
    if(quick){
      const selected=initialKind==='translation'?'translation':'essay';
      quick.querySelector('h2').textContent=selected==='essay'?'学生作文':'学生译文';
      quick.querySelector('h2 + p').remove();
      const question=quick.elements.question.closest('label');
      quick.elements.answer.closest('label').after(question);
      quick.elements.kind.value=selected;
      quick.elements.question.addEventListener('input',()=>{quick.elements.kind.value=selected;});
      if(initialKind==='summary'){
        quick.hidden=true;
        $('#practice-create').closest('details').open=true;
        $('#practice-create').elements.kind.value='summary';
        $('#practice-create').elements.points.value=10;
      }
    }
    PracticeEntry.prepare(params);
    const advanced=q=>document.querySelector(q);
    if(advanced('#practice-create')?.closest('details'))advanced('#practice-create').closest('details').open=false;
    kindFields();steps();
    if(!params.has('id'))return history();
    const route=state.routeVersion,id=Number(params.get('id'));
    const source=params.get('from_sample_set');
    const fromSamples=/^[1-9]\d*$/.test(source);
    if(fromSamples){
      $('.practice-shell').classList.add('sample-detail');
      $('.practice-header').innerHTML=`<h1>样本详批</h1><a class="btn" href="/practice?sample_set=${source}" data-nav>返回批量样本</a>`;
    }
    const grid=$('.practice-grid');
    grid.hidden=true;
    grid.insertAdjacentHTML('beforebegin','<p id="practice-loading" role="status">正在加载批改详情…</p>');
    try{
      if(!Number.isSafeInteger(id)||id<1)throw Error('批改记录编号无效。');
      await load(id,true);
      if(route!==state.routeVersion)return;
      if(fromSamples){
        const topic=$('.entry-saved-topic');
        topic.open=true;
        $('.practice-answer-layout').before(topic);
        const reviews=$('.practice-component-details');
        if(reviews)reviews.open=true;
      }
      $('#practice-loading').remove();
      grid.hidden=false;
    }catch(error){
      if(route!==state.routeVersion)return;
      const reason=[403,404].includes(error.status)?'记录不存在或无权查看。':error.message;
      $('#practice-loading').outerHTML=`<p class="notice error" role="alert">无法加载批改详情：${escapeHTML(reason)} <button class="btn" data-action="reload">重新加载</button></p>`;
      return;
    }
    history().catch(()=>{if(route===state.routeVersion)$('#practice-history').textContent='暂时无法读取最近记录。';});
  }
  const feedbackCategoryLabels={score_bias:'评分偏高/偏低',missing_or_copy:'要点遗漏或抄写误判',ocr_error:'图片识别问题',ui_or_feature:'界面或功能建议',other:'其他问题'};
  async function loadFeedbackList(){
    const host=$('#practice-feedback-list');
    if(!host)return;
    try{
      const data=await api('/api/practice/feedback');
      if(version!==state.routeVersion)return;
      const items=data.items||[];
      host.innerHTML=items.length?items.map(f=>`<article class="practice-feedback-item"><p><strong>${escapeHTML(feedbackCategoryLabels[f.category]||f.category)}</strong> · <button type="button" class="btn small" data-practice="open" data-id="${f.practice_id}">打开试卷 #${f.practice_id}</button></p><p>${escapeHTML(f.message)}</p><p class="tiny muted">${f.teacher_score_cents!=null?'教师期望分：'+money(f.teacher_score_cents)+' 分 · ':''}${escapeHTML(dateText(f.created_at))}</p></article>`).join(''):'<p class="tiny muted">暂无反馈记录。</p>';
    }catch{}
  }
  async function history(){const route=state.routeVersion,r=await api('/api/practice');if(route!==state.routeVersion)return;$('#practice-history').innerHTML=r.sessions.map(s=>`<p><button class="btn small" data-practice="open" data-id="${s.id}">${escapeHTML(labels[s.kind]||s.kind)} #${s.id}</button> ${escapeHTML(dateText(s.created_at))}</p>`).join('')||'暂无记录。';$('#practice-reuse-list').innerHTML=r.sessions.map(s=>`<p><button class="btn" type="button" data-practice="reuse" data-id="${s.id}">${escapeHTML(labels[s.kind]||s.kind)} · ${escapeHTML(s.title||s.id)}</button></p>`).join('')||'暂无已有题目，请先导入一道题。';loadFeedbackList();}
  async function load(id,rebuild=false){const route=state.routeVersion,r=await api('/api/practice/'+id);if(route!==state.routeVersion)return;if(jobId){const j=(await api('/api/grading-jobs/'+jobId)).job;if(!['queued','running'].includes(j.state)){waiting=false;jobId=null;message(j.message);}}if(route!==state.routeVersion)return;current=r;
    if(rebuild){if($('#practice-text-quick'))$('#practice-text-quick').hidden=true;for(const tab of $$('[data-workbench-kind]')){if(tab.dataset.workbenchKind===(taskKind()==='summary_cloze'?'summary':taskKind()))tab.setAttribute('aria-current','page');else tab.removeAttribute('aria-current');}gradeError=null;dirty.clear();reuseKey=key();$('#practice-create').hidden=true;$('#practice-reuse-current').hidden=false;historyReplace(id);input();productInput();PracticeEntry.loaded(current);await standard(r.binding);if(route!==state.routeVersion)return;if(pendingAnswer){$('#practice-answer').value=pendingAnswer;pendingAnswer='';dirty.add('practice-input');}}
    if($('#practice-standard-status'))$('#practice-standard-status').textContent=r.binding.standard?'当前 v'+r.binding.standard.version+' · '+r.binding.standard.status:'尚未审核绑定';preparedRules();result();return r;
  }
  function historyReplace(id){const params=new URLSearchParams({id:String(id)}),batch=new URLSearchParams(location.search).get('batch');if(batch&&/^\d+$/.test(batch))params.set('batch',batch);const source=new URLSearchParams(location.search).get('from_sample_set');if(/^[1-9]\d*$/.test(source))params.set('from_sample_set',source);if(new URLSearchParams(location.search).get('kind')==='application')params.set('kind','application');Nav.patchURL(params);}
  function productInput(){
    const host=$('#practice-input');host.dataset.ocrReview=String(Boolean(current.image_id&&!current.transcript_verified));$('#practice-verify-row').hidden=host.dataset.ocrReview!=='true';imageStatus();
  }
  function input(){
    const p=current,q=p.question,c=JSON.parse(q.writing_config||'{}'),kind=taskKind(),directImage=['essay','translation','summary'].includes(kind),imageHref=`/practice?view=image&kind=${encodeURIComponent(kind)}${p.image_id?'&source_practice_id='+p.id:''}`;
    const imageAction=directImage?`<a class="btn" href="${imageHref}" data-nav>${p.image_id?'用这张原图逐题批改':'上传图片直接批改（支持一页多题）'}</a>`:'<button type="button" class="btn" data-practice="image-mode" aria-pressed="'+Boolean(p.image_id)+'">上传图片</button>';
    const legacyImage=directImage?'':`<div id="practice-image-controls" ${p.image_id?'':'hidden'}><label class="field">单题作答图片（JPG / PNG）<input id="practice-file" type="file" accept="image/png,image/jpeg"></label><div class="button-row"><button class="btn" data-practice="upload-ocr">${localOcrPreview()?'上传并本地识别':'上传并识别'}</button><button class="btn" data-practice="ocr" ${p.image_id?'':'hidden'}>重新识别已保存图片</button><details><summary>仅保存原图</summary><button class="btn" data-practice="upload">仅保存原图，不识别</button><pre class="practice-result">${escapeHTML(p.ocr_result.text||p.ocr_result.error||'尚未识别')}</pre></details></div><p class="tiny muted">${localOcrPreview()?'仅本机识别，不上传云端、不自动纠错；请先核对否定、拼写、语法和题号。':'选择文件不会发送。识别可能计费；识别后核对，不会自动评分。'}</p></div>`;
    $('#practice-input').innerHTML=`<section class="card"><div class="card-content form-grid"><h2>${kind==='essay'?'学生作文':'学生作答'}</h2><div id="practice-question-strip" class="practice-question" tabindex="-1"><small>${escapeHTML(labels[kind])} · 满分${numberText(q.points)}分${p.source_import_id?` · <a href="/practice?view=image&image=${p.source_import_id}" data-nav>返回图片批改记录</a>`:''}</small><p><strong>${escapeHTML(q.source_text||c.requirements||q.context||'')}</strong></p>${q.answer?'<details><summary>参考答案</summary><p>'+escapeHTML(q.answer)+'</p></details>':''}</div><div class="practice-answer-modes" role="group" aria-label="作答来源"><button type="button" class="btn" data-practice="text-mode" aria-pressed="${!p.image_id}">粘贴文字</button>${imageAction}</div>${legacyImage}<div id="practice-image-status" role="status" aria-live="polite"></div>${!directImage&&localOcrPreview()&&p.ocr_result.text?`<details id="practice-ocr-original"><summary>查看原始识别文字（手工修改不改变此记录）</summary><pre class="practice-result">${escapeHTML(p.ocr_result.text)}</pre></details>`:''}<div class="practice-answer-layout ${p.image_url?'has-image':''}"><div id="practice-image-preview" ${p.image_url?'':'hidden'}>${p.image_url?`<a target="_blank" rel="noopener" href="${escapeHTML(p.image_url)}"><img src="${escapeHTML(p.image_url)}" alt="本次试批保留的原图"></a><small>点击原图放大</small>`:''}</div><div><label class="field">学生作答<textarea id="practice-answer" maxlength="20000" rows="9" placeholder="粘贴这一题的学生答案；无需姓名或班级。">${escapeHTML(p.transcript||p.ocr_result.text||'')}</textarea></label><section id="practice-annotated-paper" aria-label="原文批注与修改预览" hidden></section><div id="practice-slot-answers"></div><label id="practice-verify-row" class="inline-check"><input id="practice-verified" type="checkbox" ${p.transcript_verified?'checked':''}>我已核对识别文字</label></div></div><div id="practice-supplement"></div><button class="btn primary practice-grade" data-practice="grade">开始批改</button><details class="practice-save-later"><summary>仅保存作答，稍后评分</summary><button class="btn" data-practice="save-text">保存核对文字</button></details><p class="tiny muted">文字评分会自动保存作答。仅给批改建议，不写入正式成绩；刷新不会重新调用。</p></div></section>`;
  }
  const localOcrPreview=()=>Boolean($('meta[name=practice-local-ocr]'));
  const ocrConfigured=c=>Boolean(c.provider==='paddle_cloud'?c.paddle_token_configured:c.provider==='openai_compatible'&&c.api_key_configured&&c.base_url&&c.model);
  function imageStatus(notice=''){
    const el=$('#practice-image-status');if(!el||!current?.image_id)return;
    const state=current.ocr_state,needs=!current.transcript_verified;
    el.className='practice-image-state '+(imageBusy?'is-working':needs?'needs-check':'is-ready');
    el.innerHTML=`<strong>${imageBusy?'正在识别，暂不评分':state==='succeeded'?'请对照原图核对文字':state==='failed'?'识别未完成，原图已保留':state==='unknown'?'识别结果未知，原图已保留':needs?'原图已保存，尚未核对':'本题作答已核对'}</strong><p>${escapeHTML(notice||(state==='unknown'?(localOcrPreview()?'本地识别没有取得结果。可重试或直接粘贴本题文字，不调用云端。':'先核查上次请求；重试可能重复计费。可直接粘贴本题文字。'):needs?'请删除题干和其他题目的答案；核对后勾选确认，再开始评分。':'可以开始评分或修改文字。'))}</p>${!imageBusy&&needs?'<div class="button-row"><button class="btn" type="button" data-practice="fallback-text">改用粘贴文字</button><button class="btn" type="button" data-practice="ocr">重试识别</button><a href="/settings" target="_blank" rel="noopener">检查图片识别设置</a></div>':''}`;
    if(!document.querySelector('a.nav-item[href="/settings"]'))el.querySelector('a[href="/settings"]')?.remove();
    if(localOcrPreview()&&!imageBusy){const weak=!current.ocr_result.text?.trim()||(current.ocr_result.blocks||[]).some(b=>typeof b.confidence==='number'&&b.confidence<.8);el.insertAdjacentHTML('beforeend','<p class="tiny">'+(weak?'文字可能不清晰或尚未识别；请换清晰裁图，或改用文字。':'本地识别可能漏词、混入页码或认错字。')+' 请对照原图核对，不要将学生原本的语法错误自动改正。</p>');}
    $('#practice-image-controls')?.setAttribute('aria-busy',String(imageBusy));$('#practice-answer').readOnly=imageBusy;const primary=$('.practice-grade');if(primary)primary.disabled=imageBusy||waiting||pipeline;
  }
  async function uploadImage(){
    const file=$('#practice-file').files[0];if(!file)throw Error('请选择单题JPG或PNG图片');
    if(dirty.has('practice-input')&&$('#practice-answer').value.trim()&&!confirm('有未保存的文字。上传新图片会替换当前录入区域，继续吗？'))return false;
    const body=new FormData();body.append('image',file);await api('/api/practice/'+current.id+'/image',{method:'POST',body});ocrKey=key();await load(current.id,true);message('原图已保存，尚未评分。');return true;
  }
  async function recognizeImage(){
    if(!current.image_id)throw Error('请先上传图片');const config=document.querySelector('a.nav-item[href="/settings"]')?await api('/api/settings'):null;
    if(config&&!localOcrPreview()&&!ocrConfigured(config)){imageStatus('云端图片识别尚未配置。原图已保存；可以打开图片识别设置后重试，或直接粘贴这一题的文字。');message('图片识别未配置，尚未识别或评分；可改用文字。');focusArea('#practice-answer');return;}
    const unknown=current.ocr_state==='unknown';if(!confirm(localOcrPreview()?'仅在本机CPU识别这张裁好的单题答案图，不上传云端；不会纠正语法或自动评分。首次启动可能较慢，识别后请核对。继续吗？':unknown?'上次识别结果未知。已核查且确认可能重复计费，仍要重试吗？':'将发送这张图片到图片识别服务，可能计费；识别后还需核对，不会自动评分。继续吗？'))return;
    if(['unknown','failed','succeeded'].includes(current.ocr_state))ocrKey=key();imageBusy=true;imageStatus();message('正在识别图片，不会自动评分…');
    try{const r=await api('/api/practice/'+current.id+'/ocr',{method:'POST',body:{request_key:ocrKey,image_id:current.image_id,acknowledge_possible_recharge:unknown}});imageBusy=false;await load(current.id,true);if(r.ocr_state==='succeeded'){$('#practice-answer').value=r.ocr_result.text;dirty.add('practice-input');result();focusArea('#practice-answer');}message(r.ocr_state==='succeeded'?'识别文字已就绪。请对照原图核对这一题，再勾选确认。':localOcrPreview()?'本地识别未完成，原图已保留。可重新识别或改用文字，不调用云端。':r.ocr_result?.error||'识别未完成，原图保留，可改用文字。');}
    finally{imageBusy=false;imageStatus();}
  }
  async function standard(binding){const slotDraft=Object.fromEntries($$('[data-slot-answer]').map(el=>[el.dataset.slotAnswer,el.value]));binding??=await api('/api/questions/'+current.question_id+'/scoring-standard');if(version!==state.routeVersion)return;current.binding=binding;
    const def=binding.standard?.definition||binding.draft;const kind=current.question.scoring_mode==='translation'?'translation':current.question.kind;
    $('#practice-standard').innerHTML=`<section class="card"><form id="practice-standard-form" class="card-content practice-standard"><h2>精确评分细则</h2><p>仅作为教师自定义课堂试批标准，不代表上海官方档位。<span id="practice-standard-status">${binding.standard?'当前 v'+binding.standard.version+' · '+escapeHTML(binding.standard.status):'尚未审核绑定'}</span></p><div class="table-wrap"><table><thead><tr><th>维度</th><th>预算（分）</th><th>具体给分表现（可编辑）</th></tr></thead><tbody>${Object.entries(def.dimensions).map(([d,n])=>`<tr data-dimension="${d}"><td>${dimensionLabel(d)}</td><td><input data-budget type="number" min="0" step="0.01" value="${n/100}" aria-label="${dims[d]}预算"></td><td><textarea data-band rows="3" required placeholder="填写从零分到满分的具体表现。">${escapeHTML(binding.standard?def.score_bands[d].map(b=>b.description).join('\n'):'')}</textarea></td></tr>`).join('')}</tbody></table></div>${kind==='translation'?'<p>逐项填写中文来源片段、说明及预算；同一根因不能重复扣分。每项提供满分、半分、零分三个允许分值；无法判断交教师复核。</p><div id="practice-criteria"></div><button class="btn" type="button" data-practice="criterion">添加评分单元</button>':''}${kind==='summary_cloze'?'<p>模板中的每个 {{slot_id}} 对应一行。填写参考答案、内容/语言预算及各自允许的部分分。</p><div id="practice-slots"></div>':''}<label class="field">审核记录<textarea name="review_note" rows="2" required placeholder="说明本题给分依据、争议处理与审核意见"></textarea></label><label class="inline-check"><input name="acknowledged" type="checkbox" required>我已审核预算、档位和要点，用于本次教师自定义试批</label><button class="btn" type="submit">发布并绑定本次标准</button></form></section>`;
    if(kind==='translation'){
      for(const c of binding.standard?def.policy.criteria:[])criterion(c);
      if(!binding.standard)criterion();
    }
    if(kind==='summary_cloze'){
      const template=current.question.context,matches=[...template.matchAll(/\{\{([A-Za-z][A-Za-z0-9_-]*)\}\}/g)];
      $('#practice-slots').innerHTML=matches.map(m=>`<fieldset data-slot="${m[1]}"><legend>${m[1]}</legend><label class="field">参考答案<input data-expected required></label>${['content','language','partial_content','partial_language'].map(d=>`<label class="field">${{content:'内容预算',language:'语言预算',partial_content:'内容部分分',partial_language:'语言部分分'}[d]}<input data-slot-budget="${d}" type="number" value="0" min="0" step="0.01"></label>`).join('')}</fieldset>`).join('');
      $('#practice-slot-answers').innerHTML=matches.map(m=>`<label class="field">空 ${m[1]} 的学生作答（空白留空）<input data-slot-answer="${m[1]}"></label>`).join('');
      for(const s of def.policy.slots||[]){const el=$(`[data-slot="${s.slot_id}"]`);if(!el)continue;$('[data-expected]',el).value=s.expected_answer;for(const field of $$('[data-slot-budget]',el))field.value=s[field.dataset.slotBudget+'_cents']/100;}
      for(const el of $$('[data-slot-answer]'))el.value=slotDraft[el.dataset.slotAnswer]??current.native.score_v2_input?.slot_answers?.[el.dataset.slotAnswer]??'';
    }
    const form=$('#practice-standard-form'),card=form.parentElement,outer=document.createElement('details');outer.id='practice-rules';outer.className='practice-rules';outer.innerHTML='<summary>查看/调整评分细则</summary><div class="card-content"><label class="field">自然语言微调细则<textarea id="practice-adjustment" rows="2" maxlength="2000" placeholder="例如：重点检查语义反转，同一根因不要重复扣分"></textarea></label><button type="button" class="btn" data-practice="adjust-rules">重新生成并重算</button><div id="practice-prepared-rules"></div></div>';
    outer.querySelector('summary').textContent='进阶：查看或调整评分细则';
    const precise=document.createElement('details');precise.className='practice-existing-standard';precise.innerHTML='<summary>精确分值编辑</summary>';precise.append(form);outer.append(precise);card.append(outer);
    const settings=current.prompt_settings;
    if(kind==='translation')$('.card-content',outer).insertAdjacentHTML('afterbegin',current.natural_scoring?'<label class="field">评分方式<select id="practice-standard-mode"><option value="direct" selected>普通直接评分（一次请求）</option><option value="generated">高级逐点评分（另行准备细则）</option></select></label><p class="tiny muted">普通评分结合原题、作答和补充要求直接给建议；参考译文选填。</p>':'<label class="field">试批方式<select id="practice-standard-mode"><option value="generated" selected>按本题考点评分（默认，细则自动准备）</option><option value="quick">旧版整句粗评（仅兼容历史试批）</option></select></label><p class="tiny muted">默认自动准备并复用本题细则，按独立考点给分；仅生成课堂建议，不冒充官方档位。旧版粗评仅供历史兼容。</p>');
    $('#practice-supplement').innerHTML=`<form id="practice-prompt-form" class="form-grid"><label class="field">补充批改要求（选填）<textarea name="teacher_prompt" maxlength="6000" rows="2" placeholder="留空按通用课堂标准批改，例如：接受合理改写，重点检查语义。">${escapeHTML(settings.teacher_prompt)}</textarea></label><details class="practice-prompt-more"><summary>复用要求与常用模板</summary><div class="practice-template-bar"><button class="btn small" type="button" data-practice="previous-prompt">复用上一题要求</button><label class="sr-only" for="practice-template">选择常用模板</label><select id="practice-template">${templateOptions()}</select><button class="btn small" type="button" data-practice="save-template">保存为常用模板</button></div></details><details><summary>查看系统默认规则</summary><p class="practice-result">${escapeHTML(settings.default_prompt)}</p><div class="button-row"><button class="btn small" type="button" data-practice="default-prompt">填入后编辑</button><button class="btn small" type="submit">仅保存要求（不调用 AI）</button></div><p class="tiny muted">常用要求保存在当前浏览器，按题型自动记忆，方便下次批改复用。</p></details></form>`;
    preparedRules();
  }
  function preparedRules(){const host=$('#practice-prepared-rules');if(!host)return;const r=current.standard_request;
    if(current.binding.standard){const s=current.binding.standard;host.innerHTML=`<p>${s.definition.source_metadata.source_version==='practice-translation-quick-v1'?'已使用版本化课堂快捷粗评规则，未人工逐项审核。':s.review_note?.includes('未人工')?'已使用自动生成的试批细则，尚未人工逐项审核。':'已使用本题教师配置标准。'}同题换答案继续沿用。</p><div class="practice-dimensions">${Object.entries(s.definition.dimensions).map(([d,n])=>`<span>${escapeHTML(dimensionLabel(d))} ${money(n)} 分</span>`).join('')}</div>`;return;}
    if(!r){host.innerHTML=taskKind()==='translation'?'<p>默认直接按课堂快捷规则试批，不先调用 AI 生成细则；高级方式可生成本题细则。</p>':'<p>点击开始评分后自动生成并使用本题试批细则，无需填写详细评分表。</p>';return;}
    const states={pending:'细则等待处理',requesting:'细则生成中',unknown:'细则请求结果未知，请先核查；不会自动重发',failed:'细则生成或校验失败，未发布',needs_review:'模型返回的候选细则需要核查，请查看具体原因'};
    if(r.stale){host.innerHTML='<p>提示词或题目已变化，上次细则不可使用；请重新生成。</p>';return;}
    if(r.state==='succeeded'){const def=r.definition;host.innerHTML=`<p>${escapeHTML(r.summary)}</p><p>${Object.entries(def.dimensions).map(([d,n])=>`${escapeHTML(dimensionLabel(d))} ${money(n)} 分`).join(' · ')}；满分 ${money(def.total_score_cents)} 分</p><ul>${(def.policy.criteria||[]).map(c=>`<li>${escapeHTML(c.description)}（${money(c.max_points_cents)} 分）</li>`).join('')}</ul><p>细则已生成，点击开始评分后自动使用，仅生成建议。</p>`;return;}
    host.innerHTML=`<p>${escapeHTML(states[r.state]||r.state)}${r.job?' · '+r.job.completed+'/'+r.job.total:''}</p>${(r.conflicts||[]).map(c=>'<p>'+escapeHTML(c)+'</p>').join('')}${r.job&&['interrupted','failed'].includes(r.job.state)?'<button class="btn" data-practice="resume-rules">继续读取 / 恢复原细则任务</button>':''}`;
  }
  async function savePrompt(){const form=$('#practice-prompt-form');if(!form)return;const value=form.elements.teacher_prompt.value;if(value===current.prompt_settings.teacher_prompt){dirty.delete('practice-prompt-form');return;}current=await api('/api/practice/'+current.id+'/prompt',{method:'POST',body:{teacher_prompt:value,revision:current.revision}});dirty.delete('practice-prompt-form');standardKey=key();await standard();result();}
  async function saveAnswer(){const el=$('#practice-answer'),verify=$('#practice-verified');
    if(!el.value.trim()&&taskKind()!=='summary_cloze')throw Error('请先输入或上传学生作答。');
    if($('#practice-input').dataset.ocrReview==='true'&&taskKind()==='translation'){const numbers=[...el.value.matchAll(/^\s*(\d+)[.．、)]\s*\S/gm)].map(m=>m[1]),expected=current.question.source_text.match(/^\s*(?:第\s*(\d+)\s*题|(\d+)[.．、)])/);if(new Set(numbers).size>1)throw Error('识别文字包含多个题号。请只保留本题作答，整组材料请在整组入口核对。');if(expected&&numbers.length&&numbers[0]!==String(expected[1]||expected[2]))throw Error('识别作答的题号与当前题目不一致，请核对后只保留本题答案。');}
    if($('#practice-input').dataset.ocrReview==='true'&&!verify.checked){focusArea('#practice-verified');throw Error('请先核对识别出的学生作答，再勾选确认。');}
    const slots=Object.fromEntries($$('[data-slot-answer]').map(el=>[el.dataset.slotAnswer,el.value]));
    if(!current.transcript_verified||dirty.has('practice-input')||el.value!==current.transcript||taskKind()==='summary_cloze'){current=await api('/api/practice/'+current.id+'/text',{method:'POST',body:{transcript:el.value,verified:true,revision:current.revision,slot_answers:slots}});dirty.delete('practice-input');verify.checked=true;$('#practice-verify-row').hidden=true;$('#practice-input').dataset.ocrReview='false';}
  }
  function phase(text){PracticeEntry.grading(pipeline);message(text);for(const el of $$('#practice-input input,#practice-input textarea,#practice-input select'))el.disabled=pipeline;$('#practice-result').setAttribute('aria-busy',String(pipeline));const btn=$('.practice-grade');if(btn){btn.disabled=pipeline;btn.textContent=pipeline?text:current?.history.length?'重新评分':'开始批改';}steps();}
  async function waitRules(id,route){const began=Date.now();while(true){if(route!==state.routeVersion)throw Error('已离开试批页面，结果会保留；回来后点击继续。');current=await api('/api/practice/'+id);preparedRules();const r=current.standard_request;if(r&&!['pending','requesting'].includes(r.state))return r;if(r?.job&&!['queued','running'].includes(r.job.state))throw Error('细则任务已中断，请点击开始评分恢复原任务。');phase('正在准备本题细则，已等待 '+Math.floor((Date.now()-began)/1000)+' 秒；同题后续会复用…');await new Promise(resolve=>setTimeout(resolve,700));}}
  function ordinaryEssay(){return taskKind()==='essay'&&!JSON.parse(current.question.writing_config||'{}').source_passage;}
  async function grade(){if(pipeline)return;if(dirty.has('practice-standard-form'))throw Error('精确评分表有未保存修改，请先保存或刷新恢复。');pipeline=true;gradeError=null;clearTimeout(poll);const id=current.id,route=state.routeVersion,standardMode=current.natural_scoring?($('#practice-standard-mode')?.value||'direct'):ordinaryEssay()?'quick':($('#practice-standard-mode')?.value||'generated');let failure='';
    try{phase('正在确认作答…');await saveAnswer();await savePrompt();try{storePrompts({...savedPrompts(),previous:current.prompt_settings.teacher_prompt});}catch{}
      if(standardMode!=='direct'&&(!current.binding.standard||(taskKind()==='translation'&&standardMode==='generated'&&['practice-translation-quick-v1','practice-direct-classroom-v1'].includes(current.binding.standard.definition.source_metadata?.source_version)))){let r=current.standard_request;
        if(!ordinaryEssay()&&r?.state==='needs_review'&&!r.stale){focusArea('#practice-adjustment');throw Error('上次模型返回的候选细则需要核查，尚未评分。请先查看并调整要求，不会重复发送同一准备请求。');}
        if(!ordinaryEssay()&&r?.state==='failed'&&r.error_code==='invalid_generated_rules'&&!r.stale){phase('正在本地检查已保存回复，不重复调用模型…');current=await api('/api/practice/'+id+'/recheck-standard',{method:'POST',body:{request_id:r.id,revision:current.revision}});r=current.standard_request;}
        if(!ordinaryEssay()&&(taskKind()!=='translation'||standardMode==='generated'||r&&!r.stale)){
        phase('正在生成本题细则…');
        if(r&&['pending','requesting'].includes(r.state)&&['interrupted','failed'].includes(r.job?.state))await api('/api/grading-jobs/'+r.job.id+'/resume',{method:'POST',body:{}});
        if(!r||r.stale||!['pending','requesting','succeeded'].includes(r.state)){const body={request_key:standardKey,revision:current.revision};if(r?.state==='needs_review'&&r.stale&&!confirm('本题评分要求已更新，将重新生成评分细则，是否继续？'))return;if(r&&['unknown','failed'].includes(r.state)){if(!confirm('上次细则请求失败或结果未知，请先核查。明确重试可能重复计费，继续吗？'))return;Object.assign(body,{retry_of:r.id,acknowledge_possible_recharge:true});}await api('/api/practice/'+id+'/standard-requests',{method:'POST',body});standardKey=key();}
        r=await waitRules(id,route);if(r.stale||r.state!=='succeeded'){focusArea('#practice-adjustment');throw Error(r.state==='needs_review'?'模型返回的候选规则需要核查，请展开细则查看具体原因；不代表教师一定填错了要求。':r.state==='unknown'?'细则请求结果未知，未自动重发；请核查后再点评分。':'细则未通过校验，回复已保留；请核查后再决定是否重新请求。');}
        phase('正在应用本题细则…');current=await api('/api/practice/'+id+'/accept-standard',{method:'POST',body:{request_id:r.id,revision:current.revision,acknowledged:true,authorization_mode:'automatic_trial'}});
        const slots=Object.fromEntries($$('[data-slot-answer]').map(el=>[el.dataset.slotAnswer,el.value]));await standard();for(const el of $$('[data-slot-answer]'))el.value=slots[el.dataset.slotAnswer]||'';if(taskKind()==='summary_cloze')await saveAnswer();
        }
      }
      if(route!==state.routeVersion)return;phase('正在批改学生作答…');const p=current.projection||{},body={request_key:gradeKey,mode:'regrade_unconfirmed',standard_mode:standardMode};
      if(p.execution_state==='requesting'){await load(id);return;}
      if(p.execution_state==='unknown'){if(!confirm('上次评分结果未知，请核查后重试，可能重复计费。继续吗？'))return;Object.assign(body,{mode:'retry_unknown',retry_of_attempt_id:p.attempt_id,expected_input_hash:current.native.current_input_hash||p.input_hash,acknowledge_possible_recharge:true});}else if(p.execution_state==='failed'){if(!confirm((current.validation_failure?.message||'上次评分未取得有效结果，回复已保留。')+' 重新请求可能计费，确认重试吗？'))return;body.mode='retry_failed';}else if(current.native.ai_result?.review_reason&&!confirm(current.native.ai_result.review_reason+' 新请求可能计费，已核查仍要重评吗？'))return;
      const started=await api('/api/practice/'+id+'/grade',{method:'POST',body});jobId=started.job.id;gradeKey=key();await load(id);
    }catch(e){failure=e.message;gradeError={id,message:e.message};throw e;}finally{pipeline=false;phase(failure||(waiting?'正在批改中，请稍候…':''));result();}
  }
  function answerEdited(){const field=$('#practice-answer'),text=value=>String(value||'').replace(/\r\n?/g,'\n');return Boolean(current&&field&&text(field.value)!==text(current.transcript));}
  function steps(){const edited=answerEdited(),done=[Boolean(current),Boolean(current?.transcript_verified)&&!edited,Boolean(current?.projection?.suggested_score_cents!=null&&current.projection.applicability==='valid')&&!edited],active=!current?0:edited?1:waiting||current.history.length?2:1;for(const [i,el]of $$('.practice-steps button').entries()){el.classList.toggle('is-done',done[i]);el.setAttribute('aria-current',active===i?'step':'false');el.querySelector('span').textContent=done[i]?'✓':String(i+1);if(i===0)el.dataset.target=current?'#practice-question-strip':'#practice-create';}}

  function guidance(){const p=current,codes=p.projection?.reason_codes||[];let text,action='focus-answer',button='输入学生答案';
    if(gradeError?.id===p.id){const imageLink=p.image_id&&['essay','translation'].includes(taskKind())?'<a class="btn" href="/practice?view=image&kind='+encodeURIComponent(taskKind())+'&source_practice_id='+p.id+'" data-nav>用原图按题逐题批改</a>':'';return '<div class="notice error" role="alert" data-practice-grade-error><p>'+escapeHTML(gradeError.message)+'</p><p class="tiny muted">本次未生成有效评分；如尚未发起模型请求则不计费，请先核对输入后再决定是否重试。</p>'+imageLink+'<button class="btn" data-practice="focus-answer">返回修改作答</button><button class="btn" data-practice="new">重新录入题目</button></div>';}
    if(pipeline||waiting||['pending','requesting'].includes(p.projection?.execution_state)||['queued','running'].includes(p.standard_request?.job?.state))return '<div class="practice-guidance"><p>正在处理本次批改，请稍候。刷新只读取进度，不会重复请求。</p></div>';
    if(answerEdited()){text='新作答尚未评分。点击开始评分会保存当前文字并生成新建议，原评分保留在历史中。';action='grade';button='开始评分';}
    else if(!p.transcript.trim()){text='请输入或上传学生作答内容，再点击开始评分。';}
    else if($('#practice-input').dataset.ocrReview==='true'&&!$('#practice-verified').checked){text='请核对识别出的学生答案，确认无误后开始评分。';action='focus-verify';button='核对识别文字';}
    else if(p.projection?.execution_state==='unknown'||p.standard_request?.state==='unknown'){text='上次请求结果尚未确认，请先核查服务记录；系统不会自动重发。';action='focus-debug';button='查看排查信息';}
    else if(p.projection?.execution_state==='failed'){text=p.validation_failure?.message||'本次评分没有有效结果，答案和已有回复保留；不会按零分处理。请先核查，明确重试可能计费。';const local=['translation','essay','summary'].includes(taskKind())&&p.history[0]?.error_code==='invalid_model_response'&&p.history[0]?.input_hash===p.native.current_input_hash;action=local?(taskKind()==='translation'?'recheck-translation':'recheck-writing'):'focus-debug';button=local?'本地复核已保存回复（不调用模型）':'查看已保存记录';}
    else if(bandReceiptPending(p,p.native.ai_result||{})){text='已保存分档回复，可先在本地复核，无需再次调用AI。';action='recheck-writing';button='本地复核已保存回复（不调用模型）';}
    else if(p.native.ai_result?.review_reason){text=p.native.ai_result.review_reason;action='focus-debug';button='查看判断与原文';}
    else if(p.standard_request?.state==='needs_review'&&!p.standard_request.stale){text='模型返回的候选规则需要核查，尚未开始评分。请先查看具体原因，避免重复请求计费。';action='focus-rules';button='查看候选细则';}
    else if(!p.binding.standard&&p.standard_request?.state==='failed'){text=p.standard_request.error_code==='invalid_generated_rules'?'模型已返回，但本题细则未通过格式核验，答案已保存。再次点击将先本地检查已有回复，不重复生成细则。':'本题细则准备未完成，答案已保存。请查看排查信息后明确重试。';action=p.standard_request.error_code==='invalid_generated_rules'?'grade':'focus-debug';button=action==='grade'?'检查并继续评分':'查看排查信息';}
    else if(p.history.length&&codes.includes('legacy_model_missing')){text='历史记录缺少模型信息。请检查当前 AI 服务配置后重新评分。';action='focus-service';button='AI 服务设置';}
    else if(p.projection?.applicability==='stale'){text='作答或要求已更新，旧建议保留在历史中。点击重新评分获取新建议。';action='grade';button='重新评分';}
    else if(!p.binding.standard||codes.some(c=>['legacy_standard_missing','legacy_components_missing'].includes(c))){text='作答准备好后，点击左侧开始评分；会自动保存，无需先填写细则。';action='focus-answer';button='返回作答';}
    else{text='作答已准备好，可以开始评分。';action='focus-answer';button='返回作答';}
    if(action==='grade'){action='focus-answer';button='返回作答区';}
    return `<div class="practice-guidance"><p>${escapeHTML(reasonText(text))}</p><button class="btn" data-practice="${action}">${button}</button></div>`;
  }
  function criterion(c){const host=$('#practice-criteria');if(!host)return;host.insertAdjacentHTML('beforeend',`<fieldset data-criterion><legend>评分单元</legend><label class="field">维度<select data-criterion-dim>${['semantic','completeness','grammar','expression'].map(d=>`<option value="${d}">${dims[d]}</option>`).join('')}</select></label><label class="field">中文原句中的唯一片段<input data-source required></label><label class="field">给分说明<input data-description required></label><label class="field">预算（分）<input data-maximum type="number" min="0.01" step="0.01" required></label><label class="field">可接受改写（选填）<input data-variants></label><button type="button" class="btn" data-practice="remove-criterion">删除单元</button></fieldset>`);if(c){const el=host.lastElementChild;el.dataset.id=c.id;$('[data-criterion-dim]',el).value=c.dimension;$('[data-source]',el).value=c.source_span.text;$('[data-description]',el).value=c.description;$('[data-maximum]',el).value=c.max_points_cents/100;$('[data-variants]',el).value=Array.isArray(c.equivalent_expressions)?c.equivalent_expressions.join('; '):c.equivalent_expressions||'';}}
  function definition(form){const def=structuredClone(current.binding.standard?.definition||current.binding.draft);def.standard_type='teacher_custom';def.source_metadata={scope:'教师审核的独立课堂试批'};
    def.dimensions=Object.fromEntries($$('[data-dimension]',form).map(r=>[r.dataset.dimension,Math.round(Number($('[data-budget]',r).value)*100)]));
    def.score_bands=Object.fromEntries($$('[data-dimension]',form).map(r=>{const d=r.dataset.dimension;return[d,[{id:'teacher_range',min_score_cents:0,max_score_cents:def.dimensions[d],description:$('[data-band]',r).value}]];}));
    def.policy.requirements=current.question.translation_requirements||JSON.parse(current.question.writing_config||'{}').requirements||'';
    if(current.question.scoring_mode==='translation')def.policy.criteria=$$('[data-criterion]',form).map((r,i)=>{const text=$('[data-source]',r).value,source=current.question.source_text,index=source.indexOf(text);if(!text||index<0||source.indexOf(text,index+text.length)>=0)throw Error('中文来源片段须在原句中唯一出现。');const n=Math.round(Number($('[data-maximum]',r).value)*100);r.dataset.id||='unit_'+key().replace(/[^A-Za-z0-9]/g,'');return{id:r.dataset.id,dimension:$('[data-criterion-dim]',r).value,description:$('[data-description]',r).value,source_span:{start:Array.from(source.slice(0,index)).length,end:Array.from(source.slice(0,index+text.length)).length,text},max_points_cents:n,allowed_levels:{full:n,partial:Math.floor(n/2),none:0},equivalent_expressions:$('[data-variants]',r).value,dedup_notes:'同一根因不重复扣分；无证据或无法判断交教师复核。'};});
    if(current.question.kind==='summary_cloze'){const template=current.question.context;def.policy.slots=$$('[data-slot]',form).map((r,i)=>{const id=r.dataset.slot,marker='{{'+id+'}}',index=template.indexOf(marker),values=Object.fromEntries($$('[data-slot-budget]',r).map(el=>[el.dataset.slotBudget+'_cents',Math.round(Number(el.value)*100)]));return{slot_id:id,position:i,start:Array.from(template.slice(0,index)).length,end:Array.from(template.slice(0,index+marker.length)).length,expected_answer:$('[data-expected]',r).value,acceptable_answers:[],total_score_cents:values.content_cents+values.language_cents,...values};});}
    return def;
  }
  function bandReceiptPending(p,r){return r.prompt_version==='practice-essay-bands-v2'&&r.partial_result&&!r.receipt_recheck&&p.history[0]?.input_hash===p.native.current_input_hash;}
  function scoreRadar(proj,result={},diagnostic=false){
    if(diagnostic&&result.prompt_version!=='practice-essay-bands-v2')return '';
    const names={relevance:'切题度',development:'内容充实度',vocabulary:'词汇丰富度',grammar:'语法准确性',variety:'句式多样性',coherence:'逻辑连贯性',structure:'结构清晰度'},prefix='practice-radar-'+(diagnostic?'diagnostic':'score');
    const axes=diagnostic?Object.entries(names):[['content','内容'],['language','语言'],['organization','组织结构']],scores=diagnostic?result.radar_indicators||{}:proj.component_scores_cents||{},budgets=diagnostic?Object.fromEntries(axes.map(([id])=>[id,100])):proj.scoring_dimensions||{};
    const ready=proj.applicability==='valid'&&Number.isInteger(proj.suggested_score_cents)&&axes.every(([id])=>Number.isFinite(scores[id])&&budgets[id]>0&&scores[id]>=0&&scores[id]<=budgets[id]);
    const heading='<h3 id="'+prefix+'-heading">'+(diagnostic?'本次作文七项诊断':'内容・语言・组织结构评分')+' <small>AI 建议</small></h3>';
    if(!ready)return `<section class="practice-radar" aria-labelledby="${prefix}-heading">${heading}<p class="muted">暂无完整图表数据，不将缺项按0绘制；有效评分仍保留。</p></section>`;
    const ratios=axes.map(([id])=>scores[id]/budgets[id]),point=(i,r)=>{const angle=(-90+i*360/axes.length)*Math.PI/180;return [(160+76*r*Math.cos(angle)).toFixed(1),(130+76*r*Math.sin(angle)).toFixed(1)];};
    const polygon=values=>values.map((r,i)=>point(i,r).join(',')).join(' '),description=axes.map(([id,label],i)=>diagnostic?`${label} ${numberText(scores[id])}%`:`${label} ${money(scores[id])}/${money(budgets[id])} 分，${numberText(ratios[i]*100)}%`).join('；');
    return `<section class="practice-radar" aria-labelledby="${prefix}-heading">${heading}${diagnostic?'':`<p>建议总分 <strong>${money(proj.suggested_score_cents)} / ${money(Object.values(budgets).reduce((a,b)=>a+b,0))} 分</strong></p>`}<div class="practice-radar-body"><svg viewBox="0 0 320 260" role="img" aria-labelledby="${prefix}-title ${prefix}-desc"><title id="${prefix}-title">${diagnostic?'作文七维诊断雷达图':'作文三维评分雷达图'}</title><desc id="${prefix}-desc">${description}。外圈100%。</desc>${[.25,.5,.75,1].map(r=>`<polygon class="practice-radar-grid" points="${polygon(axes.map(()=>r))}"/>`).join('')}${axes.map((_,i)=>`<line class="practice-radar-grid" x1="160" y1="130" x2="${point(i,1)[0]}" y2="${point(i,1)[1]}"/>`).join('')}<polygon class="practice-radar-fill" points="${polygon(ratios)}"/>${axes.map(([id,label],i)=>`<circle class="practice-radar-dot" cx="${point(i,ratios[i])[0]}" cy="${point(i,ratios[i])[1]}" r="4"><title>${label} ${numberText(ratios[i]*100)}%</title></circle><text x="${point(i,1.42)[0]}" y="${point(i,1.42)[1]}" text-anchor="middle">${label}</text>`).join('')}</svg><dl>${axes.map(([id,label],i)=>`<div data-ratio="${numberText(ratios[i]*100)}"><dt>${label}</dt><dd><strong>${diagnostic?numberText(scores[id]):money(scores[id])}</strong>${diagnostic?'%':' / '+money(budgets[id])}</dd></div>`).join('')}</dl></div><p class="tiny muted">${diagnostic?'七项为本次AI诊断，不参与总分计算；不是长期能力或蓝思值测量。':'图形按各项满分比例绘制，旁列实际分数。总分包含适用的字数等调整。'}</p></section>`;
  }
  let correctionView;
  function diffWords(before, after) {
    const a = before.match(/\S+\s*|^\s+/g) || [], b = after.match(/\S+\s*|^\s+/g) || [];
    let start = 0;
    while (start < Math.min(a.length, b.length) && a[start] === b[start]) start++;
    let end = 0;
    while (end < Math.min(a.length, b.length) - start && a[a.length-1-end] === b[b.length-1-end]) end++;
    return escapeHTML(a.slice(0,start).join('')) +
      '<del>'+escapeHTML(a.slice(start,a.length-end).join(''))+'</del><ins>'+
      escapeHTML(b.slice(start,b.length-end).join(''))+'</ins>'+escapeHTML(a.slice(a.length-end).join(''));
  }
  function corrections(errors,text,essayBands=false){
    const chars=Array.from(text||''), rows=[], seen=new Set();
    const identity=JSON.stringify([current.id,current.history[0]?.id,text,errors]);
    if(correctionView?.identity!==identity) correctionView={identity,applied:new Set(),preview:false};
    for(const e of errors||[]){
      const quote=e.quote||e.student_segment||'', fix=e.suggestion||e.suggested_correction||'';
      if(!quote) continue;
      const length=Array.from(quote).length, first=text.indexOf(quote);
      const valid=Number.isInteger(e.start)&&e.start>=0&&e.end===e.start+length&&chars.slice(e.start,e.end).join('')===quote;
      if(!valid&&(first<0||text.indexOf(quote,first+1)>=0)) continue;
      const start=valid?e.start:Array.from(text.slice(0,first)).length, end=start+length;
      const key=JSON.stringify([start,end,fix]);
      if(seen.has(key)) continue;
      seen.add(key);
      rows.push({start,end,quote,fix,reason:e.explanation||e.reason||'',advanced:e.advanced});
    }
    correctionView.rows=rows;
    return rows.length?'<section class="practice-corrections"><h3>原句与改法</h3>'+rows.map((r,i)=>
      '<article class="practice-correction" data-correction="'+i+'"><button type="button" class="btn small" data-locate="'+i+'">定位原句</button><p>'+
      (r.fix?diffWords(r.quote,r.fix):escapeHTML(r.quote))+'</p><p>'+escapeHTML(r.reason)+'</p>'+
      (r.advanced?'<details><summary>进阶表达</summary>'+escapeHTML(r.advanced)+'</details>':'')+
      (r.fix&&r.fix!==r.quote?'<button type="button" class="btn small" data-apply="'+i+'">采纳修改</button>':'')+'</article>').join('')+'</section>':'';
  }
  function correctionPaper(){
    const host=$('#practice-annotated-paper');
    if(!host) return;
    const {rows,applied,preview}=correctionView||{};
    host.hidden=!rows?.length;
    const field=$('#practice-answer')?.closest('label');
    if(field) field.hidden=!host.hidden&&!host.dataset.editing;
    if(host.hidden) return;
    const oldPaper=host.querySelector('.practice-paper-text'),paperScroll=oldPaper?.scrollTop||0;
    const expanded=host.dataset.expanded==='true',paperHeight=oldPaper?.style.height||'';
    host.classList.toggle('paper-expanded',expanded);
    const chars=Array.from(current.transcript), ordered=rows.map((r,i)=>({...r,i})).sort((a,b)=>a.start-b.start);
    let end=0,body='';
    for(const r of ordered){
      if((preview&&!applied.has(r.i))||r.start<end) continue;
      body+=escapeHTML(chars.slice(end,r.start).join(''))+'<button type="button" class="practice-ink'+(preview?' applied':'')+'" data-ink="'+r.i+'">'+escapeHTML(preview?r.fix:r.quote)+'</button>';
      end=r.end;
    }
    host.innerHTML='<button type="button" class="btn small" data-paper-edit>编辑作答</button> <button type="button" class="btn small" data-paper-view>'+ (preview?'查看原文批注':'查看修改预览')+'</button> <button type="button" class="btn small" data-paper-expand aria-expanded="'+expanded+'">'+(expanded?'收起全文':'展开全文')+'</button><div class="practice-paper-text">'+body+escapeHTML(chars.slice(end).join(''))+'</div>';
    if(paperHeight)host.querySelector('.practice-paper-text').style.height=paperHeight;
    host.querySelector('.practice-paper-text').scrollTop=paperScroll;
    for(const b of $$('[data-apply]')){
      const i=Number(b.dataset.apply),r=rows[i];
      b.textContent=applied.has(i)?'已采纳 · 撤销':'采纳修改';
      b.disabled=!applied.has(i)&&[...applied].some(j=>rows[j].start<r.end&&r.start<rows[j].end);
    }
    if(correctionView.active!=null)focusCorrection(correctionView.active);
  }
  function scrollOriginalInPaper(ink){
    const paper=ink?.closest('.practice-paper-text');
    if(!paper||getComputedStyle(paper).overflowY==='visible'||paper.scrollHeight<=paper.clientHeight)return;
    const rect=ink.getBoundingClientRect(),view=paper.getBoundingClientRect();
    if(rect.top>=view.top&&rect.bottom<=view.bottom)return;
    paper.scrollTo({top:Math.max(0,paper.scrollTop+rect.top-view.top-paper.clientHeight/2+rect.height/2),behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
  }
  function focusCorrection(index){
    const list=$('#practice-result .practice-corrections');if(!list)return;
    let dock=$('#practice-result .practice-focused-correction');
    const previous=dock?.querySelector('[data-correction]');
    if(previous){const next=[...list.querySelectorAll('[data-correction]')].find(el=>Number(el.dataset.correction)>Number(previous.dataset.correction));list.insertBefore(previous,next||null);}
    const active=index==null?null:Number(index);
    if(active!=null&&(!Number.isInteger(active)||!correctionView.rows[active]))return;
    correctionView.active=active;
    if(active==null)dock?.remove();
    else{
      if(!dock){dock=document.createElement('section');dock.className='practice-focused-correction';dock.setAttribute('role','region');dock.setAttribute('aria-label','当前修改');dock.innerHTML='<div class="practice-focus-heading"><strong aria-live="polite"></strong><button type="button" class="btn small" data-close-correction aria-label="关闭当前修改">关闭</button></div>';const anchor=$('#practice-result .practice-summary')||list;anchor.before(dock);}
      dock.querySelector('strong').textContent='当前修改 · 第 '+(active+1)+' / '+correctionView.rows.length+' 处';
      dock.append($(`[data-correction="${active}"]`));dock.scrollTop=0;
    }
    for(const el of $$('[data-ink],[data-correction]')){const chosen=active!=null&&(el.dataset.ink??el.dataset.correction)===String(active);el.classList.toggle('is-selected',chosen);if(el.hasAttribute('data-ink')){if(chosen)el.setAttribute('aria-current','true');else el.removeAttribute('aria-current');}}
  }
  function highlightCorrection(i){
    for(const el of $$('[data-ink],[data-correction]'))el.classList.toggle('linked',i!=null&&(el.dataset.ink??el.dataset.correction)===i);
  }
  for(const event of ['mouseover','focusin','mouseout','focusout']){
    document.addEventListener(event,e=>{
      const el=e.target.closest?.('[data-ink],[data-correction]');
      if(!el||el.contains(e.relatedTarget)) return;
      highlightCorrection(event==='mouseout'||event==='focusout'?null:el.dataset.ink??el.dataset.correction);
    });
  }
  document.addEventListener('click',e=>{
    const b=e.target.closest?.('[data-paper-edit],[data-paper-view],[data-paper-expand],[data-close-correction],[data-apply],[data-ink],[data-locate]');
    if(!b||!correctionView) return;
    if(b.hasAttribute('data-close-correction')){const active=correctionView.active;focusCorrection(null);($(`[data-ink="${active}"]`)||$('[data-paper-view]'))?.focus({preventScroll:true});return;}
    if(b.hasAttribute('data-paper-expand')){const host=$('#practice-annotated-paper');host.dataset.expanded=String(host.dataset.expanded!=='true');correctionPaper();$('[data-paper-expand]').focus({preventScroll:true});return;}
    if(b.hasAttribute('data-paper-edit')){const field=$('#practice-answer');$('#practice-annotated-paper').dataset.editing='true';field.closest('label').hidden=false;field.focus();return;}
    if(b.hasAttribute('data-paper-view')){
      correctionView.preview=!correctionView.preview;correctionPaper();$('[data-paper-view]').focus();return;
    }
    if(b.hasAttribute('data-apply')){
      const i=Number(b.dataset.apply),applied=correctionView.applied;
      if(applied.has(i)) applied.delete(i);else applied.add(i);
      correctionView.preview=true;correctionPaper();return;
    }
    const i=b.dataset.ink??b.dataset.locate;
    if(b.hasAttribute('data-locate')&&correctionView.preview){correctionView.preview=false;correctionPaper();}
    focusCorrection(i);
    if(b.hasAttribute('data-locate')){const ink=$(`[data-ink="${i}"]`);ink?.focus({preventScroll:true});scrollOriginalInPaper(ink);}
    highlightCorrection(i);
  });
  function scoreBars(projection){
    const values=projection.component_scores_cents||{};
    const limits=projection.scoring_dimensions||{};
    const dimsList=limits.organization>0?[['content','内容'],['language','语言'],['organization','组织结构']]:[['content','内容'],['language','语言']];
    return '<div class="practice-score-bars">'+dimsList.map(([key,label])=>{
      const value=values[key], max=limits[key];
      if(!Number.isFinite(value)||!Number.isFinite(max)||max<=0||value<0||value>max) return '';
      return '<label>'+label+' <span>'+money(value)+' / '+money(max)+'</span><progress max="'+max+'" value="'+value+'">'+money(value)+'</progress></label>';
    }).join('')+'</div>';
  }
  const bandLabelMap={b1:'一档',b2:'二档',b3:'三档',b4:'四档',b5:'五档',A:'A档',B:'B档',C:'C档',D:'D档',E:'E档',F:'F档'};
  function reasonText(value){return ({evidence_quote_mismatch:'这项评分引用的文字无法对应当前作答，请核对原文；其他可信分项已保留。',evidence_ambiguous:'这项评分引用的文字出现多次，无法确定对应位置；其他可信分项已保留。',evidence_span_invalid:'这项评分缺少可核对的原文依据；其他可信分项已保留。'})[value]||value||'';}
  function wordRangeLabel(range){const [low,high]=range||[];return low!=null&&high!=null?low+'–'+high+'词':low!=null?'至少'+low+'词':high!=null?'至多'+high+'词':'未设上下限';}
  function result(){const p=current,edited=answerEdited(),outdated=edited||gradeError?.id===p.id||p.projection?.applicability==='stale'||Boolean(p.image_id&&!p.transcript_verified),proj=outdated?{...p.projection,applicability:'stale',suggested_score_cents:null,component_scores_cents:null,evidence:[]}:p.projection||{},r=outdated?{}:p.native.ai_result||{},latest=p.history[0];const status=gradeError?.id===p.id?'评分未完成，请查看原因':edited?'新作答尚未评分':outdated?'作答或要求已更新，尚未评分':r.partial_result?'部分评价已保存，尚无总分':!p.binding.standard&&p.standard_request?.state==='failed'?'本题细则准备未完成':({not_requested:'等待开始评分',requesting:'正在评分',succeeded:'建议已保存',failed:'评分未完成',unknown:'请求结果未知，需人工核查'}[proj.execution_state]||'待核对');
    const quick=p.binding.standard?.definition.source_metadata.source_version==='practice-translation-quick-v1';
    const isShanghaiSummary=taskKind()==='summary'&&r.prompt_version==='practice-summary-shanghai-v1';
    waiting=Boolean(jobId||['queued','running'].includes(p.standard_request?.job?.state)||latest&&['pending','requesting'].includes(latest.state)||proj.execution_state==='requesting');
    const teacherBadge=p.comparison?.score_cents!=null?`<p class="practice-teacher-score-badge">教师调整分：${money(p.comparison.score_cents)} / ${numberText(p.question.points)} 分${p.comparison.reason?' · '+escapeHTML(p.comparison.reason):''}</p>`:'';
    let html=`<p><strong>${status}</strong>${!outdated&&({valid:'',stale:' · 要求已变化，请重新评分',needs_review:' · 需人工复核',unverifiable_legacy:' · 历史信息不足，请重新评分'})[proj.applicability]||''}</p>${proj.suggested_score_cents==null?guidance():`<h2 class="practice-score">AI 建议 ${money(proj.suggested_score_cents)} <small>/ ${numberText(p.question.points)}</small></h2>${teacherBadge}<p class="tiny muted">仅为建议，不写入教师最终成绩。</p>`}${!outdated&&(proj.suggested_score_cents!=null||r.partial_result)?'<div class="practice-report-actions"><button type="button" class="btn small" data-practice="print-student-report">预览 / 打印学生版 PDF</button><button type="button" class="btn small" data-practice="open-feedback">反馈本题问题</button></div>':''}${quick?'<p class="tiny muted">通用课堂整句粗评：满分／半分／零分，未人工逐项审核，非官方阅卷档位。细分给分请调整高级细则。</p>':''}${taskKind()==='essay'||isShanghaiSummary?'':`<div class="practice-dimensions">${Object.entries(r.score_cap_applied&&r.uncapped_component_scores_cents||proj.component_scores_cents||{}).filter(([d])=>(!quick||d==='semantic')&&(proj.scoring_dimensions?.[d]??1)>0).map(([d,n])=>`<span>${quick?'整句':escapeHTML(dimensionLabel(d))} ${money(n)} / ${money(proj.scoring_dimensions?.[d])}</span>`).join('')}</div>`}<div class="practice-summary">${escapeHTML(proj.suggested_score_cents==null&&r.feedback===r.review_reason?'':r.feedback||r.overall_feedback||'')}</div>`;
    if((taskKind()==='essay'||isShanghaiSummary)&&proj.suggested_score_cents!=null)html+=scoreBars(proj);
    if(r.image_check_points?.length)html+=Writing.imageChecks(r);
    if(r.prompt_version==='practice-essay-bands-v2')html+='<section class="practice-score-calculation"><p>'+(r.partial_result?'部分分项待确认':'定档原分 '+money(r.base_score_cents)+' 分')+(r.word_count!=null?' · '+escapeHTML(String(r.word_count))+'词，要求'+escapeHTML(wordRangeLabel(r.word_range)):'')+(r.word_count_penalty_enabled===false?' · 本题免字数处罚':'')+'</p>'+(r.total_adjustments||[]).map(a=>'<p>'+escapeHTML(a.reason)+'：'+money(a.delta_cents)+' 分</p>').join('')+'<p class="tiny muted">高中作文项目试行细则 v2 · 分维定档，0.5分计分 · 提示词 '+escapeHTML(r.prompt_revision||'历史未记录')+' · '+(r.template_binding==='frozen'?'规则与提示词已固定':'历史模板未固定，不能据当前文件还原')+(latest?' · '+escapeHTML(dateText(latest.created_at)):'')+'。仅针对当前已保存作答，待教师终审。</p></section>';
    if(isShanghaiSummary)html+='<section class="practice-score-calculation"><p>'+(r.partial_result?'部分分项待确认':'定档原分 '+money(r.base_score_cents)+' 分')+(r.word_count!=null?' · '+escapeHTML(String(r.word_count))+' / '+escapeHTML(String(r.word_max||60))+' 词':'')+(r.word_policy_label?' · '+escapeHTML(r.word_policy_label):'')+'</p>'+(r.total_adjustments||[]).map(a=>'<p>'+escapeHTML(a.reason)+(a.delta_cents?'：'+money(a.delta_cents)+' 分':'')+'</p>').join('')+'<p class="tiny muted">上海高中英语概要写作课堂试行细则（参照 2026 一模 A–F 六档） · 提示词 '+escapeHTML(r.prompt_revision||'历史未记录')+' · '+(r.template_binding==='frozen'?'规则与提示词已固定':'历史模板未固定')+(latest?' · '+escapeHTML(dateText(latest.created_at)):'')+'。仅针对当前已保存作答，待教师终审。</p></section>';
    if(r.score_cap_applied)html+='<p class="notice">'+escapeHTML(r.score_cap_reason)+'</p>';
    if(r.next_steps?.[0])html+='<section class="practice-guidance practice-first-change"><strong>先改这一处</strong><p>'+escapeHTML(r.next_steps[0])+'</p></section>';
    if(isShanghaiSummary&&r.compression_tip)html+='<section class="practice-compression-tip"><strong>超词精简建议</strong><p>'+escapeHTML(r.compression_tip)+'</p></section>';
    html+=corrections(r.errors,p.transcript,r.prompt_version==='practice-essay-bands-v2');
    if(r.task_feedback?.length)html+='<section class="practice-task-feedback"><h3>内容与任务改进</h3>'+r.task_feedback.map(i=>'<p>'+(i.task_quote?'<strong>题目要求：</strong>'+escapeHTML(i.task_quote)+'<br>':'')+escapeHTML(i.explanation)+'</p>').join('')+'</section>';
    if(!quick&&r.scoring_mode!=='direct'&&taskKind()==='translation'&&proj.suggested_score_cents!=null){const criteria=p.binding.standard?.definition.policy.criteria||[],units=Object.fromEntries((r.semantic_units||[]).map(u=>[u.unit_id,u]));html+='<section class="practice-point-scores"><h3>本题逐点评分</h3>'+(r.criteria_results||[]).map(item=>{const c=criteria.find(c=>c.id===item.criterion_id);return c?'<article class="practice-result"><strong>'+escapeHTML(c.description)+'</strong><p>'+money(item.awarded_points_cents)+' / '+money(c.max_points_cents)+' 分</p><p>'+escapeHTML((r.program_adjustments||[]).find(a=>a.criterion_id===c.id)?.reason||units[c.id]?.explanation||'')+'</p></article>':'';}).join('')+'</section>';}
    if(r.scoring_mode==='direct'||r.prompt_version==='practice-essay-anchored-v3'||(r.component_reviews&&Object.keys(r.component_reviews).length)){
      html+='<details class="practice-component-details" '+(r.partial_result||isShanghaiSummary?'open':'')+'><summary>'+(r.partial_result?'模型分项（尚无总分）':'分项评语')+'</summary><section class="practice-point-scores">'+Object.entries(r.component_reviews||{}).map(([d,v])=>'<p><strong>'+escapeHTML(dimensionLabel(d))+' '+(v.score_cents==null?'待核':money(v.score_cents))+(r.component_max_scores?.[d]!=null?' / '+numberText(r.component_max_scores[d]):'')+' 分'+(v.band_id?'（'+escapeHTML(bandLabelMap[v.band_id]||v.band_id)+'）':'')+'</strong>：'+escapeHTML(reasonText(v.reason))+'</p>').join('')+'</section></details>';
    }
    if(taskKind()==='summary'&&r.coverage?.length){
      const vLabels={met:'已覆盖',partial:'部分覆盖',missing:'遗漏',unknown:'待核'};
      const vCls={met:'is-met',partial:'is-partial',missing:'is-missing',unknown:'is-partial'};
      const meta=[r.word_count!=null?`词数：${r.word_count} / ${r.word_max||60} 词`:'',r.copying_ratio!=null?`连续重叠预扫占比：${Math.round(r.copying_ratio*100)}%`:''].filter(Boolean).join(' · ');
      html+='<section class="practice-task-feedback"><h3>核心要点覆盖</h3>'+(meta?'<p class="tiny muted">'+escapeHTML(meta)+'</p>':'')+r.coverage.map(c=>'<p><span class="summary-badge '+(vCls[c.verdict]||'is-partial')+'">'+escapeHTML(vLabels[c.verdict]||c.verdict)+'</span><strong>'+escapeHTML(c.requirement)+'</strong>'+(c.explanation?'<br>'+escapeHTML(c.explanation):'')+(c.evidence?'<br><span class="tiny muted">学生原文依据：'+escapeHTML(c.evidence)+'</span>':'')+'</p>').join('')+'</section>';
    }
    if(taskKind()==='summary'&&r.copying_checks?.length){
      const cLabels={acceptable_term:'专名/术语保留（不扣分）',partial_lifting:'局部照搬',sentence_lifting:'整句照抄'};
      const cCls={acceptable_term:'is-term',partial_lifting:'is-lift',sentence_lifting:'is-sentence'};
      html+='<section class="practice-task-feedback"><h3>照抄与改写对照</h3>'+r.copying_checks.map(c=>'<article class="practice-copying-card"><p><span class="summary-badge '+(cCls[c.classification]||'is-lift')+'">'+escapeHTML(cLabels[c.classification]||c.classification)+'</span><strong>'+escapeHTML(c.student_quote||'')+'</strong></p>'+(c.source_quote?'<p class="tiny muted">原文对应：'+escapeHTML(c.source_quote)+'</p>':'')+(c.paraphrase_suggestion?'<p><strong>建议改写：</strong>'+escapeHTML(c.paraphrase_suggestion)+'</p>':'')+(c.explanation?'<p class="tiny muted">'+escapeHTML(c.explanation)+'</p>':'')+'</article>').join('')+'</section>';
    }
    if(taskKind()==='summary'&&r.faithfulness_issues?.length){
      const fLabels={extraneous_info:'原文外个人观点/拓展',minor_detail:'多余次要细节',distortion:'逻辑/原意曲解'};
      html+='<section class="practice-task-feedback"><h3>忠实度与去冗余提示</h3>'+r.faithfulness_issues.map(f=>'<p><span class="summary-badge is-warn">'+escapeHTML(fLabels[f.kind]||f.kind)+'</span>'+(f.quote?'<strong>'+escapeHTML(f.quote)+'</strong> — ':'')+escapeHTML(f.explanation)+'</p>').join('')+'</section>';
    }
    if(taskKind()==='summary'&&r.sample_summary){
      html+='<details class="practice-component-details"><summary>参考改写范文（≤60 词，供教师参考）</summary><section class="practice-point-scores"><p>'+escapeHTML(r.sample_summary)+'</p></section></details>';
    }
    if(taskKind()==='summary'&&r.observations?.length){
      html+='<details class="practice-component-details"><summary>概要观察与忠实度提示（'+r.observations.length+' 条）</summary><section class="practice-point-scores">'+r.observations.map(o=>'<p><strong>'+escapeHTML(o.kind)+'：</strong>'+escapeHTML(o.explanation)+'</p>').join('')+'</section></details>';
    }
    if(taskKind()==='summary_cloze'&&r.slot_results?.length){
      const sLabels={correct:'正确',partial:'部分正确',incorrect:'错误',blank:'空白',unknown:'待核',language_error:'语言错误',spelling_error:'拼写错误'};
      html+='<section class="practice-point-scores"><h3>逐空评分结果</h3>'+r.slot_results.map(s=>'<article class="practice-result"><strong>空 '+escapeHTML(s.slot_id)+' · '+escapeHTML(sLabels[s.verdict]||s.verdict)+' · '+(s.suggested_score_cents==null?'待核':money(s.suggested_score_cents)+' / '+money(s.total_score_cents)+' 分')+'</strong><p>学生作答：'+escapeHTML(s.student_answer||'（空白）')+' ｜ 参考：'+escapeHTML(s.expected_answer||'')+'</p><p>'+escapeHTML(s.explanation||'')+'</p></article>').join('')+'</section>';
    }
    if(taskKind()==='essay'&&!r.partial_result&&r.prompt_version==='practice-essay-bands-v2')html+='<details class="practice-diagnostic-details"><summary>七项能力诊断（不计入总分）</summary>'+scoreRadar(proj,r,true)+'</details>';
    if(!outdated&&(proj.suggested_score_cents!=null||r.partial_result)){
      const defaultScore=p.comparison?.score_cents!=null?(p.comparison.score_cents/100):(proj.suggested_score_cents!=null?proj.suggested_score_cents/100:'');
      html+=`<details class="practice-teacher-adjust"><summary>${p.comparison?.score_cents!=null?'修改教师调整分（已保存 '+money(p.comparison.score_cents)+' 分）':'教师调整分数（保留 AI 建议分对照）'}</summary><form id="practice-comparison" data-practice-id="${p.id}" data-input-hash="${escapeHTML(String(p.native.current_input_hash||''))}"><label class="field">教师评定分数（满分 ${numberText(p.question.points)} 分）<input name="score" type="number" min="0" max="${numberText(p.question.points)}" step="0.5" value="${escapeHTML(String(defaultScore))}" required></label><label class="field">调整理由 / 批注说明<textarea name="reason" rows="2" maxlength="2000" required placeholder="例如：第 3 点虽有语病但大意到位，内容从 3.5 上调至 4 分">${escapeHTML(p.comparison?.reason||'')}</textarea></label><button type="submit" class="btn small primary">保存教师调整分</button><p class="tiny muted">保存后同时保留 AI 建议分与教师调整分，不写入正式成绩册。</p></form></details>`;
    }
    if(r.receipt_recheck){html+='<p class="tiny muted">原模型回复已在本地复核，未重新调用服务；原失败请求与回执仍保留。</p>';if(!proj.component_scores_cents&&r.components)html+=`<p>模型分项建议（待教师复核）：${Object.entries(r.components).map(([d,n])=>escapeHTML(dimensionLabel(d))+' '+(n==null?'待核':escapeHTML(numberText(n)))).join(' · ')}</p>`;}
    $('#practice-result').innerHTML=html;correctionPaper();PracticeEntry.result(current);$('#practice-result').dataset.answerEdited=String(edited);steps();
    $('#practice-result').setAttribute('aria-busy',String(pipeline||waiting));const primary=$('.practice-grade');if(primary&&!pipeline){const local=bandReceiptPending(p,r);primary.dataset.practice=local?'recheck-writing':'grade';primary.disabled=waiting||imageBusy;primary.textContent=imageBusy?'正在识别图片…':waiting?'正在批改中…':local?'本地复核已保存回复（不调用模型）':proj.execution_state==='failed'?'明确重试评分（可能计费）':r.review_reason?'人工核查后重试（可能计费）':p.standard_request?.state==='needs_review'&&!p.standard_request.stale?'核查细则后再评分':p.history.length?'重新评分':'开始批改';}
    if(!waiting&&!pipeline&&$('#practice-message')?.textContent==='正在批改中，请稍候…刷新不会重复请求。')message(proj.execution_state==='succeeded'?'':'处理已结束，请查看结果中的原因。');
    if(waiting&&!pipeline){message('正在批改中，请稍候…刷新不会重复请求。');clearTimeout(poll);poll=setTimeout(()=>{if(version===state.routeVersion&&current?.id===p.id)load(p.id).catch(e=>{waiting=false;message(e.message+'；请刷新读取已保存状态。');});},1000);}
  }
  function message(s){const el=$('#practice-message');if(el)el.textContent=s;}
  document.addEventListener('submit',async event=>{if(!['practice-text-quick','practice-create','practice-prompt-form','practice-standard-form','practice-comparison'].includes(event.target.id))return;event.preventDefault();const form=event.target;if(form.id==='practice-comparison'&&(answerEdited()||Boolean(current.image_id&&!current.transcript_verified)||form.dataset.practiceId!==String(current.id)||form.dataset.inputHash!==String(current.native.current_input_hash||''))){message('此对照属于修改前的作答，不能保存到新作答；原草稿仍保留。');return;}await busyAction($('[type=submit]',form),async()=>{
    if(form.id==='practice-text-quick'){
      const f=form.elements,status=$('#practice-quick-status');
      let general;
      try { general=PracticeEntry.validate(form); } catch(error) { status.textContent=error.message;throw error; }
      const kind=f.kind.value;
      const summaryPolicyNote=kind==='summary'&&f.word_policy?.value?({lenient:'宽松练习（超词仅提醒，不扣分）',standard:'常规模拟（超1–5词扣0.5分，超6词及以上扣1分）',strict:'严苛考场（超1–10词扣1分，超11词及以上扣2分）'}[f.word_policy.value]||''):'';
      const instructions=[general?'未提供原题，按内容、语言、组织结构三个维度整体定档给分并给出纠错。内容评文章主题是否明确、细节或论据是否充实及观点是否自洽，不判断对未知题目的切题度与要点覆盖；未明确字数要求时不按字数扣分。':'',summaryPolicyNote,f.instructions.value].filter(Boolean).join('\n');
      const body={request_key:createKey,kind,points:Number(f.points.value),source_text:kind==='translation'?f.question.value.trim():'',requirements:kind==='translation'?instructions:f.question.value.trim()||(general?PracticeEntry.generalTask:''),reference:f.reference.value,source_passage:f.source_passage.value,template:f.template.value,key_points:f.key_points.value.split('\n').filter(t=>t.trim())};
      const answer=f.answer.value;
      status.textContent='正在保存本题与作答…';
      const created=await api('/api/practice',{method:'POST',body});
      const sourceImage=PracticeEntry.rememberImage(created);await load(created.id,true);form.hidden=true;if(sourceImage){$('#practice-input').dataset.ocrReview='true';$('#practice-verified').checked=true;}
      $('#practice-answer').value=answer;dirty.add('practice-input');
      if(kind==='summary_cloze'){
        for(const [id,value] of Object.entries(PracticeEntry.slotAnswers(answer,body.template))){const slot=$$('[data-slot-answer]').find(el=>el.dataset.slotAnswer===id);if(slot)slot.value=value;}
      }
      if(instructions&&kind!=='translation'){$('#practice-prompt-form').elements.teacher_prompt.value=instructions;dirty.add('practice-prompt-form');}
      await grade();await history();return;
    }
    if(form.id==='practice-prompt-form'){await savePrompt();message('补充要求已保存，未调用模型；重新生成细则并评分前不会采用旧建议。');return;}
    if(form.id==='practice-create'){const f=form.elements,body={request_key:createKey,kind:f.kind.value,points:Number(f.points.value)};for(const name of ['source_text','source_passage','template','requirements','reference'])body[name]=f[name].value;body.key_points=f.key_points.value.split('\n').filter(t=>t.trim());$('#practice-question-fields').open=true;const r=await api('/api/practice',{method:'POST',body});await load(r.id,true);focusArea('#practice-answer');if(nextPrompt&&nextPrompt.owner===current.owner_id&&nextPrompt.kind===taskKind()){$('#practice-prompt-form').elements.teacher_prompt.value=nextPrompt.text;dirty.add('practice-prompt-form');}nextPrompt=null;await history();}
    else if(form.id==='practice-standard-form'){const def=definition(form);await api('/api/practice/'+current.id+'/standard',{method:'POST',body:{definition:def,acknowledged:form.elements.acknowledged.checked,review_note:form.elements.review_note.value,revision:current.revision}});dirty.delete('practice-standard-form');await load(current.id);await standard();message('本次标准已审核发布并绑定；更改标准请重新填写并发布，不会覆盖历史。');}
    else{await api('/api/practice/'+current.id+'/comparison',{method:'POST',body:{score:Number(form.elements.score.value),reason:form.elements.reason.value,revision:current.revision}});dirty.delete('practice-comparison');await load(current.id);message('教师对照已保存，未写入正式成绩。');}
  });});
  document.addEventListener('input',event=>{if(location.pathname!=='/practice')return;const area=event.target.closest('#practice-create,#practice-input,#practice-prompt-form,#practice-standard-form,#practice-comparison');if(area)dirty.add(area.id);if(event.target.id==='practice-answer'&&current&&($('#practice-result').dataset.answerEdited==='true')!==answerEdited())result();});
  document.addEventListener('change',event=>{if(event.target.id==='practice-template'){const t=savedPrompts().templates[Number(event.target.value)];if(event.target.value!==''&&t){$('#practice-prompt-form').elements.teacher_prompt.value=t.text;dirty.add('practice-prompt-form');}}if(event.target.matches('#practice-create [name=kind]')){kindFields();importQuestions=[];$('#practice-import-preview').innerHTML='';}if(event.target.id==='practice-question-file')questionImageKey=key();});
  document.addEventListener('click',async event=>{const b=event.target.closest('[data-practice]');if(!b||state.busy||pipeline)return;const action=b.dataset.practice;if(action==='example'){const f=$('#practice-create').elements,s=sample[f.kind.value];for(const [k,v]of Object.entries(s))if(f[k])f[k].value=v;pendingAnswer=s.answer;$('#practice-question-fields').open=true;kindFields();dirty.add('practice-create');return;}
    if(action==='import-mode'){for(const panel of $$('[data-import-panel]'))panel.hidden=panel.dataset.importPanel!==b.dataset.mode;for(const tab of $$('[data-practice=import-mode]'))tab.setAttribute('aria-pressed',String(tab===b));if(b.dataset.mode==='manual')$('#practice-question-fields').open=true;if(b.dataset.mode==='image')await busyAction(b,importHistory);return;}
    if(action==='apply-import'){applyImported(importQuestions[Number(b.dataset.index)]);return;}
    if(['parse-material','parse-image','question-ocr','open-import','apply-image-text','reuse'].includes(action)){
      await busyAction(b,async()=>{
        if(action==='parse-material'||action==='parse-image'){await parseMaterial($(action==='parse-image'?'#practice-question-text':'#practice-material').value);return;}
        if(action==='open-import'){const records=await importHistory();const record=records.find(i=>i.id===Number(b.dataset.id));if(record)showQuestionImport(record);return;}
        if(action==='apply-image-text'){const text=$('#practice-question-text').value,target=$('#practice-import-target').value;if(!text.trim())throw Error('请先识别或填写需要导入的文字');if(target==='student'){pendingAnswer=text;}else{if(text.length>4000)throw Error('单项题目材料最多4000字，请选择对应片段');$('#practice-create').elements[target].value=text;$('#practice-question-fields').open=true;}dirty.add('practice-create');$('#practice-import-message').textContent=target==='student'?'已暂存为学生答案；保存题目后仍须核对，尚未评分。':'已填入所选位置，请核对后保存题目。';return;}
        if(action==='question-ocr'){const file=$('#practice-question-file').files[0];if(!file)throw Error('请选择题目 JPG 或 PNG 图片');const unknown=questionImport&&['unknown','requesting'].includes(questionImport.state);if(!confirm(unknown?'上一题图请求结果未知。已核查、保留同一原图并确认可能重复计费，仍要重试吗？':'将把题图发送给图片识别服务，可能计费；不会直接评分。继续吗？'))return;const body=new FormData();body.append('image',file);if(unknown){questionImageKey=key();body.append('acknowledge_possible_recharge','true');body.append('retry_of',questionImport.id);}body.append('request_key',questionImageKey);showQuestionImport(await api('/api/practice/import-image',{method:'POST',body}));await importHistory();return;}
        if(action==='reuse'){if(dirty.size&&!confirm('有未保存内容，确定沿用题目并开始新答案吗？'))return;const source=b.dataset.id?await api('/api/practice/'+b.dataset.id):current;if(!source)throw Error('请先选择已有题目');const r=await api('/api/practice/'+source.id+'/reuse',{method:'POST',body:{request_key:reuseKey,revision:source.revision}});pendingAnswer='';await load(r.id,true);await history();message(r.binding.standard?'已沿用同题及审核标准，请放入另一份学生答案。':'已沿用题目，请补齐审核标准并放入学生答案。');}
      });return;
    }
    if(action==='print-student-report'){if(current)openStudentReport(current);return;}
    if(action==='open-feedback'){if(current)openFeedbackDialog(current);return;}
    if(action==='step'){focusArea(b.dataset.target);return;}
    if(action==='focus-answer'){focusArea('#practice-answer');return;}
    if(action==='focus-verify'){focusArea('#practice-verified');return;}
    if(action==='focus-service'){
      if(document.querySelector('a.nav-item[href="/ai-settings"]'))location.href='/ai-settings';
      else message('请联系管理员核对批改服务。');
      return;
    }
    if(action==='focus-debug'){message(current.validation_failure?.message||current.native.ai_result?.review_reason||current.native.error||'请查看当前结果提示；原始处理记录已保存。');focusArea('#practice-message');return;}
    if(action==='focus-rules'){focusArea('#practice-adjustment');return;}
    if(action==='upgrade-rules'){if(dirty.size){message('请先保存修改，创建对照只复制已保存的作答。');return;}await busyAction(b,async()=>{const r=await api('/api/practice/'+current.id+'/upgrade',{method:'POST',body:{request_key:reuseKey,revision:current.revision}});await load(r.id,true);await history();message('已新建新版规则对照，尚未评分；原结果保留。点击开始评分才会调用模型。');});return;}
    if(action==='new-comparison'){if(!current||answerEdited()||current.projection?.applicability!=='valid')return;if(dirty.has('practice-comparison')&&!confirm('另建当前作答的对照会清空这份未保存的旧对照草稿，继续吗？'))return;const f=$('#practice-comparison');f.elements.score.value='';f.elements.reason.value='';f.dataset.inputHash=String(current.native.current_input_hash||'');dirty.add('practice-comparison');result();f.elements.score.focus();return;}
    if(action==='recheck-translation'){if(dirty.size){message('请先保存修改，旧回复只适用于原作答。');return;}await busyAction(b,async()=>{const a=current.history[0];current=await api('/api/practice/'+current.id+'/recheck-translation-result',{method:'POST',body:{attempt_id:a.id,expected_input_hash:a.input_hash,revision:current.revision}});result();message('已本地核对原回复，未调用模型；需教师判断的内容继续保留。');});return;}
    if(action==='recheck-writing'){if(dirty.size){message('有未保存修改，请先保存；旧回复只能复核原输入。');return;}await busyAction(b,async()=>{const a=current.history[0];current=await api('/api/practice/'+current.id+'/recheck-writing-result',{method:'POST',body:{attempt_id:a.id,expected_input_hash:a.input_hash,revision:current.revision}});result();message('已在本地复核保存；未调用模型，原失败记录保留。');});return;}
    if(action==='previous-prompt'){const value=savedPrompts().previous;if(!value){message('本机还没有该题型的上次要求。');return;}$('#practice-prompt-form').elements.teacher_prompt.value=value;dirty.add('practice-prompt-form');return;}
    if(action==='save-template'){const text=$('#practice-prompt-form').elements.teacher_prompt.value.trim();if(!text){message('请先填写要保存的补充要求。');return;}const name=prompt('为常用模板命名（最多40字）');if(!name?.trim())return;const saved=savedPrompts();saved.templates=saved.templates.filter(t=>t.name!==name.trim()).concat({name:name.trim().slice(0,40),text}).slice(-30);try{storePrompts(saved);$('#practice-template').innerHTML=templateOptions();message('模板已保存到当前浏览器，按教师及题型区分。');}catch(e){message(e.message);}return;}
    if(action==='same-kind'){if(!current)return;if(dirty.size&&!confirm('有未保存内容，确定开始同类新题吗？'))return;const inherited={kind:taskKind(),text:$('#practice-prompt-form').elements.teacher_prompt.value,owner:current.owner_id};dirty.clear();Nav.patchURL(new URLSearchParams({kind:inherited.kind}));await render();nextPrompt=inherited;$('#practice-text-quick').elements.instructions.value=inherited.text;$('#practice-create').elements.kind.value=inherited.kind;kindFields();message('同类新题已沿用补充要求，请放入新作答。');return;}
    if(action==='adjust-rules'){const text=$('#practice-adjustment').value.trim();if(!text){message('请先输入一句调整要求。');return;}const field=$('#practice-prompt-form').elements.teacher_prompt;field.value=[field.value,text].filter(Boolean).join(String.fromCharCode(10));dirty.add('practice-prompt-form');if($('#practice-standard-mode'))$('#practice-standard-mode').value='generated';await busyAction(b,grade);return;}
    if(action==='criterion'){criterion();dirty.add('practice-standard-form');return;}if(action==='remove-criterion'){b.closest('[data-criterion]').remove();dirty.add('practice-standard-form');return;}
    if(action==='new'){if(dirty.size&&!confirm('当前表单有未保存内容，确定离开吗？'))return;dirty.clear();Nav.patchURL(new URLSearchParams({single:'1'}));await render();return;}
    if(action==='open'){if(dirty.size&&!confirm('当前表单有未保存内容，确定切换吗？'))return;waiting=false;clearTimeout(poll);await busyAction(b,()=>load(Number(b.dataset.id),true));return;}
    if(action==='text-mode'||action==='image-mode'){$('#practice-image-controls').hidden=action==='text-mode';for(const tab of $$('.practice-answer-modes button'))tab.setAttribute('aria-pressed',String(tab===b));if(action==='text-mode')focusArea('#practice-answer');return;}
    if(action==='fallback-text'){$('#practice-image-controls').hidden=true;focusArea('#practice-answer');message('原图仍保留。请粘贴对应本题的作答并勾选核对，再评分。');return;}
    if(action==='default-prompt'){$('#practice-prompt-form').elements.teacher_prompt.value=current.prompt_settings.default_prompt;dirty.add('practice-prompt-form');return;}
    await busyAction(b,async()=>{const root='/api/practice/'+current.id;
      if(action==='save-text'){await saveAnswer();result();message('核对文字已保存；旧建议随输入变化失效。');}
      if(action==='upload')await uploadImage();
      if(action==='upload-ocr'&&await uploadImage())await recognizeImage();
      if(action==='ocr')await recognizeImage();
      if(action==='grade'||action==='guided-grade')await grade();
      if(action==='resume-rules'){const j=await api('/api/grading-jobs/'+current.standard_request.job.id+'/resume',{method:'POST',body:{}});jobId=j.job.id;await load(current.id);}
    });
    // The shared click helper unlocks its button; async grading stays locked until the saved job ends.
    if(action==='grade'||action==='guided-grade')result();
  });
  function dimensionLabelFor(d,item){
    const ver=item?.binding?.standard?.definition?.source_metadata?.source_version;
    return ['teacher-translation-percent-v1','teacher-translation-percent-v2'].includes(ver)?({semantic:'语义完整性与准确性',grammar:'语法与语言规范性',completeness:'指定词汇运用',expression:'表达地道性与适配性'}[d]||dims[d]||d):(dims[d]||d);
  }
  function buildCorrectionRows(errors,text){
    const chars=Array.from(text||''),rows=[],seen=new Set();
    for(const e of errors||[]){
      const quote=e.quote||e.student_segment||'',fix=e.suggestion||e.suggested_correction||'';
      if(!quote)continue;
      const length=Array.from(quote).length,first=(text||'').indexOf(quote);
      const valid=Number.isInteger(e.start)&&e.start>=0&&e.end===e.start+length&&chars.slice(e.start,e.end).join('')===quote;
      if(!valid&&(first<0||(text||'').indexOf(quote,first+1)>=0))continue;
      const start=valid?e.start:Array.from((text||'').slice(0,first)).length,end=start+length;
      const k=JSON.stringify([start,end,fix]);
      if(seen.has(k))continue;
      seen.add(k);
      rows.push({start,end,quote,fix,reason:e.explanation||e.reason||'',advanced:e.advanced});
    }
    return rows;
  }
  function buildStudentReportHtml(item,options={}){
    const includeRadar=options.includeRadar!==false,includeAdvanced=options.includeAdvanced!==false,includeSample=options.includeSample===true;
    const q=item.question||{},cfg=(()=>{try{return typeof q.writing_config==='string'?JSON.parse(q.writing_config||'{}'):(q.writing_config||{});}catch{return {};}})();
    const kind=q.scoring_mode==='translation'?'translation':(q.kind||item.kind||'essay');
    const titleMap={essay:'英语作文批改反馈（学生版）',translation:'英语中译英批改反馈（学生版）',summary:'英语概要写作批改反馈（学生版）',summary_cloze:'英语概要填空批改反馈（学生版）'};
    const bandNames={b1:'一档',b2:'二档',b3:'三档',b4:'四档',b5:'五档',A:'A档',B:'B档',C:'C档',D:'D档',E:'E档',F:'F档'};
    const proj=item.projection||{},r=item.native?.ai_result||{},text=item.transcript??item.student_answer??'';
    const topic=q.source_text||cfg.requirements||q.context||item.source_text||'';
    const isGeneral=topic.startsWith('通用作文整体评分（未提供原题）')||topic.startsWith('通用作文语言评阅（未提供原题）');
    const rows=buildCorrectionRows(r.errors||item.errors,text).sort((a,b)=>a.start-b.start);
    const chars=Array.from(text);let end=0,markedText='';
    rows.forEach((row,idx)=>{if(row.start<end)return;markedText+=escapeHTML(chars.slice(end,row.start).join(''))+'<span class="sr-mark">'+escapeHTML(row.quote)+'<sup>['+(idx+1)+']</sup></span>';end=row.end;});
    markedText+=escapeHTML(chars.slice(end).join(''));
    const final=item.effective_score_cents!=null;
    const maxPts=final && item.max_points_cents!=null?money(item.max_points_cents):q.points!=null?numberText(q.points):(proj.max_points_cents!=null?numberText(proj.max_points_cents/100):'');
    const score=item.effective_score_cents??proj.suggested_score_cents;
    const totalLine=score!=null?`${money(score)} / ${maxPts} 分`:'部分分项已评（待教师复核总分）';
    const comps=r.component_reviews||item.component_reviews||{};
    const compRows=Object.entries(comps).map(([d,v])=>`<tr><td>${escapeHTML(dimensionLabelFor(d,item))}${v.band_id?'（'+escapeHTML(bandNames[v.band_id]||v.band_id)+'）':''}</td><td>${(v.score_cents==null?'待核':money(v.score_cents))+(r.component_max_scores?.[d]!=null?' / '+numberText(r.component_max_scores[d]):'')+' 分'}</td><td>${escapeHTML(reasonText(v.reason))}</td></tr>`).join('');
    const radarHtml=includeRadar&&kind==='essay'&&!r.partial_result&&proj.suggested_score_cents!=null?`<div class="sr-radar">${scoreRadar(proj,r,false)}</div>`:'';
    const metaBits=[];
    if(item.student_label)metaBits.push(item.student_label);
    if(r.word_count!=null)metaBits.push(`词数：${r.word_count}${kind==='summary'&&r.word_max?' / '+r.word_max:''} 词`);
    if(r.word_range&&(r.word_range[0]!=null||r.word_range[1]!=null))metaBits.push(`要求：${wordRangeLabel(r.word_range)}`);
    if(r.word_count_penalty_enabled===false)metaBits.push('本题不按字数扣分');
    const adjustments=(r.total_adjustments||[]).map(a=>`<p class="sr-adjust">${escapeHTML(a.reason)}${a.delta_cents?'：'+money(a.delta_cents)+' 分':''}</p>`).join('');
    const correctionTable=rows.length?`<section class="sr-section"><h3>逐句修改清单</h3><table class="sr-table"><thead><tr><th>#</th><th>原文片段</th><th>建议修改</th><th>说明</th></tr></thead><tbody>${rows.map((row,i)=>`<tr><td>[${i+1}]</td><td>${escapeHTML(row.quote)}</td><td>${row.fix?escapeHTML(row.fix):'—'}${includeAdvanced&&row.advanced?`<div class="sr-advanced"><strong>进阶表达：</strong>${escapeHTML(row.advanced)}</div>`:''}</td><td>${escapeHTML(row.reason)}</td></tr>`).join('')}</tbody></table></section>`:'';
    const taskFb=(r.task_feedback||[]).length?`<section class="sr-section"><h3>内容与任务提示</h3>${r.task_feedback.map(i=>`<p>${i.task_quote?'<strong>题目要求：</strong>'+escapeHTML(i.task_quote)+' — ':''}${escapeHTML(i.explanation)}</p>`).join('')}</section>`:'';
    const vLabels={met:'已覆盖',partial:'部分覆盖',missing:'遗漏',unknown:'待核'};
    const coverageHtml=kind==='summary'&&(r.coverage||[]).length?`<section class="sr-section"><h3>核心要点覆盖</h3><table class="sr-table"><thead><tr><th>要点</th><th>判定</th><th>学生原文依据</th></tr></thead><tbody>${r.coverage.map(c=>`<tr><td>${escapeHTML(c.requirement)}</td><td>${escapeHTML(vLabels[c.verdict]||c.verdict)}</td><td>${escapeHTML(c.evidence||'—')}</td></tr>`).join('')}</tbody></table></section>`:'';
    const cLabels={acceptable_term:'专名/术语保留（不扣分）',partial_lifting:'局部照搬',sentence_lifting:'整句照抄'};
    const copyingHtml=kind==='summary'&&(r.copying_checks||[]).length?`<section class="sr-section"><h3>照抄与改写建议</h3><table class="sr-table"><thead><tr><th>类型</th><th>学生片段</th><th>建议改写 / 说明</th></tr></thead><tbody>${r.copying_checks.map(c=>`<tr><td>${escapeHTML(cLabels[c.classification]||c.classification)}</td><td>${escapeHTML(c.student_quote||'—')}</td><td>${c.paraphrase_suggestion?'<strong>'+escapeHTML(c.paraphrase_suggestion)+'</strong><br>':''}${escapeHTML(c.explanation||'')}</td></tr>`).join('')}</tbody></table></section>`:'';
    const fLabels={extraneous_info:'原文外观点/拓展',minor_detail:'次要细节冗余',distortion:'逻辑/原意曲解'};
    const faithHtml=kind==='summary'&&(r.faithfulness_issues||[]).length?`<section class="sr-section"><h3>忠实度与去冗余提示</h3>${r.faithfulness_issues.map(f=>`<p><strong>[${escapeHTML(fLabels[f.kind]||f.kind)}]</strong> ${f.quote?escapeHTML(f.quote)+' — ':''}${escapeHTML(f.explanation)}</p>`).join('')}</section>`:'';
    const compressionHtml=kind==='summary'&&r.compression_tip?`<section class="sr-section"><p class="sr-adjust"><strong>超词精简建议：</strong>${escapeHTML(r.compression_tip)}</p></section>`:'';
    const sampleText=r.sample_summary||q.answer||'';
    const sampleHtml=includeSample&&sampleText?`<section class="sr-section sr-sample"><h3>参考改写范文（仅供思路对照）</h3><p>${escapeHTML(sampleText)}</p></section>`:'';
    const sLabels={correct:'正确',partial:'部分正确',incorrect:'错误',blank:'空白',unknown:'待核',language_error:'语言错误',spelling_error:'拼写错误'};
    const slotsHtml=kind==='summary_cloze'&&(r.slot_results||[]).length?`<section class="sr-section"><h3>逐空评价</h3><table class="sr-table"><thead><tr><th>空位</th><th>学生作答</th><th>判定</th><th>得分</th><th>说明</th></tr></thead><tbody>${r.slot_results.map(s=>`<tr><td>${escapeHTML(s.slot_id)}</td><td>${escapeHTML(s.student_answer||'（空白）')}</td><td>${escapeHTML(sLabels[s.verdict]||s.verdict)}</td><td>${s.suggested_score_cents==null?'待核':money(s.suggested_score_cents)+' / '+money(s.total_score_cents)+' 分'}</td><td>${escapeHTML(s.explanation||'')}</td></tr>`).join('')}</tbody></table></section>`:'';
    const firstChange=r.next_steps?.[0]||item.priority_action?`<section class="sr-section sr-priority"><h3>最优先修改建议</h3><p>${escapeHTML(r.next_steps?.[0]||item.priority_action)}</p></section>`:'';
    return `<article class="student-report-sheet"><header class="sr-header"><div><h2>${escapeHTML(titleMap[kind]||'英语作业批改反馈（学生版）')}</h2>${metaBits.length?`<p class="sr-meta">${escapeHTML(metaBits.join(' · '))}</p>`:''}</div><div class="sr-score-box"><span>${final?(item.score_source==='teacher'?'最终得分（人工）':'最终得分'):'参考得分'}</span><strong>${escapeHTML(totalLine)}</strong></div></header>${topic?`<section class="sr-section sr-topic"><h3>题目要求</h3><p>${escapeHTML(isGeneral?'通用作文整体评阅（未提供原题）':topic)}</p></section>`:''}${r.feedback||item.feedback?`<section class="sr-section"><h3>整体评语</h3><p>${escapeHTML(r.feedback||item.feedback)}</p></section>`:''}${firstChange}${adjustments}${compressionHtml}${compRows?`<section class="sr-section"><h3>${final && item.score_source==='teacher'?'AI 分项评价（供参考）':'分项评价'}</h3><table class="sr-table"><thead><tr><th>维度</th><th>得分</th><th>评语</th></tr></thead><tbody>${compRows}</tbody></table></section>`:''}${radarHtml}${coverageHtml}${copyingHtml}${faithHtml}${slotsHtml}${taskFb}<section class="sr-section"><h3>学生原文（含标注位置）</h3><div class="sr-essay">${markedText}</div></section>${correctionTable}${sampleHtml}<footer class="sr-footer">本报告为 AI 辅助学习反馈，仅供订正参考；最终成绩以教师评定为准。</footer></article>`;
  }
  function openFeedbackDialog(item){
    let dialog=document.getElementById('practice-feedback-dialog');
    if(!dialog){
      dialog=document.createElement('dialog');dialog.id='practice-feedback-dialog';dialog.className='practice-feedback-dialog';
      dialog.innerHTML=`<div class="practice-feedback-head"><strong>反馈本题批改问题</strong><button type="button" class="btn small" data-fb-close>关闭</button></div><form class="practice-feedback-body" id="practice-feedback-form"><div class="practice-feedback-context" id="practice-fb-context"></div><label class="field">问题类型<select name="category"><option value="score_bias">评分偏高 / 偏低</option><option value="missing_or_copy">要点遗漏或抄写误判</option><option value="ocr_error">图片识别问题</option><option value="ui_or_feature">界面或功能建议</option><option value="other">其他问题</option></select></label><label class="field">您认为的合理分数（选填）<input name="teacher_score" type="number" min="0" step="0.5" placeholder="留空则沿用已保存的教师调整分"></label><label class="field">具体说明（必填）<textarea name="message" rows="4" maxlength="2000" required placeholder="例如：这道上海一模概要第 4 句学生已经用 own words 转述了原因，但 AI 判成了 partial_lifting。"></textarea></label><div class="button-row"><button type="submit" class="btn primary small">提交反馈（自动附带本题上下文）</button><span id="practice-fb-status" class="tiny muted" role="status"></span></div></form>`;
      document.body.append(dialog);
      dialog.addEventListener('click',e=>{if(e.target.closest('[data-fb-close]')||e.target===dialog)dialog.close();});
      dialog.querySelector('#practice-feedback-form').addEventListener('submit',async e=>{
        e.preventDefault();
        const f=e.target,status=dialog.querySelector('#practice-fb-status'),btn=f.querySelector('[type=submit]');
        const pid=Number(dialog.dataset.practiceId);
        const body={category:f.elements.category.value,message:f.elements.message.value.trim()};
        if(f.elements.teacher_score.value.trim()!=='')body.teacher_score=Number(f.elements.teacher_score.value);
        btn.disabled=true;status.textContent='正在提交…';
        try{
          await api(`/api/practice/${pid}/feedback`,{method:'POST',body});
          status.textContent='已保存，已自动绑定本题试卷上下文。';
          f.elements.message.value='';
          await loadFeedbackList();
          message('感谢反馈！已自动记录本题编号、作答、AI 评分与版本信息。');
          setTimeout(()=>dialog.close(),500);
        }catch(err){status.textContent=err.message;}
        finally{btn.disabled=false;}
      });
    }
    const q=item.question||{},kind=q.scoring_mode==='translation'?'translation':(q.kind||'essay');
    const proj=item.projection||{},r=item.native?.ai_result||{};
    dialog.dataset.practiceId=String(item.id);
    dialog.querySelector('#practice-fb-context').textContent=`将自动附带：试卷 #${item.id} · ${labels[kind]||kind} · AI 建议 ${proj.suggested_score_cents!=null?money(proj.suggested_score_cents)+'/'+numberText(q.points)+'分':'未出分'}${item.comparison?.score_cents!=null?' · 教师分 '+money(item.comparison.score_cents)+'分':''}${r.prompt_revision?' · '+r.prompt_revision:''}`;
    const scoreInput=dialog.querySelector('[name="teacher_score"]');
    scoreInput.max=numberText(q.points);
    scoreInput.value=item.comparison?.score_cents!=null?String(item.comparison.score_cents/100):'';
    dialog.querySelector('#practice-fb-status').textContent='';
    if(typeof dialog.showModal==='function'){if(!dialog.open)dialog.showModal();}
    else dialog.setAttribute('open','');
  }
  function openStudentReport(item){
    let printRoot=document.getElementById('student-report-print-root');
    if(!printRoot){printRoot=document.createElement('div');printRoot.id='student-report-print-root';document.body.append(printRoot);}
    let dialog=document.getElementById('student-report-dialog');
    if(!dialog){
      dialog=document.createElement('dialog');dialog.id='student-report-dialog';dialog.className='student-report-dialog';
      dialog.innerHTML='<div class="sr-dialog-bar"><strong>学生版批改报告预览</strong><div class="sr-dialog-controls"><label><input type="checkbox" data-sr-opt="radar" checked>含三维评分图</label><label><input type="checkbox" data-sr-opt="advanced" checked>含进阶表达</label><label><input type="checkbox" data-sr-opt="sample">附参考改写范文</label><button type="button" class="btn primary small" data-sr-print>打印 / 另存为 PDF</button><button type="button" class="btn small" data-sr-close>关闭</button></div></div><div class="sr-dialog-body"></div>';
      document.body.append(dialog);
      dialog.addEventListener('click',e=>{
        if(e.target.closest('[data-sr-close]')||e.target===dialog)dialog.close();
        if(e.target.closest('[data-sr-print]'))window.print();
      });
    }
    const barTitle=dialog.querySelector('.sr-dialog-bar strong');
    if(barTitle)barTitle.textContent='学生版批改报告预览';
    const renderBoth=()=>{
      const opts={includeRadar:dialog.querySelector('[data-sr-opt="radar"]').checked,includeAdvanced:dialog.querySelector('[data-sr-opt="advanced"]').checked,includeSample:dialog.querySelector('[data-sr-opt="sample"]').checked};
      const html=buildStudentReportHtml(item,opts);
      dialog.querySelector('.sr-dialog-body').innerHTML=html;
      printRoot.innerHTML=html;
    };
    const q=item.question||{},r=item.native?.ai_result||{},kind=q.scoring_mode==='translation'?'translation':(q.kind||item.kind||'essay');
    const radarOpt=dialog.querySelector('[data-sr-opt="radar"]');
    radarOpt.closest('label').hidden=kind!=='essay';
    const sampleOpt=dialog.querySelector('[data-sr-opt="sample"]');
    sampleOpt.checked=false;
    sampleOpt.closest('label').hidden=!(r.sample_summary||q.answer);
    dialog.onchange=renderBoth;
    renderBoth();
    if(typeof dialog.showModal==='function'){if(!dialog.open)dialog.showModal();}
    else dialog.setAttribute('open','');
  }
  function openBatchStudentReport(items,headingTitle='',groupLabel='全班'){
    if(!Array.isArray(items)||!items.length)return;
    let printRoot=document.getElementById('student-report-print-root');
    if(!printRoot){printRoot=document.createElement('div');printRoot.id='student-report-print-root';document.body.append(printRoot);}
    let dialog=document.getElementById('student-report-dialog');
    if(!dialog){
      dialog=document.createElement('dialog');dialog.id='student-report-dialog';dialog.className='student-report-dialog';
      dialog.innerHTML='<div class="sr-dialog-bar"><strong>学生版批改报告预览</strong><div class="sr-dialog-controls"><label><input type="checkbox" data-sr-opt="radar" checked>含三维评分图</label><label><input type="checkbox" data-sr-opt="advanced" checked>含进阶表达</label><label><input type="checkbox" data-sr-opt="sample">附参考改写范文</label><button type="button" class="btn primary small" data-sr-print>打印 / 另存为 PDF</button><button type="button" class="btn small" data-sr-close>关闭</button></div></div><div class="sr-dialog-body"></div>';
      document.body.append(dialog);
      dialog.addEventListener('click',e=>{
        if(e.target.closest('[data-sr-close]')||e.target===dialog)dialog.close();
        if(e.target.closest('[data-sr-print]'))window.print();
      });
    }
    const barTitle=dialog.querySelector('.sr-dialog-bar strong');
    if(barTitle)barTitle.textContent=`${groupLabel}学生版 PDF 预览（共 ${items.length} 份${headingTitle?' · '+headingTitle:''}）`;
    const hasEssay=items.some(it=>(it.question?.kind||it.kind)==='essay');
    const hasSample=items.some(it=>it.native?.ai_result?.sample_summary||it.question?.answer);
    const radarOpt=dialog.querySelector('[data-sr-opt="radar"]');
    radarOpt.closest('label').hidden=!hasEssay;
    const sampleOpt=dialog.querySelector('[data-sr-opt="sample"]');
    sampleOpt.checked=false;
    sampleOpt.closest('label').hidden=!hasSample;
    const renderAll=()=>{
      const opts={includeRadar:radarOpt.checked,includeAdvanced:dialog.querySelector('[data-sr-opt="advanced"]').checked,includeSample:sampleOpt.checked};
      const html=items.map(it=>`<div class="sr-batch-page">${buildStudentReportHtml(it,opts)}</div>`).join('');
      dialog.querySelector('.sr-dialog-body').innerHTML=html;
      printRoot.innerHTML=html;
    };
    dialog.onchange=renderAll;
    renderAll();
    if(typeof dialog.showModal==='function'){if(!dialog.open)dialog.showModal();}
    else dialog.setAttribute('open','');
  }
  return{render,hasDirty:()=>location.pathname==='/practice'&&(dirty.size>0||typeof PracticeBatch!=='undefined'&&PracticeBatch.hasDirty()),scoreBars,scoreRadar,diffWords,buildCorrectionRows,dimensionLabelFor,reasonText,wordRangeLabel,buildStudentReportHtml,openStudentReport,openBatchStudentReport};
})();
