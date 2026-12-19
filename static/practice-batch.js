/* Whole-material workbench. Individual engines and detail pages remain authoritative. */
const PracticeBatch=(()=>{
  let doc=null,mode='questions',selected=null,filter='all',dirty=false,version=0,timer=null,createKey='',runKey='',imageKey='',imageMode=false,editing=false;
  const labels={translation:'中译英',summary_cloze:'概要填空',summary:'概要写作',essay:'应用文写作',mixed:'综合题型'};
  const titles={questions:['导入题目','整套题目与教师参考答案'],answers:['导入学生作答','整套学生答案，按题号对应'],combined:['题目＋作答一起导入','混合材料自动整理']};
  const icons={questions:'<path d="M6 3h8l4 4v14H6zM14 3v5h5M9 12h6M9 16h6"/>',answers:'<path d="M7 3h10v18H5V5h2M8 3v4h8V3M8 11h6M8 15h6M8 18h4"/>',combined:'<path d="m3 7 9-4 9 4-9 4zM3 12l9 4 9-4M3 17l9 4 9-4"/>'};
  const fresh=()=>({materials:{questions:'',answers:'',combined:'',reference:''},rows:[],answers:[],kind:'translation',points:5,source_mode:'questions',teacher_prompt:'',image_ids:[],images_verified:false,job:null,results:[]});
  const uid=()=>crypto.randomUUID(),e=v=>escapeHTML(v),$q=s=>document.querySelector(s),$$q=s=>[...document.querySelectorAll(s)],live=()=>version===state.routeVersion&&location.pathname==='/practice'&&!new URLSearchParams(location.search).has('id')&&!new URLSearchParams(location.search).has('single')&&(new URLSearchParams(location.search).has('batch')||new URLSearchParams(location.search).get('view')==='batch');
  const message=t=>{if($q('#batch-message'))$q('#batch-message').textContent=t;};
  function capture(){if(!$q('#batch-material'))return;doc.materials[mode]=$q('#batch-material').value;doc.materials.reference=$q('#batch-reference').value;doc.teacher_prompt=$q('#batch-prompt').value;doc.kind=$q('#batch-kind').value;doc.points=Number($q('#batch-points').value);doc.images_verified=$q('#batch-image-verified').checked;}
  function body(){return {revision:doc.revision,materials:doc.materials,kind:doc.kind,points:doc.points,source_mode:mode,teacher_prompt:doc.teacher_prompt,image_ids:doc.image_ids,images_verified:doc.images_verified};}
  async function save(parse=false){capture();if(!doc.id){const created=await api('/api/practice/batches',{method:'POST',body:{request_key:createKey}});doc.id=created.id;doc.revision=created.revision;Nav.patchURL(new URLSearchParams({batch:String(doc.id)}));}
    doc=await api('/api/practice/batches/'+doc.id,{method:'PUT',body:{...body(),parse}});dirty=false;runKey=uid();if(parse){selected=doc.rows.find(r=>!r.ready)?.row_id||doc.rows[0]?.row_id;editing=false;}paint();message(parse?'已整理；正常对应的题目无需逐题操作。':'草稿已保存，未调用评分模型。');await history();}
  async function render(){clearTimeout(timer);version=state.routeVersion;dirty=false;editing=false;filter='all';imageMode=false;createKey=uid();runKey=uid();imageKey=uid();
    const id=Number(new URLSearchParams(location.search).get('batch'));doc=id?await api('/api/practice/batches/'+id):fresh();if(!live())return;
    const params=new URLSearchParams(location.search);
    if(!doc.id&&params.get('combined')==='1'){
      doc.source_mode='combined';const draft=PracticeEntry.combinedDraft();if(draft){doc.materials.combined=draft.text;if(draft.imageId){doc.image_ids=[draft.imageId];doc.images_verified=false;}}
      const kind=params.get('kind');
      doc.kind=kind==='application'?'essay':labels[kind]?kind:'mixed';
      doc.points=['essay','application'].includes(kind)?25:kind==='summary'?10:kind==='summary_cloze'?2:5;
    }
    mode=doc.source_mode||'questions';selected=doc.rows[0]?.row_id;paint();await history();schedule();}
  function paint(){if(!live())return;const working=doc.job&&['queued','running','interrupted'].includes(doc.job.state),ready=doc.rows.filter(r=>r.ready).length;
    $q('#breadcrumb').textContent='工作台 / 单独批改';
    $q('#main').innerHTML=`<div class="batch-head"><div><h1>整组材料试批</h1><p class="muted">按题号核对后一起批改，建议不计入班级成绩。</p></div><div class="button-row"><button class="btn" data-batch="history">历史记录</button><button class="btn" data-batch="new">新一组</button><a class="btn" href="/practice?single=1" data-nav>返回单题试批</a></div></div>
      ${!$q('meta[name=practice-enabled]')?'<p class="notice">当前环境未启用试批，请使用隔离试批地址。</p>':''}
      ${$q('meta[name=practice-mock]')?'<p class="notice">隔离演示 · Mock，识别与评分均为合成回复，不代表真实评分质量。</p>':''}
      <ol class="batch-steps" aria-label="批改步骤"><li class="done">1 导入材料</li><li class="${doc.job?'done':'current'}">2 核对对应</li><li class="${doc.job?'current':''}">3 查看批改</li></ol>
      <div class="batch-sources" role="group" aria-label="材料入口">${Object.entries(titles).map(([k,v])=>`<button data-batch="mode" data-mode="${k}" class="batch-source ${mode===k?'selected':''}" aria-pressed="${mode===k}"><svg class="batch-source-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">${icons[k]}</svg><strong>${v[0]}</strong><span>${v[1]}</span>${doc.materials[k]?'<small>已放入材料</small>':''}</button>`).join('')}</div>
      <div id="batch-message" class="batch-message" role="status" aria-live="polite"></div>
      <div class="batch-workspace"><section class="card batch-material-panel"><div class="card-content"><div class="batch-panel-heading"><h2>原始材料</h2><span>${dirty?'有未保存修改':doc.id?'草稿已保存':'文字解析不调用模型'}</span></div>
      <div class="batch-toolbar"><div class="button-row"><button class="btn ${!imageMode?'is-active':''}" data-batch="text">粘贴文字</button><button class="btn ${imageMode?'is-active':''}" data-batch="image">上传图片</button></div><div class="batch-options"><label>题型<select id="batch-kind">${Object.entries(labels).map(([k,v])=>`<option value="${k}" ${doc.kind===k?'selected':''}>${v}</option>`).join('')}</select></label><label>每题满分<input id="batch-points" type="number" min="0.01" max="1000" step="0.01" value="${doc.points}"></label></div></div>
      <div id="batch-image-panel" ${imageMode?'':'hidden'}><label class="field batch-drop">拖入图片，或选择本次材料图片（JPG / PNG）<input id="batch-image" type="file" accept="image/png,image/jpeg"></label><button class="btn" data-batch="ocr">识别并放入当前材料（可能计费）</button><p class="tiny muted">图片仅在点击识别后发送。识别后请核对文字，失败或未知不会自动重试。<a href="/practice?single=1" data-nav>识别记录与异常核查</a></p></div>
      <label class="field batch-input-label">${titles[mode][0]}<textarea id="batch-material" maxlength="200000" rows="9" placeholder="${mode==='answers'?'一次粘贴全部学生答案，例如：\n1. She followed…\n2. According to…':mode==='combined'?'题目\n1. 中文原题…\n参考答案\n1. 教师参考译文…\n学生作答\n1. 学生英文答案…':'一次粘贴整套题目，例如：\n1. 她步她父亲的后尘……（follow）\n2. 根据内部消息……（compare）'}">${e(doc.materials[mode])}</textarea></label>
      <p class="tiny muted">可一次放入多题。学生作答与教师参考答案分别保存；题号缺失或重复会提示核对。</p>
      <details class="batch-reference"><summary>教师参考答案（可整套补充，与学生作答分开）</summary><label class="field">按题号粘贴教师参考译文 / 范文<textarea id="batch-reference" maxlength="200000" rows="4">${e(doc.materials.reference)}</textarea></label></details>
      <label class="inline-check" ${doc.image_ids.length?'':'hidden'}><input id="batch-image-verified" type="checkbox" ${doc.images_verified?'checked':''}>我已核对图片识别文字及题目、作答的区分</label>
      <div class="batch-parse-row"><button class="btn primary" data-batch="parse" ${working?'disabled':''}>整理并对应整套材料</button><span class="tiny muted">不会开始评分</span></div></div></section>
      <section class="card batch-pair-panel"><div class="card-content"><div class="batch-panel-heading"><h2>对应结果</h2><span>按题号整理</span></div><p class="batch-counts">${doc.rows.length} 道题 · <span>${ready} 题已对应</span> · <b>${doc.rows.length-ready} 题待核对</b></p><div class="batch-filters"><button class="${filter==='all'?'active':''}" data-batch="filter" data-filter="all">全部 ${doc.rows.length}</button><button class="${filter==='pending'?'active':''}" data-batch="filter" data-filter="pending">待核对 ${doc.rows.length-ready}</button></div><div id="batch-pair-content"></div>${doc.answers.some(a=>!doc.rows.some(r=>r.answer_id===a.answer_id))?`<details class="batch-reference"><summary>未对应作答 ${doc.answers.filter(a=>!doc.rows.some(r=>r.answer_id===a.answer_id)).length} 份（保留原文，不参与评分）</summary>${doc.answers.filter(a=>!doc.rows.some(r=>r.answer_id===a.answer_id)).map(a=>'<p class="practice-result">'+e(a.text)+'</p>').join('')}</details>`:''}</div></section></div>
      <div class="batch-prompt"><label for="batch-prompt">补充批改要求（选填）</label><textarea id="batch-prompt" maxlength="8000" rows="2" placeholder="例如：接受合理改写，重点检查漏译，同一问题不重复扣分。">${e(doc.teacher_prompt)}</textarea><button class="btn" data-batch="previous">复用上次要求</button></div>
      <details class="batch-rule-note"><summary>查看评分说明</summary><p>翻译按各个考点分别计分，写作按题型分项评分。可在单题详情中调整标准。AI 建议分经教师确认后才计入成绩。</p><p class="tiny">新题首次批改会先生成评分细则，再评分，可能产生两次费用。后续可沿用已有细则。</p>${document.querySelector('a.nav-item[href="/settings"]')?'<a href="/ai-settings" data-nav>AI 服务设置</a> · <a href="/settings" data-nav>图片识别设置</a>':''}</details>
      <section id="batch-results"></section><details id="batch-history" class="card"><summary>历史记录</summary><div id="batch-history-list" class="card-content"></div></details>
      <div class="batch-footer"><div><strong>已就绪 ${ready} 题</strong> · <span>待核对 ${doc.rows.length-ready} 题</span><small>待核对题目不会自动评分；AI 仅提供建议。</small></div><div class="button-row"><button class="btn" data-batch="save" ${working?'disabled':''}>保存草稿</button><button class="btn primary" data-batch="grade" ${working||!ready?'disabled':''}>${working?'正在后台批改…':'开始批改已确认 '+ready+' 题'}</button></div></div>`;
    PracticeEntry.batch(doc.rows.length>0);pair();results();if(working)$$q('#batch-material,#batch-reference,#batch-prompt,#batch-kind,#batch-points,#batch-image-verified').forEach(el=>el.disabled=true);
  }
  function pair(){const rows=doc.rows.filter(r=>filter!=='pending'||!r.ready);if(!rows.some(r=>r.row_id===selected))selected=rows[0]?.row_id;
    const host=$q('#batch-pair-content'),r=rows.find(r=>r.row_id===selected);
    if(!r){host.innerHTML=`<div class="batch-empty">${doc.rows.length?'没有待核对项目，可以统一开始批改。':'放入材料后，题目和学生作答会在这里对应展示。'}${!doc.rows.length&&doc.answers.length?'<p>已保留 '+doc.answers.length+' 份作答，请继续导入题目。</p>':''}</div>`;return;}
    const q=r.question,working=doc.job&&['queued','running','interrupted'].includes(doc.job.state);
    host.innerHTML=`<div class="batch-pair-layout"><nav class="batch-question-nav" aria-label="题号">${rows.map(x=>`<button class="${x.row_id===selected?'active':''} ${x.ready?'ready':'pending'}" data-batch="select" data-row="${x.row_id}" aria-pressed="${x.row_id===selected}">${e(String(x.number))}<span class="sr-only">${x.ready?'已对应':'待核对'}</span></button>`).join('')}</nav><article class="batch-question"><div class="batch-panel-heading"><h3>第 ${e(String(r.number))} 题 · ${e(labels[q.kind]||'待分类')}</h3><span class="batch-status ${r.ready?'ready':'pending'}">${r.ready?'已对应':'待核对'}</span></div>
      ${editing?`<form id="batch-row-form"><label class="field">题型<select name="kind">${Object.entries(labels).filter(([k])=>k!=='mixed').map(([k,v])=>`<option value="${k}" ${q.kind===k?'selected':''}>${v}</option>`).join('')}</select></label><label class="field">满分<input name="points" type="number" value="${q.points}" min="0.01" max="1000" step="0.01"></label>${Object.entries({source_text:'中文原题',reference:'教师参考答案',requirements:'题目要求',source_passage:'概要原文',template:'逐空模板'}).map(([k,v])=>`<label class="field">${v}<textarea name="${k}" rows="2" maxlength="4000">${e(q[k])}</textarea></label>`).join('')}<label class="field">内容要点（一行一条）<textarea name="key_points" rows="3">${e(q.key_points.join('\n'))}</textarea></label><label class="field">学生作答<textarea name="student_answer" rows="3" maxlength="20000">${e(r.student_answer)}</textarea></label><button type="submit" class="btn primary">保存本题</button></form>`:
      `<label>${q.kind==='translation'?'中文题目':'题目要求'}</label><p class="practice-result">${e(q.source_text||q.requirements||q.source_passage||q.template)}</p><div class="batch-panel-heading"><label>对应的学生作答</label><button class="batch-link" data-batch="locate">定位原文 ↗</button></div><p class="practice-result batch-student">${e(r.student_answer||'尚未确认对应作答')}</p>
       ${r.issues.length?'<div class="batch-warning">'+r.issues.map(e).join('；')+'</div>':'<p class="batch-success">已按原题号对应，无需逐题操作。</p>'}
       <details class="batch-change-mapping" ${r.ready?'':'open'}><summary>选择／更换对应作答</summary><div class="batch-mapping"><label class="field">实际导入的学生作答<select id="batch-answer-choice"><option value="">请选择实际作答</option>${doc.answers.map(a=>`<option value="${a.answer_id}" ${a.answer_id===r.answer_id?'selected':''}>${a.number==null?'未编号':'第'+a.number+'题'} · ${e(a.text.slice(0,100))}</option>`).join('')}</select></label><button class="btn ${!r.ready?'primary':''}" data-batch="confirm" ${working?'disabled':''}>确认对应</button></div></details><div class="button-row"><button class="batch-link" data-batch="edit" ${working?'disabled':''}>编辑本题材料与作答</button>${r.ready?'<button class="batch-link" data-batch="detail" '+(working?'disabled':'')+'>本题细则与详细试批</button>':''}</div>
       <details class="batch-reference"><summary>教师参考答案 · ${q.reference?'已导入':'选填'}</summary><p class="practice-result">${e(q.reference||'翻译需教师参考译文；可在左侧整套补充，或编辑本题。')}</p></details>`}</article></div>`;
  }
  function results(){const host=$q('#batch-results');if(!doc.job){host.innerHTML='';return;}const j=doc.job,suggested=doc.results.filter(r=>r.projection?.suggested_score_cents!=null).length;
    host.innerHTML=`<section class="card"><div class="card-content"><div class="batch-panel-heading"><h2>本组批改结果</h2><span>${j.completed} / ${j.total} 题已处理</span></div><progress value="${j.completed}" max="${j.total||1}" aria-label="处理进度"></progress><p>${j.state==='done'?'批改完成：'+suggested+' 题已有建议分'+(suggested<j.total?'，'+(j.total-suggested)+' 题尚未出分。':'。'):e(j.message)}</p><p class="tiny muted">${j.state==='done'&&suggested<j.total?'未取得建议的题目不按0分统计，请查看对应原因。':'AI 已提供建议，老师可按需要查看批注或改判。'}</p>${!['queued','running','interrupted'].includes(j.state)&&doc.kind==='translation'&&doc.results.some(r=>r.practice_id&&r.projection?.suggested_score_cents==null)?'<button class="btn" data-batch="recheck">核对本组已保存回复（不调用AI）</button>':''}${doc.results.map(r=>{const p=r.projection||{},n=r.native||{},score=p.suggested_score_cents;return `<article class="batch-result-row"><div><strong>第 ${e(String(r.number))} 题</strong> <span class="batch-status ${score==null?'pending':'ready'}">${score==null?(p.execution_state==='not_requested'&&r.outcome==='needs_review'?'准备未完成':({failed:'评分未完成',unknown:'结果未知',requesting:'正在评分',not_requested:'待处理'})[p.execution_state])||'需复核':'建议 '+numberText(score/100)+' 分'}</span><p class="tiny">${e(score!=null?(n.ai_result?.overall_feedback||n.ai_result?.feedback||'本题建议已保存'):n.ai_result?.review_reason?((n.ai_result.overall_feedback||n.ai_result.feedback||'批注已保存。')+' 本题需教师核对，暂不计分。'):n.ai_result?.receipt_recheck?(n.ai_result.overall_feedback||n.ai_result.feedback||'已本地复核'):(r.message||r.validation_failure?.message||n.error||n.ai_result?.overall_feedback||n.ai_result?.feedback||''))}</p></div>${r.practice_id?`<a class="btn" href="/practice?id=${r.practice_id}&batch=${doc.id}" data-nav>查看批注／详细复核</a>`:'<span class="tiny muted">请编辑本题材料后处理</span>'}</article>`;}).join('')}${(j.state==='failed'||j.state==='interrupted'&&!j.waiting_for_child)?'<button class="btn" data-batch="resume">继续原后台任务（不重发未知单元）</button>':''}</div></section>`;
  }
  async function history(){if(!live()||!$q('#batch-history-list'))return;const [b,p]=await Promise.all([api('/api/practice/batches'),api('/api/practice')]);if(!live())return;
    $q('#batch-history-list').innerHTML=b.batches.map(x=>`<p><a href="/practice?batch=${x.id}" data-nav>整组 #${x.id} · ${e(dateText(x.created_at))}</a></p>`).join('')+p.sessions.map(x=>`<p><a href="/practice?id=${x.id}" data-nav>${e(labels[x.kind]||x.kind)} #${x.id}</a></p>`).join('')||'暂无记录。';}
  function schedule(){clearTimeout(timer);if(!live()||!doc.job||!['queued','running','interrupted'].includes(doc.job.state))return;
    timer=setTimeout(async()=>{try{const updated=await api('/api/practice/batches/'+doc.id);if(!live())return;doc=updated;paint();schedule();}catch{message('进度暂时读取失败；后台记录保留，请刷新查看，不会自动重发评分。');}},1000);}
  async function startBatch(){
    capture();if(dirty)await save(false);
    const ids=doc.rows.filter(row=>row.ready).map(row=>row.row_id);
    if(!ids.length)throw Error('请先整理材料并完成对应核对');
    await api('/api/practice/batches/'+doc.id+'/grade',{method:'POST',body:{revision:doc.revision,request_key:runKey,row_ids:ids}});
    doc=await api('/api/practice/batches/'+doc.id);dirty=false;paint();message('已提交后台批改，刷新只读取进度。');schedule();
  }
  function importMaterial(text,image){
    capture();doc.materials[mode]=text;
    if(image){doc.image_ids=[...new Set([...doc.image_ids,image.id])];doc.images_verified=false;}
    dirty=true;imageMode=false;paint();message(image?'识别文字已放入材料，请对照原图核对并勾选确认。':'文件文字已放入材料，点击开始批改会先整理对应。');
  }
  async function act(button,fn){await busyAction(button,async()=>{try{await fn();}catch(err){message(err.message);}});}
  document.addEventListener('input',ev=>{if(ev.target.closest('#batch-material,#batch-reference,#batch-prompt,#batch-kind,#batch-points,#batch-image-verified,#batch-row-form'))dirty=true;});
  document.addEventListener('change',ev=>{if(ev.target.id==='batch-image')imageKey=uid();});
  document.addEventListener('dragover',ev=>{if(live()&&ev.target.closest('.batch-material-panel')&&ev.dataTransfer?.types.includes('Files'))ev.preventDefault();});
  document.addEventListener('drop',ev=>{if(!live()||!ev.target.closest('.batch-material-panel')||!ev.dataTransfer?.files.length)return;ev.preventDefault();const file=ev.dataTransfer.files[0];if(!['image/png','image/jpeg'].includes(file.type)){message('请选择 JPG 或 PNG 图片。');return;}capture();imageMode=true;paint();const transfer=new DataTransfer();transfer.items.add(file);$q('#batch-image').files=transfer.files;imageKey=uid();message('图片已选择，尚未发送；点击识别后才会调用 OCR。');});
  document.addEventListener('submit',ev=>{if(ev.target.id!=='batch-row-form')return;ev.preventDefault();const form=ev.target;act(form.querySelector('[type=submit]'),async()=>{const q={...doc.rows.find(r=>r.row_id===selected).question};for(const k of Object.keys(q))q[k]=k==='points'?Number(form.elements[k].value):k==='key_points'?form.elements[k].value.split('\n').map(x=>x.trim()).filter(Boolean):form.elements[k].value;
    doc=await api('/api/practice/batches/'+doc.id,{method:'PUT',body:{revision:doc.revision,row_id:selected,question:q,student_answer:form.elements.student_answer.value,confirm:true}});dirty=false;editing=false;paint();message('本题已保存，未开始评分。');});});
  document.addEventListener('click',ev=>{const b=ev.target.closest('[data-batch]');if(!b||state.busy||!live())return;const action=b.dataset.batch;
    if(action==='mode'){capture();mode=b.dataset.mode;editing=false;imageMode=false;paint();return;}
    if(action==='text'||action==='image'){capture();imageMode=action==='image';paint();return;}
    if(action==='select'){if(editing&&dirty&&!confirm('本题编辑尚未保存，确定切换？'))return;capture();selected=b.dataset.row;editing=false;pair();return;}
    if(action==='filter'){capture();filter=b.dataset.filter;paint();return;}
    if(action==='edit'){capture();editing=!editing;pair();return;}
    if(action==='locate'){const r=doc.rows.find(r=>r.row_id===selected),text=r.student_answer,raw=$q('#batch-material'),i=raw.value.indexOf(text);if(i>=0){raw.focus();raw.setSelectionRange(i,i+text.length);raw.scrollIntoView({block:'center',behavior:'instant'});}else message('这份作答在其他材料入口中；切换到学生作答或综合材料可查看原文。');return;}
    if(action==='history'){$q('#batch-history').open=true;$q('#batch-history').scrollIntoView({block:'center'});history();return;}
    if(action==='new'){if(dirty&&!confirm('有未保存材料，确定开始新一组？'))return;Nav.patchURL(new URLSearchParams({view:'batch'}));render();return;}
    act(b,async()=>{
      if(action==='save')await save(false);
      if(action==='parse'){
        await save(true);
        if(doc.rows.length&&doc.rows.every(row=>row.ready)) await startBatch();
        else message('材料已整理，请核对未对应项，再批改已确认题目。');
      }
      if(action==='confirm'){const id=$q('#batch-answer-choice').value;if(!id)throw Error('请先选择对应的学生作答');capture();if(dirty)await save(false);doc=await api('/api/practice/batches/'+doc.id,{method:'PUT',body:{revision:doc.revision,row_id:selected,answer_id:id,confirm:true}});dirty=false;if(filter==='pending'&&doc.rows.every(r=>r.ready))filter='all';paint();message('已确认对应；仍缺少的评分材料会继续提示。');}
      if(action==='previous'){const h=await api('/api/practice/batches');const old=h.batches.find(x=>x.id!==doc.id);if(!old)throw Error('当前账号还没有上一组要求');const previous=await api('/api/practice/batches/'+old.id);$q('#batch-prompt').value=previous.teacher_prompt;dirty=true;message('已填入上一组补充要求，请核对后使用。');}
      if(action==='grade')await startBatch();
      if(action==='recheck'){if(dirty)throw Error('请先保存材料修改；旧回复不能用于新作答');let checked=0;const issues=[];for(const r of doc.results){if(!r.practice_id||r.projection?.suggested_score_cents!=null)continue;try{const p=await api('/api/practice/'+r.practice_id),a=p.history[0];if(!a)continue;await api('/api/practice/'+p.id+'/recheck-translation-result',{method:'POST',body:{attempt_id:a.id,expected_input_hash:a.input_hash,revision:p.revision}});checked++;}catch(err){issues.push('第'+r.number+'题：'+err.message);}}doc=await api('/api/practice/batches/'+doc.id);paint();message('已本地核对 '+checked+' 题，未调用AI。'+(issues.length?issues.join('；'):'仍标记需复核的题目需要教师判断。'));}
      if(action==='resume'){await api('/api/grading-jobs/'+doc.job.id+'/resume',{method:'POST',body:{}});doc=await api('/api/practice/batches/'+doc.id);paint();schedule();}
      if(action==='detail'){capture();if(dirty)await save(false);const p=await api('/api/practice/batches/'+doc.id+'/rows/'+selected+'/detail',{method:'POST',body:{revision:doc.revision}});location.href='/practice?id='+p.practice_id+'&batch='+doc.id;}
      if(action==='ocr'){capture();const file=$q('#batch-image').files[0];if(!file)throw Error('请先选择 JPG 或 PNG 图片');if(!confirm('将发送这张图片到已配置的 OCR 服务，可能计费。识别后须核对，不会开始评分。继续吗？'))return;
        const data=new FormData();data.append('image',file);data.append('request_key',imageKey);const r=await api('/api/practice/import-image',{method:'POST',body:data});
        if(r.state!=='succeeded')throw Error(r.error||'识别未完成，未修改已有材料；请在单题导入历史核查未知请求，不要重复发送。');
        doc.materials[mode]=[doc.materials[mode],r.text].filter(Boolean).join('\n');doc.image_ids=[...new Set([...doc.image_ids,r.id])];doc.images_verified=false;dirty=true;imageKey=uid();paint();message('识别文字已放入当前材料。请核对并勾选，再整理对应。');}
    });
  });
  return {render,importMaterial,hasDirty:()=>live()&&dirty};
})();
