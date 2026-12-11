/* One image workflow: one or many questions, with unified workbench result structure. */
const PracticeImage=(()=>{
  let version=0,key='',timer=null,previews={student:'',reference:''},referenceMode='text',pendingUpload=null,lastRecord=null,selectedItem='all';
  const itemViews=new Map();
  const q=s=>document.querySelector(s),e=t=>escapeHTML(t),uid=()=>crypto.randomUUID();
  const active=()=>version===state.routeVersion&&location.pathname==='/practice'&&new URLSearchParams(location.search).get('view')==='image';
  const money=n=>n==null?'—':numberText(n/100);
  const bandNames={b1:'一档',b2:'二档',b3:'三档',b4:'四档',b5:'五档',A:'A档',B:'B档',C:'C档',D:'D档',E:'E档',F:'F档'};
  const kindLabels={translation:'中译英',essay:'作文',summary:'概要写作'};
  const fallbackLabels={semantic:'语义完整性',grammar:'语法与语言',completeness:'指定词',expression:'表达地道性',content:'内容',language:'语言',organization:'组织结构'};
  function entry(){const header=q('.practice-header')||q('.batch-head'),p=new URLSearchParams(location.search).get('kind'),kind=p==='essay'?'essay':p==='summary'?'summary':'translation';if(header&&!q('#translation-image-entry'))header.insertAdjacentHTML('beforeend',`<a id="translation-image-entry" class="btn" href="/practice?view=image&kind=${kind}" data-nav>图片批改</a>`);}
  function releasePreviews(){for(const url of Object.values(previews))if(url)URL.revokeObjectURL(url);previews={student:'',reference:''};}
  async function openUpload(file,context){pendingUpload={file,...context};await navigate('/practice?view=image&kind='+encodeURIComponent(context.kind));}
  function syncReferenceMode(){
    const kind=q('#image-kind')?.value||'translation';
    const translation=kind==='translation',summary=kind==='summary';
    const summaryPanel=q('#summary-image-passage-panel');
    if(summaryPanel){
      summaryPanel.hidden=!summary;
      const passageEl=q('[name=source_passage]');
      if(passageEl)passageEl.required=summary;
    }
    q('#reference-text-panel').hidden=referenceMode!=='text';q('#reference-image-panel').hidden=referenceMode!=='image';
    q('[name=reference_answers]').required=translation&&referenceMode==='text';q('[name=reference_image]').required=translation&&referenceMode==='image';
    for(const button of document.querySelectorAll('[data-reference-mode]'))button.setAttribute('aria-pressed',String(button.dataset.referenceMode===referenceMode));
    q('#reference-material-label').textContent=translation?'教师参考答案（必需，文字或图片二选一）':summary?'教师参考概要（选填，仅供表达对照）':'教师参考范文（选填，仅作表达示例）';
  }
  function dimLabel(d,item){return typeof Practice!=='undefined'&&Practice.dimensionLabelFor?Practice.dimensionLabelFor(d,item):(fallbackLabels[d]||d);}
  function getItemView(itemKey,text,errors){
    const identity=JSON.stringify([itemKey,text,errors]);
    const existing=itemViews.get(itemKey);
    if(existing&&existing.identity===identity)return existing;
    const rows=typeof Practice!=='undefined'&&Practice.buildCorrectionRows?Practice.buildCorrectionRows(errors,text):[];
    const next={identity,rows,applied:new Set(),preview:false,expanded:false,active:null,text:text||''};
    itemViews.set(itemKey,next);
    return next;
  }
  function renderItemPaper(itemKey){
    const view=itemViews.get(itemKey),host=document.querySelector(`[data-img-paper="${CSS.escape(itemKey)}"]`);
    if(!view||!host)return;
    const {rows,applied,preview,expanded,text}=view;
    host.classList.toggle('paper-expanded',expanded);
    const chars=Array.from(text||''),ordered=rows.map((r,i)=>({...r,i})).sort((a,b)=>a.start-b.start);
    let end=0,body='';
    for(const r of ordered){
      if((preview&&!applied.has(r.i))||r.start<end)continue;
      const sel=view.active===r.i?' is-selected':'';
      body+=e(chars.slice(end,r.start).join(''))+`<button type="button" class="practice-ink${preview?' applied':''}${sel}" data-img-ink="${e(itemKey)}:${r.i}">${e(preview?r.fix:r.quote)}</button>`;
      end=r.end;
    }
    body+=e(chars.slice(end).join(''));
    const controls=rows.length?`<div class="img-paper-controls"><button type="button" class="btn small" data-img-view="${e(itemKey)}">${preview?'查看原文批注':'查看修改预览'}</button><button type="button" class="btn small" data-img-expand="${e(itemKey)}" aria-expanded="${expanded}">${expanded?'收起全文':'展开全文'}</button></div>`:'';
    host.innerHTML=`${controls}<div class="practice-paper-text">${body||e('未识别清楚')}</div>`;
    for(const btn of document.querySelectorAll(`[data-img-apply^="${CSS.escape(itemKey)}:"]`)){
      const i=Number(btn.dataset.imgApply.split(':').pop()),r=rows[i];
      btn.textContent=applied.has(i)?'已采纳 · 撤销':'采纳修改';
      btn.disabled=!applied.has(i)&&[...applied].some(j=>rows[j].start<r.end&&r.start<rows[j].end);
    }
    for(const card of document.querySelectorAll(`[data-img-correction^="${CSS.escape(itemKey)}:"]`)){
      const i=Number(card.dataset.imgCorrection.split(':').pop());
      card.classList.toggle('is-selected',view.active===i);
    }
  }
  function renderUnifiedItem(u,index){
    const itemKey=String(u.practice_id||('row-'+index));
    const proj=u.projection||{},r=u.native?.ai_result||{},kind=u.kind||'translation';
    const text=u.transcript??u.student_answer??'';
    const isGeneral=(u.source_text||'').startsWith('通用作文整体评分（未提供原题）')||(u.source_text||'').startsWith('通用作文语言评阅（未提供原题）');
    const view=getItemView(itemKey,text,u.errors||r.errors||[]);
    const maxPts=proj.max_points_cents!=null?numberText(proj.max_points_cents/100):(u.question?.points!=null?numberText(u.question.points):'');
    const gradeBadge=!isGeneral&&kind==='essay'&&Number(u.question?.points||25)===25&&u.suggested_score_cents!=null?(()=>{const t=u.suggested_score_cents;const g=t>=2000?'A类':t>=1600?'B类':t>=1200?'C类':t>=700?'D类':t>=400?'E类':'';return g?`<span class="entry-grade-label"> · ${g}</span>`:'';})():'';
    const scoreBlock=u.suggested_score_cents!=null
      ?`<h2 class="practice-score">AI 建议 ${money(u.suggested_score_cents)} <small>/ ${e(maxPts)}</small>${gradeBadge}</h2><p class="tiny muted">仅为建议，不写入教师最终成绩。</p>`
      :`<div class="practice-guidance"><p><strong>尚未出分</strong></p><p>${e(u.error||u.validation_failure?.message||r.review_reason||'本次未生成建议分；原回复和识别文字已保留，不会按零分处理。')}</p></div>`;
    const isShanghaiSummary=kind==='summary'&&r.prompt_version==='practice-summary-shanghai-v1';
    const actions=`<div class="practice-report-actions">${(u.suggested_score_cents!=null||r.partial_result)?`<button type="button" class="btn small" data-img-print="${index}">预览 / 打印学生版 PDF</button>`:''}${u.practice_id?`<a class="btn small" href="/practice?id=${u.practice_id}" data-nav>在文字工作台编辑 / 调分 / 反馈</a>`:''}</div>`;
    const bars=(kind==='essay'||isShanghaiSummary)&&u.suggested_score_cents!=null&&typeof Practice!=='undefined'&&Practice.scoreBars
      ?Practice.scoreBars(proj)
      :(kind!=='essay'&&!isShanghaiSummary&&proj.component_scores_cents?`<div class="practice-dimensions">${Object.entries(r.score_cap_applied&&r.uncapped_component_scores_cents||proj.component_scores_cents||{}).filter(([d])=>(proj.scoring_dimensions?.[d]??1)>0).map(([d,n])=>`<span>${e(dimLabel(d,u))} ${money(n)} / ${money(proj.scoring_dimensions?.[d])}</span>`).join('')}</div>`:'');
    const calcLine=r.prompt_version==='practice-essay-bands-v2'&&typeof Practice!=='undefined'
      ?`<section class="practice-score-calculation"><p>${r.partial_result?'部分分项待确认':'定档原分 '+money(r.base_score_cents)+' 分'}${r.word_count!=null?' · '+e(String(r.word_count))+'词，要求'+e(Practice.wordRangeLabel(r.word_range)):''}${r.word_count_penalty_enabled===false?' · 本题免字数处罚':''}</p>${(r.total_adjustments||[]).map(a=>`<p>${e(a.reason)}：${money(a.delta_cents)} 分</p>`).join('')}</section>`
      :isShanghaiSummary
        ?`<section class="practice-score-calculation"><p>${r.partial_result?'部分分项待确认':'定档原分 '+money(r.base_score_cents)+' 分'}${r.word_count!=null?' · '+e(String(r.word_count))+' / '+e(String(r.word_max||60))+' 词':''}${r.word_policy_label?' · '+e(r.word_policy_label):''}</p>${(r.total_adjustments||[]).map(a=>`<p>${e(a.reason)}${a.delta_cents?'：'+money(a.delta_cents)+' 分':''}</p>`).join('')}</section>`:'';
    const topicLine=`<div class="practice-question"><small>第 ${e(String(u.number))} 题 · ${e(kindLabels[kind]||kind)}${maxPts?' · 满分 '+e(maxPts)+' 分':''}</small><p><strong>${e(u.source_text||'未识别清楚')}</strong></p>${u.reference_answer?`<details><summary>教师参考答案</summary><p>${e(u.reference_answer)}</p></details>`:''}</div>`;
    const summaryText=u.feedback||r.feedback||'';
    const priority=u.priority_action||r.next_steps?.[0]||'';
    const compressionHtml=isShanghaiSummary&&r.compression_tip?`<section class="practice-compression-tip"><strong>超词精简建议</strong><p>${e(r.compression_tip)}</p></section>`:'';
    const diffFn=typeof Practice!=='undefined'&&Practice.diffWords?Practice.diffWords:(a,b)=>e(a)+' → '+e(b);
    const reasonFn=typeof Practice!=='undefined'&&Practice.reasonText?Practice.reasonText:v=>v||'';
    const correctionsHtml=view.rows.length?`<section class="practice-corrections"><h3>原句与改法</h3>${view.rows.map((row,i)=>`<article class="practice-correction" data-img-correction="${e(itemKey)}:${i}"><button type="button" class="btn small" data-img-locate="${e(itemKey)}:${i}">定位原句</button><p>${row.fix?diffFn(row.quote,row.fix):e(row.quote)}</p><p>${e(row.reason)}</p>${row.advanced?`<details><summary>进阶表达</summary>${e(row.advanced)}</details>`:''}${row.fix&&row.fix!==row.quote?`<button type="button" class="btn small" data-img-apply="${e(itemKey)}:${i}">采纳修改</button>`:''}</article>`).join('')}</section>`:'';
    const taskFeedback=(r.task_feedback||[]).length?`<section class="practice-task-feedback"><h3>内容与任务改进</h3>${r.task_feedback.map(i=>`<p>${i.task_quote?'<strong>题目要求：</strong>'+e(i.task_quote)+'<br>':''}${e(i.explanation)}</p>`).join('')}</section>`:'';
    const vLabels={met:'已覆盖',partial:'部分覆盖',missing:'遗漏',unknown:'待核'},vCls={met:'is-met',partial:'is-partial',missing:'is-missing',unknown:'is-partial'};
    const coverageHtml=kind==='summary'&&(r.coverage||[]).length?`<section class="practice-task-feedback"><h3>核心要点覆盖</h3>${r.coverage.map(c=>`<p><span class="summary-badge ${vCls[c.verdict]||'is-partial'}">${e(vLabels[c.verdict]||c.verdict)}</span><strong>${e(c.requirement||'')}</strong>${c.explanation?'<br>'+e(c.explanation):''}${c.evidence?'<br><span class="tiny muted">学生原文依据：'+e(c.evidence)+'</span>':''}</p>`).join('')}</section>`:'';
    const cLabels={acceptable_term:'专名/术语保留（不扣分）',partial_lifting:'局部照搬',sentence_lifting:'整句照抄'},cCls={acceptable_term:'is-term',partial_lifting:'is-lift',sentence_lifting:'is-sentence'};
    const copyingHtml=kind==='summary'&&(r.copying_checks||[]).length?`<section class="practice-task-feedback"><h3>照抄与改写对照</h3>${r.copying_checks.map(c=>`<article class="practice-copying-card"><p><span class="summary-badge ${cCls[c.classification]||'is-lift'}">${e(cLabels[c.classification]||c.classification)}</span><strong>${e(c.student_quote||'')}</strong></p>${c.source_quote?'<p class="tiny muted">原文对应：'+e(c.source_quote)+'</p>':''}${c.paraphrase_suggestion?'<p><strong>建议改写：</strong>'+e(c.paraphrase_suggestion)+'</p>':''}${c.explanation?'<p class="tiny muted">'+e(c.explanation)+'</p>':''}</article>`).join('')}</section>`:'';
    const fLabels={extraneous_info:'原文外个人观点/拓展',minor_detail:'多余次要细节',distortion:'逻辑/原意曲解'};
    const faithHtml=kind==='summary'&&(r.faithfulness_issues||[]).length?`<section class="practice-task-feedback"><h3>忠实度与去冗余提示</h3>${r.faithfulness_issues.map(f=>`<p><span class="summary-badge is-warn">${e(fLabels[f.kind]||f.kind)}</span>${f.quote?'<strong>'+e(f.quote)+'</strong> — ':''}${e(f.explanation)}</p>`).join('')}</section>`:'';
    const sampleHtml=kind==='summary'&&r.sample_summary?`<details class="practice-component-details"><summary>参考改写范文（≤60 词，供教师参考）</summary><section class="practice-point-scores"><p>${e(r.sample_summary)}</p></section></details>`:'';
    const comps=u.component_reviews||r.component_reviews||{};
    const compDetails=Object.keys(comps).length?`<details class="practice-component-details" ${r.partial_result||isShanghaiSummary?'open':''}><summary>${r.partial_result?'模型分项（尚无总分）':'分项评语'}</summary><section class="practice-point-scores">${Object.entries(comps).map(([d,v])=>`<p><strong>${e(dimLabel(d,u))} ${v.score_cents==null?'待核':money(v.score_cents)+' 分'}${v.band_id?'（'+e(bandNames[v.band_id]||v.band_id)+'）':''}</strong>：${e(reasonFn(v.reason))}</p>`).join('')}</section></details>`:'';
    const radarBlock=kind==='essay'&&!r.partial_result&&r.prompt_version==='practice-essay-bands-v2'&&typeof Practice!=='undefined'&&Practice.scoreRadar
      ?`<details class="practice-diagnostic-details"><summary>三维评分图与七项能力诊断（不计入总分）</summary>${Practice.scoreRadar(proj,r,false)}${Practice.scoreRadar(proj,r,true)}</details>`:'';
    return `<section class="image-unified-item" data-img-item="${index}">${topicLine}${isGeneral?'<p class="entry-general-note">未提供原题：内容按文章主题、充实度与自洽性评价；切题度及题目要点覆盖未评。</p>':''}${scoreBlock}${actions}${bars}${calcLine}${u.score_cap_reason?`<p class="notice">${e(u.score_cap_reason)}</p>`:''}${summaryText?`<div class="practice-summary">${e(summaryText)}</div>`:''}${priority?`<section class="practice-guidance practice-first-change"><strong>先改这一处</strong><p>${e(priority)}</p></section>`:''}${compressionHtml}<div class="image-paper-section"><h3>学生作答（点击下划线定位修改）</h3><div data-img-paper="${e(itemKey)}"></div></div>${correctionsHtml}${taskFeedback}${compDetails}${coverageHtml}${copyingHtml}${faithHtml}${sampleHtml}${radarBlock}</section>`;
  }
  async function render(){
    clearTimeout(timer);version=state.routeVersion;key=uid();releasePreviews();lastRecord=null;selectedItem='all';
    const params=new URLSearchParams(location.search),pKind=params.get('kind'),initialKind=pKind==='essay'?'essay':pKind==='summary'?'summary':'translation',sourceId=params.get('source_practice_id')||'',importId=params.get('source_import_id')||'';
    const source=sourceId?await api('/api/practice/'+encodeURIComponent(sourceId)):importId?await api('/api/practice/image-source/'+encodeURIComponent(importId)):null;if(!active())return;
    const hasSourceImage=Boolean(source?.image_id&&source?.image_url);
    const savedPassage=(()=>{try{return sessionStorage.getItem('practice-image-summary-passage')||'';}catch{return '';}})();
    const defaultPts=initialKind==='essay'?'25':initialKind==='summary'?'10':'5';
    q('#breadcrumb').textContent='工作台 / 图片批改';
    q('#main').innerHTML=`<div class="practice-shell"><nav class="button-row" aria-label="批改模式"><a class="btn" href="/practice?view=samples" data-nav>批量样本批改</a></nav><header class="practice-header"><div><h1>图片批改</h1><p>上传一页作业图，支持作文、中译英与上海概要写作；系统逐题识别、评分和保存，结果结构与文字批改一致。</p></div><a class="btn" href="/practice?kind=${initialKind}" data-nav>返回文字批改</a></header>${q('meta[name=practice-mock]')?'<p class="notice">合成演示：图片与评分回复均为模拟，不代表真实识别或评分质量。</p>':''}<div class="practice-grid"><section class="card"><div class="card-content"><form id="translation-image-form" class="form-grid"><label class="field">题型<select id="image-kind" name="kind"><option value="translation" ${initialKind==='translation'?'selected':''}>中译英</option><option value="essay" ${initialKind==='essay'?'selected':''}>作文</option><option value="summary" ${initialKind==='summary'?'selected':''}>概要写作（上海 A–F 六档）</option></select></label><section id="summary-image-passage-panel" class="form-grid" ${initialKind==='summary'?'':'hidden'}><label class="field">阅读原文（必填，同题拍多份学生卷自动保留）<textarea name="source_passage" rows="4" maxlength="4000" placeholder="粘贴阅读理解原文（≤4000字），同一篇原文连批多份学生手写图时无需重复粘贴">${e(savedPassage)}</textarea></label><label class="field">超词规则<select name="word_policy"><option value="standard" selected>常规模拟（超1-5词扣0.5，超6词扣1）</option><option value="lenient">宽松练习（超词仅提醒，不扣分）</option><option value="strict">严苛考场（超1-10词扣1，超11词扣2）</option></select></label><label class="field">核心内容要点（选填，留空由AI从原文提炼，一行一项）<textarea name="key_points" rows="2" placeholder="可选：留空则由AI从原文提炼要点再核对"></textarea></label></section><label class="field">学生作业图片（JPG / PNG）<input name="image" type="file" accept="image/png,image/jpeg" ${hasSourceImage?'':'required'}></label><input type="hidden" name="source_practice_id" value="${hasSourceImage?e(sourceId):''}"><label class="field">每题满分<input name="points" type="number" value="${defaultPts}" min="0.01" max="1000" step="0.01" required></label><section class="practice-import"><strong id="reference-material-label"></strong><div class="button-row" role="group" aria-label="教师参考答案格式"><button class="btn" type="button" data-reference-mode="text" aria-pressed="true">粘贴文字</button><button class="btn" type="button" data-reference-mode="image" aria-pressed="false">上传答案图片</button></div><div id="reference-text-panel"><label class="field"><span class="sr-only">教师参考答案文字</span><textarea name="reference_answers" rows="4" maxlength="20000" placeholder="按题号填写，例如：1. Although it was raining, he walked to school."></textarea></label></div><div id="reference-image-panel" hidden><label class="field">教师答案页（JPG / PNG）<input name="reference_image" type="file" accept="image/png,image/jpeg"></label></div><div id="reference-image-preview"></div></section><label class="field">补充批改要求（选填）<textarea name="requirements" rows="2" maxlength="8000" placeholder="例如：接受合理改写；同一错误只扣一次。"></textarea></label><p class="tiny muted">一次提交一张学生作业图；中译英须提供教师答案，概要写作须提供阅读原文（内容5+语言5，≤60词），作文沿用内容10、语言10、组织结构5规则。每题单独出分；此入口发送图片到已配置的 AI 服务，可能计费；刷新只读取结果，不自动重发。</p><input type="hidden" name="request_key" value=""><button class="btn primary" type="submit">开始批改</button><p id="translation-image-status" role="status" aria-live="polite"></p></form><div id="translation-image-preview">${hasSourceImage?`<details open><summary>使用已保存的学生作业图</summary><a href="${e(source.image_url)}" target="_blank" rel="noopener"><img src="${e(source.image_url)}" alt="已保存的学生作业原图" style="max-width:100%;max-height:480px"></a><button class="btn small" type="button" data-image-clear-source>改传另一张图片</button></details>`:''}</div></div></section><section class="card practice-result-card"><div class="card-content"><h2>批改结果</h2><div id="translation-image-results"><p class="muted">每题的建议分、原文高亮批注、分项评价和优先改法将显示在这里。</p></div></div></section></div><details class="practice-recent"><summary>图片批改历史</summary><div id="translation-image-history"></div></details></div>`;
    if(typeof PracticeEntry!=='undefined'&&PracticeEntry.chrome)PracticeEntry.chrome(initialKind);
    syncReferenceMode();
    if(importId&&hasSourceImage){const input=document.createElement('input');input.type='hidden';input.name='source_import_id';input.value=importId;q('#translation-image-form').append(input);q('#translation-image-status').textContent='已带入之前保存的作业原图，无需重新上传或单独识别。';}
    if(pendingUpload){
      const incoming=pendingUpload;pendingUpload=null;const form=q('#translation-image-form');
      const transfer=new DataTransfer();transfer.items.add(incoming.file);form.elements.image.files=transfer.files;
      if(incoming.points)form.elements.points.value=incoming.points;
      if(incoming.source_passage&&form.elements.source_passage)form.elements.source_passage.value=incoming.source_passage;
      if(incoming.key_points&&form.elements.key_points)form.elements.key_points.value=incoming.key_points;
      if(incoming.word_policy&&form.elements.word_policy)form.elements.word_policy.value=incoming.word_policy;
      form.elements.reference_answers.value=incoming.reference||'';form.elements.requirements.value=incoming.requirements||'';
      previews.student=URL.createObjectURL(incoming.file);q('#translation-image-preview').innerHTML=`<img src="${previews.student}" alt="已选择的学生作业图片，尚未发送" style="max-width:100%;max-height:420px">`;
      q('#translation-image-status').textContent=initialKind==='translation'?'作业图片已带入。请提供教师参考答案后点击开始批改。':initialKind==='summary'?'学生概要图片已带入。核对上方阅读原文后点击开始批改。':'作业图片已带入，点击开始批改即可。';
    }
    const history=await api('/api/practice/translation-images');if(!active())return;
    q('#translation-image-history').innerHTML=history.images.map(r=>`<p><button class="btn" data-image-result="${r.id}">图片 #${r.id} · ${e(({succeeded:'已处理',queued:'等待处理',requesting:'批改中',failed:'未完成',unknown:'结果未知'})[r.state]||'已保存')} · ${e(kindLabels[r.kind]||r.kind)}</button></p>`).join('')||'<p>暂无记录</p>';
    const id=Number(params.get('image'));if(id)await load(id);
  }
  function renderResults(r){
    const host=q('#translation-image-results');if(!host)return;
    const waiting=['queued','requesting'].includes(r.state)&&!r.can_resume;
    if(!r.items.length){
      host.innerHTML='<p>'+e(waiting?'正在处理，请稍候。':r.error||'本次未取得可用题目。原图已保留，可重新上传或改用文字批改。')+'</p>';
    }else{
      const tabs=r.items.length>1?`<div class="image-item-tabs" role="tablist" aria-label="逐题切换"><button type="button" class="btn small${selectedItem==='all'?' primary':''}" data-img-tab="all">全部 ${r.items.length} 题</button>${r.items.map((u,i)=>`<button type="button" class="btn small${selectedItem===String(i)?' primary':''}" data-img-tab="${i}">第 ${e(String(u.number))} 题 · ${u.suggested_score_cents==null?'未出分':money(u.suggested_score_cents)+'分'}</button>`).join('')}</div>`:'';
      const visible=r.items.map((u,i)=>({u,i})).filter(({i})=>selectedItem==='all'||selectedItem===String(i));
      host.innerHTML=tabs+visible.map(({u,i})=>renderUnifiedItem(u,i)).join('');
      for(const {u,i} of visible)renderItemPaper(String(u.practice_id||('row-'+i)));
    }
    if(r.can_resume)host.insertAdjacentHTML('beforeend',`<button class="btn" data-image-resume="${r.job_id}" data-import-id="${r.id}">继续处理已保存回复（不调用模型）</button>`);
    if(r.can_recheck)host.insertAdjacentHTML('beforeend',`<button class="btn" data-image-recheck="${r.id}">本地重新处理已保存回复（不调用模型）</button>`);
  }
  async function load(id){
    const r=await api('/api/practice/translation-image/'+id);if(!active())return;
    if(lastRecord?.id!==r.id)selectedItem='all';
    lastRecord=r;
    if(r.kind&&q('#image-kind')&&q('#image-kind').value!==r.kind){q('#image-kind').value=r.kind;syncReferenceMode();if(typeof PracticeEntry!=='undefined'&&PracticeEntry.chrome)PracticeEntry.chrome(r.kind);}
    if(r.kind==='summary'&&r.source_passage&&q('[name=source_passage]')){q('[name=source_passage]').value=r.source_passage;try{sessionStorage.setItem('practice-image-summary-passage',r.source_passage);}catch{}}
    q('#translation-image-preview').innerHTML=`<details open><summary>学生作业原图</summary><a href="${e(r.image_url)}" target="_blank" rel="noopener"><img src="${e(r.image_url)}" alt="本次学生作业原图" style="max-width:100%;max-height:420px"></a></details>${r.source_passage?`<details><summary>阅读原文</summary><pre class="practice-result">${e(r.source_passage)}</pre></details>`:''}${r.reference_image_url?`<details><summary>教师答案原图</summary><a href="${e(r.reference_image_url)}" target="_blank" rel="noopener"><img src="${e(r.reference_image_url)}" alt="本次教师参考答案原图" style="max-width:100%;max-height:320px"></a></details>`:''}${r.reference_answers?`<details><summary>教师参考答案文字</summary><pre class="practice-result">${e(r.reference_answers)}</pre></details>`:''}`;
    const waiting=['queued','requesting'].includes(r.state)&&!r.can_resume;q('#translation-image-form button[type=submit]').disabled=waiting;
    q('#translation-image-status').textContent=r.can_resume?'回复已保存，可继续本地处理，不会调用模型。':waiting?'正在识别和批改，刷新不会重复调用。':r.error||'本次处理结束；识别文字和原图均已保存。';
    renderResults(r);
    clearTimeout(timer);if(waiting)timer=setTimeout(()=>load(id).catch(()=>{if(active())q('#translation-image-status').textContent='进度读取暂时失败，刷新只会查看已保存状态。';}),1000);
  }
  document.addEventListener('change',event=>{
    if(!event.target.closest('#translation-image-form'))return;
    key=uid();q('[name=request_key]').value=key;
    if(event.target.id==='image-kind'){const points=q('[name=points]');points.value=event.target.value==='essay'?'25':event.target.value==='summary'?'10':'5';syncReferenceMode();if(typeof PracticeEntry!=='undefined'&&PracticeEntry.chrome)PracticeEntry.chrome(event.target.value);}
    if(event.target.dataset.referenceMode){referenceMode=event.target.dataset.referenceMode;syncReferenceMode();}
    if(event.target.matches('[name=image]')){const file=event.target.files[0];if(!file)return;q('[name=source_practice_id]').value='';q('[name=source_import_id]')?.remove();const original=q('#translation-image-preview');if(previews.student)URL.revokeObjectURL(previews.student);previews.student=file?URL.createObjectURL(file):'';original.innerHTML=previews.student?`<img src="${previews.student}" alt="已选择的学生作业图片，尚未发送" style="max-width:100%;max-height:420px">`:'';}
    if(event.target.matches('[name=reference_image]')){const file=event.target.files[0];if(previews.reference)URL.revokeObjectURL(previews.reference);previews.reference=file?URL.createObjectURL(file):'';q('#reference-image-preview').innerHTML=previews.reference?`<img src="${previews.reference}" alt="已选择的教师答案图片，尚未发送" style="max-width:100%;max-height:320px">`:'';}
  });
  document.addEventListener('input',event=>{
    if(event.target.matches('#translation-image-form textarea')){
      key=uid();q('[name=request_key]').value=key;
      if(event.target.name==='source_passage'){try{sessionStorage.setItem('practice-image-summary-passage',event.target.value);}catch{}}
    }
  });
  document.addEventListener('click',event=>{
    if(event.target.closest('[data-image-clear-source]')){q('[name=image]').click();return;}
    const mode=event.target.closest('[data-reference-mode]');if(mode){referenceMode=mode.dataset.referenceMode;key=uid();q('[name=request_key]').value=key;syncReferenceMode();return;}
    const resume=event.target.closest('[data-image-resume]');if(resume&&active()){busyAction(resume,async()=>{await api('/api/grading-jobs/'+resume.dataset.imageResume+'/resume',{method:'POST',body:{}});await load(resume.dataset.importId);});return;}
    const recheck=event.target.closest('[data-image-recheck]');if(recheck&&active()){busyAction(recheck,async()=>{const r=await api('/api/practice/translation-image/'+recheck.dataset.imageRecheck+'/recheck',{method:'POST',body:{}});if(!active())return;await load(r.id);});return;}
    const tab=event.target.closest('[data-img-tab]');if(tab&&active()&&lastRecord){selectedItem=tab.dataset.imgTab;renderResults(lastRecord);return;}
    const printBtn=event.target.closest('[data-img-print]');if(printBtn&&active()&&lastRecord){const item=lastRecord.items[Number(printBtn.dataset.imgPrint)];if(item&&typeof Practice!=='undefined'&&Practice.openStudentReport)Practice.openStudentReport(item);return;}
    const viewBtn=event.target.closest('[data-img-view]');if(viewBtn&&active()){const k=viewBtn.dataset.imgView,v=itemViews.get(k);if(v){v.preview=!v.preview;renderItemPaper(k);}return;}
    const expBtn=event.target.closest('[data-img-expand]');if(expBtn&&active()){const k=expBtn.dataset.imgExpand,v=itemViews.get(k);if(v){v.expanded=!v.expanded;renderItemPaper(k);}return;}
    const applyBtn=event.target.closest('[data-img-apply]');if(applyBtn&&active()){const [k,idx]=applyBtn.dataset.imgApply.split(':'),v=itemViews.get(k),i=Number(idx);if(v){if(v.applied.has(i))v.applied.delete(i);else v.applied.add(i);v.preview=true;renderItemPaper(k);}return;}
    const inkOrLocate=event.target.closest('[data-img-ink],[data-img-locate]');if(inkOrLocate&&active()){const raw=inkOrLocate.dataset.imgInk||inkOrLocate.dataset.imgLocate;const [k,idx]=raw.split(':'),v=itemViews.get(k),i=Number(idx);if(v){if(inkOrLocate.hasAttribute('data-img-locate')&&v.preview)v.preview=false;v.active=i;renderItemPaper(k);const target=inkOrLocate.hasAttribute('data-img-ink')?document.querySelector(`[data-img-correction="${CSS.escape(k)}:${i}"]`):document.querySelector(`[data-img-ink="${CSS.escape(k)}:${i}"]`);target?.scrollIntoView({behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth',block:'nearest'});}return;}
    const button=event.target.closest('[data-image-result]');if(!button||!active())return;const id=button.dataset.imageResult;Nav.patchURL(new URLSearchParams({view:'image',image:id}));load(id).catch(error=>{q('#translation-image-status').textContent=error.message;});
  });
  document.addEventListener('submit',async event=>{
    if(event.target.id!=='translation-image-form')return;event.preventDefault();const form=event.target;
    const referenceText=form.elements.reference_answers.value.trim(),referenceFile=form.elements.reference_image.files[0];
    if(form.elements.kind.value==='translation'&&!(referenceMode==='text'?referenceText:referenceFile)){q('#translation-image-status').textContent='中译英需要教师参考答案，请粘贴文字或上传答案图片。';return;}
    if(form.elements.kind.value==='summary'&&!form.elements.source_passage.value.trim()){q('#translation-image-status').textContent='概要写作图片批改须先粘贴阅读原文。';form.elements.source_passage.focus();return;}
    if(!form.reportValidity())return;const button=form.querySelector('[type=submit]');
    await busyAction(button,async()=>{const data=new FormData(form);data.set('request_key',key);if(referenceMode==='text')data.delete('reference_image');else data.delete('reference_answers');q('#translation-image-status').textContent='正在识别题目、作答并批改…';try{const r=await api('/api/practice/translation-image',{method:'POST',body:data});if(!active())return;Nav.patchURL(new URLSearchParams({view:'image',image:String(r.id)}));await load(r.id);}catch(error){q('#translation-image-status').textContent=error.message;}});
  });
  return {render,entry,openUpload};
})();
