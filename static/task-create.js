'use strict';
const TaskCreate = (() => {
  const types = {
    summary: ['概要写作', '上海 A–F 六档 · ≤60 词'],
    essay: ['应用文写作', '内容 / 语言 / 组织'],
    translation: ['中译英', '逐句语义与表达'],
    dictation: ['单词默写', '词组短语精确匹配'],
    grammar: ['语法填空', '语篇内嵌空精确匹配'],
    summary_cloze: ['概要填空', '逐空核对与部分分'],
    mixed: ['综合试卷', '多题型 Word 导入']
  };
  let selected = 'summary', mode = 'direct', importedDraft = false;
  let transItems = [{source_text: '', answer: '', translation_requirements: '', points: 5}];

  const isDedicatedCard = () => ['summary', 'essay', 'translation'].includes(selected) && !importedDraft;

  function defaults() {
    if (selected === 'translation') return {kind: 'sentence', scoring_mode: 'translation', points: 5};
    if (selected === 'summary') return {kind: 'summary', points: 10, writing_config: {profile: 'shanghai-summary', word_max: 60, requirements: 'Summarize the main idea and the main point(s) of the passage in no more than 60 words.'}};
    if (selected === 'essay') return {kind: 'essay', points: 25, writing_config: {profile: 'shanghai-essay', word_min: 120, word_max: 150}};
    if (selected === 'summary_cloze') return {kind: 'summary_cloze', points: 2};
    if (selected === 'grammar') return {kind: 'grammar', points: 1};
    return {kind: 'word', points: 1};
  }

  function sourceField(id, label, optional = false) {
    return `<label class="material-drop field"><strong>${label}</strong><span class="material-upload-icon" aria-hidden="true">↑</span><span>拖入 Word 文件，或<span class="material-link">选择文件</span></span><small>${optional ? '可以稍后补充' : '支持可编辑 .docx，不超过 5 MB'}</small><input id="${id}" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" aria-label="${label}"><span class="material-filename" data-material-files="${id}" aria-live="polite">尚未选择文件</span></label>`;
  }

  function example() {
    const examples = {
      dictation: '1. apple\n2. go to school',
      grammar: 'Grammar 每题一分，共两分，区分大小写。\nSection B\nIt is the time (1) ________ they work hard (2) ________ (make) progress.\n\n答案：\n1. when  2. making',
      translation: '中译英（5分）\n1. 他每天步行去学校。\n参考译文：He walks to school every day.',
      summary_cloze: '概要填空（2分）\n阅读材料：Students worked in the garden.\n写作要求：Complete: Students {{s1}} in the garden.\n参考答案：worked',
      summary: '概要写作（10分）\n阅读材料：在此粘贴英文原文。\n写作要求：Summarize the passage in no more than 60 words.\n参考范文：可选，粘贴参考概要。',
      essay: '应用文写作（25分）\n写作要求：Write an email about a school activity and explain why you enjoyed it.\n参考范文：可选，粘贴参考邮件。'
    };
    return examples[selected] || examples.translation + '\n\n' + examples.essay;
  }

  function transCardHTML(item, idx) {
    return `<article class="tc-trans-item" data-tc-trans="${idx}">
      <div class="tc-trans-head">
        <strong>第 ${idx + 1} 题 · 中译英</strong>
        ${transItems.length > 1 ? `<button type="button" class="btn small" data-tc-remove-trans="${idx}">删除本题</button>` : ''}
      </div>
      <label class="field">中文原题<textarea data-tc-trans-field="source_text" rows="2" maxlength="4000" required placeholder="例如：别忘了关煤气灶，然后把电蒸锅插头拔了，好吗？（forget）">${escapeHTML(item.source_text || '')}</textarea></label>
      <label class="field">英文参考译文<textarea data-tc-trans-field="answer" rows="2" maxlength="4000" required placeholder="例如：Don't forget to turn off the gas stove and unplug the electric steamer, will you?">${escapeHTML(item.answer || '')}</textarea></label>
      <div class="tc-row-2">
        <label class="field">提示词 / 语法要求（选填）<input data-tc-trans-field="translation_requirements" maxlength="2000" value="${escapeHTML(item.translation_requirements || '')}" placeholder="例如：使用 forget / 定语从句"></label>
        <label class="field">本题分值<input data-tc-trans-field="points" type="number" min="0.01" max="1000" step="0.01" value="${item.points ?? 5}" required></label>
      </div>
    </article>`;
  }

  function directCardEditorHTML() {
    if (selected === 'summary') {
      return `<section class="card tc-writing-card" id="tc-direct-panel">
        <div class="card-header"><div><h2>填写上海概要写作题目</h2><p>默认采用上海高考概要标准（内容 5 + 语言 5，A–F 六档，≤60 词）；内容要点可留空由 AI 从原文提炼。</p></div><span class="badge blue">上海概要 · 10 分</span></div>
        <div class="card-content">
          <div class="tc-meta-grid">
            <label class="field">作业名称<input name="task_name" maxlength="120" required placeholder="例如：高三一模概要写作 · Post-holiday Blues"></label>
            <div class="tc-row-2">
              <label class="field">满分<input id="tc-sum-points" type="number" min="0.5" max="100" step="0.5" value="10" required></label>
              <label class="field">词数上限<input id="tc-sum-word-max" type="number" min="20" max="500" value="60"></label>
            </div>
          </div>
          <label class="field">阅读原文（必填）<textarea id="tc-sum-passage" rows="7" maxlength="20000" required placeholder="粘贴需要学生概括的英文阅读理解原文…"></textarea></label>
          <div class="tc-row-2">
            <label class="field">写作要求<textarea id="tc-sum-req" rows="2" maxlength="4000">Summarize the main idea and the main point(s) of the passage in no more than 60 words.</textarea></label>
            <label class="field">超词扣分规则<select id="task-summary-word-policy"><option value="standard" selected>常规模拟（超 1–5 词扣 0.5 分，超 6 词扣 1 分）</option><option value="lenient">宽松练习（超词仅提醒，不扣分）</option><option value="strict">严苛考场（超 1–10 词扣 1 分，超 11 词扣 2 分）</option></select></label>
          </div>
          <details class="tc-collapse">
            <summary>选填：自定义核心要点或参考范文（不填也可直接 AI 批改）</summary>
            <div class="form-grid">
              <label class="field">核心内容要点（一行一条，留空则由 AI 自动从原文提炼）<textarea id="tc-sum-points-list" rows="3" maxlength="10000" placeholder="可选：每行写一条要点"></textarea></label>
              <label class="field">参考改写范文（选填，供教师与学生对照）<textarea id="tc-sum-sample" rows="4" maxlength="4000" placeholder="可选：粘贴 ≤60 词的参考概要范文"></textarea></label>
            </div>
          </details>
        </div>
      </section>`;
    }
    if (selected === 'essay') {
      return `<section class="card tc-writing-card" id="tc-direct-panel">
        <div class="card-header"><div><h2>填写应用文 / 作文题目</h2><p>默认采用上海高中作文三维定档标准（内容 10 + 语言 10 + 组织 5）；无需提前手写 JSON。</p></div><span class="badge blue">作文 · 25 分</span></div>
        <div class="card-content">
          <div class="tc-meta-grid">
            <label class="field">作业名称<input name="task_name" maxlength="120" required placeholder="例如：高三一模应用文 · 时间胶囊英文信"></label>
            <div class="tc-row-3">
              <label class="field">满分<input id="tc-essay-points" type="number" min="1" max="100" step="0.5" value="25" required></label>
              <label class="field">最少词数<input id="tc-essay-min" type="number" min="1" max="2000" value="120"></label>
              <label class="field">最多词数<input id="tc-essay-max" type="number" min="1" max="2000" value="150"></label>
            </div>
          </div>
          <label class="field">写作题目与要求（必填）<textarea id="tc-essay-req" rows="5" maxlength="4000" required placeholder="粘贴完整中文或英文作文题干与必答要点…"></textarea></label>
          <details class="tc-collapse">
            <summary>选填：参考范文、补充阅读材料或拆解要点</summary>
            <div class="form-grid">
              <label class="field">参考范文（选填，多行文本）<textarea id="tc-essay-sample" rows="5" maxlength="4000" placeholder="可选：粘贴教师参考范文"></textarea></label>
              <label class="field">阅读背景材料（选填）<textarea id="tc-essay-passage" rows="3" maxlength="20000"></textarea></label>
              <label class="field">必答内容要点（选填，一行一条）<textarea id="tc-essay-points-list" rows="3" maxlength="10000"></textarea></label>
            </div>
          </details>
        </div>
      </section>`;
    }
    return `<section class="card tc-writing-card" id="tc-direct-panel">
      <div class="card-header"><div><h2>填写中译英题目</h2><p>逐句填写中文原题与英文参考译文；合理的其他译法同样得分，AI 仅生成建议分。</p></div><button type="button" class="btn small primary" data-tc-add-trans>＋ 添加下一句</button></div>
      <div class="card-content">
        <label class="field" style="max-width:520px">作业名称<input name="task_name" maxlength="120" required placeholder="例如：高三一模中译英专项（4 句）"></label>
        <div class="tc-trans-wrap" id="tc-trans-list">${transItems.map((it, i) => transCardHTML(it, i)).join('')}</div>
        <div class="button-row"><button type="button" class="btn small" data-tc-add-trans>＋ 再添加一句中译英</button></div>
      </div>
    </section>`;
  }

  function importPanelHTML() {
    const label = types[selected][0];
    return `<section class="card material-panel" id="tc-import-panel" ${mode === 'direct' ? 'hidden' : ''}>
      <div class="card-header"><div><h2>${mode === 'text' ? '粘贴文本智能分题' : '上传 Word 导入' + label}</h2><p>${selected === 'mixed' ? '自动识别综合卷中的多种题型，导入后可逐题核对修改。' : '解析后自动填入下方核对表，预览阶段不会创建作业。'}</p></div></div>
      <div class="card-content">
        <div id="material-word" class="material-import-grid" ${mode === 'word' ? '' : 'hidden'}>${sourceField('word-file', '试题材料 (.docx)')}${sourceField('answer-word-file', '参考答案（选填）', true)}</div>
        <div id="material-text" class="material-import-grid" ${mode === 'text' ? '' : 'hidden'}>
          <label class="field">试题材料<textarea id="material-text-input" rows="7" maxlength="200000" placeholder="${escapeHTML(example())}"></textarea></label>
          <label class="field">参考答案（选填）<textarea id="material-answer-text" rows="7" maxlength="200000" placeholder="例如：1. 参考答案；也可在试题中用“参考译文：”或“参考范文：”标注。"></textarea></label>
        </div>
        <details class="material-help"><summary>查看可识别格式示例</summary><pre>${escapeHTML(example())}</pre></details>
        <div id="word-warnings" role="status" aria-live="polite"></div>
        <p class="notice error" id="material-error" role="alert" hidden></p>
        <div class="material-actions">
          ${mode === 'word' ? '<button class="btn" type="button" data-action="preview-word-ai">AI 辅助分题（Word）</button>' : ''}
          <button class="btn primary" type="button" data-action="preview-word">导入并预览题目</button>
        </div>
        ${mode === 'word' && selected === 'mixed' ? '<details class="material-advanced"><summary class="tiny muted" style="cursor:pointer">旧版兼容：按原有分组选择答案 Word</summary><div style="margin-top:10px"><button class="btn small" type="button" data-action="preview-answer-word">识别并预览答案</button><div id="answer-word-preview" aria-live="polite"></div></div></details>' : ''}
      </div>
    </section>`;
  }

  function tableEditorHTML() {
    const showTable = !isDedicatedCard() && (mode === 'direct' || importedDraft);
    const hasWordPolicy = selected === 'summary' || selected === 'mixed';
    return `<section class="card task-review-panel" id="task-editor-panel" ${showTable ? '' : 'hidden'}>
      <div class="card-header"><div><h2>${importedDraft ? '核对导入的题目与分值' : '填写题目与标准答案'}</h2><p>${importedDraft ? '请核对自动识别的题型、材料、参考答案与分值，确认无误后创建。' : '支持逐题添加或按行批量粘贴默写答案。'}</p></div><button class="btn small" type="button" data-action="add-row">＋ 添加一题</button></div>
      <div class="card-content form-grid">
        <label class="field">作业名称<input name="task_name" maxlength="120" ${showTable ? 'required' : ''} placeholder="为本次作业填写名称"></label>
        <input id="word-source-name" type="hidden">
        ${selected === 'dictation' || selected === 'mixed' ? '<details class="tc-collapse" ' + (selected === 'dictation' && !importedDraft ? 'open' : '') + '><summary>按行批量粘贴默写答案（一行一题，最快录入）</summary><div class="paste-row"><label class="field">每行一道词/短语/句子<textarea id="paste-answers" rows="4" placeholder="apple\ngo to school\nlook forward to"></textarea></label><button class="btn" type="button" data-action="paste-rows">批量加入题目表</button></div></details>' : ''}
        ${importedDraft ? '<details class="tc-collapse"><summary>试卷原文与说明（可修改）</summary><div class="form-grid"><label class="field">试题说明<textarea id="task-instructions" maxlength="4000" rows="2"></textarea></label><label class="field">完整题干<textarea id="task-passage" maxlength="200000" rows="6"></textarea></label></div></details>' : '<input id="task-instructions" type="hidden"><input id="task-passage" type="hidden">'}
        ${hasWordPolicy && importedDraft ? '<label class="field" style="max-width:420px">上海概要超词规则<select id="task-summary-word-policy"><option value="standard" selected>常规模拟（超 1–5 词扣 0.5 分，超 6 词扣 1 分）</option><option value="lenient">宽松练习（不扣分）</option><option value="strict">严苛考场（超 1–10 词扣 1 分，超 11 词扣 2 分）</option></select></label>' : ''}
      </div>
      <div class="table-wrap"><table class="answer-editor"><thead><tr><th>题号</th><th>类型</th><th>题目、材料与参考答案</th><th>可接受写法（选填）</th><th>分值</th><th></th></tr></thead><tbody id="answer-rows">${answerRow(1, '', defaults())}</tbody></table></div>
    </section>`;
  }

  function footerHTML() {
    const hasScoring = typeof Scoring !== 'undefined' && Scoring.enabled();
    const showAutoBind = hasScoring && ['summary', 'essay', 'translation', 'mixed'].includes(selected);
    return `<section class="card" id="tc-submit-bar">
      <div class="tc-footer">
        <div class="tc-footer-options">
          ${showAutoBind ? '<label class="inline-check"><input id="auto-bind-classroom-standard" type="checkbox" checked>创建后自动启用新版课堂评分标准（上海概要 A–F / 作文三维定档 / 中译英分项）</label>' : ''}
          <label class="inline-check" id="word-confirmation" ${importedDraft ? '' : 'hidden'}><input id="word-confirmed" type="checkbox" ${importedDraft ? 'required' : ''}>我已核对自动导入的题型、题目材料、参考答案与分值</label>
          <span class="tiny muted">写作、概要与中译英的 AI 建议分须教师核对后才计入正式成绩。</span>
        </div>
        <div class="tc-footer-actions">
          <span id="editor-total" class="muted">共 1 题</span>
          <button class="btn primary" id="tc-submit-btn" type="submit">确认并创建作业</button>
        </div>
      </div>
    </section>`;
  }

  function renderWorkspace() {
    const host = $('#task-create-content');
    if (!host) return;
    const directLabel = selected === 'mixed' ? '手动逐题添加' : '直接填写（推荐）';
    const modeBar = `<div class="tc-mode-bar">
      <div class="tc-mode-tabs" role="group" aria-label="录题方式">
        <button type="button" class="tc-mode-tab" data-create-action="mode" data-mode="direct" aria-pressed="${mode === 'direct'}">${directLabel}</button>
        <button type="button" class="tc-mode-tab" data-create-action="mode" data-mode="text" aria-pressed="${mode === 'text'}">粘贴文本分题</button>
        <button type="button" class="tc-mode-tab" data-create-action="mode" data-mode="word" aria-pressed="${mode === 'word'}">上传 Word (.docx)</button>
      </div>
      ${importedDraft ? '<button type="button" class="btn small" data-create-action="reset-direct">返回简洁表单</button>' : ''}
    </div>`;
    const mainBody = mode === 'direct' && isDedicatedCard()
      ? directCardEditorHTML()
      : importPanelHTML() + tableEditorHTML();
    const showFooter = mode === 'direct' || importedDraft;
    host.innerHTML = `<div class="tc-shell">${modeBar}${mainBody}${showFooter ? footerHTML() : ''}</div>`;
    updateSummary();
  }

  function choose(type, initial = false) {
    if (!types[type] || state.busy) return;
    if (!initial && selected !== type && state.newTaskDirty && !confirm('切换题型会清空当前未保存的填写内容，是否继续？')) return;
    selected = type;
    importedDraft = false;
    mode = (type === 'mixed' || type === 'grammar') ? 'word' : 'direct';
    transItems = [{source_text: '', answer: '', translation_requirements: '', points: 5}];
    $$('#task-type-cards button').forEach(b => {
      const active = b.dataset.taskType === type;
      b.classList.toggle('selected', active);
      b.setAttribute('aria-pressed', String(active));
    });
    state.newTaskDirty = false;
    renderWorkspace();
  }

  function render() {
    const qType = new URLSearchParams(location.search).get('type');
    selected = types[qType] ? qType : 'summary';
    importedDraft = false;
    mode = selected === 'mixed' ? 'word' : 'direct';
    $('#breadcrumb').textContent = '作业管理 / 新建作业';
    $('#main').innerHTML = heading('新建作业', '选择题型后直接填写或导入试题；勾选班级可一步布置并自动启用新版课堂标准。', '<a class="btn" href="/assignments" data-nav>返回作业管理</a>') +
      `<div class="tc-shell"><div class="tc-type-bar" id="task-type-cards" role="tablist" aria-label="选择作业题型">${Object.entries(types).map(([id, v]) => `<button type="button" class="tc-type-pill" data-task-type="${id}" aria-pressed="false"><span>${v[0]}</span><small>${v[1]}</small></button>`).join('')}</div><form id="new-task-form"><div id="task-create-classes-slot"></div><div id="task-create-content"></div></form></div>`;
    choose(selected, true);
  }

  function showEditor() {
    const panel = $('#task-editor-panel');
    if (panel) panel.hidden = false;
    const bar = $('#tc-submit-bar');
    if (bar) bar.hidden = false;
    updateSummary();
  }

  function applyDraft(draft) {
    importedDraft = true;
    renderWorkspace();
    $('#answer-rows').innerHTML = draft.questions.map(q => answerRow(q.number, q.answer, q)).join('');
    const nameInput = $('#task-editor-panel [name="task_name"]');
    if (nameInput) nameInput.value = draft.name || '';
    if ($('#task-passage')) $('#task-passage').value = draft.passage || '';
    if ($('#task-instructions')) $('#task-instructions').value = draft.instructions || '';
    if ($('#word-source-name')) $('#word-source-name').value = draft.source_name || '';
    if ($('#word-warnings')) {
      $('#word-warnings').innerHTML = '<p>已预览 ' + draft.questions.length + ' 道题，尚未保存。</p>' + (draft.warnings?.length ? '<ul>' + draft.warnings.map(w => '<li>' + escapeHTML(w) + '</li>').join('') + '</ul>' : '');
    }
    if ($('#word-confirmed')) $('#word-confirmed').checked = false;
    state.newTaskDirty = true;
    updateSummary();
    $('#task-editor-panel')?.scrollIntoView({block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'});
  }

  async function preview(useAI = false) {
    const version = state.routeVersion, type = selected;
    if (importedDraft && state.newTaskDirty && !confirm('重新导入会替换下方未保存的题目表，是否继续？')) return;
    if (useAI && mode !== 'word') throw new Error('AI 辅助仅用于 Word；粘贴文本请点击“导入并预览题目”。');
    if (useAI && !confirm('将把这份 Word 的文字发送到当前配置的 AI 服务，可能计费。继续分题预览吗？')) return;
    let draft;
    try {
      if ($('#material-error')) $('#material-error').hidden = true;
      if (mode === 'text') {
        draft = await api('/api/tasks/import-text', {method: 'POST', body: {task_type: type, text: $('#material-text-input').value, answers_text: $('#material-answer-text').value}});
      } else {
        const body = new FormData();
        body.append('file', selectedWord('#word-file'));
        body.append('task_type', type);
        const answer = $('#answer-word-file')?.files?.[0];
        if (answer) body.append('answers_file', selectedWord('#answer-word-file'));
        if (useAI) body.append('mode', 'ai');
        draft = await api('/api/tasks/import-word', {method: 'POST', body});
      }
      if (version !== state.routeVersion || selected !== type) return;
      applyDraft(draft);
      toast('预览已生成，请核对后创建。');
    } catch (error) {
      if (version === state.routeVersion && $('#material-error')) {
        $('#material-error').textContent = error.message;
        $('#material-error').hidden = false;
        return;
      }
      throw error;
    }
  }

  function syncTransFromDOM() {
    const cards = $$('[data-tc-trans]');
    if (!cards.length) return;
    transItems = cards.map(card => ({
      source_text: $('[data-tc-trans-field="source_text"]', card).value,
      answer: $('[data-tc-trans-field="answer"]', card).value,
      translation_requirements: $('[data-tc-trans-field="translation_requirements"]', card).value,
      points: Number($('[data-tc-trans-field="points"]', card).value || 5)
    }));
  }

  function updateSummary() {
    const totalEl = $('#editor-total'), btn = $('#tc-submit-btn');
    if (!totalEl) return;
    const checkedClasses = $$('input[name=workflow_classes]:checked').length;
    if (btn) btn.textContent = checkedClasses > 0 ? `创建并布置到 ${checkedClasses} 个班级` : '保存为试题模板';
    if (mode === 'direct' && isDedicatedCard()) {
      if (selected === 'summary') {
        const pts = Number($('#tc-sum-points')?.value || 10);
        totalEl.textContent = `概要写作 1 题 · 总分 ${numberText(pts)} 分`;
      } else if (selected === 'essay') {
        const pts = Number($('#tc-essay-points')?.value || 25);
        totalEl.textContent = `应用文写作 1 题 · 总分 ${numberText(pts)} 分`;
      } else {
        const cards = $$('[data-tc-trans]');
        const sum = cards.reduce((acc, c) => acc + Number($('[data-tc-trans-field="points"]', c)?.value || 5), 0);
        totalEl.textContent = `中译英 ${cards.length} 题 · 总分 ${numberText(sum)} 分`;
      }
      return;
    }
    const rows = $$('#answer-rows tr');
    const counts = {};
    rows.forEach(row => { const kind = $('select', row).value; counts[kind] = (counts[kind] || 0) + 1; });
    const pts = rows.reduce((sum, row) => sum + Number($('.points-input', row).value.trim() || 1), 0);
    totalEl.textContent = `${Object.entries(counts).map(([kind, n]) => (kindNames[kind] || (kind === 'translation' ? '中译英' : '待分类')) + ' ' + n + ' 题').join(' · ')} · 共 ${rows.length} 题 · 总分 ${numberText(pts)} 分`;
  }

  function collectQuestions(form) {
    const nameInput = form.querySelector('#tc-direct-panel [name="task_name"], #task-editor-panel [name="task_name"]');
    const taskName = (nameInput?.value || '').trim();
    if (!taskName) throw new Error('请填写作业名称。');

    if (mode === 'direct' && isDedicatedCard()) {
      if (selected === 'summary') {
        const passage = ($('#tc-sum-passage')?.value || '').trim();
        if (!passage) throw new Error('请粘贴概要写作的阅读原文。');
        const pts = Number($('#tc-sum-points')?.value || 10);
        const wmax = $('#tc-sum-word-max')?.value === '' ? 60 : Number($('#tc-sum-word-max').value);
        const req = ($('#tc-sum-req')?.value || '').trim() || 'Summarize the main idea and the main point(s) of the passage in no more than 60 words.';
        const kp = ($('#tc-sum-points-list')?.value || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean);
        const sample = ($('#tc-sum-sample')?.value || '').trim();
        return {
          taskName,
          questions: [{
            number: 1, kind: 'summary', scoring_mode: 'strict', points: pts, answer: sample, variants: [],
            context: '', hint: '', paper_section: '', paper_number: '',
            writing_config: {profile: 'shanghai-summary', source_passage: passage, requirements: req, word_min: null, word_max: wmax, key_points: kp}
          }],
          passage: '', instructions: '', sourceName: '',
          wordPolicy: $('#task-summary-word-policy')?.value || 'standard',
          needsConfirm: false
        };
      }
      if (selected === 'essay') {
        const req = ($('#tc-essay-req')?.value || '').trim();
        if (!req) throw new Error('请填写写作题目与要求。');
        const pts = Number($('#tc-essay-points')?.value || 25);
        const wmin = $('#tc-essay-min')?.value === '' ? null : Number($('#tc-essay-min').value);
        const wmax = $('#tc-essay-max')?.value === '' ? null : Number($('#tc-essay-max').value);
        const sample = ($('#tc-essay-sample')?.value || '').trim();
        const passage = ($('#tc-essay-passage')?.value || '').trim();
        const kp = ($('#tc-essay-points-list')?.value || '').split(/\r?\n/).map(s => s.trim()).filter(Boolean);
        return {
          taskName,
          questions: [{
            number: 1, kind: 'essay', scoring_mode: 'strict', points: pts, answer: sample, variants: [],
            context: '', hint: '', paper_section: '', paper_number: '',
            writing_config: {profile: 'shanghai-essay', source_passage: passage, requirements: req, word_min: wmin, word_max: wmax, key_points: kp}
          }],
          passage: '', instructions: '', sourceName: '',
          wordPolicy: 'standard',
          needsConfirm: false
        };
      }
      syncTransFromDOM();
      if (!transItems.length) throw new Error('请至少填写一道中译英题目。');
      const questions = transItems.map((it, idx) => {
        const src = (it.source_text || '').trim(), ans = (it.answer || '').trim();
        if (!src) throw new Error(`第 ${idx + 1} 题缺少中文原题。`);
        if (!ans) throw new Error(`第 ${idx + 1} 题缺少英文参考译文。`);
        return {
          number: idx + 1, kind: 'sentence', scoring_mode: 'translation',
          source_text: src, answer: ans, translation_requirements: (it.translation_requirements || '').trim(),
          variants: [], points: Number(it.points || 5),
          context: '', hint: '', paper_section: '', paper_number: ''
        };
      });
      return {taskName, questions, passage: '', instructions: '', sourceName: '', wordPolicy: 'standard', needsConfirm: false};
    }

    const rows = $$('#answer-rows tr');
    if (!rows.length) throw new Error('请至少添加一道题。');
    const questions = rows.map(row => ({
      ...Translation.creationValues(row),
      ...Writing.creationValues(row),
      number: Number($('.number-input', row).value),
      paper_section: $('.paper-section-input', row).value.trim(),
      paper_number: $('.paper-number-input', row).value,
      context: $('.context-input', row).value,
      hint: $('.hint-input', row).value,
      kind: $('select', row).value === 'translation' ? 'sentence' : $('select', row).value,
      answer: $('.answer-input', row).value.trim(),
      variants: $('.variant-input', row).value.split('|').map(x => x.trim()).filter(Boolean),
      points: Number($('.points-input', row).value.trim() || 1)
    }));
    if (questions.some(q => !q.answer && !Writing.isWriting(q.kind))) throw new Error('每道题都需要填写标准答案。');
    const sourceName = $('#word-source-name')?.value || '';
    if ((importedDraft || sourceName) && !$('#word-confirmed')?.checked) throw new Error('请先核对自动导入的题目并勾选确认。');
    return {
      taskName, questions,
      passage: $('#task-passage')?.value || '',
      instructions: $('#task-instructions')?.value || '',
      sourceName,
      wordPolicy: $('#task-summary-word-policy')?.value || 'standard',
      needsConfirm: Boolean(importedDraft || sourceName)
    };
  }

  document.addEventListener('click', event => {
    const card = event.target.closest('[data-task-type]');
    if (card) { if (selected !== card.dataset.taskType) choose(card.dataset.taskType); return; }
    const addTrans = event.target.closest('[data-tc-add-trans]');
    if (addTrans && !state.busy) {
      syncTransFromDOM();
      transItems.push({source_text: '', answer: '', translation_requirements: '', points: 5});
      const host = $('#tc-trans-list');
      if (host) host.innerHTML = transItems.map((it, i) => transCardHTML(it, i)).join('');
      state.newTaskDirty = true;
      updateSummary();
      return;
    }
    const remTrans = event.target.closest('[data-tc-remove-trans]');
    if (remTrans && !state.busy) {
      syncTransFromDOM();
      transItems.splice(Number(remTrans.dataset.tcRemoveTrans), 1);
      if (!transItems.length) transItems.push({source_text: '', answer: '', translation_requirements: '', points: 5});
      const host = $('#tc-trans-list');
      if (host) host.innerHTML = transItems.map((it, i) => transCardHTML(it, i)).join('');
      state.newTaskDirty = true;
      updateSummary();
      return;
    }
    const button = event.target.closest('[data-create-action]');
    if (!button || state.busy) return;
    const action = button.dataset.createAction;
    if (action === 'reset-direct') {
      if (state.newTaskDirty && !confirm('返回简洁表单会清空当前导入的预览题目，是否继续？')) return;
      importedDraft = false; mode = 'direct'; state.newTaskDirty = false;
      renderWorkspace();
      return;
    }
    if (action === 'mode') {
      const next = button.dataset.mode;
      if (next === mode) return;
      mode = next;
      renderWorkspace();
    }
  });

  document.addEventListener('change', event => {
    const label = $(`[data-material-files="${event.target.id}"]`);
    if (label) label.textContent = event.target.files?.[0]?.name || '尚未选择文件';
    if (event.target.matches('input[name=workflow_classes]')) updateSummary();
  });

  return {
    render, preview, showEditor, defaults, updateSummary, collectQuestions,
    creationPayload: () => ({task_type: selected, material_reviewed: importedDraft ? !!$('#word-confirmed')?.checked : true})
  };
})();
