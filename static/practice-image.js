/* One image workflow: one or many questions, with per-question native results. */
const PracticeImage=(()=>{
  let version=0,key='',timer=null,previews={student:'',reference:''},referenceMode='text',pendingUpload=null;
  const q=s=>document.querySelector(s),e=t=>escapeHTML(t),uid=()=>crypto.randomUUID();
  const active=()=>version===state.routeVersion&&location.pathname==='/practice'&&new URLSearchParams(location.search).get('view')==='image';
  function entry(){const header=q('.practice-header')||q('.batch-head'),kind=new URLSearchParams(location.search).get('kind')==='essay'?'essay':'translation';if(header&&!q('#translation-image-entry'))header.insertAdjacentHTML('beforeend',`<a id="translation-image-entry" class="btn" href="/practice?view=image&kind=${kind}" data-nav>图片批改</a>`);}
  function releasePreviews(){for(const url of Object.values(previews))if(url)URL.revokeObjectURL(url);previews={student:'',reference:''};}
  async function openUpload(file,context){pendingUpload={file,...context};await navigate('/practice?view=image&kind='+encodeURIComponent(context.kind));}
  function syncReferenceMode(){
    const translation=q('#image-kind')?.value==='translation';
    q('#reference-text-panel').hidden=referenceMode!=='text';q('#reference-image-panel').hidden=referenceMode!=='image';
    q('[name=reference_answers]').required=translation&&referenceMode==='text';q('[name=reference_image]').required=translation&&referenceMode==='image';
    for(const button of document.querySelectorAll('[data-reference-mode]'))button.setAttribute('aria-pressed',String(button.dataset.referenceMode===referenceMode));
    q('#reference-material-label').textContent=translation?'教师参考答案（必需，文字或图片二选一）':'教师参考范文（选填，仅作表达示例）';
  }
  async function render(){
    clearTimeout(timer);version=state.routeVersion;key=uid();releasePreviews();
    const params=new URLSearchParams(location.search),initialKind=params.get('kind')==='essay'?'essay':'translation',sourceId=params.get('source_practice_id')||'',importId=params.get('source_import_id')||'';
    const source=sourceId?await api('/api/practice/'+encodeURIComponent(sourceId)):importId?await api('/api/practice/image-source/'+encodeURIComponent(importId)):null;if(!active())return;
    const hasSourceImage=Boolean(source?.image_id&&source?.image_url);
    q('#breadcrumb').textContent='工作台 / 图片批改';
    q('#main').innerHTML=`<div class="practice-shell"><header class="practice-header"><div><h1>图片批改</h1><p>上传一页作业图，可包含多道同题型题目；系统逐题识别、评分和保存。</p></div><a class="btn" href="/practice" data-nav>返回文字批改</a></header>${q('meta[name=practice-mock]')?'<p class="notice">合成演示：图片与评分回复均为模拟，不代表真实识别或评分质量。</p>':''}<div class="practice-grid"><section class="card"><div class="card-content"><form id="translation-image-form" class="form-grid"><label class="field">题型<select id="image-kind" name="kind"><option value="translation" ${initialKind==='translation'?'selected':''}>中译英</option><option value="essay" ${initialKind==='essay'?'selected':''}>作文</option></select></label><label class="field">学生作业图片（JPG / PNG）<input name="image" type="file" accept="image/png,image/jpeg" ${hasSourceImage?'':'required'}></label><input type="hidden" name="source_practice_id" value="${hasSourceImage?e(sourceId):''}"><label class="field">每题满分<input name="points" type="number" value="${initialKind==='essay'?'25':'5'}" min="0.01" max="1000" step="0.01" required></label><section class="practice-import"><strong id="reference-material-label"></strong><div class="button-row" role="group" aria-label="教师参考答案格式"><button class="btn" type="button" data-reference-mode="text" aria-pressed="true">粘贴文字</button><button class="btn" type="button" data-reference-mode="image" aria-pressed="false">上传答案图片</button></div><div id="reference-text-panel"><label class="field"><span class="sr-only">教师参考答案文字</span><textarea name="reference_answers" rows="4" maxlength="20000" placeholder="按题号填写，例如：1. Although it was raining, he walked to school."></textarea></label></div><div id="reference-image-panel" hidden><label class="field">教师答案页（JPG / PNG）<input name="reference_image" type="file" accept="image/png,image/jpeg"></label></div><div id="reference-image-preview"></div></section><label class="field">补充批改要求（选填）<textarea name="requirements" rows="2" maxlength="8000" placeholder="例如：接受合理改写；同一错误只扣一次。"></textarea></label><p class="tiny muted">一次提交一张学生作业图；中译英须同时提供教师答案，作文沿用内容10、语言10、组织结构5的规则。每题单独出分；模糊或缺少匹配答案的题会单独标出。此入口发送图片到已配置的 AI 服务，可能计费；刷新只读取结果，不自动重发。</p><input type="hidden" name="request_key" value=""><button class="btn primary" type="submit">开始批改</button><p id="translation-image-status" role="status" aria-live="polite"></p></form><div id="translation-image-preview">${hasSourceImage?`<details open><summary>使用已保存的学生作业图</summary><a href="${e(source.image_url)}" target="_blank" rel="noopener"><img src="${e(source.image_url)}" alt="已保存的学生作业原图" style="max-width:100%;max-height:480px"></a><button class="btn small" type="button" data-image-clear-source>改传另一张图片</button></details>`:''}</div></div></section><section class="card"><div class="card-content"><h2>逐题批改建议</h2><div id="translation-image-results"><p>每题的建议分、扣分理由和改法将显示在这里。</p></div></div></section></div><details class="practice-recent"><summary>图片批改历史</summary><div id="translation-image-history"></div></details></div>`;
    syncReferenceMode();
    if(importId&&hasSourceImage){const input=document.createElement('input');input.type='hidden';input.name='source_import_id';input.value=importId;q('#translation-image-form').append(input);q('#translation-image-status').textContent='已带入之前保存的作业原图，无需重新上传或单独识别。';}
    if(pendingUpload){
      const incoming=pendingUpload;pendingUpload=null;const form=q('#translation-image-form');
      const transfer=new DataTransfer();transfer.items.add(incoming.file);form.elements.image.files=transfer.files;
      if(incoming.points)form.elements.points.value=incoming.points;
      form.elements.reference_answers.value=incoming.reference||'';form.elements.requirements.value=incoming.requirements||'';
      previews.student=URL.createObjectURL(incoming.file);q('#translation-image-preview').innerHTML=`<img src="${previews.student}" alt="已选择的学生作业图片，尚未发送" style="max-width:100%;max-height:420px">`;
      q('#translation-image-status').textContent=initialKind==='translation'?'作业图片已带入。请提供教师参考答案后点击开始批改。':'作业图片已带入，点击开始批改即可。';
    }
    const history=await api('/api/practice/translation-images');if(!active())return;
    q('#translation-image-history').innerHTML=history.images.map(r=>`<p><button class="btn" data-image-result="${r.id}">图片 #${r.id} · ${e(({succeeded:'已处理',queued:'等待处理',requesting:'批改中',failed:'未完成',unknown:'结果未知'})[r.state]||'已保存')} · ${e(r.kind==='essay'?'作文':'中译英')}</button></p>`).join('')||'<p>暂无记录</p>';
    const id=Number(params.get('image'));if(id)await load(id);
  }
  async function load(id){
    const r=await api('/api/practice/translation-image/'+id);if(!active())return;
    q('#translation-image-preview').innerHTML=`<details open><summary>学生作业原图</summary><a href="${e(r.image_url)}" target="_blank" rel="noopener"><img src="${e(r.image_url)}" alt="本次学生作业原图" style="max-width:100%;max-height:420px"></a></details>${r.reference_image_url?`<details><summary>教师答案原图</summary><a href="${e(r.reference_image_url)}" target="_blank" rel="noopener"><img src="${e(r.reference_image_url)}" alt="本次教师参考答案原图" style="max-width:100%;max-height:320px"></a></details>`:''}${r.reference_answers?`<details><summary>教师参考答案文字</summary><pre class="practice-result">${e(r.reference_answers)}</pre></details>`:''}`;
    const waiting=['queued','requesting'].includes(r.state)&&!r.can_resume;q('#translation-image-form button[type=submit]').disabled=waiting;
    q('#translation-image-status').textContent=r.can_resume?'回复已保存，可继续本地处理，不会调用模型。':waiting?'正在识别和批改，刷新不会重复调用。':r.error||'本次处理结束；识别文字和原图均已保存。';
    const labels={semantic:'语义完整性',grammar:'语法与语言',completeness:'指定词',expression:'表达地道性',content:'内容',language:'语言',organization:'组织结构'};
    q('#translation-image-results').innerHTML=r.items.length?r.items.map(u=>`<article class="practice-correction"><h3>第 ${e(String(u.number))} 题 · ${e(u.kind==='essay'?'作文':'中译英')} · ${u.suggested_score_cents==null?'尚未出分':numberText(u.suggested_score_cents/100)+' / '+numberText(u.projection.max_points_cents/100)+' 分'}</h3><p><strong>题目：</strong>${e(u.source_text||'未识别清楚')}</p>${u.reference_answer?'<p><strong>教师参考答案：</strong>'+e(u.reference_answer)+'</p>':''}<p><strong>学生作答：</strong>${e(u.student_answer||'未识别清楚')}</p><p>${e(u.error||u.validation_failure?.message||u.feedback||'')}</p>${u.priority_action?'<div class="practice-first-change"><strong>优先修改</strong><p>'+e(u.priority_action)+'</p></div>':''}${u.score_cap_reason?'<p class="notice">'+e(u.score_cap_reason)+'</p>':''}<details><summary>分项与原句修改</summary>${Object.entries(u.component_reviews||{}).map(([k,v])=>'<p><strong>'+e(labels[k]||k)+' '+(v.score_cents==null?'待核':numberText(v.score_cents/100)+'分')+'：</strong>'+e(v.reason)+'</p>').join('')}${(u.errors||[]).map(x=>'<p><mark>'+e(x.quote||x.student_segment||'')+'</mark>：'+e(x.explanation||'')+'<br>改为：'+e(x.suggestion||x.suggested_correction||'')+'</p>').join('')}</details>${u.practice_id?`<a href="/practice?id=${u.practice_id}" data-nav>查看完整记录或修改作答</a>`:''}</article>`).join(''):'<p>'+e(waiting?'正在处理，请稍候。':r.error||'本次未取得可用题目。原图已保留，可重新上传或改用文字批改。')+'</p>';
    if(r.can_resume)q('#translation-image-results').insertAdjacentHTML('beforeend',`<button class="btn" data-image-resume="${r.job_id}" data-import-id="${id}">继续处理已保存回复（不调用模型）</button>`);
    if(r.can_recheck)q('#translation-image-results').insertAdjacentHTML('beforeend',`<button class="btn" data-image-recheck="${id}">本地重新处理已保存回复（不调用模型）</button>`);
    clearTimeout(timer);if(waiting)timer=setTimeout(()=>load(id).catch(()=>{if(active())q('#translation-image-status').textContent='进度读取暂时失败，刷新只会查看已保存状态。';}),1000);
  }
  document.addEventListener('change',event=>{
    if(!event.target.closest('#translation-image-form'))return;
    key=uid();q('[name=request_key]').value=key;
    if(event.target.id==='image-kind'){const points=q('[name=points]');points.value=event.target.value==='essay'?'25':'5';syncReferenceMode();}
    if(event.target.dataset.referenceMode){referenceMode=event.target.dataset.referenceMode;syncReferenceMode();}
    if(event.target.matches('[name=image]')){const file=event.target.files[0];if(!file)return;q('[name=source_practice_id]').value='';q('[name=source_import_id]')?.remove();const original=q('#translation-image-preview');if(previews.student)URL.revokeObjectURL(previews.student);previews.student=file?URL.createObjectURL(file):'';original.innerHTML=previews.student?`<img src="${previews.student}" alt="已选择的学生作业图片，尚未发送" style="max-width:100%;max-height:420px">`:'';}
    if(event.target.matches('[name=reference_image]')){const file=event.target.files[0];if(previews.reference)URL.revokeObjectURL(previews.reference);previews.reference=file?URL.createObjectURL(file):'';q('#reference-image-preview').innerHTML=previews.reference?`<img src="${previews.reference}" alt="已选择的教师答案图片，尚未发送" style="max-width:100%;max-height:320px">`:'';}
  });
  document.addEventListener('input',event=>{if(event.target.matches('#translation-image-form textarea')){key=uid();q('[name=request_key]').value=key;}});
  document.addEventListener('click',event=>{
    if(event.target.closest('[data-image-clear-source]')){q('[name=image]').click();return;}
    const mode=event.target.closest('[data-reference-mode]');if(mode){referenceMode=mode.dataset.referenceMode;key=uid();q('[name=request_key]').value=key;syncReferenceMode();return;}
    const resume=event.target.closest('[data-image-resume]');if(resume&&active()){busyAction(resume,async()=>{await api('/api/grading-jobs/'+resume.dataset.imageResume+'/resume',{method:'POST',body:{}});await load(resume.dataset.importId);});return;}
    const recheck=event.target.closest('[data-image-recheck]');if(recheck&&active()){busyAction(recheck,async()=>{const r=await api('/api/practice/translation-image/'+recheck.dataset.imageRecheck+'/recheck',{method:'POST',body:{}});if(!active())return;await load(r.id);});return;}
    const button=event.target.closest('[data-image-result]');if(!button||!active())return;const id=button.dataset.imageResult;Nav.patchURL(new URLSearchParams({view:'image',image:id}));load(id).catch(error=>{q('#translation-image-status').textContent=error.message;});
  });
  document.addEventListener('submit',async event=>{
    if(event.target.id!=='translation-image-form')return;event.preventDefault();const form=event.target;
    const referenceText=form.elements.reference_answers.value.trim(),referenceFile=form.elements.reference_image.files[0];
    if(form.elements.kind.value==='translation'&&!(referenceMode==='text'?referenceText:referenceFile)){q('#translation-image-status').textContent='中译英需要教师参考答案，请粘贴文字或上传答案图片。';return;}
    if(!form.reportValidity())return;const button=form.querySelector('[type=submit]');
    await busyAction(button,async()=>{const data=new FormData(form);data.set('request_key',key);if(referenceMode==='text')data.delete('reference_image');else data.delete('reference_answers');q('#translation-image-status').textContent='正在识别题目、作答并批改…';try{const r=await api('/api/practice/translation-image',{method:'POST',body:data});if(!active())return;Nav.patchURL(new URLSearchParams({view:'image',image:String(r.id)}));await load(r.id);}catch(error){q('#translation-image-status').textContent=error.message;}});
  });
  return {render,entry,openUpload};
})();
