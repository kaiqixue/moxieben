'use strict';
const TaskCreate = (() => {
  const types = {
    dictation: ['单词与短语默写', '词汇、短语与严格匹配练习', 'Aa'],
    translation: ['中译英', '中文原题、参考译文与语义评分', '中→英'],
    summary_cloze: ['概要填空', '逐空核对答案与部分得分', '＿ …'],
    summary: ['概要写作', '原文材料、核心要点与概括表达', '≡'],
    essay: ['应用文写作', '任务要求、语言与篇章组织', '✉'],
    mixed: ['综合试卷', '多种题型混合，分题后由教师核对', '☷']
  };
  let selected = 'mixed', mode = 'word';
  function defaults() {
    if(selected==='translation')return {kind:'sentence',scoring_mode:'translation',points:5};
    if(selected==='summary')return {kind:'summary',points:10,writing_config:{profile:'shanghai-summary',word_max:60,requirements:'Summarize the main idea and the main point(s) of the passage in no more than 60 words.'}};
    if(selected==='essay')return {kind:'essay',points:25,writing_config:{profile:'shanghai-essay',word_min:120,word_max:150}};
    if(selected==='summary_cloze')return {kind:'summary_cloze',points:2};
    return {kind:'word',points:1};
  }
  function steps(stage=1) {
    $$('#task-creation-steps li').forEach((el,i)=>{el.classList.toggle('current',i+1===stage);if(i+1===stage)el.setAttribute('aria-current','step');else el.removeAttribute('aria-current');});
  }
  function sourceField(id,label,optional=false) {
    return `<label class="material-drop field"><strong>${label}</strong><span class="material-upload-icon" aria-hidden="true">↑</span><span>拖入 Word 文件，或<span class="material-link">选择文件</span></span><small>${optional?'可以稍后补充':'支持可编辑 .docx，不超过 5 MB'}</small><input id="${id}" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" aria-label="${label}"><span class="material-filename" data-material-files="${id}" aria-live="polite">尚未选择文件</span></label>`;
  }
  function formContent() {
    const label=types[selected][0];
    const hasScoring=typeof Scoring!=='undefined'&&Scoring.enabled();
    const autoBindBlock=hasScoring&&['summary','essay','translation','mixed'].includes(selected)
      ?`<label class="inline-check"><input id="auto-bind-classroom-standard" type="checkbox" checked>创建后自动启用新版课堂评分标准（上海概要 A–F / 作文三维定档 / 中译英分项）</label>${selected==='summary'||selected==='mixed'?'<label class="field" style="max-width:420px;margin-top:8px">上海概要超词规则<select id="task-summary-word-policy"><option value="standard" selected>常规模拟（超 1–5 词扣 0.5 分，超 6 词扣 1 分）</option><option value="lenient">宽松练习（超词仅提醒，不扣分）</option><option value="strict">严苛考场（超 1–10 词扣 1 分，超 11 词扣 2 分）</option></select></label>':''}`:'';
    const editorHidden=['summary','essay','translation'].includes(selected)?'':'hidden';
    return `<section class="card material-panel"><div class="card-header"><div><h2>导入${label}</h2><p>${selected==='mixed'?'自动建议题型，核对后分别设置答案与评分标准。':'可导入 Word / 粘贴文本，或直接在下方表单填写题目。'}</p></div><span class="badge">已选择：${label}</span></div><div class="card-content"><div class="material-tabs" role="group" aria-label="材料录入方式"><button type="button" class="btn" data-create-action="mode" data-mode="word" aria-pressed="true">上传 Word</button><button type="button" class="btn" data-create-action="mode" data-mode="text" aria-pressed="false">粘贴文本</button><button type="button" class="btn" data-create-action="manual">手动录入</button></div><div id="material-word" class="material-import-grid">${sourceField('word-file','试题材料')}${sourceField('answer-word-file','参考答案（选填）',true)}</div><div id="material-text" class="material-import-grid" hidden><label class="field">试题材料<textarea id="material-text-input" rows="8" maxlength="200000" placeholder="${escapeHTML(example())}"></textarea></label><label class="field">参考答案（选填）<textarea id="material-answer-text" rows="8" maxlength="200000" placeholder="例如：1. 参考答案；也可以在试题中用“参考译文：”或“参考范文：”标注。"></textarea></label></div><details class="material-help"><summary>查看可识别格式与导入边界</summary><p>综合试卷请保留“单词默写 / 中译英 / 概要填空 / 概要写作 / 应用文写作”等标题；题号可在各组重新从 1 开始。也支持原有 Section A/B 试卷格式。</p><pre>${escapeHTML(example())}</pre><p>未可靠分类的题目须手动选择。不会编造答案；扫描图片请使用后续照片上传流程。预览尚不创建作业。</p></details><div class="material-process"><span>上传材料</span><span aria-hidden="true">→</span><span>识别并分类</span><span aria-hidden="true">→</span><span>教师核对</span></div><p class="muted tiny">普通解析不调用 AI。AI 辅助仅在你明确点击后发送 Word 文字，可能计费；分题结果仍须核对。</p><div id="word-warnings" role="status" aria-live="polite"></div><p class="notice error" id="material-error" role="alert" hidden></p><div class="material-actions"><button class="btn" type="button" data-action="preview-word-ai">AI 辅助分题（Word）</button><button class="btn primary" type="button" data-action="preview-word">导入并预览</button></div></div></section><section class="card task-review-panel" id="task-editor-panel" ${editorHidden}><div class="card-header"><div><h2>核对题目与评分要求</h2><p>已按所选题型带入默认模板与分值，均可修改；确认后才创建。</p></div><button class="btn small" type="button" data-action="add-row">＋ 添加一题</button></div><div class="card-content form-grid"><label class="field">任务名称<input name="task_name" maxlength="120" required placeholder="为本次作业填写名称"></label><input id="word-source-name" type="hidden"><details><summary>试卷原文与说明（可修改）</summary><label class="field">试题说明<textarea id="task-instructions" maxlength="4000" rows="2"></textarea></label><label class="field">完整题干<textarea id="task-passage" maxlength="200000" rows="8"></textarea></label></details>${selected==='dictation'||selected==='mixed'?'<details><summary>按行批量添加默写答案</summary><div class="paste-row"><label class="field">一行一题<textarea id="paste-answers" rows="3"></textarea></label><button class="btn" type="button" data-action="paste-rows">添加到答案表</button></div></details>':''}</div><div class="table-wrap"><table class="answer-editor"><thead><tr><th>题号</th><th>类型</th><th>题目、材料与参考答案</th><th>可接受写法（选填）</th><th>分值</th><th></th></tr></thead><tbody id="answer-rows">${answerRow(1,'',defaults())}</tbody></table></div><div class="card-content">${autoBindBlock}<label class="inline-check" id="word-confirmation"><input id="word-confirmed" type="checkbox" required>我已核对题型、中文原题、写作材料、参考答案及分值</label><p class="muted tiny">AI 仅生成评分建议，须由教师核对后确认最终成绩。</p></div><div class="editor-footer"><span id="editor-total" class="muted">共 1 题 · 总分 1 分</span><button class="btn primary" type="submit">确认并创建作业</button></div></section><details class="card material-advanced"><summary class="card-content">高级：按原有分组选择答案 Word</summary><div class="card-content"><p>用于旧版半句 / 整句 / 写作答案分组。填入时会替换题目表，请核对后使用；综合试卷优先使用上方“参考答案”配对。</p><button class="btn" type="button" data-action="preview-answer-word">识别并预览答案</button><div id="answer-word-preview" aria-live="polite"></div></div></details>`;
  }
  function example() {
    const examples={dictation:'1. apple\n2. go to school',translation:'中译英（5分）\n1. 他每天步行去学校。\n参考译文：He walks to school every day.',summary_cloze:'概要填空（2分）\n阅读材料：Students worked in the garden.\n写作要求：Complete: Students {{s1}} in the garden.\n参考答案：worked',summary:'概要写作（10分）\n阅读材料：在此粘贴英文原文。\n写作要求：Summarize the passage in no more than 60 words.\n参考范文：可选，粘贴参考概要。',essay:'应用文写作（25分）\n写作要求：Write an email about a school activity and explain why you enjoyed it.\n参考范文：可选，粘贴参考邮件。'};
    return examples[selected]||examples.translation+'\n\n'+examples.essay;
  }
  function choose(type,initial=false) {
    if(!types[type]||state.busy)return;
    if(!initial&&selected!==type&&state.newTaskDirty&&!confirm('更换题型入口会清空当前未保存的导入草稿，是否继续？'))return;
    selected=type;mode='word';
    $$('#task-type-cards button').forEach(b=>{const active=b.dataset.taskType===type;b.classList.toggle('selected',active);b.setAttribute('aria-pressed',String(active));});
    $('#task-create-content').innerHTML=formContent();state.newTaskDirty=false;steps(1);updateEditorTotal();
  }
  function render() {
    selected='mixed';mode='word';
    $('#breadcrumb').textContent='工作台 / 新建批改任务';
    $('#main').innerHTML=heading('新建批改任务','先选择作业类型，再导入题目、参考答案与评分要求。','<a class="btn" href="/tasks" data-nav>返回任务列表</a>')+
      '<ol class="task-creation-steps" id="task-creation-steps" aria-label="创建步骤"><li>选择题型</li><li>导入与核对</li><li>创建作业</li></ol><div class="task-type-cards" id="task-type-cards">'+Object.entries(types).map(([id,v])=>`<button type="button" class="task-type-card" data-task-type="${id}" aria-pressed="false"><span class="task-type-icon" aria-hidden="true">${v[2]}</span><span class="task-type-copy"><strong>${v[0]}</strong><small>${v[1]}</small></span><span class="task-type-check" aria-hidden="true">✓ 已选择</span><span class="task-type-arrow" aria-hidden="true">›</span></button>`).join('')+'</div><form id="new-task-form"><div id="task-create-content"></div></form>';
    choose('mixed',true);
  }
  function showEditor() {$('#task-editor-panel').hidden=false;steps(2);updateEditorTotal();}
  function applyDraft(draft) {
    $('#answer-rows').innerHTML=draft.questions.map(q=>answerRow(q.number,q.answer,q)).join('');
    $('#new-task-form').elements.task_name.value=draft.name;
    $('#task-passage').value=draft.passage||'';$('#task-instructions').value=draft.instructions||'';
    $('#word-source-name').value=draft.source_name||'';
    $('#word-warnings').innerHTML='<p>已预览 '+draft.questions.length+' 道题，尚未保存。</p><ul>'+draft.warnings.map(w=>'<li>'+escapeHTML(w)+'</li>').join('')+'</ul>';
    $('#word-confirmed').checked=false;state.newTaskDirty=true;showEditor();
    $('#task-editor-panel').scrollIntoView({block:'start',behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
  }
  async function preview(useAI=false) {
    const version=state.routeVersion,type=selected;
    if(!$('#task-editor-panel').hidden&&state.newTaskDirty&&!confirm('重新导入会替换下方未保存的题目表，是否继续？'))return;
    if(useAI&&mode!=='word')throw new Error('AI 辅助仅用于 Word；粘贴文本请点击“导入并预览”。');
    if(useAI&&!confirm('将把这份 Word 的文字发送到当前配置的 AI 服务，可能计费。继续分题预览吗？'))return;
    let draft;
    try {
      $('#material-error').hidden=true;
      if(mode==='text')draft=await api('/api/tasks/import-text',{method:'POST',body:{task_type:type,text:$('#material-text-input').value,answers_text:$('#material-answer-text').value}});
      else {
        const body=new FormData();body.append('file',selectedWord('#word-file'));body.append('task_type',type);
        const answer=$('#answer-word-file').files[0];
        if(answer)body.append('answers_file',selectedWord('#answer-word-file'));
        if(useAI)body.append('mode','ai');
        draft=await api('/api/tasks/import-word',{method:'POST',body});
      }
      if(version!==state.routeVersion||selected!==type)return;
      applyDraft(draft);toast('预览已生成，请核对后创建。');
    } catch(error) {
      if(version===state.routeVersion){$('#material-error').textContent=error.message;$('#material-error').hidden=false;}
      throw error;
    }
  }
  document.addEventListener('click',event=>{
    const card=event.target.closest('[data-task-type]');if(card){if(selected!==card.dataset.taskType)choose(card.dataset.taskType);return;}
    const button=event.target.closest('[data-create-action]');if(!button||state.busy)return;
    if(button.dataset.createAction==='manual'){showEditor();$('#new-task-form').elements.task_name.focus();return;}
    if(button.dataset.createAction==='mode'){
      mode=button.dataset.mode;$('#material-word').hidden=mode!=='word';$('#material-text').hidden=mode!=='text';
      $$('[data-create-action=mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.mode===mode)));
    }
  });
  document.addEventListener('change',event=>{
    const label=$(`[data-material-files="${event.target.id}"]`);if(label)label.textContent=event.target.files?.[0]?.name||'尚未选择文件';
  });
  return {render,preview,showEditor,defaults,creationPayload:()=>({task_type:selected,material_reviewed:!!$('#word-confirmed')?.checked})};
})();
