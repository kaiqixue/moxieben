const PracticeSamples = (() => {
  const endpoint = '/api/practice/sample-sets';
  const home = '/practice?view=samples';
  const defaults = {summary:10, essay:25, translation:5};
  const states = {queued:'排队中', running:'批改中', succeeded:'已出分', failed:'未出分', unknown:'结果待核查'};
  const e = value => escapeHTML(value);
  const points = value => value == null ? '—' : numberText(value / 100);
  const signed = value => value > 0 ? '+' + points(value) : points(value);
  const submissionError = error => {
    const message=error?.message||'提交未完成。';
    return error?.status>=400&&error.status<500?message:`${message} 若请求中断，先查看历史记录；材料未改时再次点击会读取原批次，不重复安排评分。`;
  };
  const effScore = obj => obj?.effective_score_cents ?? obj?.teacher_ref_score_cents ?? obj?.suggested_score_cents ?? null;
  function itemReports(item) {
    const multi = item.sub_items?.length > 0;
    const itemEff = effScore(item);
    const total = itemEff == null ? '总分待补齐' : `总分 ${points(itemEff)} / ${points(item.max_points_cents)}`;
    return (multi ? item.sub_items : [item]).filter(part => effScore(part) != null).map(part => ({
      ...part, effective_score_cents:effScore(part), kind:item.kind, student_answer:part.transcript,
      student_label:multi ? `${item.label} · 第 ${part.number} 题 · ${total}` : item.label,
    }));
  }
  function scoreCell(item, set) {
    const itemEff = effScore(item);
    const state = states[item.effective_state ?? item.state] || '待核查';
    const manual = (item.has_teacher_override ?? (item.teacher_ref_score_cents != null)) && itemEff != null;
    const chips = (item.sub_items || []).map(sub => {
      const score = effScore(sub);
      const source = (sub.score_source ?? (sub.teacher_ref_score_cents != null ? 'teacher' : null)) === 'teacher' ? '（人工）' : '';
      return `<span class="sample-subchip${score==null?' is-err':''}">第${e(sub.number)}题 ${score==null?'未出分':points(score)+'/'+points(sub.max_points_cents)+source}</span>`;
    }).join('');
    return `${state}${manual?'（含人工）':''}<br>${points(itemEff)} / ${numberText(set.points)}${chips?`<div class="sample-subchips">${chips}</div>`:''}`;
  }
  const comment = item => (effScore(item) == null && item.error) || item.feedback?.slice(0,180) || '—';
  function parseTranslationTasks(raw) {
    const text = (raw || '').replace(/\r\n?/g, '\n');
    const re = /^\s*(?:第\s*)?(\d+)\s*(?:题\s*)?[.．、:：)）-]\s*/gm;
    const markers = [...text.matchAll(re)];
    if (markers.length < 2) return [];
    const seen = new Set(), list = [];
    markers.forEach((m, i) => {
      const num = m[1];
      if (seen.has(num)) return;
      seen.add(num);
      const body = text.slice(m.index + m[0].length, markers[i + 1]?.index).trim();
      if (!body) return;
      const ptMatch = body.match(/[（(\[]\s*(\d+(?:\.\d{1,2})?)\s*分\s*[）)\]]/);
      list.push({num, body, inlinePoints: ptMatch ? ptMatch[1] : ''});
    });
    return list.length >= 2 ? list : [];
  }
  const examples = {
    summary:['School gardens help students learn about nature and work together.', 'Students grow vegetables at school.', 'Gardens give students practical science experience and help them cooperate.'],
    essay:['Dear Sam, our school garden opened last week. We planted vegetables together. Would you like to visit it? Best, Li Hua', 'Dear Sam, I like our school garden. Come and see it! Li Hua', 'Dear Sam, I am writing to invite you to visit our new school garden. Our class grows vegetables there and learns how plants develop. Best, Li Hua'],
    translation:['Working together makes the task easier.', 'Work together make the task easy.', 'The task becomes easier when we work together.']
  };

  function parseText(raw) {
    const text = raw.replace(/\r\n?/g, '\n').trim();
    const labels = /^===[ \t]*(.*?)[ \t]*===[ \t]*$/gm;
    const markers = [...text.matchAll(labels)];
    const blocks = markers.length ? markers.map((marker,index) => ({
      label:marker[1].trim(),
      text:text.slice(marker.index + marker[0].length, markers[index+1]?.index)
    })) : ( /^---[ \t]*$/m.test(text) ? text.split(/^---[ \t]*$/m) : text.split(/\n[ \t]*\n+/)).map(text => ({text}));
    if (markers.length && text.slice(0,markers[0].index).trim()) blocks.unshift({text:text.slice(0,markers[0].index)});
    return blocks.map(item => ({...item,text:item.text.trim()})).filter(item => item.text);
  }

  function csvAnswers(raw) {
    const rows = [];
    let field = '', quoted = false;
    for (let i=0; i<raw.length; i++) {
      const char = raw[i];
      if (char === '"') {
        if (quoted && raw[i+1] === '"') { field += '"'; i++; }
        else if (quoted || !field) quoted = !quoted;
        else field += char;
      } else if (!quoted && char === ',') {
        throw new Error('请上传只包含作答的一列表格。');
      } else if (!quoted && char === '\n') {
        rows.push(field.trim()); field = '';
      } else field += char;
    }
    if (quoted) throw new Error('表格中有未闭合的引号，请检查文件。');
    rows.push(field.trim());
    if (/^(作答|学生作答|answer|text)$/i.test(rows[0])) rows.shift();
    return rows.filter(Boolean);
  }

  async function render() {
    const breadcrumb=document.querySelector('#breadcrumb');
    if(breadcrumb)breadcrumb.textContent='单独批改 / 批量样本批改';
    const root = document.querySelector('#main');
    const sid = new URLSearchParams(location.search).get('sample_set');
    root.innerHTML = `<div class="practice-shell practice-samples">
      <header class="practice-header"><h1>批量样本批改（免名单）</h1><a class="btn" href="/practice" data-nav>返回单独批改</a></header>
      <p class="notice">同一道题，批改多份匿名作答，无需班级名单。人工分保存后即为该题最终分，清空恢复 AI 建议分。试批不计入正式成绩。</p>
      ${document.querySelector('meta[name=practice-mock]')?'<p class="notice">当前为合成模拟预览，识别和分数仅验证操作流程。</p>':''}
      <p data-sample-message role="status" aria-live="polite"></p>
      <form data-sample-form ${sid?'hidden':''}>
        <section class="card"><div class="card-content form-grid">
          <h2>题目设置（全组共用）</h2>
          <div class="practice-row"><label class="field">题型<select name="kind"><option value="summary">上海概要写作 A–F 六档</option><option value="essay">作文三维定档</option><option value="translation">中译英分项</option></select></label>
          <label class="field">满分<input name="points" type="number" min=".01" max="1000" step=".01" value="10" required></label></div>
          <div class="form-grid" data-sample-fields></div>
          <label class="field">补充要求（选填）<textarea name="teacher_prompt" maxlength="4000" rows="2"></textarea></label>
          <label class="field">样本组名称（选填）<input name="title" maxlength="120"></label>
        </div></section>
        <section class="card"><div class="card-content form-grid">
          <h2>添加匿名样本</h2>
          <div class="button-row" aria-label="作答来源"><button type="button" class="btn" data-mode="text">粘贴多份文字 / 上传表格</button><button type="button" class="btn" data-mode="image">上传多张照片</button></div>
          <div data-sample-text><label class="field">学生作答<textarea name="answers" rows="7" placeholder="用独立一行的 ---、空行或 === 标签 === 分隔样本"></textarea></label>
            <label class="field">上传单列 CSV 或 TXT<input type="file" accept=".csv,.txt" data-text-file></label>
            <button type="button" class="btn" data-examples>填入 3 份示例样本</button>
            <div data-text-preview></div>
          </div>
          <div data-sample-images hidden><label class="field" data-drop>选择或拖入 JPG / PNG 照片（最多 30 张，每张最多 10 MB）<input type="file" accept=".jpg,.jpeg,.png" multiple data-photo-file></label><p class="tiny muted">每张照片对应一位学生的作答（中译英含多道小题时，请在上方按 1. 2. 3. 编号填写）；请勿把多位学生的作答放进同一张照片。</p><div data-photo-preview class="sample-photos"></div></div>
          <p class="tiny muted">每份样本分别请求一次评分，可能计费。失败不自动重试，刷新只查看保存结果。</p><div><button type="submit" class="btn primary">开始批改</button></div>
        </div></section>
      </form>
      <section class="card" data-sample-results ${sid?'':'hidden'}><div class="card-content form-grid">
        <h2 data-result-title>批量批改结果与校准对照</h2>
        <div class="button-row"><button type="button" class="btn" data-group-pdf disabled>导出全组学生版 PDF</button><button type="button" class="btn" data-recompute hidden>本地重新算分（不重调模型）</button><a class="btn" href="${endpoint}/${encodeURIComponent(sid||'')}/export.csv">导出对照表 CSV</a><a class="btn" data-nav href="${home}">新一批样本</a></div>
        <progress data-progress aria-label="批改进度"></progress><p data-metrics></p><p data-question-stats class="tiny muted"></p><p data-bands class="tiny muted"></p>
        <div class="table-wrap"><table><thead><tr><th>样本</th><th>状态与最终分</th><th>评语</th><th>人工补分 / 改判（留空沿用 AI 分）</th><th>分差（AI − 人工）</th><th>操作</th></tr></thead><tbody data-sample-rows></tbody></table></div>
      </div></section>
      <details class="card"><summary class="card-content">历史批量样本组</summary><div class="card-content" data-sample-history>正在读取…</div></details>
    </div>`;
    const page = root.firstElementChild;
    const find = selector => page.querySelector(selector);
    const message = text => { find('[data-sample-message]').textContent = text; };
    const form = find('[data-sample-form]');
    const fields = form.elements;
    let mode = 'text', photos = [], data, saving = false, requestKey=crypto.randomUUID(), customQuestionPoints = {};
    form.addEventListener('input',()=>{if(!saving)requestKey=crypto.randomUUID();});
    form.addEventListener('change',()=>{if(!saving)requestKey=crypto.randomUUID();});
    const pendingEdits = new Map();
    const failedEdits = new Set();
    let saveQueue = Promise.resolve();
    const photosPreview = find('[data-photo-preview]');
    const observer = new MutationObserver(() => {
      if (page.isConnected) return;
      photos.forEach(photo => URL.revokeObjectURL(photo.url));
      observer.disconnect();
    });
    observer.observe(root,{childList:true});

    function syncQuestionPoints() {
      const box = find('[data-question-points]');
      if (!box) return;
      const tasks = fields.kind.value === 'translation' ? parseTranslationTasks(fields.source_text?.value) : [];
      if (mode !== 'image' || !tasks.length) { box.hidden = true; box.innerHTML = ''; return; }
      const fallback = fields.points.value || String(defaults.translation);
      const total = tasks.reduce((sum, t) => {
        const val = Number(customQuestionPoints[t.num] ?? (t.inlinePoints || fallback));
        return sum + (Number.isFinite(val) ? val : 0);
      }, 0);
      box.hidden = false;
      box.innerHTML = `<div class="tiny muted">已识别 ${tasks.length} 道编号小题（合计满分 ${numberText(total)} 分），可分别设置每题分值：</div><div class="sample-qpoints-row">${tasks.map(t => {
        const val = customQuestionPoints[t.num] ?? (t.inlinePoints || fallback);
        return `<label class="field sample-qpoint-item">第 ${e(t.num)} 题<input type="number" min=".01" max="1000" step=".01" data-qpoint="${e(t.num)}" value="${e(val)}"></label>`;
      }).join('')}</div>`;
    }

    function configure() {
      const kind = fields.kind.value;
      fields.points.value = defaults[kind];
      customQuestionPoints = {};
      find('[data-sample-fields]').innerHTML = kind === 'summary'
        ? '<label class="field">阅读原文<textarea name="source_passage" maxlength="4000" rows="4" required></textarea></label><label class="field">超词规则<select name="word_policy"><option value="standard">常规模拟</option><option value="lenient">宽松练习</option><option value="strict">严苛考场</option></select></label>'
        : kind === 'essay'
          ? '<label class="field">写作要求<textarea name="requirements" maxlength="4000" rows="4" required></textarea></label>'
          : '<label class="field">中文原题<textarea name="source_text" maxlength="4000" rows="4" placeholder="单题直接填写；多题请按 1. 2. 3. 编号换行填写" required></textarea></label><div data-question-points class="sample-qpoints" hidden></div><label class="field">参考译文（选填）<textarea name="reference" maxlength="4000" rows="4" placeholder="多题请按对应题号 1. 2. 3. 换行填写"></textarea></label>';
      if (kind === 'translation') {
        fields.source_text.addEventListener('input', syncQuestionPoints);
        find('[data-question-points]').addEventListener('input', ({target}) => {
          if (!target.matches('[data-qpoint]')) return;
          customQuestionPoints[target.dataset.qpoint] = target.value;
          const tasks = parseTranslationTasks(fields.source_text?.value);
          const fallback = fields.points.value || String(defaults.translation);
          const total = tasks.reduce((sum, t) => {
            const val = Number(customQuestionPoints[t.num] ?? (t.inlinePoints || fallback));
            return sum + (Number.isFinite(val) ? val : 0);
          }, 0);
          const tip = find('[data-question-points] .muted');
          if (tip) tip.textContent = `已识别 ${tasks.length} 道编号小题（合计满分 ${numberText(total)} 分），可分别设置每题分值：`;
        });
      }
    }
    fields.kind.onchange = configure;
    fields.points.addEventListener('input', syncQuestionPoints);
    configure();

    function setMode(value) {
      if(mode!==value)requestKey=crypto.randomUUID();
      mode = value;
      syncQuestionPoints();
      find('[data-sample-text]').hidden = mode !== 'text';
      find('[data-sample-images]').hidden = mode !== 'image';
      page.querySelectorAll('[data-mode]').forEach(btn => btn.setAttribute('aria-pressed',String(btn.dataset.mode===mode)));
    }
    page.querySelectorAll('[data-mode]').forEach(btn => btn.onclick = () => setMode(btn.dataset.mode));
    setMode(mode);

    function previewText() {
      const items = parseText(fields.answers.value);
      find('[data-text-preview]').innerHTML = `<p>已识别 ${items.length} 份样本（最多 50 份）</p><ol>${items.map((item,i)=>`<li><strong>${e(item.label||'样本 '+(i+1))}</strong> · ${e(item.text.slice(0,100))}</li>`).join('')}</ol>`;
    }
    fields.answers.oninput = previewText;
    find('[data-examples]').onclick = () => {
      const kind = fields.kind.value;
      if (kind === 'summary') fields.source_passage.value ||= 'School gardens give students a chance to learn science by growing plants. They observe how plants develop and work together to care for the garden.';
      if (kind === 'essay') fields.requirements.value ||= 'Write an email to Sam describing your new school garden and inviting Sam to visit.';
      if (kind === 'translation') {
        fields.source_text.value ||= '合作使这项任务更容易。';
        fields.reference.value ||= 'Working together makes this task easier.';
      }
      fields.answers.value = examples[kind].join('\n---\n');
      requestKey=crypto.randomUUID();
      previewText();
    };
    find('[data-text-file]').onchange = async event => {
      const file = event.target.files[0];
      if (!file) return;
      try {
        const raw = (await file.text()).replace(/^\uFEFF/,'').replace(/\r\n?/g,'\n');
        fields.answers.value = /\.csv$/i.test(file.name)
          ? csvAnswers(raw).map((answer,i)=>`=== 样本 ${i+1} ===\n${answer}`).join('\n')
          : raw;
        previewText(); message('');
        requestKey=crypto.randomUUID();
      } catch (error) { message(error.message); }
      event.target.value = '';
    };
    function previewPhotos() {
      photosPreview.innerHTML = photos.map((photo,i)=>`<div><img src="${photo.url}" alt="样本 ${i+1}"><label class="field">样本 ${i+1}<input maxlength="60" data-photo-label="${i}" placeholder="备注名（选填）" value="${e(photo.label)}"></label><button class="btn small" type="button" data-remove="${i}">移除</button></div>`).join('');
    }
    function addPhotos(list) {
      const files = [...list];
      if (photos.length+files.length>30) return message('一批最多添加 30 张照片。');
      if (files.some(file=>! /\.(jpe?g|png)$/i.test(file.name) || file.size>10*1024*1024)) return message('请选择 10 MB 以内的 JPG 或 PNG 照片。');
      photos.push(...files.map(file=>({file,url:URL.createObjectURL(file),label:''})));
      requestKey=crypto.randomUUID();
      previewPhotos(); message('');
    }
    find('[data-photo-file]').onchange = event => { addPhotos(event.target.files); event.target.value=''; };
    find('[data-drop]').ondragover = event => event.preventDefault();
    find('[data-drop]').ondrop = event => { event.preventDefault(); addPhotos(event.dataTransfer.files); };
    photosPreview.oninput = ({target}) => { if (target.matches('[data-photo-label]')) photos[target.dataset.photoLabel].label=target.value; };
    photosPreview.onclick = ({target}) => {
      if (!target.matches('[data-remove]')) return;
      const [photo] = photos.splice(Number(target.dataset.remove),1);
      requestKey=crypto.randomUUID();
      URL.revokeObjectURL(photo.url); previewPhotos();
    };
    form.onsubmit = async event => {
      event.preventDefault();
      if (saving) return;
      const body = new FormData(form);
      body.delete('answers');
      body.set('request_key',requestKey);
      const items = parseText(fields.answers.value);
      if (mode==='text' && (!items.length || items.length>50)) return message('请输入 1 至 50 份作答。');
      if (mode==='image' && !photos.length) return message('请先添加照片。');
      if (mode==='image') {
        photos.forEach(photo=>body.append('images',photo.file));
        body.set('labels_json',JSON.stringify(photos.map(photo=>photo.label)));
        body.set('reference_answers',body.get('reference')||'');
        if (fields.kind.value === 'translation') {
          const tasks = parseTranslationTasks(fields.source_text?.value);
          if (tasks.length) {
            const qp = {};
            const fallback = fields.points.value || String(defaults.translation);
            tasks.forEach(t => { qp[t.num] = customQuestionPoints[t.num] ?? (t.inlinePoints || fallback); });
            body.set('question_points_json', JSON.stringify(qp));
          }
        }
      }
      saving=true; form.querySelector('[type=submit]').disabled=true;
      message('正在保存样本并安排批改…');
      try {
        const batch = await api(endpoint,{method:'POST',body:mode==='image'?body:{...Object.fromEntries(body),items}});
        if (page.isConnected) await navigate('/practice?sample_set='+batch.set.id);
      } catch (error) { if (page.isConnected) message(submissionError(error)); }
      finally { saving=false; form.querySelector('[type=submit]').disabled=false; }
    };

    function refSummary(item, set) {
      const filled = item.sub_items.filter(sub => sub.teacher_ref_score_cents != null).length;
      const missing = item.sub_items.filter(sub => effScore(sub) == null).length;
      const itemEff = effScore(item);
      if (missing) return `仅需补填 ${missing} 道未出分题（其余默认用 AI 分）`;
      if (filled && itemEff != null)
        return `已补/改 ${filled} 题 · 最终 ${points(itemEff)} / ${numberText(set.points)}`;
      return '留空默认沿用 AI 分（改哪题填哪题）';
    }
    function differences(item) {
      if (!item.sub_items?.length) return signed(item.diff_cents);
      return item.sub_items.map(sub => `<div class="sample-score-line">第${e(sub.number)}题 ${signed(sub.diff_cents)}</div>`).join('')
        + `<div class="tiny">总分差 ${signed(item.diff_cents)}</div>`;
    }
    const historyScore = set => `已出分 ${set.effective_succeeded??0}/${set.total_count} · 最终均分 ${points(set.effective_avg_score_cents)}`;
    function show(batch) {
      data = batch;
      const {set,summary,items} = batch;
      find('[data-result-title]').textContent=set.title;
      const history = find(`[data-history-score="${set.id}"]`);
      if (history) history.textContent = historyScore({...set,...summary});
      const progress=find('[data-progress]');
      progress.max=set.total_count; progress.value=summary.completed;
      find('[data-metrics]').textContent=`已处理 ${summary.completed}/${set.total_count} · 已出分 ${summary.effective_succeeded??summary.succeeded??0} · 最终均分 ${points(summary.effective_avg_score_cents??summary.avg_score_cents)} · AI 均分 ${points(summary.avg_score_cents)} · AI 最高 / 最低 ${points(summary.max_score_cents)} / ${points(summary.min_score_cents)} · 已对照 ${summary.ref_compared_count} · 平均绝对分差 ${points(summary.mae_cents)} · 平均偏差 ${signed(summary.mean_bias_cents)}`;
      find('[data-group-pdf]').disabled=!items.some(item=>itemReports(item).length);
      const recomputeBtn = find('[data-recompute]');
      if (recomputeBtn) recomputeBtn.hidden = !(summary.recomputable_count > 0);
      const qStats = find('[data-question-stats]');
      if (qStats) qStats.textContent = (summary.question_stats||[]).length
        ? '分题均分：' + summary.question_stats.map(q => q.ref_avg_score_cents == null
          ? `第 ${q.number} 题 ${points(q.avg_score_cents)} / ${points(q.max_points_cents)}`
          : `第 ${q.number} 题 AI ${points(q.avg_score_cents)} / 人工 ${points(q.ref_avg_score_cents)}（平均偏差 ${signed(q.mean_bias_cents)}，对照 ${q.ref_compared_count} 份）`).join(' · ')
        : '';
      const dimNames={content:'内容',language:'语言',organization:'组织结构',grammar:'语法',semantic:'语义',expression:'表达',completeness:'指定词'};
      const bandNames={b1:'一档',b2:'二档',b3:'三档',b4:'四档',b5:'五档'};
      find('[data-bands]').textContent=Object.entries(summary.band_counts||{}).map(([dim,counts])=>(dimNames[dim]||'分项')+'：'+Object.entries(counts).map(([band,count])=>(bandNames[band]||band+'档')+' '+count+'份').join('、')).join('；');
      const rows=find('[data-sample-rows]');
      if (pendingEdits.size || failedEdits.size || rows.contains(document.activeElement) && document.activeElement.matches('input')) {
        for (const item of items) {
          const score = rows.querySelector(`[data-score="${item.id}"]`);
          if (score) score.innerHTML = scoreCell(item, set);
          const feedback = rows.querySelector(`[data-comment="${item.id}"]`);
          if (feedback) feedback.textContent = comment(item);
          const pdf = rows.querySelector(`[data-item-pdf="${item.id}"]`);
          if (pdf) pdf.disabled = !itemReports(item).length;
          const total = rows.querySelector(`[data-total="${item.id}"]`);
          if (total && item.sub_items?.length) total.textContent = refSummary(item, set);
          const diff = rows.querySelector(`[data-diff="${item.id}"]`);
          if (diff) diff.innerHTML = differences(item);
        }
        return;
      }
      rows.innerHTML=items.map(item=>{
        const subs = item.sub_items || [];
        const isMulti = subs.length > 0;
        const actionLinks = isMulti
          ? subs.filter(sub => sub.practice_id).map(sub => `<a class="btn small" data-nav href="/practice?id=${sub.practice_id}&amp;from_sample_set=${set.id}">第${e(sub.number)}题详批</a>`).join(' ')
          : (item.practice_id ? `<a class="btn small" data-nav href="/practice?id=${item.practice_id}&amp;from_sample_set=${set.id}">查看详批</a>` : '');
        const hasPdf = itemReports(item).length > 0;
        const inputs = isMulti
          ? subs.map(sub => {
              const needFill = effScore(sub) == null;
              const ph = sub.suggested_score_cents != null ? `AI ${points(sub.suggested_score_cents)}` : '需补分';
              return `<label class="sample-score-line">第${e(sub.number)}题
              <input class="${needFill?'is-missing':''}" aria-label="${e(item.label)}第${e(sub.number)}题人工分" data-ref="${item.id}" data-sub-number="${e(sub.number)}" type="number" min="0" max="${sub.max_points_cents/100}" step=".01" placeholder="${e(ph)}" value="${sub.teacher_ref_score_cents==null?'':sub.teacher_ref_score_cents/100}">
              / ${points(sub.max_points_cents)}</label>`;
            }).join('')
            + `<div class="tiny" data-total="${item.id}">${refSummary(item,set)}</div><div class="tiny" data-save-status="${item.id}"></div>`
          : `<input class="${effScore(item)==null?'is-missing':''}" aria-label="${e(item.label)}人工分" data-ref="${item.id}" type="number" min="0" max="${set.points}" step=".01" placeholder="${e(item.suggested_score_cents!=null?'AI '+points(item.suggested_score_cents):'需补分')}" value="${item.teacher_ref_score_cents==null?'':item.teacher_ref_score_cents/100}"><div class="tiny" data-save-status="${item.id}"></div>`;
        return `<tr><td><label class="field"><span class="sr-only">样本 ${item.seq} 备注名</span><input data-label="${item.id}" aria-label="样本 ${item.seq} 备注名" maxlength="60" value="${e(item.label)}"></label>${item.image_url?`<br><a href="${e(item.image_url)}" target="_blank" rel="noopener"><img class="sample-thumb" src="${e(item.image_url)}" alt="查看原图"></a>`:''}</td>
        <td data-score="${item.id}">${scoreCell(item,set)}</td>
        <td data-comment="${item.id}">${e(comment(item))}</td>
        <td>${inputs}</td>
        <td data-diff="${item.id}">${differences(item)}</td><td><div class="sample-actions">${actionLinks}<button class="btn small" type="button" data-item-pdf="${item.id}" ${hasPdf?'':'disabled'}>学生版 PDF</button></div></td></tr>`;
      }).join('');
    }
    function saveInput(target, force = false) {
      if (!target || !target.matches('[data-ref],[data-label]')) return;
      const label=target.matches('[data-label]');
      const value=target.value, previous=pendingEdits.get(target)?.value ?? target.defaultValue;
      const itemId = target.dataset.ref||target.dataset.label;
      const rowStatus = find(`[data-save-status="${itemId}"]`);
      if (!target.validity.valid || label&&!value.trim()) {
        const errMsg = label?'备注名不能为空，最多60字。':'人工分须在零到满分之间，最多保留两位小数。';
        if (rowStatus) { rowStatus.className = 'tiny status-warning'; rowStatus.textContent = errMsg; }
        message(errMsg);
        return;
      }
      if (!force && !failedEdits.has(target) && value===previous) return;
      const body=label?{label:value}:{teacher_ref_score:value||null};
      if (target.hasAttribute('data-sub-number')) body.sub_number=target.dataset.subNumber;
      const edit={value};
      pendingEdits.set(target,edit);
      if (rowStatus) { rowStatus.className = 'tiny muted'; rowStatus.textContent = '正在保存…'; }
      saveQueue=saveQueue.then(async ()=>{
        try {
          const updated=await api(`${endpoint}/${sid}/items/${itemId}`,{method:'PATCH',body});
          target.defaultValue=value;
          failedEdits.delete(target);
          target.classList?.toggle('is-missing', false);
          target.classList?.toggle('is-save-error', false);
          if (pendingEdits.get(target)===edit) pendingEdits.delete(target);
          show(updated);
          const freshStatus = find(`[data-save-status="${itemId}"]`);
          if (freshStatus) { freshStatus.className = 'tiny sample-save-ok'; freshStatus.textContent = label?'备注名已保存 ✓':'已保存并生效 ✓'; }
          message(label?'备注名已保存。':'人工分已保存并生效。');
        } catch (error) {
          if (pendingEdits.get(target)===edit) pendingEdits.delete(target);
          failedEdits.add(target);
          target.classList?.toggle('is-save-error', true);
          const errText = error.message||'保存失败，请确认服务已重启后重试。';
          const freshStatus = find(`[data-save-status="${itemId}"]`);
          if (freshStatus) {
            freshStatus.className = 'tiny status-warning';
            freshStatus.innerHTML = `未保存：${e(errText)} <button type="button" class="btn small" data-retry-save="${e(itemId)}">重试</button>`;
          }
          message(`保存失败：${errText}`);
        }
      });
    }
    find('[data-sample-rows]').addEventListener('keydown',event=>{
      if (event.key==='Enter' && !event.isComposing && event.target.matches('[data-ref],[data-label]')) {
        event.preventDefault();
        event.target.blur();
      }
    });
    find('[data-sample-rows]').addEventListener('focusout',({target})=>saveInput(target));
    find('[data-group-pdf]').onclick=async ()=>{
      await saveQueue;
      Practice.openBatchStudentReport(data.items.flatMap(itemReports),data.set.title,'全组');
    };
    find('[data-recompute]').onclick=async ()=>{
      const btn=find('[data-recompute]');
      btn.disabled=true;
      message('正在基于已保存的识图结果本地重新算分（不重调模型）…');
      try {
        const res=await api(`${endpoint}/${encodeURIComponent(sid)}/recompute`,{method:'POST'});
        show(res);
        message(res.requeued?`已安排 ${res.requeued} 份样本本地重新算分…`:'没有需要重新算分的样本。');
        if (res.summary.pending) poll();
      } catch (error) { message(error?.message||'本地重新算分失败，请稍后重试。'); }
      finally { btn.disabled=false; }
    };
    find('[data-sample-rows]').onclick=async ({target})=>{
      if (target.matches('[data-retry-save]')) {
        const retryId = target.dataset.retrySave;
        for (const inp of [...failedEdits]) {
          if ((inp.dataset.ref||inp.dataset.label) === retryId) saveInput(inp, true);
        }
        return;
      }
      if (!target.matches('[data-item-pdf]')) return;
      await saveQueue;
      const item=data.items.find(it=>it.id===Number(target.dataset.itemPdf));
      const list=itemReports(item);
      if (list.length > 1) Practice.openBatchStudentReport(list, data.set.title, item.label);
      else if (list.length === 1) Practice.openStudentReport(list[0]);
    };
    async function poll() {
      try {
        const before=saveQueue;
        const batch=await api(endpoint+'/'+encodeURIComponent(sid));
        if (!page.isConnected) return;
        if (!pendingEdits.size && before===saveQueue) show(batch);
        if (batch.summary.pending) setTimeout(()=>{ if(page.isConnected) poll(); },1500);
      } catch (_) { if (page.isConnected) message('暂时无法读取批改结果，刷新页面可重新查看。'); }
    }
    if (sid) poll();
    try {
      const {sets}=await api(endpoint);
      find('[data-sample-history]').innerHTML=sets.length?sets.map(set=>`<p><a data-nav href="/practice?sample_set=${set.id}">${e(set.title)}</a> · ${e(set.kind_label)} · <span data-history-score="${set.id}">${historyScore(set.id===data?.set.id?{...set,...data.summary}:set)}</span></p>`).join(''):'暂无批量样本记录。';
    } catch (_) { find('[data-sample-history]').textContent='暂时无法读取历史记录。'; }
  }
  return {render,submissionError};
})();
