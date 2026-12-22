'use strict';

// Assignment pages share the same context; changing a tab never creates a submission.
const Workspace=(()=>{
  let upload={entries:[],aid:null},poll;
  const tab=()=>new URLSearchParams(location.search).get('tab')||'grades';
  function href(data,name){const p=new URLSearchParams(location.search);for(const k of ['photo','student','view'])p.delete(k);p.set('tab',name);return `/assignments/${data.id}?${p}`;}
  function analysisHref(id,view){const p=new URLSearchParams(location.search);for(const k of ['photo','student','tab','view'])p.delete(k);if(view==='students')p.set('view',view);return `/assignments/${id}/analysis${p.size?'?'+p:''}`;}
  function header(data,active=tab()){
    const archived=!!data.class_archived;
    $('#breadcrumb').textContent=`班级作业 / ${data.class_name} / ${data.task_name}`;
    const source=Nav.assignmentReturn().path.split('?')[0];
    const label=source==='/'?'返回工作台':source.startsWith('/classes/')?'返回班级':'返回作业管理';
    return heading(data.task_name,`${data.class_name} · ${data.term||'本次作业'}${archived?' · 已归档，仅可查看':''}`,`<button class="btn" type="button" data-assignment-return>${label}</button>`)+
      `<nav class="workspace-nav" data-workspace-nav aria-label="本次班级作业">${[['upload','上传照片'],['grades',archived?'历史成绩':'成绩'],['attention',data.is_pure_ai_scoring?'识别与归属':'待核对'],['analysis','讲评']].filter(([name])=>!archived||['grades','analysis'].includes(name)).map(([name,label])=>`<a data-nav href="${escapeHTML(name==='analysis'?analysisHref(data.id):href(data,name))}" ${name===active?'aria-current="page"':''}>${label}${name==='attention'?` <span data-workspace-count class="${data.counts?.attention_items>0?'has-items':''}">${data.counts?.attention_items??'—'}</span>`:''}</a>`).join('')}</nav>`;
  }
  function normalize(){
    const p=new URLSearchParams(location.search);let changed=false;
    for(const key of ['q','order','view'])if(p.has(key)){p.set('g.'+key,p.get(key));p.delete(key);changed=true;}
    if(p.get('g.view')==='uncertain'){p.set('tab','attention');p.set('a.kind','question');p.delete('g.view');changed=true;}
    else if(p.get('g.view')==='attention'){p.set('tab','attention');p.delete('g.view');changed=true;}
    if(!p.has('tab')){p.set('tab',p.has('photo')?'attention':'grades');changed=true;}
    if(!['upload','grades','attention'].includes(p.get('tab'))){p.set('tab','grades');changed=true;}
    if(changed)Nav.patchURL(p);
  }
  function scoreHTML(s,total){
    const points=s.total_points??total,valid=s.is_final&&Number.isFinite(s.score)&&Number.isFinite(points);
    const ratio=valid&&points>0?Math.min(100,Math.max(0,s.score/points*100)):null;
    return `<span class="grade-score" data-visual-number="score-${s.id}">${valid?`${numberText(s.score)} / ${numberText(points)}`:'—'}</span>${ratio==null?'':`<span class="grade-progress ${ratio<60?'low':''}" aria-hidden="true"><span style="transform:scaleX(${ratio/100})"></span></span>`}${!s.is_final&&s.submission_id?'<span class="tiny muted">暂无最终成绩</span>':''}<div class="tiny muted grade-source">${escapeHTML(s.grading_source||'')}</div>`;
  }
  function exceptionsHTML(data){
    const c=data.counts||{},n=key=>Number.isFinite(c[key])&&c[key]>=0?c[key]:null;
    const count=n('attention_items'),unknown=count===null,processing=n('processing_submissions');
    const parts=[];
    if(n('attention_submissions')>0)parts.push(`涉及 ${n('attention_submissions')} 份答卷`);
    if(n('failed_submissions')>0)parts.push(`批改失败 ${n('failed_submissions')} 份答卷`);
    if(n('uncertain_questions'))parts.push(`识别不确定 ${n('uncertain_questions')} 题`);
    if(n('identity_photos')>0)parts.push(`归属待确认 ${n('identity_photos')} 张照片`);
    if(n('ungraded_submissions')>0)parts.push(`待计分 ${n('ungraded_submissions')} 份答卷`);
    const empty=n('submitted')===0&&count===0;
    const title=unknown?'状态暂不可用':count>0?`${data.is_pure_ai_scoring?'识别与归属待核对':'待核对'} ${count} 项`:processing>0?'后台正在处理':empty?'还没有照片':'未发现识别异常，可按需抽查';
    const detail=unknown?'待核对数量尚未取得，请重新读取状态。':count>0?parts.join(' · ')||'照片、答卷与题目的具体项目见待核对列表。':processing>0?'处理完成后自动更新成绩，无需重复上传。':empty?'上传本次照片后会自动批改。':'点击名单中的学生查看原图与本次作答。';
    return `<section class="exception-band ${unknown?'is-unknown':count>0?'':processing>0?'is-processing':'is-clear'}" id="assignment-exceptions" aria-label="本次需要处理的项目" role="status" aria-live="polite" aria-atomic="true"><div class="exception-main"><span class="exception-dot" aria-hidden="true"></span><strong>${title}</strong><span class="exception-detail">${escapeHTML(detail)}</span>${processing>0?`<span class="badge blue" data-processing>后台处理中 ${processing} 份答卷</span>`:''}</div>${count>0?`<a class="btn small" href="${escapeHTML(href(data,'attention'))}" data-nav>核对异常</a>`:''}</section>`;
  }
  function statusUnavailable(){
    const band=$('#assignment-exceptions');if(!band)return;
    band.className='exception-band is-unknown';band.innerHTML='<div class="exception-main"><strong>状态暂不可用</strong><span class="exception-detail">保留上次成绩，待核对数量暂时无法获取。</span></div><button class="btn small" data-action="reload">重新读取状态</button>';
    updateVisualNumber($('[data-workspace-count]'),'—');
  }
  function updateExceptionDetails(summary){
    const band=$('#assignment-exceptions');
    if(!band||!summary||band.classList.contains('is-unknown')||document.activeElement?.closest('#assignment-exceptions'))return;
    const data=classUI.data,counts={...data.counts,identity_photos:summary.identity_photos};
    const template=document.createElement('template');template.innerHTML=exceptionsHTML({...data,counts});
    replaceVisualContent(band,template.content.firstElementChild.innerHTML);
  }
  function grades(data){
    const students=data.students||[],archived=data.class_archived;
    const collapseTable=Boolean(data.is_pure_ai_scoring&&typeof Scoring!=='undefined'&&Scoring.enabled());
    const tableBlock=`<details class="roster-counts"><summary class="class-details-summary">按提交和批改状态筛选名单</summary>${classCounts(data.counts)}</details><div class="card-content">${recognitionControls('assignment',students)}</div>${data.counts?.submitted===0?`<p class="card-content notice">还没有照片，${archived?'恢复班级后可上传。':`<a href="${escapeHTML(href(data,'upload'))}" data-nav>上传照片</a>`}</p>`:''}<div class="table-wrap recognition-table"><table><thead><tr><th>学号</th><th>学生</th><th>成绩</th><th>批改状态与识别情况</th><th>教师核对</th><th>操作</th></tr></thead><tbody>${students.map(s=>{
      const dest=s.submission_id?`/submissions/${s.submission_id}`:href(data,'upload')+`&student=${s.id}`;
      return `<tr data-class-assignment-row="${s.id}" data-recognition-id="${s.id}"><td>${escapeHTML(s.student_code)}</td><td>${!s.submission_id&&archived?escapeHTML(s.name):`<a data-nav ${s.submission_id?'data-student-answer':`data-upload-student="${s.id}"`} href="${escapeHTML(dest)}"><strong>${escapeHTML(s.name)}</strong></a>`}${s.exempt?'<span class="tiny muted"> · 免交</span>':''}</td><td>${scoreHTML(s,data.total_points)}</td><td>${recognitionHTML(s,'assignment')}</td><td>已核对 ${numberText(s.confirmed_count)} 题</td><td><div class="button-row">${s.submission_id?`<a class="btn small" data-nav href="${dest}">查看成绩</a>`:!archived&&!s.exempt?`<a class="btn small" data-nav href="${escapeHTML(dest)}">上传照片</a>`:''}${!archived?`<button class="btn small" data-class-action="exempt" data-id="${s.id}">${s.exempt?'恢复应交':'免交'}</button>`:''}</div></td></tr>`;
    }).join('')}</tbody></table></div><div id="assignment-recognition-empty" class="card-content muted" hidden>没有符合筛选条件的学生。</div>`;
    return `<section class="card" id="assignment-summary"><div class="card-content summary-strip"><div class="grade-kpi"><span>已交 / 应交 · 人</span><strong data-visual-number="submitted">${data.counts?.submitted??'—'} / ${data.counts?.expected??'—'}</strong></div><div class="grade-kpi"><span>已计分 · 份</span><strong data-visual-number="completed">${data.counts?.completed??'—'}</strong></div><div class="grade-kpi"><span>最终均分 / 满分</span><strong data-visual-number="average">${data.final_average==null?'—':`${numberText(data.final_average)} / ${numberText(data.total_points)}`}</strong></div></div></section>${exceptionsHTML(data)}<section class="card" id="assignment-students"><div class="card-header"><div><h2>${collapseTable?'全班成绩汇总与导出':'本次成绩'}</h2><p>${collapseTable?'写作、概要与中译英请优先在上方「英语批量评分与集中复核」中处理；下方保留总分明细、导出与免交管理。':'点击姓名查看本次答卷；未交学生进入上传，不会建立空答卷。'}</p></div><div class="button-row">${archived?'':`<a class="btn primary" href="${escapeHTML(href(data,'upload'))}" data-nav>上传照片</a>`}<a class="btn" href="/assignments/${data.id}/grades-print" target="_blank" rel="noopener">打印成绩单</a><details class="action-menu"><summary class="btn">更多操作</summary><div class="action-menu-content"><a class="btn" href="/assignments/${data.id}/grades-print" target="_blank" rel="noopener">打印成绩单</a><a class="btn" href="/assignments/${data.id}/grades.xlsx">导出 Excel</a><a class="btn" href="/assignments/${data.id}/grades.csv">导出 CSV</a><a class="btn" href="/assignments/${data.id}/answer-card" target="_blank" rel="noopener">打印答题卡</a><a class="btn" href="/assignments/${data.id}/answer-card/download?format=pdf">下载 PDF</a><a class="btn" href="/assignments/${data.id}/answer-card/download?format=docx">下载 Word</a><a class="btn" data-nav href="/tasks/${data.task_id}">标准答案与布置</a><a class="btn" data-nav href="/classes/${data.class_id}">班级与历史档案</a>${archived?'':`<button class="btn" data-class-action="assignment-add">补充应交学生</button><button class="btn" data-class-action="copy-unsubmitted" ${unsubmittedStudents(data).length?"":"disabled"}>复制未交名单</button>`}</div></details></div></div>${collapseTable?`<details class="assignment-students-collapse"><summary class="class-details-summary" style="padding:12px 20px;cursor:pointer">展开全班总分与免交明细表（${students.length} 人）</summary>${tableBlock}</details>`:tableBlock}</section>`;
  }
  function cardSettings(data){
    const card=data.answer_card||{},fmt=card.format,s=fmt||card.suggestion,archived=data.class_archived,links=`<a class="btn small" href="/assignments/${data.id}/answer-card" target="_blank" rel="noopener">打印答题卡</a><a class="btn small" href="/assignments/${data.id}/answer-card/download?format=pdf">下载 PDF</a><a class="btn small" href="/assignments/${data.id}/answer-card/download?format=docx">下载 Word</a>`;
    const status=fmt?`<p><span class="badge blue">已保存</span> 学号 ${escapeHTML(card.description)} · 模板 <code>${escapeHTML(fmt.format_code)}</code></p>`:`<p class="muted">尚未保存：打印的是原有完整学号栏，身份照旧按学号 / 姓名匹配。</p>`;
    const frozen=fmt&&!card.editable?`<p class="tiny muted">本次作业已有上传照片，格式已固定，避免已打印的纸张失配；如需新格式请另开作业。</p>`:'';
    const form=!archived&&card.editable&&s?`<div class="form-grid" data-card-format><label class="field">学号总位数<input type="number" min="1" max="20" name="id_length" value="${Number(s.id_length)}"></label><label class="field">预印固定前缀<input name="id_prefix" inputmode="numeric" value="${escapeHTML(s.id_prefix)}" placeholder="留空则学生填写全部"><span class="tiny muted">须与本次名单全部学号开头一致；印在卡上，学生不用写。</span></label><label class="field">学号填写方式<select name="entry_mode">${(card.supported_modes||[]).map(m=>`<option value="${escapeHTML(m)}">${m==='handwritten'?'手写数字（每格一位）':escapeHTML(m)}</option>`).join('')}</select><span class="tiny muted">填涂识别尚未完成验收，暂不提供。</span></label><p data-card-variable class="notice"></p><div class="button-row"><button class="btn primary" type="button" data-card-save>${fmt?'保存修改':'保存本次答题卡格式'}</button>${fmt?'<button class="btn" type="button" data-card-clear>清除，改回原学号栏</button>':''}</div></div>`:'';
    const problem=!s&&card.problem?`<p class="notice warn">${escapeHTML(card.problem)}</p>`:'';
    const openAttr=fmt||data.is_pure_ai_scoring?'':'open';
    return `<details class="card" id="answer-card-settings" ${openAttr}><summary class="class-details-summary">答题卡设置（学号栏）${fmt?` <span class="badge blue">${escapeHTML(fmt.format_code)}</span>${card.editable?'':' <span class="tiny muted">已上传照片，格式已固定</span>'}`:data.is_pure_ai_scoring?' <span class="tiny muted">写作/概要/翻译作业可跳过，直接上传手写卷或在成绩页录入文字</span>':''}</summary><div class="card-content">${status}${problem}${frozen}${form}<p class="tiny muted">保存后先打印预览核对，再发给学生。学号栏仍是机器读数：写错或误读成另一位学生的学号时系统不一定能发现，请抽查“学号栏匹配”的照片。上传独立答题卡时请在下方选择“独立答题卡（按题号作答）”。</p><div class="button-row">${links}</div></div></details>`;
  }
  function cardVariable(){
    const box=$('[data-card-format]');if(!box)return;const n=Number(box.querySelector('[name=id_length]').value),p=box.querySelector('[name=id_prefix]').value.trim(),left=n-p.length;
    $('[data-card-variable]').textContent=!Number.isInteger(n)||n<1?'请填写学号总位数。':left<1?'预印前缀须短于学号总位数，至少留一位由学生填写。':/\D/.test(p)?'预印前缀只能填写数字。':p?`卡上印“学号前缀：${p}”，学生填写后 ${left} 位（${left} 个方格）。`:`学生填写全部 ${n} 位（${n} 个方格）。`;
  }
  async function saveCard(button,body){
    if(state.busy)return;state.busy=true;button.disabled=true;setButtonBusy(button,true);clearActionError(button);
    try{const card=await api(`/api/assignments/${classUI.data.id}/answer-card-format`,{method:'POST',body});classUI.data.answer_card=card;$('#answer-card-settings').outerHTML=cardSettings(classUI.data);$('#answer-card-settings').open=true;cardVariable();toast(body.clear?'已改回原学号栏。':'答题卡格式已保存，请打印预览核对。');}
    catch(error){showActionError(button,error);button.disabled=false;}
    finally{state.busy=false;setButtonBusy(button,false);}
  }
  function uploadPage(data){
    const target=data.students.find(s=>s.id===Number(new URLSearchParams(location.search).get('student'))&&!s.exempt);
    return cardSettings(data)+`<section class="card"><div class="card-header"><div><h2>上传本次照片</h2><p>选择后先检查文件，再提交。全部照片确认上传后再离开本页。</p><p>未自动匹配的照片（包括未署名且未匹配的照片）会进入「待核对」，请查看原图并手动选择学生认领。仅需匿名试批时，可前往<a href="/practice?view=samples" data-nav>批量样本批改（免名单）</a>。</p></div></div><div class="card-content form-grid">${target?`<div id="upload-target" class="notice">指定学生：<strong>${escapeHTML(target.student_code)} ${escapeHTML(target.name)}</strong><p>上传后仍须对照原图明确确认归属，不会自动覆盖识别结果。</p><button class="btn small" data-upload-cancel-target>取消指定</button></div>`:''}${answerLayoutField('batch-answer-layout')}${uploadZone({id:'batch-photo-input',multiple:!target})}<div id="upload-file-list" role="status" aria-live="polite"></div><div class="button-row"><button class="btn primary" data-workspace-upload>上传并自动批改</button></div><div id="batch-progress" tabindex="-1" role="status" aria-live="polite"></div><div id="batch-job-status" role="status" aria-live="polite"></div><details class="more-operations"><summary>更多操作 · 识别维护</summary><p class="tiny muted">未匹配的 PaddleOCR 照片会自动复读一次左上角签名，疑难签名小图按管理员设置交给 AI 核验，可能消耗额度。重复照片请人工确认。</p><div class="button-row"><button class="btn" data-class-action="batch-signature">批量复读左上角签名</button><button class="btn" data-class-action="batch-identity-review">AI复核待归属照片</button><button class="btn" data-class-action="batch-identify-all">重试未完成识别</button><button class="btn" data-class-action="batch-match">重新匹配已有文字</button><button class="btn" data-class-action="batch-grade-all">重试未出成绩答卷</button></div></details></div></section>${archive()}`;
  }
  function capturePanel(data){
    if(!captureOwner||data.archived||new URLSearchParams(location.search).has('student'))return '';
    return `<section class="card"><div class="card-content form-grid">
      <div class="button-row"><button type="button" class="btn primary" data-capture="open">打开相机连拍</button><button type="button" class="btn" data-pwa-install>安装到桌面</button></div>
      <p id="capture-result" class="tiny muted" role="status">每拍一张就开始上传，服务器收到后自动批改。</p>
    </div></section>
    <dialog id="capture-dialog" aria-labelledby="capture-title" data-assignment="${data.id}">
      <div class="capture-heading"><h2 id="capture-title">连拍答卷</h2><button type="button" class="btn small" data-capture="pause">暂停</button></div>
      <div class="capture-preview"><video autoplay muted playsinline hidden aria-label="答卷拍摄预览"></video>
        <button type="button" class="btn" data-capture="camera">开启相机</button>
      </div>
      <div class="capture-controls">
        <p id="capture-instruction">把姓名和整张答卷放进画面。</p>
        <button type="button" class="btn primary" data-capture="shot" disabled>拍下一张答卷</button>
        <button type="button" class="btn" data-capture="append" disabled>补拍上一张的第二页</button>
      </div>
      <p id="capture-progress" role="status" aria-live="polite"></p>
      <p id="capture-error" class="notice warn" role="alert" hidden></p>
      <div class="button-row">
        <button type="button" class="btn" data-capture="retry" hidden>重试</button>
        <button type="button" class="btn" data-capture="finish" disabled>结束拍摄</button>
      </div>
    </dialog>`;
  }
  function archive(){return '<details class="card" id="assignment-photo-archive"><summary class="class-details-summary">照片档案 <span id="photo-archive-count"></span></summary><div class="card-content"><p id="batch-match-summary"></p><div id="batch-photo-queue">正在读取已上传照片…</div></div></details>';}
  function attentionPage(){return '<section class="card" id="assignment-attention"><div class="card-header"><div><h2>待核对</h2><p>归属按照片、失败与待批改按答卷、不确定按题目计数。</p></div></div><div class="card-content"><div class="recognition-toolbar"><div id="attention-views" class="button-row" role="group" aria-label="核对视图"></div><label class="field recognition-search">搜索学生<input id="attention-search" type="search" placeholder="姓名、学号或照片编号"></label><label class="field">项目类型<select id="attention-kind"><option value="all">全部</option><option value="question">识别不确定</option><option value="identity">归属待确认</option><option value="grading_failed">批改失败</option><option value="ungraded">待批改</option></select></label><label class="field">排序<select id="attention-order"><option value="priority">异常优先</option><option value="number">按学号</option></select></label></div><p id="attention-count" role="status" aria-live="polite">正在读取状态…</p><div id="attention-results"></div></div></section>'+archive();}
  const savingReviews=new Set();
  function quickCard(item){
    const name=escapeHTML(item.student_name||'未署名'),text=(item.transcript||'').trim();
    const href=`/submissions/${item.submission_id}?attention=1&queue=assignment&from=${encodeURIComponent(location.pathname+location.search)}&question=${item.question_id}&filter=uncertain`;
    const unclear=/[�\u0000-\u001f{}]|[?#]{2,}/.test(text);
    const reading=!text?'没有识别到文字，请查看原图':unclear?'字迹难辨，请查看原图':escapeHTML(text);
    const hint=/拼写误差/.test(item.reason)?'可能存在拼写错误，请逐字核对原图。':
      !unclear&&/识别异常|乱码|串行/.test(item.reason)?'识别结果可能与题意不符，请核对原图。':'';
    const ai=item.ai_transcript?`<p class="quick-suggestion">AI 复读 · <strong>${escapeHTML(item.ai_transcript)}</strong>${item.ai_suggested_score==null?'':` · 建议 ${numberText(item.ai_suggested_score)} 分`}</p>`:'';
    const locked=savingReviews.has(item.id)||classUI.data.archived||classUI.data.class_archived;
    return `<article class="quick-card" data-attention-item="${escapeHTML(item.id)}">
      <div><strong>${name}</strong> <span class="muted">${escapeHTML(item.student_code)}</span></div>
      <button type="button" class="quick-crop" title="放大核对">
        <img loading="lazy" decoding="async" src="${escapeHTML(item.crop_url)}" alt="${name}的作答原图">
        <span>${item.crop_kind==='page'?'未定位，显示整页 · ':item.crop_kind==='large'?'区域较大，':''}点击图片放大核对</span>
      </button>
      <p>当前识别 · <strong>${reading}</strong></p>
      ${hint?`<p class="tiny status-warning">${hint}</p>`:''}
      ${ai}
      ${item.quick_review===false?`<a class="btn small" data-nav href="${escapeHTML(href)}">打开评分面板</a>`:
        `<div class="quick-actions">${[['correct','判对',item.points,'primary'],['incorrect','判错',0,'danger'],['blank','未作答',0,'']].map(([decision,label,score,style])=>
          `<button type="button" class="btn small ${style}" data-quick-review="${decision}" ${locked?'disabled':''}>${label} · ${numberText(score)} 分</button>`).join('')}</div>`}
      <a class="quick-paper" data-nav href="${escapeHTML(href)}">打开完整答卷 ↗</a>
    </article>`;
  }
  function openQuickImage(trigger){
    const card=trigger.closest('[data-attention-item]'),id=card.dataset.attentionItem;
    const item=classUI.attention.items.find(i=>i.id===id);
    if(!item||savingReviews.has(id))return;
    const dialog=document.createElement('dialog');
    dialog.className='quick-view';
    dialog.dataset.attentionItem=id;
    dialog.setAttribute('aria-labelledby','quick-title');
    dialog.innerHTML=`<div class="button-row">
      <strong id="quick-title">${escapeHTML(item.student_name||item.student_code)} · 第 ${escapeHTML(item.question_number)} 题 · 标准答案 ${escapeHTML(item.answer||'见评分面板')}</strong>
      <button class="btn small" data-tool="out">缩小</button><button class="btn small" data-tool="in">放大</button>
      <button class="btn small" data-tool="turn">旋转 90°</button>
      <button class="btn small" data-tool="page">查看整页</button>
      <button class="btn small" data-tool="close" autofocus>关闭</button></div>
      <div class="quick-scroll"><div><img alt="作答原图"></div></div>
      <div role="alert"></div>`;
    const actions=$('.quick-actions',card);
    if(actions)dialog.append(actions.cloneNode(true));
    dialog.append($('.quick-paper',card).cloneNode(true));
    $('#assignment-attention').append(dialog);
    const viewport=$('.quick-scroll',dialog),img=$('img',dialog),error=$('[role="alert"]',dialog);
    let zoom=1,angle=0,full=item.crop_kind==='page';
    function fit(){
      if(!img.naturalWidth)return;
      const sideways=angle%180!==0;
      const w=sideways?img.naturalHeight:img.naturalWidth,h=sideways?img.naturalWidth:img.naturalHeight;
      const scale=zoom*Math.min(viewport.clientWidth/w,viewport.clientHeight/h);
      img.parentElement.style.width=w*scale+'px';
      img.parentElement.style.height=h*scale+'px';
      img.style.width=img.naturalWidth*scale+'px';
      img.style.transform=`translate(-50%,-50%) rotate(${angle}deg)`;
      viewport.scrollLeft=(viewport.scrollWidth-viewport.clientWidth)/2;
      viewport.scrollTop=(viewport.scrollHeight-viewport.clientHeight)/2;
    }
    const page=$('[data-tool="page"]',dialog);
    page.hidden=item.crop_kind==='page';
    function load(){
      zoom=1;
      error.textContent='';
      page.textContent=full?'查看局部':'查看整页';
      img.src=item.crop_url+(full?'?full=1':'');
    }
    img.onload=fit;
    img.onerror=()=>error.textContent='图片加载失败，请打开完整答卷核对。';
    dialog.onclick=e=>{
      if(e.target.closest('a'))return dialog.close();
      switch(e.target.dataset.tool){
        case 'close':return dialog.close();
        case 'page':full=!full;return load();
        case 'in':zoom=Math.min(8,zoom*1.5);break;
        case 'out':zoom=Math.max(1,zoom/1.5);break;
        case 'turn':angle=(angle+90)%360;break;
        default:return;
      }
      fit();
    };
    const observer=new ResizeObserver(fit);
    observer.observe(viewport);
    dialog.onclose=()=>{observer.disconnect();dialog.remove();};
    dialog.showModal();
    load();
  }
  function quickGroups(items){
    const groups=new Map();
    for(const item of items){
      const n=item.question_number;
      if(!groups.has(n))groups.set(n,[]);
      groups.get(n).push(item);
    }
    return [...groups].sort(([a],[b])=>a-b).map(([n,group])=>`
      <section class="quick-group">
        <h3>第 ${escapeHTML(n)} 题 · 标准答案 <strong>${escapeHTML(group[0].answer||'见评分面板')}</strong> · ${group.length} 人待核对</h3>
        <div class="quick-grid">${group.map(quickCard).join('')}</div>
      </section>`).join('');
  }
  async function saveQuickReview(button){
    const card=button.closest('[data-attention-item]'),id=card.dataset.attentionItem;
    const item=classUI.attention?.items.find(i=>i.id===id),version=state.routeVersion;
    if(!item||savingReviews.has(id)||state.busy)return;
    savingReviews.add(id);
    const modal=card.tagName==='DIALOG';
    $$('[data-quick-review]',card).forEach(b=>b.disabled=true);
    setButtonBusy(button,true);
    const decision=button.dataset.quickReview;
    let saved;
    try{
      saved=await api(`/api/submissions/${item.submission_id}/reviews/${item.question_id}`,{method:'POST',body:{
        quick_decision:decision,confirmed:true,confirmed_blank:decision==='blank',score_override:decision==='correct'?item.points:0
      }});
    }catch(error){
      savingReviews.delete(id);
      if(version===state.routeVersion){
        if(modal&&card.open){
          $('[role="alert"]',card).textContent=error.message;
          $$('[data-quick-review]',card).forEach(b=>b.disabled=false);
          setButtonBusy(button,false);
        }else{
          attention(classUI.attention,true);
          toast(error.message,true);
        }
      }
      return;
    }
    if(modal)card.close();
    else if(card.isConnected&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
      await card.animate([{opacity:1},{opacity:0,transform:'translateY(-6px)'}],{duration:160,fill:'forwards'}).finished.catch(()=>{});
    }
    savingReviews.delete(id);
    if(version!==state.routeVersion)return;
    const data=classUI.attention;
    if(!data?.items.some(i=>i.id===id))return;
    data.items=data.items.filter(i=>i.id!==id);
    data.summary.attention_count--;
    data.summary.uncertain_questions--;
    // A teacher edit changes the revision used to validate all suggestions on this paper.
    const siblings=data.items.filter(i=>i.kind==='question'&&i.submission_id===item.submission_id);
    if(!siblings.length)data.summary.uncertain_submissions--;
    for(const other of siblings)other.ai_transcript=other.ai_suggested_score=null;
    attention(data,true);
    if(saved.recognition?.state==='ungraded')loadAssignmentWorkbench(classUI.data.id);
  }
  function attention(data,keepCrops=false){
    const panel=$('#attention-results');if(!panel)return;classUI.attention=data;
    if(!$('#batch-job-status')) panel.insertAdjacentHTML('beforebegin', '<div id="batch-job-status" role="status" aria-live="polite"></div>');
    const missing = Number(data.recoverable || 0);
    $('#grade-missing')?.remove();
    if(missing && !classUI.data?.class_archived && !classUI.data?.archived)
      panel.insertAdjacentHTML('beforebegin', `<div id="grade-missing" class="notice warn">${missing} 份答卷已识别但尚未批改。仅使用已有识别结果，不调用云端服务。 <button type="button" class="btn primary" data-class-action="batch-missing">一键补批</button></div>`);
    if(!$('#ai-review-remaining')) panel.insertAdjacentHTML('beforebegin', '<p class="muted tiny">启用 AI 复核后，批改完成会自动复核；点击此按钮将优先用已保存的 AI 结果本地结算，仅对缺失或失败项补调模型。</p><button id="ai-review-remaining" class="btn" data-class-action="batch-ai-review">智能复核待核对项</button>');
    if(!$('#identity-review-remaining'))panel.insertAdjacentHTML('beforebegin','<button id="signature-review-remaining" class="btn" data-class-action="batch-signature">批量复读左上角签名</button><button id="identity-review-remaining" class="btn" data-class-action="batch-identity-review">AI复核待归属照片</button>');
    $('#identity-review-remaining').disabled=!!classUI.data?.class_archived||state.busy||['queued','running'].includes(classUI.job?.state)||!data.summary.identity_photos;
    if ($('#signature-review-remaining')) $('#signature-review-remaining').disabled=$('#identity-review-remaining').disabled;
    $('#ai-review-remaining').disabled=!!classUI.data?.class_archived || !!classUI.data?.archived || state.busy || ['queued','running'].includes(classUI.job?.state);
    const p=new URLSearchParams(location.search),q=p.get('a.q')||'',order=p.get('a.order')||'priority';
    const total=data.summary.uncertain_questions,parallel=total>0&&p.get('a.view')==='parallel';
    const kind=parallel?'question':p.get('a.kind')||'all';
    const views=$('#attention-views');
    if(views)views.innerHTML=`<button type="button" class="btn small ${parallel?'':'primary'}" data-attention-view="list" aria-pressed="${!parallel}">逐项列表</button>
      <button type="button" class="btn small ${parallel?'primary':total?'soft':''}" data-attention-view="parallel" aria-pressed="${parallel}" ${total?'':'disabled'}>按题并排快审 · ${total} 题</button>`;
    $('#attention-kind').disabled=parallel;
    $('#attention-search').value=q;$('#attention-kind').value=kind;$('#attention-order').value=order;
    const words=q.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean),rank={grading_failed:0,question:1,identity:2,ungraded:3};
    const items=[...data.items].filter(i=>(kind==='all'||i.kind===kind)&&words.every(w=>`${i.student_name||''} ${i.student_code||''} ${i.photo_id||''}`.toLocaleLowerCase().includes(w))).sort((a,b)=>(order==='priority'?(rank[a.kind]??4)-(rank[b.kind]??4):0)||String(a.student_code||'').localeCompare(String(b.student_code||''),'zh-CN',{numeric:true}));
    $('#attention-count').textContent=`显示 ${items.length} / ${data.summary.attention_count} 项 · 归属 ${data.summary.identity_photos} 张照片 · 失败 ${data.summary.failed_submissions} 份答卷 · 待批改 ${data.summary.ungraded_submissions} 份答卷 · 不确定 ${data.summary.uncertain_questions} 题`;
    const count=$('[data-workspace-count]');if(count){updateVisualNumber(count,data.summary.attention_count);count.classList.toggle('has-items',data.summary.attention_count>0);}
    if(parallel&&items.length){
      const template=document.createElement('template');
      template.innerHTML=quickGroups(items);
      if(keepCrops){
        const images=new Map($$('.quick-crop img',panel).map(img=>[img.getAttribute('src'),img]));
        for(const img of $$('.quick-crop img',template.content)){
          const old=images.get(img.getAttribute('src'));
          if(old)img.replaceWith(old);
        }
      }
      panel.replaceChildren(template.content);
      return;
    }
    panel.innerHTML=items.length?`<div class="attention-list">${items.map(i=>i.kind==='identity'?`<article class="attention-item identity-attention" data-attention-item="${escapeHTML(i.id)}"><strong>照片 #${i.photo_id} · 归属待确认</strong>${identityEvidenceHTML(classUI.batchPhotos.find(p=>p.id===i.photo_id)||{id:i.photo_id},i.reason)}</article>`:`<article class="attention-item" data-attention-item="${escapeHTML(i.id)}"><div><strong>${escapeHTML(i.student_name||`照片 #${i.photo_id}`)}</strong> <span class="muted tiny">${escapeHTML(i.student_code||'')}${i.number?` · 第 ${i.number} 题`:''}</span><p>${escapeHTML(i.reason)}</p></div>${i.kind==='identity'?`<button class="btn primary small" data-class-action="batch-confirm" data-id="${i.photo_id}">确认学生归属</button>`:`<a class="btn primary small" data-nav href="/submissions/${i.submission_id}?attention=1&queue=assignment&from=${encodeURIComponent(location.pathname+location.search)}${i.question_id?`&question=${i.question_id}&filter=uncertain`:''}">${i.kind==='question'?'核对本题':i.kind==='grading_failed'?'查看失败原因':'开始批改'}</a>`}</article>`).join('')}</div>`:`<p class="notice">${data.items.length?'没有符合筛选条件的项目。':data.summary.processing_photos||['queued','running'].includes(classUI.job?.state)?'正在后台处理；暂不展示待核对题，完成后自动刷新。':'未发现识别异常，可按需抽查。'}</p>`;
  }
  async function refresh(background=false){
    const match=location.pathname.match(/^\/assignments\/(\d+)\/?$/);if(!match)return false;
    const version=state.routeVersion,data=await api(`/api/assignments/${match[1]}`);if(version!==state.routeVersion)return false;
    if(background&&hasListInteraction())return false;
    classUI.data=data;classUI.refreshPending=false;
    if(tab()==='grades'){
      const old=$('#assignment-students'),tpl=document.createElement('template');tpl.innerHTML=grades(data);
      markChangedNumbers($('#assignment-summary'),tpl.content.querySelector('#assignment-summary'));
      markChangedNumbers($('tbody',old),tpl.content.querySelector('tbody'));
      $('#assignment-summary')?.replaceWith(tpl.content.querySelector('#assignment-summary'));
      const band=$('#assignment-exceptions'),freshBand=tpl.content.querySelector('#assignment-exceptions');
      if(band&&freshBand)band.replaceWith(freshBand);
      // Keep the search, filter and sort controls alive; only replace result data.
      $('tbody',old)?.replaceWith(tpl.content.querySelector('tbody'));
      $('.recognition-overview',old)?.replaceWith(tpl.content.querySelector('.recognition-overview'));
      $('.class-counts',old)?.replaceWith(tpl.content.querySelector('.class-counts'));
      const copy=$('[data-class-action=copy-unsubmitted]',old);
      if(copy)copy.disabled=!unsubmittedStudents(data).length;
      mountRecognitionList('assignment',data.students);
      await Translation.mountAssignment(data,background);
      const count=$('[data-workspace-count]');if(count){updateVisualNumber(count,data.counts?.attention_items??'—');count.classList.toggle('has-items',data.counts?.attention_items>0);}
    }
    await loadAssignmentWorkbench(data.id,true);return true;
  }
  async function routePage(id){
    clearTimeout(poll);clearTimeout(classJobTimer);normalize();const version=state.routeVersion;
    const data=await api(`/api/assignments/${id}`);if(version!==state.routeVersion)return;
    if(data.class_archived&&tab()!=='grades'){const p=new URLSearchParams(location.search);p.set('tab','grades');p.delete('photo');Nav.patchURL(p);}
    classUI.data=data;classUI.batchPhotos=[];classUI.batchSummary=null;classUI.job=null;classUI.singlePhoto=null;classUI.attention=null;classUI.refreshPending=false;classUI.photoReadError='';classUI.startError='';
    $('#main').innerHTML=header(data)+(tab()==='upload'?capturePanel(data)+uploadPage(data):tab()==='attention'?attentionPage():grades(data));
    if(tab()==='upload'){cardVariable();restoreReceipts(id);updateUpload();if(captureDialog())void mountCapture(data.id);}
    if(tab()==='grades'){mountRecognitionList('assignment',data.students);await Translation.mountAssignment(data);if(version!==state.routeVersion)return;}
    else {await loadAssignmentWorkbench(data.id,true);if(version!==state.routeVersion)return;const photo=Number(new URLSearchParams(location.search).get('photo'));if(photo&&!data.class_archived)await openBatchIdentity(photo);}
    if(tab()==='grades')scheduleGrades(version,id);
    if(tab()==='upload'&&location.hash==='#batch-progress')requestAnimationFrame(()=>requestAnimationFrame(()=>{
      if(version!==state.routeVersion)return;
      const panel=$('#batch-progress');
      panel?.focus({preventScroll:true});panel?.scrollIntoView({block:'center',behavior:'instant'});
    }));
  }
  function scheduleGrades(version,id){clearTimeout(poll);poll=setTimeout(async()=>{if(version!==state.routeVersion)return;if(!document.hidden&&!hasListInteraction()&&!document.activeElement?.matches('a,button')){try{await refresh(true)}catch{statusUnavailable();const p=$('#assignment-recognition-count');if(p)p.textContent='状态暂不可用，保留上次数据。';}}if(version===state.routeVersion)scheduleGrades(version,id)},3500);}
  const labels={pending:'未提交',uploading:'上传中',confirmed:'已确认',failed:'明确失败',unknown:'响应未确认'};
  const blocked=()=>['queued','running','interrupted','failed'].includes(classUI.job?.state);
  const receiptKey=aid=>`batch-upload-receipts:${aid}`;
  const failureKey=aid=>`batch-upload-failures:${aid}`;
  const uploadId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
  const captureStorage=aid=>`assignment-capture:${aid}`;
  const captureOwner=document.querySelector('meta[name="capture-owner"]')?.content;
  const ownerSignal='assignment-capture-owner';
  let captureDB;
  let capture;
  let captureLocked=false;
  const captureDialog=()=>$('#capture-dialog');
  const captureButton=name=>$('[data-capture="'+name+'"]');
  function openCaptureDB(){
    if(!captureDB)captureDB=new Promise((resolve,reject)=>{
      const request=indexedDB.open('assignment-capture',1);
      request.onupgradeneeded=()=>request.result.createObjectStore('queues');
      request.onsuccess=()=>resolve(request.result);
      request.onerror=()=>reject(request.error);
      request.onblocked=()=>reject(new Error('浏览器照片存储暂时不可用。'));
    }).catch(error=>{captureDB=null;throw error;});
    return captureDB;
  }
  // A read and its update share one transaction, including writes from other tabs.
  async function captureRecord(c,change){
    if(captureLocked)throw new Error('请重新打开作业页。');
    const db=await openCaptureDB();
    if(captureLocked)throw new Error('请重新打开作业页。');
    return new Promise((resolve,reject)=>{
      const key=[captureOwner,c.aid];
      const transaction=db.transaction('queues',change?'readwrite':'readonly');
      const store=transaction.objectStore('queues'),request=store.get(key);
      let value,failure;
      request.onsuccess=()=>{
        try{
          value=request.result;
          if(!change)return;
          if(captureLocked)throw new Error('请重新打开作业页。');
          value=change(value);
          if(value)store.put(value,key);
          else store.delete(key);
        }catch(error){failure=error;transaction.abort();}
      };
      transaction.oncomplete=()=>resolve(value);
      transaction.onabort=()=>reject(failure||transaction.error);
    });
  }
  function applyCaptureRecord(c,record){
    c.id=record?.id||uploadId();
    c.entries=record?.entries||[];
    c.closing=!!record?.closing;
  }
  function lockCapture(){
    captureLocked=true;
    stopCamera();
    captureDialog()?.close();
    capture=undefined;
    if(captureButton('open'))captureButton('open').disabled=true;
    const status=$('#capture-result');
    if(status)status.textContent='登录状态已变化。照片仍保存在原账号下，请重新登录后打开作业。';
  }
  if(captureOwner){
    try{localStorage.setItem(ownerSignal,captureOwner);}catch{}
    window.addEventListener('storage',event=>{
      if(event.key===ownerSignal&&event.newValue!==captureOwner)lockCapture();
    });
    window.addEventListener('pageshow',event=>{
      if(event.persisted){
        try{if(localStorage.getItem(ownerSignal)!==captureOwner)lockCapture();}catch{}
      }
    });
    document.addEventListener('submit',event=>{
      if(!event.target.matches('.teacher-logout'))return;
      try{localStorage.setItem(ownerSignal,'');}catch{}
      lockCapture();
    },true);
  }
  async function captureRequest(path,options={},timeout=20000){
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),timeout);
    try{return await api(path,{...options,signal:controller.signal});}
    finally{clearTimeout(timer);}
  }
  function updateCapture(){
    if(!captureDialog()||!capture)return;
    const c=capture, ready=c.stream&&$('video',captureDialog()).videoWidth;
    const remaining=c.entries.filter(entry=>!entry.id).length;
    const busy=c.loading||c.finishing||c.snapping;
    const last=c.entries.at(-1);
    captureButton('shot').disabled=!!(busy||!ready||c.finished||c.closing||c.storageError||c.legacy);
    captureButton('append').disabled=captureButton('shot').disabled||!last||!!last.parent;
    captureButton('camera').hidden=!!c.stream||c.finished||c.closing;
    captureButton('camera').disabled=!!(busy||c.opening||c.storageError);
    captureButton('retry').hidden=!(c.uploadError||c.storageError);
    captureButton('retry').disabled=!!(busy||c.sending);
    captureButton('pause').disabled=!!(c.finishing||c.snapping);
    captureButton('finish').disabled=!!(busy||c.sending||remaining||!c.entries.length||c.finished||!navigator.onLine);
    const progress=$('#capture-progress');
    const status=c.loading?'正在读取本机拍摄记录…':`已拍 ${c.entries.length} 张 · 已上传 ${c.entries.length-remaining} 张${remaining?` · 已暂存 ${remaining} 张`:''}${navigator.onLine?'':' · 等待联网'}`;
    if(progress.textContent!==status)progress.textContent=status;
    const message=c.cameraError||c.storageError||c.uploadError||c.finishError||(c.legacy?'联网后会核对上次拍摄的上传记录。':'');
    const error=$('#capture-error');
    if(error.textContent!==message)error.textContent=message;
    error.hidden=!message;
    captureButton('open').textContent=c.entries.length&&!c.finished?'继续拍摄 / 结束拍摄':'打开相机连拍';
    captureButton('open').disabled=!!c.loading;
    if(!c.finished){
      $('#capture-result').textContent=c.storageError||c.uploadError||(c.entries.length?status:'每拍一张就开始上传，服务器收到后自动批改。');
    }
  }
  function stopCamera(){
    if(!capture)return;
    capture.opening=null;
    capture.stream?.getTracks().forEach(track=>track.stop());
    capture.stream=null;
    const video=captureDialog()?.querySelector('video');
    if(video){video.srcObject=null;video.hidden=true;}
    updateCapture();
  }
  async function startCamera(c){
    if(c.opening||c.stream||!captureDialog()?.open)return;
    const request={};
    c.opening=request;c.cameraError='';updateCapture();
    try{
      if(!navigator.mediaDevices?.getUserMedia)throw new Error();
      const stream=await navigator.mediaDevices.getUserMedia({audio:false,video:{facingMode:{ideal:'environment'},width:{ideal:2560},height:{ideal:1920}}});
      if(c!==capture||c.opening!==request||!captureDialog()?.open){stream.getTracks().forEach(track=>track.stop());return;}
      c.stream=stream;
      const video=$('video',captureDialog());
      stream.getVideoTracks()[0]?.addEventListener('ended',()=>{
        if(c===capture&&c.stream===stream){c.cameraError='相机已断开，可以重新开启。';stopCamera();}
      });
      video.srcObject=stream;video.hidden=false;
      await video.play();
    }catch{
      if(c===capture&&c.opening===request){
        c.cameraError='相机未能打开。请检查相机权限，或暂停后使用下方的照片上传入口。';
        stopCamera();
      }
    }finally{
      if(c===capture&&c.opening===request){c.opening=null;updateCapture();}
    }
  }
  async function mountCapture(aid){
    if(captureLocked){
      lockCapture();return;
    }
    const c=capture={aid,id:uploadId(),entries:[],loading:true,verify:true};
    updateCapture();
    try{
      const record=await captureRecord(c);
      if(c!==capture)return;
      applyCaptureRecord(c,record);
      if(!record){
        try{
          const old=sessionStorage.getItem(captureStorage(aid));
          if(/^[0-9a-f]{32}$/.test(old)){c.id=old;c.legacy=true;}
        }catch{}
        if(!c.legacy)c.verify=false;
      }
    }catch{c.storageError='无法读取浏览器的照片暂存。请重试，或使用下方的文件上传。';}
    finally{c.loading=false;if(c===capture)updateCapture();}
    if(c.entries.length||c.legacy)void sendCapture(c);
  }
  async function reconcileCapture(c){
    const {photos}=await captureRequest(`/api/assignments/${c.aid}/photos?summary=1`);
    if(c!==capture)return;
    const prior=photos.filter(p=>p.match_details?.capture?.id===c.id);
    const receipts=new Map(prior.map(photo=>[photo.upload_id,photo]));
    const tokens=new Map(prior.map(photo=>[photo.id,photo.upload_id]));
    const closed=prior.some(p=>p.match_details.capture.closed);
    let finishedCount;
    const record=await captureRecord(c,current=>{
      if(current&&current.id!==c.id)throw new Error('本次拍摄已在其他窗口更新，请重新打开作业。');
      const entries=(current?.entries||[]).map(entry=>{
        const accepted=receipts.get(entry.token);
        if(!accepted)return entry;
        receipts.delete(entry.token);
        const {blob,...kept}=entry;
        return {...kept,id:accepted.id};
      });
      for(const photo of receipts.values()){
        entries.push({id:photo.id,token:photo.upload_id,parent:tokens.get(photo.match_details.capture.append_to),layout:photo.answer_layout});
      }
      if(closed){
        if(entries.some(entry=>!entry.id))throw new Error('服务器已结束这次拍摄，仍有照片未上传。请保留本机资料并联系管理员。');
        finishedCount=entries.length;
        return;
      }
      if(!entries.length)return current;
      return {id:c.id,entries,closing:current?.closing};
    });
    if(c!==capture)return;
    if(c.legacy){
      try{sessionStorage.removeItem(captureStorage(c.aid));}catch{}
      c.legacy=false;
    }
    if(finishedCount)showCaptureFinished(c,finishedCount);
    else if(record)applyCaptureRecord(c,record);
    c.verify=false;
  }
  async function shoot(c,append){
    if(!c.stream||c.snapping||captureButton(append?'append':'shot').disabled)return;
    const video=$('video',captureDialog()), canvas=document.createElement('canvas');
    if(video.readyState<2||!video.videoWidth)return;
    const last=c.entries.at(-1);
    const layout=typeof $('#batch-answer-layout')?.value==='string'?$('#batch-answer-layout').value:undefined;
    c.snapping=true;c.finishError='';c.cameraError='';updateCapture();
    try{
      const scale=Math.min(1,2400/Math.max(video.videoWidth,video.videoHeight));
      canvas.width=Math.round(video.videoWidth*scale);canvas.height=Math.round(video.videoHeight*scale);
      canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height);
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/jpeg',0.9));
      if(c!==capture)return;
      if(!blob?.size)throw new Error();
      const entry={blob,token:uploadId(),parent:append?last.token:null,layout:append?last.layout:layout};
      const record=await captureRecord(c,current=>{
        if(current?(current.id!==c.id||current.closing):c.entries.length)throw new Error();
        const entries=current?.entries||[];
        if(append&&entries.at(-1)?.token!==last.token)throw new Error();
        return {id:c.id,entries:[...entries,entry]};
      });
      if(c===capture)applyCaptureRecord(c,record);
    }catch{c.cameraError='这张照片未暂存。请检查浏览器空间、关闭同一作业的其他窗口，再重新拍摄。';}
    finally{c.snapping=false;if(c===capture)updateCapture();}
    void sendCapture(c);
  }
  async function sendCapture(c){
    if(c!==capture||c.sending||c.loading||c.storageError||c.uploadError||c.finished||!navigator.onLine)return;
    c.sending=true;
    try{
      if(c.verify&&(c.entries.length||c.legacy))await reconcileCapture(c);
      while(c===capture&&!c.closing&&!c.finished){
        const entry=c.entries.find(photo=>!photo.id);
        if(!entry)break;
        const body=new FormData();
        body.set('image',entry.blob,'capture.jpg');
        body.set('capture_id',c.id);body.set('upload_id',entry.token);
        if(entry.layout)body.set('answer_layout',entry.layout);
        if(entry.parent)body.set('append_to_upload_id',entry.parent);
        const photo=await captureRequest(`/api/assignments/${c.aid}/photos`,{method:'POST',body},45000);
        if(!photo.id||photo.upload_id!==entry.token)throw new Error('未能核实照片回执。');
        const record=await captureRecord(c,current=>{
          if(!current||current.id!==c.id)throw new Error('本次拍摄已在其他窗口更新，请重新打开作业。');
          const entries=current.entries.map(value=>value.token===entry.token
            ? {token:value.token,parent:value.parent,layout:value.layout,id:photo.id}:value);
          return {...current,entries};
        });
        if(c!==capture)return;
        applyCaptureRecord(c,record);
        updateCapture();
        if(!c.watching){c.watching=true;void loadAssignmentWorkbench(c.aid,true);}
      }
    }catch(error){
      if([401,403,404].includes(error.status)&&c===capture){lockCapture();return;}
      c.verify=true;
      c.uploadError=`上传已暂停，未确认的照片仍在本机。 ${error.status||navigator.onLine?error.message:''}`;
    }finally{
      c.sending=false;
      if(c===capture){
        updateCapture();
        if(c.retryRequested){c.retryRequested=false;retryCapture(c);}
      }
    }
    if(c===capture&&c.closing&&!c.finished&&!c.uploadError&&!c.finishing)void finishCapture(c);
  }
  function showCaptureFinished(c,count){
    c.finished=true;
    c.entries=[];
    stopCamera();captureDialog().close();
    $('#capture-result').innerHTML=`已上传 ${count} 张。可在 <a data-nav href="/assignments/${c.aid}?tab=attention">待核对</a> 确认学生，或 <a data-nav href="/assignments/${c.aid}?tab=grades">查看成绩</a>。`;
    void loadAssignmentWorkbench(c.aid,true);
  }
  async function finishCapture(c){
    if(captureButton('finish').disabled)return;
    c.finishing=true;c.finishError='';updateCapture();
    try{
      const record=await captureRecord(c,current=>{
        if(!current||current.id!==c.id||current.entries.some(entry=>!entry.id))throw new Error('还有未核对的照片，请重新打开作业后再结束。');
        return {...current,closing:true};
      });
      if(c!==capture)return;
      applyCaptureRecord(c,record);
      const receipt=await captureRequest(`/api/assignments/${c.aid}/captures/${c.id}/finish`,{
        method:'POST',body:{photo_count:c.entries.length}});
      if(!receipt.closed||receipt.photos!==c.entries.length)throw new Error('结束回执不完整。');
      await captureRecord(c,current=>current?.id===c.id?undefined:current);
      if(c===capture)showCaptureFinished(c,receipt.photos);
    }catch(error){
      if([401,403,404].includes(error.status)&&c===capture){lockCapture();return;}
      c.verify=true;
      c.finishError=error.status?error.message:'暂时未能结束拍摄。请联网后重试。';
    }
    finally{c.finishing=false;if(c===capture)updateCapture();}
  }
  function retryCapture(c){
    if(!c||c.finished||!navigator.onLine)return;
    if(c.sending){c.retryRequested=true;return;}
    c.uploadError='';
    void sendCapture(c);
  }
  document.addEventListener('click',async event=>{
    const name=event.target.closest('[data-capture]')?.dataset.capture;
    if(!name||!captureDialog())return;
    if(name==='open'){
      if(state.busy||captureLocked||capture?.loading)return;
      const aid=Number(captureDialog().dataset.assignment);
      if((!capture?.entries.length||capture.finished)&&blocked()&&!capture?.legacy)return toast('请先完成当前后台任务，再开始拍摄。',true);
      if(!capture||capture.finished)await mountCapture(aid);
      const c=capture;
      if(!c||captureLocked||!captureDialog()||c.finished)return;
      captureDialog().showModal();updateCapture();
      if(!c.storageError&&!c.closing)void startCamera(c);
    }else if(name==='pause'){
      stopCamera();captureDialog().close();
    }else if(name==='camera')void startCamera(capture);
    else if(name==='shot'||name==='append')void shoot(capture,name==='append');
    else if(name==='finish')void finishCapture(capture);
    else if(name==='retry'){
      if(capture.storageError){await mountCapture(capture.aid);return;}
      retryCapture(capture);updateCapture();
    }
  });
  document.addEventListener('loadeddata',event=>{if(event.target.closest?.('#capture-dialog'))updateCapture();},true);
  document.addEventListener('cancel',event=>{
    if(event.target!==captureDialog())return;
    if(capture?.finishing||capture?.snapping)event.preventDefault();
    else stopCamera();
  },true);
  window.addEventListener('pagehide',stopCamera);
  window.addEventListener('offline',updateCapture);
  window.addEventListener('online',()=>{
    updateCapture();
    if(capture){capture.verify=true;retryCapture(capture);}
  });
  async function fingerprint(file){
    return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer())),b=>b.toString(16).padStart(2,'0')).join('');
  }
  function rememberReceipts(){
    // Store receipt metadata only, never the photo or student name.
    try {
      const records=upload.entries.filter(e=>['uploading','unknown'].includes(e.status)).map(({id,name,digest,layout,target})=>({id,name,digest,layout,target}));
      if(records.length)sessionStorage.setItem(receiptKey(upload.aid),JSON.stringify(records));
      else sessionStorage.removeItem(receiptKey(upload.aid));
      return true;
    }catch{return false;}
  }
  function storedUploads(key){
    try{
      const records=JSON.parse(sessionStorage.getItem(key)||'[]');
      return Array.isArray(records)?records.filter(e=>e&&/^[0-9a-f]{32}$/.test(e.id)&&typeof e.name==='string'):[];
    }catch{return [];}
  }
  function restoreReceipts(aid){
    const unknown=storedUploads(receiptKey(aid));
    const failed=storedUploads(failureKey(aid)).filter(e=>!unknown.some(r=>r.id===e.id));
    upload={aid,entries:[
      ...unknown.map(e=>({...e,status:'unknown',file:null})),
      ...failed.map(e=>({...e,status:'failed',file:null}))
    ]};
    rememberFailures();
  }

  function uploadIssues(aid){
    const unknown=storedUploads(receiptKey(aid));
    const failed=storedUploads(failureKey(aid)).filter(e=>!unknown.some(r=>r.id===e.id));
    return {unknown:unknown.length,failed:failed.length};
  }
  function rememberFailures(){
    try{
      const failed=upload.entries.filter(e=>e.status==='failed').map(({id,name,digest,layout,target})=>({id,name,digest,layout,target}));
      if(failed.length)sessionStorage.setItem(failureKey(upload.aid),JSON.stringify(failed));
      else sessionStorage.removeItem(failureKey(upload.aid));
    }catch{}
  }
  function updateUpload(){
    const input=$('#batch-photo-input'), list=$('#upload-file-list'), panel=$('#batch-progress');
    if(!input||!list||!panel)return;
    const files=new DataTransfer();
    for(const e of upload.entries)if(e.file&&['pending','failed'].includes(e.status))files.items.add(e.file);
    input.files=files.files;updateUploadFiles(input);
    list.innerHTML=upload.entries.map((e,i)=>`<div class="upload-file" data-upload-state="${e.status}"><span>${escapeHTML(e.name)} · ${labels[e.status]}${e.photo?` · 照片 #${e.photo.id}`:''}${['failed','unknown'].includes(e.status)&&!e.file?' · 可重新选择原文件':''}${e.error?` · ${escapeHTML(e.error)}`:''}</span>${['pending','failed'].includes(e.status)?`<button class="btn small" type="button" data-upload-remove="${i}" aria-label="移除 ${escapeHTML(e.name)}" ${state.busy?'disabled':''}>移除</button>`:''}</div>`).join('');
    const count=status=>upload.entries.filter(e=>e.status===status).length;
    const unknown=count('unknown'), failed=count('failed'), confirmed=count('confirmed'), pending=count('pending');
    panel.innerHTML=upload.entries.length?`已确认上传 ${confirmed} 张；未提交 ${pending} 张；上传中 ${count('uploading')} 张；明确失败 ${failed} 张；响应未确认 ${unknown} 张。`:'';
    if(pending&&!unknown&&!count('uploading')&&confirmed)panel.insertAdjacentHTML('beforeend',`<p class="notice warn">还有 ${pending} 张未提交。请留在此页，等后台处理结束后点击「上传并自动批改」继续。</p>`);
    if(upload.entries.some(e=>e.status==='failed'&&!e.file))panel.insertAdjacentHTML('beforeend','<p class="notice warn">请重新选择失败照片的原文件，再点击重试。也可移除无需处理的记录。</p>');
    if(upload.entries.some(e=>e.status==='failed'&&e.file))panel.insertAdjacentHTML('beforeend',` <button class="btn small" data-upload-retry ${state.busy||blocked()?'disabled':''}>重试失败照片</button>`);
    if(unknown){
      panel.insertAdjacentHTML('beforeend',` <button class="btn small" data-upload-check ${state.busy?'disabled':''}>核对上传记录</button>`);
      if(upload.entries.some(e=>e.status==='unknown'&&e.missing&&e.file))
        panel.insertAdjacentHTML('beforeend',` <button class="btn small" data-upload-resend ${state.busy||blocked()?'disabled':''}>按原上传标识重试</button>`);
    }
  }
  async function readReceipts(){
    const aid=upload.aid,version=state.routeVersion;
    await loadBatchPhotos(aid);
    if(version!==state.routeVersion)return [];
    const found=[];
    for(const e of upload.entries.filter(e=>e.status==='unknown')){
      const saved=classUI.photoReadError?null:classUI.batchPhotos.find(p=>p.upload_id===e.id);
      if(saved){
        Object.assign(e,{status:'confirmed',photo:saved,error:'',file:null,missing:false});
        found.push(e);
      }else{
        e.missing=!classUI.photoReadError;
        e.error=e.missing?'暂未找到对应记录，可核对后按原标识重试。':'暂时无法读取照片档案，请稍后核对。';
      }
    }
    rememberReceipts();
    $('#assignment-photo-archive').open=true;renderBatchPhotos();
    return found;
  }
  async function afterUploads(accepted){
    const target=accepted.find(e=>e.target&&!e.photo.submission_id);
    if(target){
      if(!classUI.batchPhotos.some(p=>p.id===target.photo.id))await loadBatchPhotos(upload.aid);
      await openBatchIdentity(target.photo.id);
      const select=$('#class-batch-confirm [name=assignment_student_id]');
      if(select){select.value=String(target.target);select.dispatchEvent(new Event('change',{bubbles:true}));}
    }else if(!blocked()&&accepted.some(e=>!e.target&&!e.photo.submission_id))await beginBackgroundGrading();
  }
  async function submitFiles(button,mode='pending'){
    if(state.busy||blocked()&&mode!=='check')return;
    if(capture?.entries.length&&!capture.finished&&mode!=='check')return toast('请先结束本次连拍，再上传其他照片。',true);
    const entries=upload.entries.filter(e=>mode==='resend'?e.status==='unknown'&&e.missing&&e.file:e.status===mode&&e.file);
    if(!entries.length&&mode!=='check')return toast('没有可提交的照片。',true);
    if(entries.length>100)return toast('单次最多100张照片。',true);
    const target=Number(new URLSearchParams(location.search).get('student'));
    if(target&&mode!=='check'&&entries.length!==1)return toast('指定学生时请一次上传一张，逐张确认归属。',true);
    if(mode==='pending'&&upload.entries.some(e=>e.status==='unknown'))return toast('请先核对响应未确认的照片。',true);
    if(entries.some(({file:f})=>!/^image\/(jpeg|png)$/.test(f.type)||!/\.(jpe?g|png)$/i.test(f.name)||f.size>10*1024*1024))
      return toast('请选择不超过10MB的 JPG / PNG。',true);
    state.busy=true;setButtonBusy(button,true);clearActionError(button);
    const version=state.routeVersion,aid=upload.aid,accepted=[];
    const controls=$$('#batch-photo-input,#batch-answer-layout,[data-workspace-upload],[data-upload-cancel-target]');
    controls.forEach(el=>el.disabled=true);
    try{
      if(mode==='check')accepted.push(...await readReceipts());
      else for(const entry of entries){
        const prior=entry.status;
        entry.layout??=$('#batch-answer-layout').value;
        if(prior!=='unknown')entry.target=target;
        entry.digest??=await fingerprint(entry.file);
        Object.assign(entry,{status:'uploading',error:''});
        if(!rememberReceipts()){
          // The current page can still reconcile. Avoid hiding the reload limitation.
          toast('浏览器无法保存上传标识；请在此页核对结果后再离开。',true);
        }
        updateUpload();
        const body=new FormData();
        body.append('image',entry.file);body.append('answer_layout',entry.layout);body.append('upload_id',entry.id);
        try{
          const result=await api(`/api/assignments/${aid}/photos`,{method:'POST',body,signal:AbortSignal.timeout(30000)});
          if(!Number.isInteger(result.id)||result.upload_id!==entry.id)throw new Error('服务器未返回可核对的上传回执。');
          Object.assign(entry,{status:'confirmed',photo:result,file:null});
          accepted.push(entry);
        }catch(error){
          const failed=prior!=='unknown'&&[400,403,404,409,413,415,422].includes(error.status);
          Object.assign(entry,{status:failed?'failed':'unknown',missing:false,error:error.message});
          if(!failed){accepted.push(...await readReceipts());break;}
        }finally{rememberReceipts();rememberFailures();updateUpload();}
      }
      if(accepted.length)await afterUploads(accepted);
    }catch(error){if(version===state.routeVersion)showActionError(button,error);}
    finally{
      if(version===state.routeVersion){
        state.busy=false;setButtonBusy(button,false);
        controls.forEach(el=>{if(el.isConnected)el.disabled=false});
        updateUpload();renderGradingJob(classUI.job);
      }
    }
  }
  document.addEventListener('change',async e=>{
    if(e.target.id==='batch-photo-input'&&!state.busy){
      const files=[...e.target.files];
      const unknown=upload.entries.filter(item=>item.status==='unknown');
      const detached=upload.entries.filter(item=>!item.file&&['unknown','failed'].includes(item.status));
      state.busy=true;e.target.disabled=true;
      try{
        for(const file of files){
          if(detached.length){
            const digest=await fingerprint(file);
            const match=detached.find(item=>!item.file&&item.digest===digest);
            if(match){match.file=file;continue;}
          }
          if(unknown.length){toast('请先核对未确认项；只能重新选择与原照片内容相同的文件。',true);continue;}
          if(upload.entries.some(item=>item.file&&item.name===file.name&&item.file.size===file.size&&item.file.lastModified===file.lastModified))continue;
          upload.entries.push({id:uploadId(),name:file.name,file,status:'pending'});
        }
      }catch(error){toast(error.message,true);}
      finally{state.busy=false;}
      updateUpload();renderGradingJob(classUI.job);
    }
    if(['attention-kind','attention-order'].includes(e.target.id))updateAttention(e.target.id==='attention-kind'?'kind':'order',e.target.value);
  });
  function updateAttention(key,value){const p=new URLSearchParams(location.search);value&&value!=='all'?p.set('a.'+key,value):p.delete('a.'+key);Nav.patchURL(p);if(classUI.attention)attention(classUI.attention);}
  document.addEventListener('input',e=>{if(e.target.id==='attention-search'&&!e.isComposing)updateAttention('q',e.target.value);if(e.target.closest('[data-card-format]'))cardVariable();});
  document.addEventListener('compositionend',e=>{if(e.target.id==='attention-search')updateAttention('q',e.target.value);});
  document.addEventListener('click',e=>{
    const view=e.target.closest('[data-attention-view]');
    if(view){updateAttention('view',view.dataset.attentionView==='parallel'?'parallel':'');return;}
    const verdict=e.target.closest('[data-quick-review]');
    if(verdict)return saveQuickReview(verdict);
    const crop=e.target.closest('.quick-crop');
    if(crop)return openQuickImage(crop);
    const card=e.target.closest('[data-card-save],[data-card-clear]');
    if(card){const box=$('[data-card-format]');if(card.hasAttribute('data-card-clear')){if(confirm('清除后打印的是原有完整学号栏，确定吗？'))saveCard(card,{clear:true});}else saveCard(card,{entry_mode:box.querySelector('[name=entry_mode]').value,id_length:Number(box.querySelector('[name=id_length]').value),id_prefix:box.querySelector('[name=id_prefix]').value.trim()});return;}
    const b=e.target.closest('[data-workspace-upload],[data-upload-retry],[data-upload-check],[data-upload-resend],[data-upload-remove],[data-upload-cancel-target]');if(!b||state.busy)return;

    if(b.hasAttribute('data-upload-remove')){const [entry]=upload.entries.splice(Number(b.dataset.uploadRemove),1);if(entry?.status==='failed')rememberFailures();updateUpload();}
    else if(b.hasAttribute('data-upload-cancel-target')){const p=new URLSearchParams(location.search);p.delete('student');Nav.patchURL(p);$('#upload-target')?.remove();$('#batch-photo-input').multiple=true;}
    else submitFiles(b,b.hasAttribute('data-upload-check')?'check':b.hasAttribute('data-upload-resend')?'resend':b.hasAttribute('data-upload-retry')?'failed':'pending');
  });
  return {header,analysisHref,uploadIssues,route:routePage,refresh,attention,statusUnavailable,updateExceptionDetails,
    hasFiles:()=>upload.entries.some(e=>e.file||e.status==='unknown')||!!capture?.snapping,
    clearUpload:()=>{stopCamera();capture=undefined;upload={entries:[],aid:null}}};
})();


