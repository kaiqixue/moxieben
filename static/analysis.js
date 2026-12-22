'use strict';

const Analysis=(()=>{
  let report=null,selections={},expanded={};
  const actual=i=>({blank:'教师已确认未作答',teacher_verdict:'教师原图判错，未补录作答文字',missing:'未取得作答文字（不代表未作答）',illegible:'识别存疑 / 需对照原图'})[i.answer_status]??i.transcript??i.text??'';
  const fingerprint=g=>({answer_status:g.answer_status,text:g.text});
  const same=(a,b)=>a?.answer_status===b?.answer_status&&a?.text===b?.text;
  function capture(){return location.pathname.endsWith('/analysis')?{selections,expanded}:null;}
  function restore(saved){
    if(!report||!saved)return;selections={...saved.selections};expanded={...saved.expanded};let missing=false;
    for(const q of report.questions){if(selections[q.id]&&!q.common_answers.some(g=>same(fingerprint(g),selections[q.id]))){delete selections[q.id];missing=true;}apply(q.id);}
    if(missing)toast('原作答分组已更新，已回到该题全部答错学生。');
  }
  function apply(id){
    const q=report.questions.find(q=>q.id===Number(id)),card=$(`[data-analysis-question="${id}"]`);if(!q||!card)return;
    const group=q.common_answers.find(g=>same(fingerprint(g),selections[id])),selected=group?String(group.id):'all';
    $$('[data-answer-filter]',card).forEach(b=>{b.setAttribute('aria-pressed',String(b.dataset.answerFilter===selected));b.hidden=b.classList.contains('extra-answer')&&!expanded[id];});
    const more=$('[data-answer-more]',card);if(more){more.setAttribute('aria-expanded',String(!!expanded[id]));more.textContent=expanded[id]?'收起低频答案':`另有 ${q.common_answers.length-5} 种 · 展开`;}
    $$('.student-links a[data-answer-group]',card).forEach(a=>a.hidden=selected!=='all'&&a.dataset.answerGroup!==selected);
    const count=$('[data-answer-count]',card);if(count)count.textContent=group?`提交“${actual(group)}”的学生：${group.count} 人`:`全部答错学生：${q.wrong_count} 人`;
  }
  function studentLink(student,q,group){return `<a data-nav ${group!=null?`data-answer-group="${group}"`:''} href="/submissions/${student.submission_id}?question=${q.id}${student.uncertain?'&filter=uncertain':''}">${escapeHTML(student.student_code)} ${escapeHTML(student.student_name||student.name)}</a>`;}
  function questions(){return report.questions.map(q=>`<section class="card analysis-question" data-analysis-question="${q.id}"><div class="card-header"><h2>第 ${q.number} 题 · ${kindNames[q.kind]||'题目'}</h2><span>${q.valid_count?`${q.wrong_count} / ${q.valid_count} 人答错 · ${q.wrong_rate}%`:'暂无有效计分样本'}</span></div><div class="card-content"><p>参考答案：<strong>${escapeHTML(q.answer)}</strong>${q.variants?.length?` <span class="muted">（可接受：${q.variants.map(escapeHTML).join(' / ')}）</span>`:''}</p>${contextHTML(q)}${q.common_answers.length?`<div class="answer-filters" role="group" aria-label="第 ${q.number} 题常见作答"><span>常见作答：</span><button class="common-answer" data-answer-filter="all" aria-pressed="true">全部 · ${q.wrong_count} 人</button>${q.common_answers.map((g,i)=>`<button class="common-answer ${i>4?'extra-answer':''}" data-answer-filter="${g.id}" aria-pressed="false" ${i>4?'hidden':''}>${escapeHTML(actual(g))} · ${g.count} 人</button>`).join('')}${q.common_answers.length>5?'<button class="btn small" data-answer-more aria-expanded="false">展开低频答案</button>':''}</div><p data-answer-count role="status" aria-live="polite">全部答错学生：${q.wrong_count} 人</p><div class="student-links">${q.mistakes.map(m=>studentLink(m,q,m.answer_group)).join('')}</div>`:'<p class="muted">本题未发现明确错题。</p>'}${q.pending_count?`<div class="notice warn">另有 ${q.pending_count} 人本题待核对，不计入明确错题率。${(q.pending_groups||[]).map(g=>`<strong> ${escapeHTML(g.text)} · ${g.count} 人</strong>`).join('')}<div class="student-links">${report.students.filter(s=>(s.pending||[]).some(p=>p.question_id===q.id)).map(s=>studentLink({...s,uncertain:true},q)).join('')}</div></div>`:''}</div></section>`).join('');}
  function students(selected){
    const chosen=selected?report.students.filter(s=>String(s.id)===selected):report.students.filter(s=>s.errors?.length||s.pending?.length);
    return `<div class="card card-content analysis-picker"><label class="field">订正学生<select id="analysis-student"><option value="">全部有错题或待核对的学生</option>${report.students.map(s=>`<option value="${s.id}" ${String(s.id)===selected?'selected':''}>${escapeHTML(s.student_code)} ${escapeHTML(s.name)}</option>`).join('')}</select></label></div>`+chosen.map(s=>`<section class="card student-sheet"><div class="card-header"><h2>${escapeHTML(s.student_code)} ${escapeHTML(s.name)}</h2></div><div class="card-content">${(s.errors||[]).map(i=>`<article class="correction-question"><h3>第 ${i.number} 题</h3><p>原作答：${escapeHTML(actual(i))}</p><p>参考答案：${escapeHTML(i.answer)}</p><p>${studentLink(s,{id:i.question_id})}</p><div class="correction-line" aria-label="订正书写区"></div></article>`).join('')||'<p>该学生暂无明确错题。</p>'}${s.pending?.length?`<div class="notice warn"><strong>待老师核对，暂不订正</strong>${s.pending.map(i=>`<p>第 ${i.number} 题 · ${escapeHTML(i.answer_status==='illegible'?actual(i):'待核对')} · ${studentLink({...s,uncertain:true},{id:i.question_id})}</p>`).join('')}</div>`:''}</div></section>`).join('');
  }
  const dims={content:'内容',language:'语言',organization:'组织与连贯',semantic:'语义',completeness:'信息完整',grammar:'语法',expression:'表达'};
  const bandLabels={A:'A档',B:'B档',C:'C档',D:'D档',E:'E档',F:'F档',b1:'一档',b2:'二档',b3:'三档',b4:'四档',b5:'五档'};
  const errLabels={grammar:'语法',spelling:'拼写',vocabulary:'词汇',collocation:'搭配',syntax:'句法',punctuation:'标点',expression:'表达',coherence:'连贯',content:'内容',semantic:'语义',omission:'信息遗漏',addition:'多余信息',mistranslation:'误译',logic:'逻辑',word_order:'语序',copying:'照抄',task:'任务要求'};
  function writingAnalysisHTML(wa){
    if(!wa?.questions?.length)return '';
    const qCards=wa.questions.map(q=>{
      const compStrip=Object.entries(q.component_averages||{}).map(([d,v])=>`<div class="grade-kpi"><span>${escapeHTML(dims[d]||d)}均分</span><strong>${numberText(v)}</strong></div>`).join('');
      const bandBlocks=Object.entries(q.band_distribution||{}).map(([dim,dist])=>{
        const total=Object.values(dist).reduce((a,b)=>a+b,0)||1;
        const order=['A','B','C','D','E','F','b1','b2','b3','b4','b5'];
        const entries=Object.entries(dist).sort((a,b)=>(order.indexOf(a[0])===-1?99:order.indexOf(a[0]))-(order.indexOf(b[0])===-1?99:order.indexOf(b[0])));
        return `<div style="margin:12px 0"><strong>${escapeHTML(dims[dim]||dim)}档位分布</strong><div style="display:grid;gap:7px;margin-top:7px">${entries.map(([bid,cnt])=>{const pct=Math.round(cnt*100/total);return `<div style="display:grid;grid-template-columns:64px 1fr 82px;align-items:center;gap:10px;font-size:13px;font-variant-numeric:tabular-nums"><span>${escapeHTML(bandLabels[bid]||bid)}</span><div style="height:8px;background:var(--border-default);border-radius:99px;overflow:hidden"><div style="height:100%;width:${pct}%;background:var(--accent-primary);border-radius:99px"></div></div><span class="muted">${cnt} 人 (${pct}%)</span></div>`;}).join('')}</div></div>`;
      }).join('');
      const summaryWarn=q.kind==='summary'&&(q.over_word_limit_count||q.copying_issue_count)
        ?`<p class="notice warn">上海概要专项提醒：超词扣分 <strong>${q.over_word_limit_count}</strong> 人 · 存在局部/整句照抄 <strong>${q.copying_issue_count}</strong> 人。</p>`:'';
      const covHtml=q.coverage_summary?.length
        ?`<div style="margin-top:12px"><h4>核心要点覆盖率（按遗漏率从高到低）</h4><div class="table-wrap"><table><thead><tr><th>核心要点</th><th>已覆盖</th><th>部分覆盖</th><th>遗漏</th></tr></thead><tbody>${q.coverage_summary.map(c=>`<tr><td>${escapeHTML(c.requirement)}</td><td>${c.met} 人</td><td>${c.partial} 人</td><td><strong>${c.missing} 人</strong></td></tr>`).join('')}</tbody></table></div></div>`:'';
      const errHtml=q.frequent_errors?.length
        ?`<div style="margin-top:12px"><h4>高频共性问题 Top ${q.frequent_errors.length}</h4><div style="display:grid;gap:8px">${q.frequent_errors.map(g=>`<article class="practice-correction"><p><strong>${escapeHTML(errLabels[g.type]||g.type)}</strong> · 出现 <strong>${g.count}</strong> 次</p>${g.examples.map(ex=>`<p class="tiny" style="margin:4px 0"><a data-nav href="/submissions/${ex.submission_id}?question=${q.question_id}">${escapeHTML(ex.student_code)} ${escapeHTML(ex.student_name)}</a>：${ex.quote?`<code>${escapeHTML(ex.quote)}</code>`:''}${ex.suggestion?` → <strong>${escapeHTML(ex.suggestion)}</strong>`:''}${ex.explanation?` <span class="muted">（${escapeHTML(ex.explanation)}）</span>`:''}</p>`).join('')}</article>`).join('')}</div></div>`:'';
      const scores=s=>[s.ai_score!=null?'AI 建议分 '+numberText(s.ai_score):'',
        s.final_score!=null?'教师最终分 '+numberText(s.final_score):''].filter(Boolean).join(' · ');
      const stuHtml=q.students?.length
        ?`<details style="margin-top:12px"><summary>按学生查看本题得分（${q.students.length} 人）</summary><div class="student-links" style="margin-top:8px">${q.students.map(s=>`<a data-nav href="/submissions/${s.submission_id}?question=${q.question_id}">${escapeHTML(s.student_code)} ${escapeHTML(s.student_name)} · ${scores(s)}</a>`).join('')}</div></details>`:'';
      const finalStats=q.avg_final_score!=null?`<div class="grade-kpi"><span>教师最终均分</span><strong>${numberText(q.avg_final_score)} / ${numberText(q.points)}</strong></div>`:'';
      const aiStats=q.scored_count?`<div class="grade-kpi"><span>AI 参考均分</span><strong>${numberText(q.avg_ai_score)} / ${numberText(q.points)}</strong></div><div class="grade-kpi"><span>AI 建议最高 / 最低</span><strong>${numberText(q.max_ai_score)} / ${numberText(q.min_ai_score)}</strong></div>${compStrip}`:'';
      const content=q.confirmed_count||q.scored_count
        ?`<div class="summary-strip" style="margin:0 0 14px">${finalStats}${aiStats}</div>${q.scored_count?summaryWarn+bandBlocks+covHtml+errHtml:''}${stuHtml}`
        :'<p class="muted">本题尚无教师确认成绩或 AI 建议。可在「成绩」页查看作答并手动评分。</p>';
      return `<section class="card analysis-question"><div class="card-header"><h2>第 ${q.number} 题 · ${escapeHTML(kindNames[q.kind]||(q.kind==='translation'?'中译英':q.kind))}（满分 ${numberText(q.points)} 分）</h2><span>已出 AI 建议 ${q.scored_count} 人 · 教师已确认 ${q.confirmed_count} 人</span></div><div class="card-content">${content}</div></section>`;
    }).join('');
    return `<h2>写作 / 概要 / 中译英学情讲评</h2><p class="muted">统计数据包含已生成的 AI 建议分（参考）与教师确认分，帮助快速定位全班共性扣分点与薄弱要点。</p>${qCards}`;
  }
  async function render(id){
    const version=state.routeVersion;const data=await api(`/api/assignments/${id}/analysis`);if(version!==state.routeVersion)return;
    report=data;selections={};expanded={};const p=new URLSearchParams(location.search),view=p.get('view')==='students'?'students':'class',selected=p.get('student')||'',counts=data.counts;
    const hasWriting=Boolean(data.writing_analysis?.questions?.length);
    const hasDictation=(data.questions||[]).some(q=>q.scoring_mode!=='translation'&&!['essay','summary','summary_cloze'].includes(q.kind));
    const batchPdfBtn=hasWriting&&data.writing_analysis.total_scored_units>0&&typeof Scoring!=='undefined'&&Scoring.openBatchStudentReports
      ?`<button class="btn primary" type="button" data-analysis-batch-pdf="${id}">全班学生版 PDF（${data.writing_analysis.total_scored_units} 份）</button>`:'';
    $('#main').innerHTML=Workspace.header(data.assignment,'analysis')+`<div class="analysis-page"><div class="analysis-tools"><div class="button-row"><a class="btn ${view==='class'?'primary':''}" ${view==='class'?'aria-current="page"':''} data-nav href="${escapeHTML(Workspace.analysisHref(id))}">全班讲评</a><a class="btn ${view==='students'?'primary':''}" ${view==='students'?'aria-current="page"':''} data-nav href="${escapeHTML(Workspace.analysisHref(id,'students'))}">按学生订正</a></div><div class="button-row">${batchPdfBtn}<button class="btn" data-analysis-print>打印${view==='students'?'订正单':'讲评报告'}</button><a class="btn" id="analysis-download" href="/assignments/${id}/analysis/download?view=${view}${selected?'&student='+encodeURIComponent(selected):''}">下载${view==='students'?'订正单':'讲评报告'}</a></div></div><div class="card card-content summary-strip"><span>已计分 <strong>${counts.final} / ${counts.expected}</strong> 人</span>${hasWriting?`<span>AI 建议 <strong>${data.writing_analysis.total_scored_units}</strong> 题次</span>`:''}<span>明确错题 <strong>${counts.wrong_answers}</strong> 人次</span><span>待核对 <strong>${counts.pending_questions}</strong> 题</span></div>${view==='class'?(hasWriting?writingAnalysisHTML(data.writing_analysis):'')+(hasDictation||!hasWriting?'<p class="muted">不确定题不混入明确错题；点击常见作答可查看提交该答案的学生。</p><h2>优先讲评</h2>'+questions():''):students(selected)}</div>`;
  }
  document.addEventListener('click',async e=>{
    const pdfBtn=e.target.closest('[data-analysis-batch-pdf]');
    if(pdfBtn&&location.pathname.endsWith('/analysis')){
      const aid=Number(pdfBtn.dataset.analysisBatchPdf);
      await busyAction(pdfBtn,async()=>{const ov=await api(`/api/assignments/${aid}/scoring`);await Scoring.openBatchStudentReports(ov);});
      return;
    }
    const b=e.target.closest('[data-answer-filter],[data-answer-more],[data-analysis-print]');if(!b||!location.pathname.endsWith('/analysis'))return;
    if(b.hasAttribute('data-analysis-print'))return print();
    const id=Number(b.closest('[data-analysis-question]').dataset.analysisQuestion),q=report.questions.find(q=>q.id===id);
    if(b.hasAttribute('data-answer-more')){expanded[id]=!expanded[id];if(!expanded[id]&&q.common_answers.findIndex(g=>same(fingerprint(g),selections[id]))>=5)delete selections[id];}
    else{const g=q.common_answers.find(g=>String(g.id)===b.dataset.answerFilter);if(g)selections[id]=fingerprint(g);else delete selections[id];}
    apply(id);Nav.capture();
  });
  document.addEventListener('change',e=>{if(e.target.id==='analysis-student'){const p=new URLSearchParams(location.search);e.target.value?p.set('student',e.target.value):p.delete('student');navigate(location.pathname+'?'+p);}});
  return {render,capture,restore};
})();
