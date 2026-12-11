'use strict';
const PracticeEntry = (() => {
  const drafts = new Map();
  const generalTask = '通用作文整体评分（未提供原题）';
  const modes = {
    essay: {label:'作文', placeholder:'在这里粘贴学生作文，或拖入图片、Word、TXT 文件。', dimensions:'内容 10 · 语言 10 · 组织结构 5', points:25},
    application: {label:'应用文', placeholder:'粘贴邮件、书信、通知等学生作答，或拖入文件。', dimensions:'内容 10 · 语言 10 · 组织结构 5', points:25},
    translation: {label:'中译英', placeholder:'粘贴学生英文译文，中文原题收在下方「题目与要求」。', dimensions:'按本题满分及指定词要求换算', points:5},
    summary: {label:'概要写作', placeholder:'粘贴学生概要（建议 ≤60 词），阅读原文填在下方。', dimensions:'内容 5 · 语言 5（A–F 六档，≤60 词）', points:10},
    summary_cloze: {label:'概要填空', placeholder:'按 s1: 答案 的形式粘贴逐空作答，也可在建题后逐空核对。', dimensions:'按模板逐空评分', points:2}
  };
  let selected = 'essay';
  let importing = false;
  let readKey = '';
  let lastResult = '';
  let pendingMixed=null;
  let sliderPosition=null;
  let imageContext=null;
  const q = selector => document.querySelector(selector);

  function tabMarkup(active) {
    return '<nav class="entry-tabs" aria-label="批改题型"><span class="entry-slider" aria-hidden="true"></span>' +
      Object.entries(modes).map(([id, mode]) => `<a data-nav data-entry-kind="${id}" href="/practice?kind=${id}" ${active===id?'aria-current="page"':''}>${mode.label}</a>`).join('') +
      `<a data-nav data-entry-kind="mixed" href="/practice?view=batch&combined=1" ${active==='mixed'?'aria-current="page"':''}>综合作业</a><a data-nav data-entry-kind="samples" href="/practice?view=samples" ${active==='samples'?'aria-current="page"':''}>批量样本</a></nav>`;
  }
  function slider() {
    const nav=q('.entry-tabs'), active=nav?.querySelector('[aria-current="page"]'), pill=nav?.querySelector('.entry-slider');
    if(active&&pill) Object.assign(pill.style,{width:active.offsetWidth+'px',transform:`translateX(${active.offsetLeft}px)`});
  }
  function chrome(active) {
    document.body.classList.add('workbench-page');
    const old=q('.practice-modes');
    if(old) old.outerHTML=tabMarkup(active);
    else if(!q('.entry-tabs')) q('#main').insertAdjacentHTML('afterbegin',tabMarkup(active));
    q('.entry-tabs')?.querySelectorAll('[data-entry-kind]').forEach(link=>{
      if(link.dataset.entryKind===active) link.setAttribute('aria-current','page');
      else link.removeAttribute('aria-current');
    });
    const pill=q('.entry-slider');
    if(pill&&sliderPosition){pill.style.transition='none';Object.assign(pill.style,sliderPosition);void pill.offsetWidth;pill.style.transition='';}
    requestAnimationFrame(()=>{slider();if(pill)sliderPosition={width:pill.style.width,transform:pill.style.transform};});
  }
  function prepare(params) {
    imageContext=null;
    selected=params.get('kind')||'essay';
    if(!modes[selected]) selected='essay';
    chrome(selected);
    const form=q('#practice-text-quick');
    if(!form) return;
    const mode=modes[selected];
    form.hidden=false;
    form.dataset.entryKind=selected;
    form.innerHTML=`<div class="card-content entry-editor">
      <div class="entry-card-head"><h2>学生${mode.label==='中译英'?'译文':mode.label==='概要填空'?'作答':mode.label==='概要写作'?'概要':'作文'}</h2><label class="entry-switch"><input type="checkbox" id="entry-combined">题目与作答合并导入</label></div>
      <div class="entry-dropzone" data-entry-drop><label for="entry-answer" id="entry-answer-label">学生作答</label>
        <textarea id="entry-answer" name="answer" rows="9" maxlength="20000" placeholder="${mode.placeholder}"></textarea>
        <div class="entry-file-row"><label class="entry-file-label">上传图片或文档<input id="entry-file" type="file" accept="image/png,image/jpeg,.docx,.txt,text/plain"></label><span id="entry-count">0 词</span></div>
        <div id="entry-image-preview"></div><span class="entry-scan" aria-hidden="true"></span>
      </div>
      <label class="entry-confirm" id="entry-ocr-confirm" hidden><input id="entry-verified" type="checkbox">我已对照原图核对识别文字，保留了学生原有错误</label>
      <details class="entry-fold" id="entry-topic" ${selected==='summary'?'open':''}><summary>题目与要求<span id="entry-topic-badge">选填</span></summary><div class="entry-fold-body">
        <label class="field">${selected==='translation'?'中文原题':selected==='summary'||selected==='summary_cloze'?'写作要求（选填）':'写作题目'}<textarea name="question" rows="2" maxlength="4000"></textarea></label>
        <div ${selected==='summary'||selected==='summary_cloze'?'':'hidden'}>
          <label class="field">阅读原文${selected==='summary'?'（必填）':''}<textarea name="source_passage" rows="4" maxlength="4000" placeholder="粘贴阅读理解原文（支持 4000 字以内）"></textarea></label>
          <label class="field" ${selected==='summary'?'':'hidden'}>核心内容要点（选填，留空由AI从原文提炼，一行一项）<textarea name="key_points" rows="2" placeholder="可选：每行写一条核心要点；留空则由AI先从原文提炼要点再逐条核对"></textarea></label>
          <label class="field" ${selected==='summary_cloze'?'':'hidden'}>概要填空模板<textarea name="template" rows="2" placeholder="The students {{s1}} together."></textarea></label>
        </div>
        <label class="field">参考译文／范文（选填）<textarea name="reference" rows="2" maxlength="4000"></textarea></label>
        <div class="entry-file-row"><label class="entry-file-label">导入题目文件<input id="entry-topic-file" type="file" accept="image/png,image/jpeg,.docx,.txt,text/plain"></label><span id="entry-topic-file-state"></span></div>
      </div></details>
      <details class="entry-fold"><summary>补充批改要求<span>选填</span></summary><div class="entry-fold-body"><label class="field">补充批改要求<textarea name="instructions" rows="2" maxlength="4000" placeholder="例如：接受合理改写，重点关注时态。"></textarea></label></div></details>
      <div class="entry-options"><label>满分<input name="points" type="number" min="0.01" max="1000" step="0.01" value="${mode.points}"></label>${selected==='summary'?'<label>超词规则<select name="word_policy"><option value="standard" selected>常规模拟（超1-5词扣0.5，超6词扣1）</option><option value="lenient">宽松练习（超词仅提醒，不扣分）</option><option value="strict">严苛考场（超1-10词扣1，超11词扣2）</option></select></label>':''}<span id="entry-dimensions">${mode.dimensions}</span></div>
      <input type="hidden" name="kind" value="${selected==='application'?'essay':selected}">
      <button class="btn primary entry-primary" type="submit">开始批改<span>Ctrl + Enter</span></button>
      <p id="practice-quick-status" role="status" aria-live="polite"></p>
      <p class="entry-scope" id="entry-scope">${selected==='essay'||selected==='application'?'题目选填；未附题目也按内容、语言、组织结构给出建议总分，内容评价文章本身。':selected==='summary'?'参照上海高三一模 A–F 六档（内容 5 + 语言 5，≤60 词）；必填阅读原文，核心要点可留空由 AI 提炼。':'本题需要对应的原题或阅读材料。'}</p>
    </div>`;
    const saved=drafts.get(selected);
    if(saved){for(const [name,value] of Object.entries(saved))if(form.elements[name])form.elements[name].value=value;
      if(saved.imageUrl){form.dataset.imageUrl=saved.imageUrl;showImage(q('#entry-image-preview'),saved.imageUrl);q('#entry-ocr-confirm').hidden=false;q('#entry-verified').checked=saved.verified===true;}
    }
    readKey=crypto.randomUUID();
    update(form);
  }
  function showImage(host,url){if(!host||!/^\/api\/practice\/import-images\/\d+$/.test(url))return;const link=document.createElement('a');link.href=url;link.target='_blank';link.rel='noopener';link.textContent='查看已保存原图';host.replaceChildren(link);}
  function rememberImage(created){const url=q('#practice-text-quick')?.dataset.imageUrl;if(url)try{sessionStorage.setItem(`practice-import:${created.owner_id}:${created.id}`,url);}catch{}return url;}
  function capture() {
    const form=q('#practice-text-quick');
    if(!form||form.hidden||!form.dataset.entryKind) return;
    drafts.set(form.dataset.entryKind,{imageUrl:form.dataset.imageUrl||'',verified:q('#entry-verified').checked,...Object.fromEntries(['answer','question','reference','instructions','points','source_passage','key_points','template','word_policy'].map(name=>[name,form.elements[name]?.value||'']))});
  }
  function update(form) {
    const f=form.elements;
    const count=f.answer.value.trim().match(/\S+/g)?.length||0;
    const countEl=q('#entry-count');
    if(selected==='summary'){
      const over=count-60;
      countEl.textContent=over>0?`${count} / 60 词（超 ${over} 词）`:`${count} / 60 词`;
      countEl.classList.toggle('word-count-ok',count>0&&count<=60);
      countEl.classList.toggle('word-count-near',over>0&&over<=5);
      countEl.classList.toggle('word-count-over',over>5);
    } else {
      countEl.textContent=count+' 词';
      countEl.classList.remove('word-count-ok','word-count-near','word-count-over');
    }
    const attached=Boolean(f.question.value.trim()||f.source_passage.value.trim()||f.template.value.trim());
    q('#entry-topic-badge').textContent=attached?'已附带题目':['essay','application'].includes(selected)?'选填':'按题型补充';q('#entry-topic-badge').classList.toggle('attached',attached);
    const dims=q('#entry-dimensions');
    if(['essay','application'].includes(selected)){const n=Number(f.points.value);dims.textContent=`内容 ${numberText(n*.4)} · 语言 ${numberText(n*.4)} · 组织结构 ${numberText(n*.2)}`;}
    if(selected==='summary'){const n=Number(f.points.value);dims.textContent=`内容 ${numberText(n*.5)} · 语言 ${numberText(n*.5)}（A–F 六档，≤60 词）`;}
    if(selected==='translation') dims.textContent='指定词 35% / 30% / 20% / 15%；无指定词 47% / 38% / 15%';
    capture();
  }
  function slotAnswers(answer,template){
    const allowed=new Set([...template.matchAll(/\{\{([A-Za-z][A-Za-z0-9_-]*)\}\}/g)].map(m=>m[1])),values={};
    for(const line of answer.split('\n').filter(x=>x.trim())){const m=line.match(/^\s*(?:\{\{)?([A-Za-z][A-Za-z0-9_-]*)(?:\}\})?\s*[:：=]\s*(.*)$/);if(!m||!allowed.has(m[1])||Object.hasOwn(values,m[1]))throw Error('请按 s1: 答案 一行一空填写，空号须与模板一致且不能重复。');values[m[1]]=m[2];}
    return values;
  }
  function validate(form) {
    if(importing) throw Error('文件正在读取，请稍候。');
    if(!q('#entry-ocr-confirm').hidden&&!q('#entry-verified').checked) throw Error('请先对照原图核对识别文字并勾选确认。');
    const f=form.elements, kind=f.kind.value;
    if(!f.answer.value.trim()) { f.answer.focus(); throw Error('请先放入学生作答。'); }
    if(kind==='translation'&&!f.question.value.trim()||kind==='summary'&&!f.source_passage.value.trim()||kind==='summary_cloze'&&!f.template.value.includes('{{')) {
      q('#entry-topic').open=true;
      throw Error(kind==='translation'?'请在「题目与要求」中补充中文原题。':kind==='summary'?'请在「题目与要求」中补充阅读原文。':'请补充带 {{slot_id}} 的概要填空模板。');
    }
    if(kind==='summary_cloze')slotAnswers(f.answer.value,f.template.value);
    return !f.question.value.trim()&&(kind==='essay');
  }
  async function importFile(file,target='answer') {
    if(!file||importing) return;
    if(target==='answer'&&['essay','application','translation','summary'].includes(selected)&&['image/png','image/jpeg'].includes(file.type)){
      if(file.size>10*1024*1024){(q('#practice-message')||q('#practice-quick-status')).textContent='图片超过10MB，请缩小后上传。';return;}
      const fields=q('#practice-text-quick')?.elements;
      capture();
      await PracticeImage.openUpload(file,imageContext||{kind:selected==='application'?'essay':selected,points:fields?.points.value,reference:fields?.reference.value,requirements:fields?.instructions.value,source_passage:fields?.source_passage?.value||'',key_points:fields?.key_points?.value||'',word_policy:fields?.word_policy?.value||'standard'});
      return;
    }
    const batch=target==='batch';
    const form=q('#practice-text-quick'), field=batch?q('#batch-material'):q('#practice-answer')&&target==='answer'?q('#practice-answer'):form?.elements[target];
    if(!field) return;
    if(field.value.trim()&&!confirm('将用文件文字替换当前输入，继续吗？')) return;
    importing=true;
    const status=batch?q('#batch-message'):q('#practice-message')&&q('#practice-answer')?q('#practice-message'):q('#practice-quick-status');
    const submit=batch?q('[data-batch=parse]'):q('#practice-answer')?q('.practice-grade'):form.querySelector('[type=submit]');
    if(!readKey) readKey=crypto.randomUUID();
    submit.disabled=true;
    status.textContent='正在读取文件…';
    try {
      let text, imageRecord;
      if(file.size>10*1024*1024) throw Error('文件超过10MB，请拆分后上传。');
      if(/\.(txt)$/i.test(file.name)) text=await file.text();
      else if(/\.docx$/i.test(file.name)) {
        const body=new FormData(); body.append('file',file);
        text=(await api('/api/practice/import-document',{method:'POST',body})).text;
      } else if(['image/png','image/jpeg'].includes(file.type)) {
        status.textContent='正在识别图片，可能产生OCR费用…';
        const body=new FormData(); body.append('image',file); body.append('request_key',readKey);
        const record=await api('/api/practice/import-image',{method:'POST',body});
        if(!field.isConnected) return;
        imageRecord=record;
        if(record.image_url) {
          const host=batch?q('#entry-batch-image-preview'):target==='answer'?q('#entry-image-preview'):q('#entry-topic-file-state');
          showImage(host,record.image_url);
          if(!batch&&!q('#practice-answer'))form.dataset.imageUrl=record.image_url;
          if(!batch&&q('#practice-answer'))try{sessionStorage.setItem(`practice-import:${host.closest('#practice-input')?.dataset.owner||''}:${new URLSearchParams(location.search).get('id')}`,record.image_url);}catch{}
        }
        if(record.state!=='succeeded') throw Error(record.error||'图片识别未完成，原图已保存。请核查识别记录后决定是否重试。');
        text=record.text;
        if(!batch&&q('#practice-answer')) {
          q('#practice-input').dataset.ocrReview='true';q('#practice-verify-row').hidden=false;q('#practice-verified').checked=false;
        } else if(!batch) { q('#entry-ocr-confirm').hidden=false;q('#entry-verified').checked=false; }
      } else throw Error('支持 JPG、PNG、可编辑 DOCX 和 UTF-8 TXT 文件。');
      if(!field.isConnected) return;
      if(batch) {
        PracticeBatch.importMaterial(text,imageRecord);
        readKey=crypto.randomUUID();
        return;
      }
      if(text.length>field.maxLength&&field.maxLength>0) throw Error('文件文字超过当前输入区长度限制，请按题拆分。');
      field.value=text;
      field.dispatchEvent(new Event('input',{bubbles:true}));
      readKey=crypto.randomUUID();
      status.textContent='文字已放入输入区，请核对后开始批改。';
      if(target==='question') q('#entry-topic').open=true;
      const picker=q(target==='question'?'#entry-topic-file':'#entry-file');if(picker)picker.value='';
    } catch(error) { status.textContent=error.message; }
    finally { importing=false;submit.disabled=false; }
  }
  function loaded(current) {
    const kind=current.question.scoring_mode==='translation'?'translation':current.question.kind==='essay'&&new URLSearchParams(location.search).get('kind')==='application'?'application':current.question.kind;
    selected=kind;imageContext={kind:kind==='application'?'essay':kind,points:current.question.points,reference:current.question.answer||'',requirements:current.prompt_settings?.teacher_prompt||''};
    chrome(kind);
    const input=q('#practice-input'),content=input?.querySelector('.card-content');
    if(!content||content.dataset.organized) return;
    content.dataset.organized='true';input.dataset.owner=current.owner_id;
    const topic=q('#practice-question-strip');
    const fold=document.createElement('details');fold.className='entry-fold entry-saved-topic';
    fold.innerHTML='<summary>题目与要求<span>已附带题目</span></summary><div class="entry-fold-body"></div>';
    fold.querySelector('div').append(topic);
    const layout=q('.practice-answer-layout');
    layout.after(fold);
    q('#practice-answer').placeholder=modes[kind]?.placeholder||'粘贴学生作答';
    const supplement=q('#practice-supplement');
    if(supplement){const requirements=document.createElement('details');requirements.className='entry-fold';requirements.innerHTML='<summary>补充批改要求<span>选填</span></summary>';supplement.before(requirements);requirements.append(supplement);}
    const h=content.querySelector('h2');h.textContent=kind==='translation'?'学生译文':'学生作答';
    content.classList.add('entry-editor');
    const legacy=document.createElement('details');legacy.className='entry-fold';legacy.innerHTML='<summary>原图记录与识别操作<span>更多</span></summary>';content.append(legacy);for(const el of [content.querySelector('.practice-answer-modes'),q('#practice-image-controls')])if(el)legacy.append(el);
    const uploads=document.createElement('div');uploads.className='entry-file-row';
    uploads.innerHTML='<label class="entry-file-label">上传图片或文档<input id="entry-file" type="file" accept="image/png,image/jpeg,.docx,.txt,text/plain"></label><span id="entry-image-preview"></span>';
    layout.after(uploads);
    try{showImage(q('#entry-image-preview'),sessionStorage.getItem(`practice-import:${current.owner_id}:${current.id}`)||'');}catch{}
    layout.classList.add('entry-dropzone');
    layout.dataset.entryDrop='';
    layout.insertAdjacentHTML('beforeend','<span class="entry-scan" aria-hidden="true"></span>');
  }
  function result(current) {
    const host=q('#practice-result');
    if(!host) return;
    const revision=current.history[0]?.id||'';
    const isGeneral=current.question.context?.startsWith('通用作文语言评阅（未提供原题）')||current.question.context?.startsWith('通用作文整体评分（未提供原题）');
    if(isGeneral) {
      if(!host.querySelector('.entry-general-note')) host.insertAdjacentHTML('afterbegin','<p class="entry-general-note">未提供原题：内容、语言、组织结构仍按25分制评分；切题度与题目要点覆盖未评定。</p>');
    }
    if(current.question.context?.startsWith(generalTask)&&!host.querySelector('.entry-general-note'))host.insertAdjacentHTML('afterbegin','<p class="entry-general-note">未提供原题：内容按文章主题、充实度与自洽性评价；切题度及题目要点覆盖未评。</p>');
    const total=current.projection?.suggested_score_cents;
    if(!isGeneral&&current.question.kind==='essay'&&Number(current.question.points)===25&&total!=null&&host.querySelector('.practice-score')&&!host.querySelector('.entry-grade-label')){const label=total>=2000?'A类':total>=1600?'B类':total>=1200?'C类':total>=700?'D类':total>=400?'E类':'';if(label){const badge=document.createElement('span');badge.className='entry-grade-label';badge.textContent=' · '+label;host.querySelector('.practice-score').append(badge);}}
    if(revision&&revision!==lastResult&&current.native.ai_result) {
      host.classList.remove('entry-results-arrive');void host.offsetWidth;host.classList.add('entry-results-arrive');lastResult=revision;
    }
    host.querySelectorAll('.practice-correction').forEach((card,i)=>card.style.setProperty('--entry-delay',Math.min(i,12)*60+'ms'));
  }
  function combinedDraft(){const draft=pendingMixed;pendingMixed=null;return draft;}
  function grading(active) { q('#practice-input .entry-dropzone')?.classList.toggle('entry-scanning',active); }
  function batch(hasRows=false) {
    chrome('mixed');
    q('.batch-head h1').textContent='综合作业';
    const sources=q('.batch-sources');
    const advanced=document.createElement('details');advanced.className='entry-fold entry-batch-sources';
    advanced.innerHTML='<summary>分别导入题目或学生作答<span>更多导入方式</span></summary>';
    sources.before(advanced);advanced.append(sources);
    const label=q('.batch-input-label');label.classList.add('entry-dropzone');label.dataset.entryBatchDrop='';
    const upload=document.createElement('div');upload.className='entry-file-row';
    upload.innerHTML='<label class="entry-file-label">上传图片或文档<input id="entry-batch-file" type="file" accept="image/png,image/jpeg,.docx,.txt,text/plain"></label><span id="entry-batch-image-preview"></span>';
    label.after(upload);
    q('.batch-material-panel .batch-panel-heading h2').textContent='题目与作答';
    const parse=q('[data-batch=parse]'), grade=q('[data-batch=grade]');
    parse.textContent=hasRows?'重新整理材料':'开始批改';
    if(hasRows)parse.classList.remove('primary');
    else grade.hidden=true;
    const extra=q('.batch-prompt');if(extra){const fold=document.createElement('details');fold.className='entry-fold';fold.innerHTML='<summary>补充批改要求<span>选填</span></summary>';extra.before(fold);fold.append(extra);}
  }
  window.addEventListener('resize',slider);
  document.addEventListener('input',event=>{const form=event.target.closest('#practice-text-quick');if(form?.dataset.entryKind) update(form);});
  document.addEventListener('click',event=>{if(event.target.closest('[data-entry-kind]')) capture();});
  document.addEventListener('change',event=>{
    if(event.target.id==='entry-file') importFile(event.target.files[0]);
    if(event.target.id==='entry-topic-file') importFile(event.target.files[0],'question');
    if(event.target.id==='entry-batch-file') importFile(event.target.files[0],'batch');
    if(event.target.id==='entry-verified')capture();
    if(event.target.id==='entry-combined'&&event.target.checked){capture();const f=q('#practice-text-quick').elements;pendingMixed={imageId:Number(q('#practice-text-quick').dataset.imageUrl?.match(/\d+$/)?.[0])||null,text:[f.question.value.trim()?'题目\n1. '+f.question.value.trim():'',f.reference.value.trim()?'参考答案\n1. '+f.reference.value.trim():'',f.answer.value.trim()?'学生作答\n1. '+f.answer.value.trim():''].filter(Boolean).join('\n')};navigate('/practice?view=batch&combined=1&kind='+selected);}
  });
  document.addEventListener('dragover',event=>{const drop=event.target.closest('[data-entry-drop],[data-entry-batch-drop]');if(drop&&event.dataTransfer.types.includes('Files')){event.preventDefault();drop.classList.add('entry-dragover');}});
  document.addEventListener('dragleave',event=>event.target.closest('[data-entry-drop],[data-entry-batch-drop]')?.classList.remove('entry-dragover'));
  document.addEventListener('drop',event=>{const drop=event.target.closest('[data-entry-drop],[data-entry-batch-drop]');if(!drop||!event.dataTransfer.files.length)return;event.preventDefault();drop.classList.remove('entry-dragover');event.stopPropagation();importFile(event.dataTransfer.files[0],drop.hasAttribute('data-entry-batch-drop')?'batch':'answer');},true);
  document.addEventListener('keydown',event=>{if((event.ctrlKey||event.metaKey)&&event.key==='Enter'&&location.pathname==='/practice'){const form=q('#practice-text-quick');if(form&&!form.hidden&&!state.busy&&!importing){event.preventDefault();form.requestSubmit();}}});
  return {prepare,loaded,result,grading,validate,tabMarkup,chrome,generalTask,importFile,batch,rememberImage,combinedDraft,slotAnswers};
})();
