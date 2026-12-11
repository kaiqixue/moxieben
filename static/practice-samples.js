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
  const report = item => ({...item, student_label:item.label, student_answer:item.transcript});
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
      <p class="notice">同一道题，批改多份匿名作答，无需班级名单。AI 建议分和人工参考分用于对照，不计入正式成绩。</p>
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
          <div data-sample-images hidden><label class="field" data-drop>选择或拖入 JPG / PNG 照片（最多 30 张，每张最多 10 MB）<input type="file" accept=".jpg,.jpeg,.png" multiple data-photo-file></label><p class="tiny muted">每张照片对应一份作答，使用上方全组共用题目；请勿把多位学生的作答放进同一张照片。</p><div data-photo-preview class="sample-photos"></div></div>
          <p class="tiny muted">每份样本分别请求一次评分，可能计费。失败不自动重试，刷新只查看保存结果。</p><div><button type="submit" class="btn primary">开始批改</button></div>
        </div></section>
      </form>
      <section class="card" data-sample-results ${sid?'':'hidden'}><div class="card-content form-grid">
        <h2 data-result-title>批量批改结果与校准对照</h2>
        <div class="button-row"><button type="button" class="btn" data-group-pdf disabled>导出全组学生版 PDF</button><a class="btn" href="${endpoint}/${encodeURIComponent(sid||'')}/export.csv">导出对照表 CSV</a><a class="btn" data-nav href="${home}">新一批样本</a></div>
        <progress data-progress aria-label="批改进度"></progress><p data-metrics></p><p data-bands class="tiny muted"></p>
        <div class="table-wrap"><table><thead><tr><th>样本</th><th>状态与建议分</th><th>评语</th><th>人工参考分</th><th>分差</th><th>操作</th></tr></thead><tbody data-sample-rows></tbody></table></div>
      </div></section>
      <details class="card"><summary class="card-content">历史批量样本组</summary><div class="card-content" data-sample-history>正在读取…</div></details>
    </div>`;
    const page = root.firstElementChild;
    const find = selector => page.querySelector(selector);
    const message = text => { find('[data-sample-message]').textContent = text; };
    const form = find('[data-sample-form]');
    const fields = form.elements;
    let mode = 'text', photos = [], data, saving = false, requestKey=crypto.randomUUID();
    form.addEventListener('input',()=>{if(!saving)requestKey=crypto.randomUUID();});
    form.addEventListener('change',()=>{if(!saving)requestKey=crypto.randomUUID();});
    const pendingEdits = new Set();
    const photosPreview = find('[data-photo-preview]');
    const observer = new MutationObserver(() => {
      if (page.isConnected) return;
      photos.forEach(photo => URL.revokeObjectURL(photo.url));
      observer.disconnect();
    });
    observer.observe(root,{childList:true});

    function configure() {
      const kind = fields.kind.value;
      fields.points.value = defaults[kind];
      find('[data-sample-fields]').innerHTML = kind === 'summary'
        ? '<label class="field">阅读原文<textarea name="source_passage" maxlength="4000" rows="4" required></textarea></label><label class="field">超词规则<select name="word_policy"><option value="standard">常规模拟</option><option value="lenient">宽松练习</option><option value="strict">严苛考场</option></select></label>'
        : kind === 'essay'
          ? '<label class="field">写作要求<textarea name="requirements" maxlength="4000" rows="4" required></textarea></label>'
          : '<label class="field">中文原题<textarea name="source_text" maxlength="4000" rows="3" required></textarea></label><label class="field">参考译文<textarea name="reference" maxlength="4000" rows="3" required></textarea></label>';
    }
    fields.kind.onchange = configure;
    configure();

    function setMode(value) {
      if(mode!==value)requestKey=crypto.randomUUID();
      mode = value;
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
      }
      saving=true; form.querySelector('[type=submit]').disabled=true;
      message('正在保存样本并安排批改…');
      try {
        const batch = await api(endpoint,{method:'POST',body:mode==='image'?body:{...Object.fromEntries(body),items}});
        if (page.isConnected) await navigate('/practice?sample_set='+batch.set.id);
      } catch (error) { if (page.isConnected) message(submissionError(error)); }
      finally { saving=false; form.querySelector('[type=submit]').disabled=false; }
    };

    function show(batch) {
      data = batch;
      const {set,summary,items} = batch;
      find('[data-result-title]').textContent=set.title;
      const progress=find('[data-progress]');
      progress.max=set.total_count; progress.value=summary.completed;
      find('[data-metrics]').textContent=`已处理 ${summary.completed}/${set.total_count} · 已出分 ${summary.succeeded} · AI 均分 ${points(summary.avg_score_cents)} · 最高 / 最低 ${points(summary.max_score_cents)} / ${points(summary.min_score_cents)} · 已对照 ${summary.ref_compared_count} · 平均绝对分差 ${points(summary.mae_cents)} · 平均偏差 ${signed(summary.mean_bias_cents)}`;
      find('[data-group-pdf]').disabled=!summary.succeeded;
      const dimNames={content:'内容',language:'语言',organization:'组织结构',grammar:'语法',semantic:'语义',expression:'表达',completeness:'指定词'};
      const bandNames={b1:'一档',b2:'二档',b3:'三档',b4:'四档',b5:'五档'};
      find('[data-bands]').textContent=Object.entries(summary.band_counts||{}).map(([dim,counts])=>(dimNames[dim]||'分项')+'：'+Object.entries(counts).map(([band,count])=>(bandNames[band]||band+'档')+' '+count+'份').join('、')).join('；');
      const rows=find('[data-sample-rows]');
      if (pendingEdits.size || rows.contains(document.activeElement) && document.activeElement.matches('input')) return;
      rows.innerHTML=items.map(item=>`<tr><td><label class="field"><span class="sr-only">样本 ${item.seq} 备注名</span><input data-label="${item.id}" aria-label="样本 ${item.seq} 备注名" maxlength="60" value="${e(item.label)}"></label>${item.image_url?`<br><a href="${e(item.image_url)}" target="_blank" rel="noopener"><img class="sample-thumb" src="${e(item.image_url)}" alt="查看原图"></a>`:''}</td>
        <td>${states[item.state]||'待核查'}<br>${points(item.suggested_score_cents)} / ${numberText(set.points)}</td>
        <td>${e(item.error||item.feedback?.slice(0,160)||'—')}</td>
        <td><input aria-label="${e(item.label)}人工参考分" data-ref="${item.id}" type="number" min="0" max="${set.points}" step=".01" value="${item.teacher_ref_score_cents==null?'':item.teacher_ref_score_cents/100}"></td>
        <td>${signed(item.diff_cents)}</td><td>${item.practice_id?`<a class="btn small" data-nav href="/practice?id=${item.practice_id}">查看详批</a>`:''}
        ${item.suggested_score_cents!=null?`<button class="btn small" type="button" data-item-pdf="${item.id}">学生版 PDF</button>`:''}</td></tr>`).join('');
    }
    find('[data-sample-rows]').addEventListener('focusout',async ({target})=>{
      if (!target.matches('[data-ref],[data-label]') || target.value===target.defaultValue) return;
      const label=target.matches('[data-label]');
      if (!target.validity.valid || label&&!target.value.trim()) { message(label?'备注名不能为空，最多60字。':'人工参考分须在零到满分之间，最多保留两位小数。'); target.value=target.defaultValue; return; }
      pendingEdits.add(target);
      try {
        const updated=await api(`${endpoint}/${sid}/items/${target.dataset.ref||target.dataset.label}`,{method:'PATCH',body:label?{label:target.value}:{teacher_ref_score:target.value||null}});
        target.defaultValue=target.value;
        pendingEdits.delete(target); show(updated); message(label?'备注名已保存。':'人工参考分已保存。');
      } catch (_) { target.value=target.defaultValue; message('保存失败，已恢复原值，请再试一次。'); }
      finally { pendingEdits.delete(target); }
    });
    find('[data-group-pdf]').onclick=()=>Practice.openBatchStudentReport(data.items.filter(item=>item.suggested_score_cents!=null).map(report),data.set.title,'全组');
    find('[data-sample-rows]').onclick=({target})=>{
      if (target.matches('[data-item-pdf]')) Practice.openStudentReport(report(data.items.find(item=>item.id===Number(target.dataset.itemPdf))));
    };
    async function poll() {
      try {
        const batch=await api(endpoint+'/'+encodeURIComponent(sid));
        if (!page.isConnected) return;
        if (!pendingEdits.size) show(batch);
        if (batch.summary.pending) setTimeout(()=>{ if(page.isConnected) poll(); },1500);
      } catch (_) { if (page.isConnected) message('暂时无法读取批改结果，刷新页面可重新查看。'); }
    }
    if (sid) poll();
    try {
      const {sets}=await api(endpoint);
      find('[data-sample-history]').innerHTML=sets.length?sets.map(set=>`<p><a data-nav href="/practice?sample_set=${set.id}">${e(set.title)}</a> · ${e(set.kind_label)} · 已出分 ${set.succeeded_count}/${set.total_count} · 均分 ${set.average_score==null?'—':numberText(set.average_score)}</p>`).join(''):'暂无批量样本记录。';
    } catch (_) { find('[data-sample-history]').textContent='暂时无法读取历史记录。'; }
  }
  return {render,submissionError};
})();
