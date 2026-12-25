'use strict';
const Writing = (() => {
  const kinds=['summary_cloze','summary','essay'], drafts=new Map(), undos=new Map();
  let detail=null,epoch=0;
  const isWriting=kind=>kinds.includes(kind);
  const dims={content:'内容',expression:'概括与改写',language:'语言',organization:'组织与连贯'};
  function imageChecks(r){
    if(!r.image_check_points?.length)return '';
    return '<aside><strong>建议核对原图（不自动改分）</strong>'+r.image_check_points.map(p=>
      '<p>'+escapeHTML(dims[p.dimension]||'整篇')+' · '+escapeHTML(p.reason)+'<br>'+escapeHTML(p.quote)+'</p>').join('')+'</aside>';
  }
  function reset(){epoch++;detail=null;drafts.clear();undos.clear();}
  function creationFields(q,kind){const c=q.writing_config||{};return `<div class="writing-creation" ${isWriting(kind)?'':'hidden'}><label class="field">写作评分模板<select class="writing-profile"><option value="custom" ${!c.profile||c.profile==='custom'?'selected':''}>自定义 · 保留当前满分</option><option value="shanghai-summary" ${kind==='summary'?'':'disabled'} ${c.profile==='shanghai-summary'?'selected':''}>上海概要 · 内容 5＋语言 5（A–F 六档，≤60 词）</option><option value="shanghai-essay" ${kind==='essay'?'':'disabled'} ${c.profile==='shanghai-essay'?'selected':''}>上海作文 · 内容 10＋语言 10＋组织 5</option></select></label><p class="tiny muted">选模板自动带入对应满分与词数提示；创建后可一键启用新版课堂标准。</p><label class="field">阅读材料<textarea class="writing-source" rows="5" maxlength="20000">${escapeHTML(c.source_passage||'')}</textarea></label><label class="field">写作要求 / 填空说明<textarea class="writing-requirements" rows="3" maxlength="4000">${escapeHTML(c.requirements||'')}</textarea></label><div class="manual-row"><label class="field">最少词数（选填）<input class="writing-min" type="number" min="1" max="10000" value="${c.word_min??''}"></label><label class="field">最多词数（选填）<input class="writing-max" type="number" min="1" max="10000" value="${c.word_max??''}"></label></div><label class="field">内容要点（选填；启用上海概要/作文新版标准时可留空由 AI 提炼，一行一项）<textarea class="writing-key-points" maxlength="10000" rows="3">${escapeHTML((c.key_points||[]).map(p=>p.text??p).join('\n'))}</textarea></label><p class="tiny muted">下方填写参考范文，允许留空。其他参考版本放在“可接受写法”，多个版本仍是一道题；评分依据题意及要求。</p></div>`;}
  function creationValues(row){if(!isWriting($('select',row).value))return {};const value=name=>$(`.writing-${name}`,row).value;return {writing_config:{profile:value('profile'),source_passage:value('source'),requirements:value('requirements'),word_min:value('min')===''?null:Number(value('min')),word_max:value('max')===''?null:Number(value('max')),key_points:value('key-points').split('\n').map(s=>s.trim()).filter(Boolean)}};}
  async function loadSubmission(sub){if(!sub.reviews?.some(q=>isWriting(q.kind)))return;const current=epoch;const data=await api(`/api/submissions/${sub.id}/writing`);if(current===epoch)detail=data;}
  const question=id=>detail?.questions?.find(q=>Number(q.question_id)===Number(id));
  function draft(q){return drafts.get(q.question_id)||{transcript:q.transcript||'',confirmed_blank:!!q.confirmed_blank,score:q.confirmed&&q.score!=null?q.score:'',reason:''};}
  function highlighted(text,errors){const chars=Array.from(text||''),marks=new Set();for(const e of errors||[]){if(Number.isInteger(e.start)&&Number.isInteger(e.end)&&e.start>=0&&e.end>e.start&&chars.slice(e.start,e.end).join('')===e.quote)for(let i=e.start;i<e.end;i++)marks.add(i);}let html='',open=false;chars.forEach((c,i)=>{if(marks.has(i)!==open){open=marks.has(i);html+=open?'<mark>':'</mark>';}html+=escapeHTML(c);});return html+(open?'</mark>':'');}
  function coverageHTML(transcript,coverage){
    if(!coverage?.length)return '';
    const verdicts={met:'已满足',partial:'部分满足',missing:'缺失',unknown:'无法判断'};
    const chars=Array.from(transcript||'');
    return '<ul>'+coverage.map(c=>{
      let location='';
      if(c.evidence && chars.slice(c.start,c.end).join('')===c.evidence){
        const before=chars.slice(Math.max(0,c.start-80),c.start).join('');
        const after=chars.slice(c.end,c.end+80).join('');
        location=`<details><summary>查看原文位置</summary><div class="question-context">${escapeHTML(before)}<mark>${escapeHTML(c.evidence)}</mark>${escapeHTML(after)}</div></details>`;
      }
      return `<li>${escapeHTML(c.requirement)} · ${verdicts[c.verdict]||'待核对'}${c.evidence?`<blockquote>${escapeHTML(c.evidence)}</blockquote>`:''}${location}</li>`;
    }).join('')+'</ul>';
  }
  function quickAnchor(q,d){
    const raw=[q.score,d.score,q.ai_result?.score].find(v=>
      (typeof v==='number'||typeof v==='string'&&v.trim())&&Number.isFinite(Number(v)));
    const score=raw===undefined?null:Math.min(Number(q.points),Math.max(0,Math.round(Number(raw)*2)/2));
    const label=Number(q.points)===25&&score!=null
      ?(score>=20?'A类':score>=16?'B类':score>=12?'C类':score>=7?'D类':'E类'):'';
    return {score,label,text:Array.from(d.transcript?.trim()||q.transcript?.trim()||'').slice(0,4000).join(''),
      reason:Array.from(d.reason?.trim()||q.ai_result?.feedback||'').slice(0,280).join('')};
  }
  function editSettings(q,anchors,prefill){
    const title=anchors?'本题脱敏标杆卷':'本题内容要点';
    const sid=state.submission.id, routeVersion=state.routeVersion;
    const dialog=document.createElement('dialog');
    dialog.setAttribute('aria-label',title);
    const existing=q.writing_config.key_points||[];
    const rows=existing.map(p=>`<label class="field">已有要点<input maxlength="1000" data-point-id="${escapeHTML(p.requirement_id)}" value="${escapeHTML(p.text)}"></label>`).join('');
    const papers=[...(q.writing_config.anchor_papers||[])];
    let notice='';
    if(anchors&&prefill){
      const slot=[0,1,2].find(i=>!papers[i]||Object.values(papers[i]).every(v=>v==null||String(v).trim()===''));
      if(slot!==undefined)papers[slot]=prefill;
      notice='<p class="notice warn" role="status"><strong>'+(slot===undefined
        ?'3 个标杆卷槽位已满，请先清空或修改其中一个后再保存'
        :'已带入当前作答，保存前请核对并删除姓名、学号等个人隐私信息')+'</strong></p>';
    }
    const fields=anchors?'<p>仅填写本人有权使用的脱敏文本，删除姓名、学号和联系方式。评分时会发给已配置的模型。整组留空可移除。</p>'+[0,1,2].map(i=>{
      const p=papers[i]||{};
      return `<fieldset data-paper><legend>标杆卷 ${i+1}</legend>
        <label class="field">档位<input maxlength="64" value="${escapeHTML(p.band_id??p.label??'')}"></label>
        <label class="field">分数<input type="number" min="0" max="${q.points}" step="0.5" value="${p.score??''}"></label>
        <label class="field">脱敏正文<textarea maxlength="4000" rows="4">${escapeHTML(p.text||'')}</textarea></label>
        <label class="field">定档理由<input maxlength="300" value="${escapeHTML(p.reason||'')}"></label></fieldset>`;
    }).join(''):`${rows}${rows?'<p class="tiny muted">清空已有要点可将其移除。</p>':''}<label class="field">新增要点（每行一个）<textarea rows="4"></textarea></label>`;
    dialog.innerHTML=`<form><h3>${title}</h3>${notice}<p>保存后适用于这道题的所有答卷。修改会使旧 AI 建议失效，已确认的教师成绩保留。</p>${fields}<p role="alert"></p><button type="button" class="btn" data-cancel>取消</button> <button type="submit" class="btn primary">保存${title}</button></form>`;
    document.body.append(dialog);
    dialog.addEventListener('close',()=>dialog.remove(),{once:true});
    dialog.querySelector('[data-cancel]').onclick=()=>dialog.close();
    dialog.querySelector('form').onsubmit=async event=>{
      event.preventDefault();
      const body={expected_revision:q.question_revision};
      if(anchors){
        body.anchor_papers=Array.from(dialog.querySelectorAll('[data-paper]'),(row,i)=>{
          const [label,score,text,reason]=Array.from(row.querySelectorAll('input,textarea'),el=>el.value.trim());
          if(!label&&!score&&!text&&!reason)return null;
          return {[papers[i]?.band_id?'band_id':'label']:label,score:score===''?null:Number(score),text,reason};
        }).filter(Boolean);
      }else{
        const points=Array.from(dialog.querySelectorAll('[data-point-id]'),el=>({requirement_id:el.dataset.pointId,text:el.value.trim()})).filter(p=>p.text);
        for(const text of dialog.querySelector('textarea').value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean))points.push({text});
        body.key_points=points;
      }
      const submit=dialog.querySelector('[type=submit]'),message=dialog.querySelector('[role=alert]');
      if(submit.disabled)return;
      if(!anchors&&!body.key_points.length){message.textContent='请至少填写一个内容要点。';return;}
      submit.disabled=true;
      try{
        await api(`/api/submissions/${sid}/reviews/${q.question_id}/writing-${anchors?'anchors':'points'}`,{method:'POST',body});
        dialog.close();
        if(routeVersion===state.routeVersion){await reload();toast(title+'已保存。');}
      }catch(error){
        message.textContent=error.message;
        if(routeVersion===state.routeVersion)await reload();
      }finally{submit.disabled=false;}
    };
    dialog.showModal();
  }
  const bandLabels={b1:'一档',b2:'二档',b3:'三档',b4:'四档',b5:'五档',A:'A档',B:'B档',C:'C档',D:'D档',E:'E档',F:'F档'};
  function richResultHTML(q,r,id,usable,dirty){
    const proj=q.score_v2||{},hasPractice=typeof Practice!=='undefined';
    const isShanghaiSummary=q.kind==='summary'&&r.prompt_version==='practice-summary-shanghai-v1';
    const isEssayBands=q.kind==='essay'&&r.prompt_version==='practice-essay-bands-v2';
    const money=n=>n==null?'—':numberText(n/100);
    const bars=(isEssayBands||isShanghaiSummary)&&proj.suggested_score_cents!=null&&hasPractice&&Practice.scoreBars
      ?Practice.scoreBars(proj)
      :`<p>${Object.entries(r.components||{}).map(([k,v])=>escapeHTML(dims[k]||k)+' '+numberText(v)+' / '+numberText(q.component_maximum?.[k]??q.points)).join(' · ')}</p>`;
    const calc=isShanghaiSummary
      ?`<section class="practice-score-calculation"><p>${r.partial_result?'部分分项待确认':'定档原分 '+money(r.base_score_cents)+' 分'}${r.word_count!=null?' · '+escapeHTML(String(r.word_count))+' / '+escapeHTML(String(r.word_max||60))+' 词':''}${r.word_policy_label?' · '+escapeHTML(r.word_policy_label):''}</p>${(r.total_adjustments||[]).map(a=>`<p>${escapeHTML(a.reason)}${a.delta_cents?'：'+money(a.delta_cents)+' 分':''}</p>`).join('')}</section>`
      :isEssayBands&&hasPractice
        ?`<section class="practice-score-calculation"><p>${r.partial_result?'部分分项待确认':'定档原分 '+money(r.base_score_cents)+' 分'}${r.word_count!=null?' · '+escapeHTML(String(r.word_count))+'词，要求'+escapeHTML(Practice.wordRangeLabel(r.word_range)):''}${r.word_count_penalty_enabled===false?' · 本题免字数处罚':''}</p>${(r.total_adjustments||[]).map(a=>`<p>${escapeHTML(a.reason)}：${money(a.delta_cents)} 分</p>`).join('')}</section>`:'';
    const firstChange=r.next_steps?.[0]?`<section class="practice-guidance practice-first-change"><strong>先改这一处</strong><p>${escapeHTML(r.next_steps[0])}</p></section>`:'';
    const compression=isShanghaiSummary&&r.compression_tip?`<section class="practice-compression-tip"><strong>超词精简建议</strong><p>${escapeHTML(r.compression_tip)}</p></section>`:'';
    const comps=r.component_reviews&&Object.keys(r.component_reviews).length
      ?`<details class="practice-component-details" open><summary>分项档位与评语</summary><section class="practice-point-scores">${Object.entries(r.component_reviews).map(([d,v])=>`<p><strong>${escapeHTML(dims[d]||d)} ${v.score_cents==null?'待核':money(v.score_cents)+' 分'}${v.band_id?'（'+escapeHTML(bandLabels[v.band_id]||v.band_id)+'）':''}</strong>：${escapeHTML(v.reason||'')}</p>`).join('')}</section></details>`:'';
    const vLabels={met:'已覆盖',partial:'部分覆盖',missing:'遗漏',unknown:'待核'},vCls={met:'is-met',partial:'is-partial',missing:'is-missing',unknown:'is-partial'};
    const cov=q.kind==='summary'&&(r.coverage||[]).length
      ?`<section class="practice-task-feedback"><h4>核心要点覆盖</h4>${r.coverage.map(c=>`<p><span class="summary-badge ${vCls[c.verdict]||'is-partial'}">${escapeHTML(vLabels[c.verdict]||c.verdict)}</span><strong>${escapeHTML(c.requirement||'')}</strong>${c.explanation?'<br>'+escapeHTML(c.explanation):''}${c.evidence?'<br><span class="tiny muted">学生原文依据：'+escapeHTML(c.evidence)+'</span>':''}</p>`).join('')}</section>`
      :coverageHTML(q.transcript,r.coverage);
    const cLabels={acceptable_term:'专名/术语保留（不扣分）',partial_lifting:'局部照搬',sentence_lifting:'整句照抄'},cCls={acceptable_term:'is-term',partial_lifting:'is-lift',sentence_lifting:'is-sentence'};
    const copying=q.kind==='summary'&&(r.copying_checks||[]).length
      ?`<section class="practice-task-feedback"><h4>照抄与改写对照</h4>${r.copying_checks.map(c=>`<article class="practice-copying-card"><p><span class="summary-badge ${cCls[c.classification]||'is-lift'}">${escapeHTML(cLabels[c.classification]||c.classification)}</span><strong>${escapeHTML(c.student_quote||'')}</strong></p>${c.source_quote?'<p class="tiny muted">原文对应：'+escapeHTML(c.source_quote)+'</p>':''}${c.paraphrase_suggestion?'<p><strong>建议改写：</strong>'+escapeHTML(c.paraphrase_suggestion)+'</p>':''}${c.explanation?'<p class="tiny muted">'+escapeHTML(c.explanation)+'</p>':''}</article>`).join('')}</section>`:'';
    const fLabels={extraneous_info:'原文外个人观点/拓展',minor_detail:'多余次要细节',distortion:'逻辑/原意曲解'};
    const faith=q.kind==='summary'&&(r.faithfulness_issues||[]).length
      ?`<section class="practice-task-feedback"><h4>忠实度与去冗余提示</h4>${r.faithfulness_issues.map(f=>`<p><span class="summary-badge is-warn">${escapeHTML(fLabels[f.kind]||f.kind)}</span>${f.quote?'<strong>'+escapeHTML(f.quote)+'</strong> — ':''}${escapeHTML(f.explanation)}</p>`).join('')}</section>`:'';
    const sample=q.kind==='summary'&&r.sample_summary
      ?`<details class="practice-component-details"><summary>参考改写范文（≤60 词，供教师参考）</summary><section class="practice-point-scores"><p>${escapeHTML(r.sample_summary)}</p></section></details>`:'';
    const diffFn=hasPractice&&Practice.diffWords?Practice.diffWords:(a,b)=>escapeHTML(a)+' → '+escapeHTML(b);
    const errs=(r.errors||[]).length?`<section class="practice-corrections"><h4>原句与改法</h4>${r.errors.map(e=>`<article class="practice-correction"><p>${e.quote&&e.suggestion?diffFn(e.quote,e.suggestion):'<strong>'+escapeHTML(e.quote||'内容遗漏')+'</strong>'}</p><p>${escapeHTML(e.explanation||'')}</p>${e.advanced?'<details><summary>进阶表达</summary>'+escapeHTML(e.advanced)+'</details>':''}</article>`).join('')}</section>`:'';
    const radar=isEssayBands&&!r.partial_result&&hasPractice&&Practice.scoreRadar
      ?`<details class="practice-diagnostic-details"><summary>三维评分图与七项能力诊断（不计入总分）</summary>${Practice.scoreRadar(proj,r,false)}${Practice.scoreRadar(proj,r,true)}</details>`:'';
    const actions=`<div class="practice-report-actions">${r.score!=null||r.partial_result?`<button type="button" class="btn small" data-writing-action="print-student-report" data-id="${id}">预览 / 打印学生版 PDF</button>`:''}${typeof Scoring!=='undefined'&&Scoring.enabled()?`<button type="button" class="btn small" data-writing-action="feedback" data-id="${id}">反馈本题问题</button>`:''}</div>`;
    return `<section aria-label="写作评分建议"><h4>${r.score==null?'有要点无法判断，请教师复核':'AI 建议 '+numberText(r.score)+' / '+numberText(q.points)}</h4>${actions}${bars}${calc}${imageChecks(r)}<p>${escapeHTML(r.feedback||'')}</p>${firstChange}${compression}<div class="question-context">${highlighted(q.transcript,r.errors)}</div>${comps}${cov}${copying}${faith}${typeof Scoring!=='undefined'?Scoring.slotHTML(r):''}${errs}${sample}${radar}${r.strengths?.length?`<p>优点：${r.strengths.map(escapeHTML).join('；')}</p>`:''}${typeof Scoring!=='undefined'&&Scoring.enabled()?'<label class="inline-check"><input type="checkbox" data-writing-confirm-feedback>我也已核对这些批注，同意用于教学讲评</label>':''}<button class="btn small primary" type="button" data-writing-action="adopt" data-id="${id}" ${!usable||dirty?'disabled':''}>核对后采纳建议分</button></section>`;
  }
  function reviewHTML(base){const q={...base,...question(base.question_id)},id=q.question_id,d=draft(q),r=q.ai_result,dirty=drafts.has(id),active=state.activeQuestion===id,locked=state.busy||isGrading(state.submission)||state.submission.identity?.class_archived;
    const usable=r&&r.score!=null&&r.can_adopt!==false&&q.ai_state==='completed'&&!q.confirmed,score=q.score==null?'待核对':numberText(q.score),button=(action,label,disabled=false)=>`<button class="btn small" type="button" data-writing-action="${action}" data-id="${id}" ${locked||disabled?'disabled':''}>${label}</button>`;
    const limits=q.writing_config||{},references=[q.answer,...(q.variants||[])].filter(Boolean);
    const v2Classroom=typeof Scoring!=='undefined'&&Scoring.enabled()&&(q.kind==='summary'||q.kind==='essay');
    const needsPoints=!v2Classroom&&!limits.key_points?.length;
    const anchorButtons=q.kind==='essay'?button('anchors',`脱敏标杆卷（${limits.anchor_papers?.length||0}/3）`)+
      (d.transcript?.trim()||q.transcript?.trim()?button('quick-anchor','设为本题标杆'):''):'';
    return `<article class="review-card writing-review ${active?'active':''}" data-question-id="${id}"><div class="review-head" tabindex="0" role="button" data-action="focus-question" data-id="${id}" aria-label="查看第 ${q.number} 题写作"><h3>${q.number} ${kindNames[q.kind]} ${badge(q.confirmed?'教师已确认':'待教师评分',q.confirmed?'green':'amber')}</h3><span class="score">${score}<small> / ${numberText(q.points)}</small></span></div>${active?`<div class="review-body">${typeof Scoring!=='undefined'?Scoring.questionTools(q):''}<p class="notice">写作采用内容与语言综合评价，AI 仅生成建议，教师确认后才计入最终成绩。</p>${contextHTML(q)}${button('points',limits.key_points?.length?'编辑本题要点':'补充本题要点（选填）')}${anchorButtons}${needsPoints?'<p class="notice">补充内容要点后可生成 AI 建议，也可直接人工评分。</p>':''}${limits.source_passage?`<details><summary>阅读材料</summary><div class="question-context">${escapeHTML(limits.source_passage)}</div></details>`:''}<p>${escapeHTML(limits.requirements||'请根据题目要求核对学生作答。')}</p>${references.length?`<details><summary>参考范文（${references.length}）</summary>${references.map((s,i)=>`<p class="question-context"><strong>参考 ${i+1}</strong><br>${escapeHTML(s)}</p>`).join('')}</details>`:''}<p>当前作答共 ${q.word_count??'—'} 词${limits.word_min!=null?' · 最少 '+limits.word_min+' 词':''}${limits.word_max!=null?' · 最多 '+limits.word_max+' 词':''}。</p><fieldset class="review-edit-fields" ${locked?'disabled':''}><label class="field">学生作答原文<textarea rows="8" data-writing-field="transcript" aria-label="第 ${q.number} 题写作作答" maxlength="16000">${escapeHTML(d.transcript)}</textarea></label><label class="inline-check"><input type="checkbox" data-writing-field="confirmed_blank" ${d.confirmed_blank?'checked':''}>确认本题未作答（请先清空上方作答内容）</label>${button('transcript','保存学生作答')}${button('discard','撤销未保存修改',!dirty)}<div class="button-row" style="margin:8px 0">${button('grade',['failed','unknown','requesting'].includes(q.ai_state)?'重新 AI 批改':'生成 AI 批改建议',dirty||q.confirmed||needsPoints||!q.transcript?.trim())}</div>${q.ai_state==='stale'?'<p class="notice warn">学生作答或评分设置已修改，请重新生成批改建议。</p>':''}${q.error?`<p class="notice error" role="alert">${escapeHTML(q.error)}</p>`:''}${r?richResultHTML(q,r,id,usable,dirty):'<p class="muted">尚无 AI 批改建议，确认学生作答后可点击上方按钮生成。</p>'}<hr><label class="field">教师最终分数<input data-writing-field="score" type="number" min="0" max="${q.points}" step="0.01" value="${escapeHTML(d.score)}"></label><label class="field">改分说明<input data-writing-field="reason" maxlength="1000" value="${escapeHTML(d.reason)}"></label>${button('manual','保存教师评分')}${undos.has(id)?button('undo','撤销上次确认'):''}</fieldset></div>`:`<div class="review-summary">${q.word_count??'—'} 词 · ${q.confirmed?'教师评分已保存':'待核对作答及评分'} ${button('focus','查看并批改')}</div>`}</article>`;
  }
  async function reload(){const version=state.routeVersion,sid=state.submission.id;const [sub,data]=await Promise.all([api(`/api/submissions/${sid}`),api(`/api/submissions/${sid}/writing`)]);if(version!==state.routeVersion)return;state.submission=sub;detail=data;renderSubmission();}
  async function associate(id,text,region){const q=question(id);if(!q)throw new Error('写作状态尚未加载，请刷新页面。');const hadDraft=drafts.has(id),current={...draft(q)},transcript=[current.transcript,text].filter(Boolean).join('\n');const base=state.submission.reviews.find(q=>q.question_id===id);const regions=[...(base?.regions||[]),region];
    drafts.set(id,{...current,transcript,confirmed_blank:false});
    await api(`/api/submissions/${state.submission.id}/reviews/${id}/writing-confirm`,{method:'POST',body:{expected_revision:q.revision,action:'transcript',transcript,confirmed_blank:false,regions}});
    drafts.delete(id);await reload();if(hadDraft&&(current.reason||String(current.score)!==String(draft(question(id)).score)))drafts.set(id,{...current,transcript,confirmed_blank:false});
  }
  async function execute(id,action){const q=question(id);if(!q)throw new Error('写作状态尚未加载，请刷新页面。');const sid=state.submission.id,path=`/api/submissions/${sid}/reviews/${id}`,d=draft(q),body={expected_revision:q.revision};let response;
    if(action==='grade'&&typeof Scoring!=='undefined'&&Scoring.enabled()){if(drafts.has(id))throw new Error('请先保存原文。');await Scoring.grade(sid,id);return;}if(action==='grade'){if(drafts.has(id))throw new Error('请先保存或放弃本题修改，再生成评分建议。');response=await api(path+'/writing-grade',{method:'POST',body:{...body,retry:['failed','unknown','requesting'].includes(q.ai_state)}});}
    else if(action==='undo')response=await api(path+'/writing-undo',{method:'POST',body:{event_id:undos.get(id)}});
    else {body.action=action;if(action==='transcript'){body.transcript=d.transcript;body.confirmed_blank=!!d.confirmed_blank;}else if(action==='adopt'){if(drafts.has(id))throw new Error('请先保存或放弃本题修改。');body.event_id=q.ai_result?.event_id;if(typeof Scoring!=='undefined'&&Scoring.enabled())body.confirm_feedback=!!document.querySelector('[data-question-id="'+id+'"] [data-writing-confirm-feedback]')?.checked;}else {if(d.transcript!==(q.transcript||'')||!!d.confirmed_blank!==!!q.confirmed_blank)throw new Error('请先保存修改后的转录。');if(d.score===''||!Number.isFinite(Number(d.score)))throw new Error('请填写教师最终分数。');if(!d.reason.trim())throw new Error('请填写人工评分理由。');body.score=Number(d.score);body.reason=d.reason;}
      response=await api(path+'/writing-confirm',{method:'POST',body});}
    if(response.undo?.event_id)undos.set(id,response.undo.event_id);else if(action==='undo')undos.delete(id);drafts.delete(id);await reload();toast(action==='grade'?'写作建议已生成，请核对。':action==='transcript'?'转录已保存，需重新生成评分建议。':'教师操作已保存。');
  }
  for(const name of ['input','change'])document.addEventListener(name,event=>{const el=event.target,card=el.closest('[data-question-id]');if(!card||!el.dataset.writingField)return;const id=Number(card.dataset.questionId),q=question(id);if(!q)return;const d={...draft(q)};d[el.dataset.writingField]=el.type==='checkbox'?el.checked:el.value;drafts.set(id,d);
    if(q.kind==='essay'&&el.dataset.writingField==='transcript'&&!q.transcript?.trim()){
      const quick=$('[data-writing-action=quick-anchor]',card);
      if(!d.transcript.trim())quick?.remove();
      else if(!quick)$('[data-writing-action=anchors]',card)?.insertAdjacentHTML('afterend',`<button class="btn small" type="button" data-writing-action="quick-anchor" data-id="${id}">设为本题标杆</button>`);
    }
    const discard=$('[data-writing-action=discard]',card);if(discard)discard.disabled=false;for(const action of ['grade','adopt']){const button=$('[data-writing-action='+action+']',card);if(button)button.disabled=true;}});
  document.addEventListener('change',event=>{const el=event.target,row=el.closest('#answer-rows tr');if(!row)return;if(el.matches('.points-input')&&el.value.trim()===''){el.value=1;updateEditorTotal();}const kind=$('select',row).value;if(el.matches('.writing-profile')&&el.value!=='custom'){const p=$('.points-input',row);p.value=el.value==='shanghai-summary'?10:25;if(el.value==='shanghai-summary')$('.writing-max',row).value=60;else{$('.writing-min',row).value=120;$('.writing-max',row).value=150;}state.newTaskDirty=true;updateEditorTotal();}if(el.matches('td:nth-child(2) select')){const host=$('.writing-creation',row);host.hidden=!isWriting(kind);const profile=$('.writing-profile',row);for(const option of profile.options)option.disabled=option.value==='shanghai-summary'?kind!=='summary':option.value==='shanghai-essay'?kind!=='essay':false;if(profile.selectedOptions[0]?.disabled)profile.value='custom';$('.answer-input',row).required=!isWriting(kind);}});
  document.addEventListener('click',async event=>{const button=event.target.closest('[data-writing-action]');if(!button)return;const action=button.dataset.writingAction,id=Number(button.dataset.id);if(action==='quick-anchor'){
      const q=question(id);
      editSettings(q,true,quickAnchor(q,draft(q)));return;
    }
    if(action==='points'||action==='anchors'){editSettings(question(id),action==='anchors');return;}if(action==='focus'){selectReviewQuestion(id);renderSubmission();return;}if(action==='discard'){drafts.delete(id);renderSubmission();return;}if(action==='print-student-report'){if(typeof Scoring!=='undefined'&&Scoring.openClassroomStudentReport)Scoring.openClassroomStudentReport(question(id),state.submission);return;}if(action==='feedback'){const q=question(id),iden=state.submission?.identity||{};if(typeof Scoring!=='undefined'&&Scoring.openSubmissionFeedback)Scoring.openSubmissionFeedback(state.submission.id,id,{number:q.number,kind:q.kind,points:q.points,student:[iden.student_code,iden.name].filter(Boolean).join(' '),ai_score_cents:q.score_v2?.suggested_score_cents,teacher_score_cents:q.score_v2?.teacher_final_score_cents});return;}await busyAction(button,async()=>{try{await execute(id,action);}catch(error){try{await reload();}catch{}throw error;}});if(state.submission&&!state.busy)renderReviews();});
  async function saveDrafts(){if(drafts.size)throw new Error('请在写作面板保存转录或确认教师评分，避免自动提交未核对的分数。');}
  return {imageChecks,isWriting,reset,creationFields,creationValues,loadSubmission,reviewHTML,highlighted,saveDrafts,associate,hasDirty:()=>drafts.size>0};
})();
