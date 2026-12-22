'use strict';
const Scoring = (() => {
  const labels={translation:'中译英',summary_cloze:'概要填空',summary:'概要写作',essay:'作文'};
  const dimLabels={content:'内容',language:'语言',organization:'组织结构',expression:'表达',semantic:'语义准确',completeness:'要点完整',grammar:'语法规范'};
  const states={pending:'待批改',requesting:'批改中',succeeded:'待教师确认',failed:'批改失败',unknown:'请求结果未知，请先核对费用',needs_review:'待教师核查',confirmed:'已确认',stale:'作答已改·需重批',skipped:'已批改'};
  const policyLabels={standard:'常规模拟（超 1–5 词扣 0.5 分，超 6 词及以上扣 1 分）',lenient:'宽松练习（超词仅提醒，不扣分）',strict:'严苛考场（超 1–10 词扣 1 分，超 11 词及以上扣 2 分）'};
  const busy=new Set(),intents=new Map(),selectedKeys=new Set();
  let overview=null,timer=null,currentAid=null,filters={q:'',status:'all',question:''};
  const enabled=()=>document.querySelector('meta[name=scoring-v2]')?.content==='enabled';
  const key=()=>crypto.randomUUID();
  const money=n=>n==null?'—':String(n/100);
  const button=(action,label,id='',disabled=false)=>'<button type="button" class="btn small" data-score-action="'+action+'" data-id="'+id+'" '+(disabled?'disabled':'')+'>'+label+'</button>';
  const bandNames={b1:'一档',b2:'二档',b3:'三档',b4:'四档',b5:'五档',A:'A档',B:'B档',C:'C档',D:'D档',E:'E档',F:'F档'};
  function bindClassroomStandard(qid,wordPolicy=''){
    const body={};
    if(wordPolicy)body.word_policy=wordPolicy;
    return api('/api/questions/'+qid+'/scoring-standard/classroom',{method:'POST',body});
  }
  function buildStudentReportItem(q,sub,studentMeta=null){
    const kind=q.scoring_mode==='translation'?'translation':(q.kind||'essay');
    const iden=studentMeta||sub?.identity||{};
    const r=q.ai_result?.result||q.ai_result||{};
    const text=q.transcript??q.student_answer??'';
    return {
      question:{
        kind,
        scoring_mode:q.scoring_mode||(kind==='translation'?'translation':'strict'),
        points:q.points,
        source_text:q.source_text||'',
        context:q.context||q.writing_config?.requirements||'',
        answer:q.answer||q.reference_answer||'',
        writing_config:q.writing_config||{},
      },
      transcript:text,
      projection:q.score_v2||{},
      binding:{standard:{definition:{source_metadata:{source_version:r.prompt_version||''}}}},
      native:{ai_result:r},
      feedback:r.feedback||'',
      errors:r.errors||[],
      component_reviews:r.component_reviews||{},
      priority_action:(r.next_steps||[])[0]||'',
      student_label:[iden.class_name,iden.student_code,iden.name].filter(Boolean).join(' · '),
    };
  }
  function openClassroomStudentReport(q,sub,studentMeta=null){
    if(typeof Practice==='undefined'||!Practice.openStudentReport){toast('学生版 PDF 报告组件未加载。',true);return;}
    Practice.openStudentReport(buildStudentReportItem(q,sub,studentMeta));
  }
  async function openBatchStudentReports(data){
    if(typeof Practice==='undefined'||!Practice.openBatchStudentReport){toast('批量学生版 PDF 组件未加载。',true);return;}
    const pairs=[];
    for(const s of data.students||[]){
      if(s.exempt||!s.submission_id)continue;
      for(const q of s.questions||[]){
        if(q.score_v2?.suggested_score_cents!=null)pairs.push({s,q});
      }
    }
    if(!pairs.length){toast('当前暂无已生成 AI 建议分的学生答卷。',true);return;}
    const items=[];
    for(const {s,q} of pairs){
      const {q:nq,sub}=await nativeQuestion(s.submission_id,q.question_id);
      items.push(buildStudentReportItem(nq,sub,{class_name:data.class_name,student_code:s.student_code,name:s.name}));
    }
    Practice.openBatchStudentReport(items,`${data.class_name} · ${data.task_name}`);
  }
  function openSubmissionFeedback(sid,qid,info={}){
    let dlg=document.getElementById('classroom-feedback-dialog');
    if(!dlg){
      dlg=document.createElement('dialog');dlg.id='classroom-feedback-dialog';dlg.className='practice-feedback-dialog';
      dlg.innerHTML=`<div class="practice-feedback-head"><strong>反馈本题批改问题（作业管理）</strong><button type="button" class="btn small" data-cfb-close>关闭</button></div><form class="practice-feedback-body" id="classroom-feedback-form"><div class="practice-feedback-context" id="classroom-fb-context"></div><label class="field">问题类型<select name="category"><option value="score_bias">评分偏高 / 偏低</option><option value="missing_or_copy">要点遗漏或抄写误判</option><option value="ocr_error">OCR 识别问题</option><option value="ui_or_feature">界面或功能建议</option><option value="other">其他问题</option></select></label><label class="field">您认为的合理分数（选填）<input name="teacher_score" type="number" min="0" step="0.5" placeholder="留空则沿用已确认的教师分"></label><label class="field">具体说明（必填）<textarea name="message" rows="4" maxlength="2000" required placeholder="例如：这名学生的概要第 3 句已经转述到位，AI 内容分偏低 0.5 分。"></textarea></label><div class="button-row"><button type="submit" class="btn primary small">提交反馈（自动附带答卷上下文）</button><span id="classroom-fb-status" class="tiny muted" role="status"></span></div></form>`;
      document.body.append(dlg);
      dlg.addEventListener('click',e=>{if(e.target.closest('[data-cfb-close]')||e.target===dlg)dlg.close();});
      dlg.querySelector('#classroom-feedback-form').addEventListener('submit',async e=>{
        e.preventDefault();
        const f=e.target,st=dlg.querySelector('#classroom-fb-status'),btn=f.querySelector('[type=submit]');
        const body={category:f.elements.category.value,message:f.elements.message.value.trim()};
        if(f.elements.teacher_score.value.trim()!=='')body.teacher_score=Number(f.elements.teacher_score.value);
        btn.disabled=true;st.textContent='正在提交…';
        try{
          await api(`/api/submissions/${dlg.dataset.sid}/reviews/${dlg.dataset.qid}/feedback`,{method:'POST',body});
          st.textContent='已保存，管理员端收件箱可立即查看本题完整答卷上下文。';
          f.elements.message.value='';
          toast('反馈已提交并自动绑定本题答卷上下文。');
          setTimeout(()=>dlg.close(),500);
        }catch(err){st.textContent=err.message;}
        finally{btn.disabled=false;}
      });
    }
    dlg.dataset.sid=String(sid);dlg.dataset.qid=String(qid);
    dlg.querySelector('#classroom-fb-context').textContent=`将自动附带：答卷 #${sid} · 第 ${info.number??'—'} 题 · ${labels[info.kind]||info.kind||'写作/翻译'}${info.student?' · '+info.student:''}${info.ai_score_cents!=null?' · AI 建议 '+money(info.ai_score_cents)+'/'+(info.points??'—')+'分':''}`;
    const scoreInput=dlg.querySelector('[name="teacher_score"]');
    if(info.points!=null)scoreInput.max=String(info.points);
    scoreInput.value=info.teacher_score_cents!=null?String(info.teacher_score_cents/100):'';
    dlg.querySelector('#classroom-fb-status').textContent='';
    if(typeof dlg.showModal==='function'){if(!dlg.open)dlg.showModal();}
    else dlg.setAttribute('open','');
  }
  function questionTools(q){
    if(!enabled())return '';
    const id=q.question_id??q.id;
    const p=q.score_v2||{};
    const kind=q.scoring_mode==='translation'?'translation':q.kind;
    const canQuick=['essay','summary'].includes(kind);
    return '<div class="button-row" style="margin-bottom:8px">'+(canQuick&&!p.scoring_standard_id?'<button type="button" class="btn small primary" data-score-action="quick-classroom" data-id="'+id+'">启用智能评分</button>':'')+button('standard',kind==='translation'?'查看和确认翻译细则':'查看评分规则',id)+(q.kind==='summary_cloze'?button('slots','逐空录入与核对',id):'')+button('history-detail','评分记录',id)+'</div>';
  }
  function slotHTML(result){
    if(!result?.slot_results?.length)return '';
    return '<div class="table-wrap"><table><thead><tr><th>空位</th><th>学生答案</th><th>建议分 / 满分</th><th>评判说明</th></tr></thead><tbody>'+result.slot_results.map((s,i)=>'<tr><td>第 '+(i+1)+' 空</td><td>'+escapeHTML(s.student_answer||'（空白）')+'</td><td>'+money(s.suggested_score_cents)+' / '+money(s.total_score_cents)+'</td><td>'+escapeHTML(s.explanation||s.verdict||'')+'</td></tr>').join('')+'</tbody></table></div>';
  }
  function evidenceHTML(item){
    const p=item.score_v2,r=item.native?.ai_result||{},text=item.native?.transcript??item.native?.student_answer??'';
    const compLine=Object.entries(p?.component_scores_cents||{}).map(([k,v])=>escapeHTML(dimLabels[k]||k)+' '+money(v)+' 分').join(' · ');
    const errs=(r.errors||[]).map(e=>'<li>'+(e.quote??e.student_segment?'<strong>'+escapeHTML(e.quote??e.student_segment)+'</strong>':'')+(e.suggestion??e.suggested_correction?' → '+escapeHTML(e.suggestion??e.suggested_correction):'')+(e.explanation?'<p class="tiny muted">'+escapeHTML(e.explanation)+'</p>':'')+'</li>').join('');
    const details=[...(r.point_notes||[]),...(r.polish||[]).map(t=>'润色（不扣分） '+t),...(r.uncertainty||[])].map(t=>'<p>'+escapeHTML(t)+'</p>').join('');
    const breakdown=(r.unit_judgments||[]).map(u=>{const row=r.criteria_results?.find(c=>c.criterion_id===u.id);return '<p>'+escapeHTML(u.quote||'待核')+' · '+money(row?.awarded_points_cents)+' 分 · '+escapeHTML(u.reason)+'</p>';}).join('');
    return (item.native?.confirmed_blank?'<p>教师已核实空白，请人工确认成绩。</p>':'')+(r.capped_suggestion_cents!=null?'<p>封顶后供核对 '+money(r.capped_suggestion_cents)+' 分</p>':'')+(item.state==='needs_review'&&r.review_reason?'<p class="tiny">'+escapeHTML(r.review_reason)+'</p>':'')+'<details><summary>查看作答与批改评语</summary><div class="question-context">'+escapeHTML(text||'（暂无作答文字）')+'</div>'+(compLine?'<p><strong>分项得分：</strong>'+compLine+'</p>':'')+(r.feedback?'<p>'+escapeHTML(r.feedback)+'</p>':'')+(errs?'<ul>'+errs+'</ul>':'')+breakdown+details+slotHTML(r)+'</details>';
  }
  const answerText=q=>String(q.native?.student_answer||q.native?.transcript||'').trim().replace(/\s+/g,' ');
  function nearbyAnswer(text,anchor){
    if(text===anchor)return true;
    const a=text.split(' '),b=anchor.split(' ');
    if(Math.min(a.length,b.length)<4||Math.abs(a.length-b.length)>1)return false;
    let i=0;
    while(i<a.length&&i<b.length&&a[i]===b[i])i++;
    return a.slice(i+Number(a.length>=b.length)).join(' ')===b.slice(i+Number(b.length>=a.length)).join(' ');
  }
  function matchesRow(s,q){
    if(filters.near&&(q.question_id!==filters.near.qid||!nearbyAnswer(answerText(q),filters.near.text)))return false;
    const query=filters.q.trim().toLowerCase();
    if(query&&!`${s.student_code||''} ${s.name||''}`.toLowerCase().includes(query))return false;
    if(filters.question&&String(q.question_id)!==filters.question)return false;
    if(filters.status==='pending_confirm')return q.score_v2?.suggested_score_cents!=null&&q.state==='succeeded'&&!q.disposition&&!q.native?.ai_result?.needs_teacher_review;
    if(filters.status==='confirmed')return q.state==='confirmed';
    if(filters.status==='not_submitted')return !s.submission_id;
    if(filters.status==='issues')return q.state!=='confirmed'&&(q.disposition||q.native?.ai_result?.needs_teacher_review||['failed','unknown','needs_review','stale'].includes(q.state));
    return true;
  }
  function overviewHTML(data){
    const job=data.jobs?.[0],locked=data.assignment.archived;
    const pendingRules=(data.questions||[]).filter(q=>q.kind==='translation'&&!q.scoring_standard_id);
    const unbound=(data.questions||[]).filter(q=>!q.scoring_standard_id&&['essay','summary'].includes(q.kind));
    const hasUnboundSummary=unbound.some(q=>q.kind==='summary');
    const translationButtons=(pendingRules.length?'<p class="notice"><strong>请先确认 '+pendingRules.length+' 道翻译题的评分细则。</strong> 可先保存作答，确认前不发送翻译答案批改。AI 仅提供建议，异常须逐题复核。</p>':'')+(data.questions||[]).filter(q=>q.kind==='translation'&&!locked).map(q=>button('standard','第 '+q.number+' 题 · '+(q.scoring_standard_id?'查看细则':'待确认细则'),q.question_id)).join('');
    const quickBindBanner=unbound.length&&!locked&&!pendingRules.length?`<div class="notice" style="margin-bottom:10px"><strong>有 ${unbound.length} 道题尚未启用评分方案</strong>：一键启用默认评分方案（作文三维定档 / 上海概要 A–F 六档）并开始全班批量批改。${hasUnboundSummary?'<label class="inline-check" style="margin-left:8px">概要超词规则 <select id="batch-summary-word-policy"><option value="standard" selected>常规模拟（超1-5词扣0.5，超6词扣1）</option><option value="lenient">宽松练习（仅提醒不扣分）</option><option value="strict">严苛考场（超1-10词扣1，超11词扣2）</option></select></label>':''} <button type="button" class="btn small primary" data-score-action="bind-and-batch">一键启用并全班批改</button></div>`:'';
    const allUnits=[];
    for(const s of data.students||[]){
      if(s.exempt)continue;
      for(const q of s.questions||[])allUnits.push({s,q,key:s.submission_id?`${s.submission_id}:${q.question_id}`:''});
    }
    const adoptableKeys=new Set(allUnits.filter(u=>u.key&&u.q.score_v2?.suggested_score_cents!=null&&u.q.state==='succeeded'&&!u.q.native?.ai_result?.needs_teacher_review&&!u.q.disposition&&!locked).map(u=>u.key));

    const scoredCount=allUnits.filter(u=>u.q.score_v2?.suggested_score_cents!=null).length;
    const visibleRows=allUnits.filter(u=>matchesRow(u.s,u.q));
    const visibleAdoptable=visibleRows.filter(u=>adoptableKeys.has(u.key));
    const visibleKeys=new Set(visibleAdoptable.map(u=>u.key));
    for(const k of selectedKeys)if(!visibleKeys.has(k))selectedKeys.delete(k);
    const issue=u=>u.q.state!=='confirmed'&&(['failed','unknown','needs_review','stale'].includes(u.q.state)||Boolean(u.q.disposition||u.q.native?.ai_result?.needs_teacher_review));
    const errorNames={grammar:'语法',syntax:'句法',vocabulary:'用词',spelling:'拼写',semantic:'语义',punctuation:'标点',collocation:'搭配',word_order:'语序',omission:'漏译'};
    const errorGroup=u=>{const e=u.q.native?.ai_result?.errors?.[0];return e?.affected_criterion==='keyword'?'指定词':errorNames[e?.error_type]||e?.error_type||'无错误分类';};
    const group=u=>filters.view==='error'?errorGroup(u):filters.view==='question'?'第 '+u.q.number+' 题':'';
    const answerKey=u=>answerText(u.q);
    const answerGroup=u=>u.q.question_id+'|'+answerKey(u);
    const repeats=new Map();
    for(const u of visibleRows)if(answerKey(u))repeats.set(answerGroup(u),(repeats.get(answerGroup(u))||0)+1);
    visibleRows.sort((a,b)=>Number(issue(b))-Number(issue(a))||group(a).localeCompare(group(b),'zh',{numeric:true})||(filters.view==='question'?answerKey(a).localeCompare(answerKey(b)):0));
    const allChecked=visibleAdoptable.length>0&&visibleAdoptable.every(u=>selectedKeys.has(u.key));
    const unsubmitted=allUnits.filter(u=>!u.s.submission_id).length;
    const statusCounts=Object.entries(data.counts||{}).filter(([k])=>k!=='total')
      .map(([k,v])=>[states[k]||k,k==='pending'?v-unsubmitted:v]);
    if(unsubmitted)statusCounts.unshift(['未交',unsubmitted]);
    const viewControl='<label class="field">复核视图<select data-score-filter="view">'+Object.entries({student:'按学生',question:'按题目',error:'按首个错误类型'}).map(([k,v])=>'<option value="'+k+'" '+(filters.view===k?'selected':'')+'>'+v+'</option>').join('')+'</select></label>';
    const filterBar=`<div class="recognition-toolbar" style="margin:10px 0">${viewControl}<label class="field recognition-search">搜索学生<input type="search" data-score-filter="q" value="${escapeHTML(filters.q)}" placeholder="姓名或学号"></label><label class="field">筛选状态<select data-score-filter="status"><option value="all" ${filters.status==='all'?'selected':''}>全部（${allUnits.length}）</option><option value="pending_confirm" ${filters.status==='pending_confirm'?'selected':''}>待确认 AI 建议（${adoptableKeys.size}）</option><option value="confirmed" ${filters.status==='confirmed'?'selected':''}>教师已确认</option><option value="not_submitted" ${filters.status==='not_submitted'?'selected':''}>尚未录入</option><option value="issues" ${filters.status==='issues'?'selected':''}>失败或待核查</option></select></label>${(data.questions||[]).length>1?`<label class="field">题号<select data-score-filter="question"><option value="">全部题目</option>${data.questions.map(q=>`<option value="${q.question_id}" ${filters.question===String(q.question_id)?'selected':''}>第 ${q.number} 题 · ${escapeHTML(labels[q.kind]||q.kind)}</option>`).join('')}</select></label>`:''}</div>`;
    const groupHint=filters.near?'<p class="notice">第 '+escapeHTML(String(filters.near.number))+' 题 · 对照「'+escapeHTML(filters.near.text)+'」。仅显示当前筛选范围内相同或相差一个词的作答（至少四词才比较差异）。请核对否定、时态等差异，每份仍使用各自的建议分。 '+button('leave-group','退出分组')+'</p>':'';
    const rowsHtml=visibleRows.length?visibleRows.map(({s,q,key:rowKey})=>{
      const selectable=adoptableKeys.has(rowKey),canAdopt=selectable,hasScore=q.score_v2?.suggested_score_cents!=null;
      const ai=q.native?.ai_result, adoptedRun=q.native?.teacher_confirmation?.source_ai_run_id;
      const adoptedScore=q.state==='confirmed'&&adoptedRun!=null&&ai?.ai_run_id===adoptedRun&&Number.isFinite(ai.suggested_score)
        ?Math.round(ai.suggested_score*100):null;
      const aiLabel=adoptedScore==null?'AI':'已采纳 AI 建议';
      const aiScore=adoptedScore??q.score_v2?.suggested_score_cents;
      const same=repeats.get(answerGroup({q}))||0;
      const sameBadge=(same>1?'<span class="badge blue">同题相同作答 '+same+' 份</span>':'')+
        (q.kind==='translation'&&rowKey&&answerText(q)&&!filters.near?button('near','查看相似作答',rowKey):'');
      const srcBadge=q.transcript_source==='photo_ocr'?' <span class="badge blue" title="来自手写照片多模态识图，复核采纳时建议对照原图">照片识图</span>':'';
      const photoLink=q.photo_page_id?`<a class="btn small" href="/api/pages/${q.photo_page_id}/image" target="_blank" rel="noopener">查看原图</a>`:'';
      const moreMenu=s.submission_id?`<details class="action-menu"><summary class="btn small">更多</summary><div class="action-menu-content">${photoLink}${q.kind==='translation'?'':button('manual','教师改判',rowKey,locked||q.state==='confirmed')}${button('grade','重新评分 / 处理异常',rowKey,locked||q.state==='confirmed')}${button('feedback','反馈问题',rowKey)}${q.disposition?button('ready','返回正常复核',rowKey,locked):button('defer','暂缓处理',rowKey,locked||q.state==='confirmed')}${button('detail','标记详细批改',rowKey,locked||q.state==='confirmed')}</div></details>`:'';
      return `<tr><td>${selectable?`<input type="checkbox" data-score-select="${rowKey}" aria-label="选择 ${escapeHTML(s.name)} 第 ${q.number} 题" ${selectedKeys.has(rowKey)?'checked':''}>`:''}</td><td>${filters.view==='error'?badge(escapeHTML(group({q})),'blue'):''}<strong>${escapeHTML(s.student_code)} ${escapeHTML(s.name)}</strong>${srcBadge}<p class="tiny muted">第 ${q.number} 题 · ${labels[q.kind]}</p>${q.kind==='translation'&&s.submission_id&&q.state!=='confirmed'?button('manual','改总分',rowKey,locked):''}</td><td>${badge(!s.submission_id?'未交':states[q.state]||q.state,q.state==='confirmed'?'green':hasScore?'blue':q.state==='failed'?'red':'amber')}<p>${aiLabel} <strong>${money(aiScore)}</strong> / 最终 <strong>${money(q.score_v2?.teacher_final_score_cents)}</strong></p>${q.disposition?`<span class="tiny muted">${q.disposition==='deferred'?'暂缓处理':'需要详细批改'}</span>`:''}</td><td>${sameBadge}${evidenceHTML(q)}</td><td><div class="button-row">${s.submission_id?`<a class="btn small" data-nav href="/submissions/${s.submission_id}?question=${q.question_id}">打开详卷</a>${canAdopt?`<button type="button" class="btn small primary" data-score-action="adopt" data-id="${rowKey}">采纳建议</button>`:''}${hasScore?button('student-pdf','学生版 PDF',rowKey):''}${moreMenu}`:`<button type="button" class="btn small primary" data-score-action="enter-text" data-id="${s.id}" ${locked?'disabled':''}>录入并核对文字</button><a class="btn small" data-nav href="/assignments/${data.assignment.id}?tab=upload&student=${s.id}">上传照片</a>`}</div>${s.submission_id&&q.kind!=='translation'&&canAdopt?`<label class="inline-check tiny muted" style="margin-top:4px"><input type="checkbox" data-confirm-feedback="${rowKey}">核对批注并用于讲评</label>`:''}</td></tr>`;
    }).join(''):'<tr><td colspan="5" class="muted">没有符合筛选条件的学生记录。</td></tr>';
    const photoCount=new Set(allUnits.filter(u=>u.q.needs_photo_ocr).map(u=>u.s.submission_id)).size;
    const photoOcrBtn=(data.photo_ocr_pending_count>0&&!locked&&!pendingRules.length)?`<button type="button" class="btn small soft" data-score-action="transcribe-photos">批量识图转写照片（${photoCount} 份，${data.photo_ocr_pending_count} 题）</button>`:'';
    return '<div class="card-header"><div><h2>全班批量批改与复核</h2><p>'+escapeHTML(data.class_name)+' · '+escapeHTML(data.task_name)+' · '+data.student_count+' 名学生</p></div><div class="button-row">'+(locked?'':'<button type="button" class="btn small soft" data-score-action="bulk-text-import">批量导入文字作答</button>')+(scoredCount?`<button type="button" class="btn small" data-score-action="batch-student-pdf">全班学生版 PDF（${scoredCount} 份）</button>`:'')+button('refresh','刷新')+'</div></div><div class="card-content">'+translationButtons+quickBindBanner+'<p>'+statusCounts.filter(([,v])=>v>0).map(([label,v])=>label+' '+v+' 题').join(' · ')+'</p><div class="button-row"><button type="button" class="btn small primary" data-score-action="batch" '+(locked||pendingRules.length?'disabled':'')+'>一键批量 AI 批改</button>'+photoOcrBtn+(data.counts?.failed?button('retry-failed','重试失败项','',locked):'')+(adoptableKeys.size?`<button type="button" class="btn small primary" data-score-action="batch-adopt" ${selectedKeys.size===0||locked?'disabled':''}>采纳已勾选成绩（${selectedKeys.size}）</button>`:'')+(job&&['interrupted','failed'].includes(job.state)?button('resume','继续未完成项',job.id,locked):'')+'</div><p class="tiny muted" style="margin:8px 0">AI 建议分须经教师核对后逐份或勾选批量采纳，未确认成绩不计入总分统计。</p><p role="status" aria-live="polite">'+(job?'批改进度：'+job.completed+' / '+job.total+' · '+escapeHTML(({queued:'排队中',running:'正在批改',done:'已完成',interrupted:'已暂停',failed:'部分失败'})[job.state]||'处理中'):'')+'</p>'+filterBar+groupHint+'<div class="table-wrap"><p class="tiny muted">显示 '+visibleRows.length+' / '+allUnits.length+' 条记录</p><table><thead><tr><th style="width:32px"><input type="checkbox" data-score-select-all aria-label="全选当前可采纳项" '+(allChecked?'checked':'')+(visibleAdoptable.length?'':' disabled')+'></th><th>学生 / 题目</th><th>状态与分数</th><th>作答与评语</th><th>操作</th></tr></thead><tbody>'+rowsHtml+'</tbody></table></div><details><summary>已确认的班级讲评要点</summary><p>'+escapeHTML(data.feedback?.note||'')+'</p><p>'+Object.entries(data.feedback?.frequent_errors||{}).map(([k,v])=>escapeHTML(k)+' '+v).join(' · ')+'</p>'+(data.feedback?.evaluations||[]).map(e=>'<p>第 '+e.question_id+' 题 · '+escapeHTML(e.feedback)+'</p>').join('')+'</details></div>';
  }
  async function mountAssignment(data,background=false){
    if(!enabled())return;
    const version=state.routeVersion,result=await api('/api/assignments/'+data.id+'/scoring');
    if(version!==state.routeVersion||!result.questions.length)return;
    if(currentAid!==data.id){currentAid=data.id;selectedKeys.clear();filters={q:'',status:'all',question:''};}
    const activeJob=result.jobs.some(j=>['queued','running'].includes(j.state));
    const schedule=(keep=activeJob)=>{
      clearTimeout(timer);
      if(keep)timer=setTimeout(()=>{
        if(location.pathname==='/assignments/'+data.id)mountAssignment(data,true).catch(e=>toast(e.message,true));
      },1800);
    };
    let host=document.querySelector('#scoring-overview');
    // Keep the visible rows and their expected revisions together during review.
    if(background&&host?.querySelector('details[open],[data-score-select]:checked,[data-confirm-feedback]:checked')){
      const pendingSync=JSON.stringify(result.counts)!==JSON.stringify(overview?.counts)||JSON.stringify(result.jobs)!==JSON.stringify(overview?.jobs);
      schedule(activeJob||pendingSync);
      return;
    }
    overview=result;
    if(!host){host=document.createElement('section');host.id='scoring-overview';host.className='card';document.querySelector('#assignment-students')?.before(host);}
    // Closing an import dialog restores focus to its button. Only defer for active edits.
    const editing=host.querySelector('[data-score-filter]:focus')||document.querySelector('[data-score-dialog][open]');
    if(!editing)host.innerHTML=overviewHTML(result);
    schedule(activeJob);
    if(!activeJob&&editing)editing.addEventListener(editing.matches('dialog')?'close':'blur',()=>{
      if(version===state.routeVersion&&overview===result&&!host.querySelector('details[open]'))rerenderOverview();
    },{once:true});
  }
  async function mountTask(task){
    if(!enabled())return;
    const questions=task.questions.filter(q=>q.scoring_mode==='translation'||['essay','summary','summary_cloze'].includes(q.kind));
    if(!questions.length)return;
    let host=document.querySelector('#scoring-standards');
    if(!host){host=document.createElement('section');host.id='scoring-standards';host.className='card';document.querySelector('#task-class-panel')?.after(host);}
    host.innerHTML='<div class="card-header"><div><h2>评分方案</h2><p>作文和概要可启用默认规则。中译英请逐题查看、修改并确认，异常作答须单独复核。</p></div></div><div class="card-content">'+questions.map(q=>{
      const qid=q.id??q.question_id,kind=q.scoring_mode==='translation'?'translation':q.kind;
      const bound=Boolean(q.scoring_standard_id);
      const canQuick=['essay','summary'].includes(kind);
      const policySel=kind==='summary'?' <select data-task-word-policy="'+qid+'"><option value="standard" selected>常规模拟（超1-5词扣0.5，超6词扣1）</option><option value="lenient">宽松练习（仅提醒不扣分）</option><option value="strict">严苛考场（超1-10词扣1，超11词扣2）</option></select>':'';
      return '<p>第 '+q.number+' 题 · '+escapeHTML(labels[kind])+'（'+q.points+' 分） '+(bound?'<span class="badge green">已启用评分方案</span> ':'<span class="badge amber">待启用</span> ')+policySel+(canQuick&&(!bound||kind==='summary')?' <button type="button" class="btn small primary" data-score-action="quick-classroom-task" data-id="'+qid+'">'+(bound?'应用超词规则':'启用默认评分方案')+'</button> ':'')+button('standard',kind==='translation'?'查看和确认翻译细则':'查看评分规则',qid)+'</p>';
    }).join('')+'</div>';
  }
  function dialog(title,html){
    const el=document.createElement('dialog');el.dataset.scoreDialog='true';el.setAttribute('aria-label',title);
    el.innerHTML='<form><h3>'+escapeHTML(title)+'</h3>'+html+'<p role="alert"></p>'+button('close','关闭')+'</form>';
    document.body.append(el);el.addEventListener('close',()=>el.remove(),{once:true});
    el.querySelector('[data-score-action=close]').onclick=()=>el.close();el.showModal();return el;
  }

  function pointsEditor(el,qid,binding,def){
    const source=def.policy.source_text,total=def.total_score_cents;
    const current=def.policy.points_rules;
    const keyword=current?.keyword??source.match(/[（(]\s*([A-Za-z-]+)\s*[）)]/)?.[1]??'';
    const step=total%50===0?50:1;
    const init=current||{mode:'practice',step,penalty:step,reserve:Math.min(2*step,total),reverse:Math.floor(total*.4/step)*step,isolated:Math.floor(total*.2/step)*step,instructions:binding.requirements||'',keyword};
    const field=(k,label,v,type='text')=>'<label class="field">'+label+'<input data-point="'+k+'" type="'+type+'" '+(type==='number'?'min="0" step="0.01"':'')+' value="'+escapeHTML(String(v??''))+'"></label>';
    const num=(k,label,v)=>field(k,label,money(v),'number');
    const root=document.createElement('section');
    root.innerHTML='<h4>逐点评分 · '+escapeHTML(source)+'</h4><label class="field">模式<select data-point="mode"><option value="practice">日常练习</option><option value="exam">考试</option></select></label>'+
      '<div class="button-row">'+field('keyword','指定词（选填）',keyword)+Object.entries({step:'评分步长',reserve:'语言分上限',penalty:'每处明确错误扣分',reverse:'核心反译上限',isolated:'孤立词上限'}).map(([k,v])=>num(k,v,init[k])).join('')+'</div>'+
      '<label class="field">原卷细则或补充要求<textarea data-point="instructions" maxlength="4000">'+escapeHTML(init.instructions)+'</textarea></label>'+
      '<p class="tiny muted">考试优先按原卷细则，请核对具体分值。部分分填 0 表示无中间档。轻微问题仅提醒，同根只扣一次。</p>'+
      '<div data-points></div><div class="button-row"><button type="button" class="btn" data-add>添加得分点</button><button type="button" class="btn" data-draft>AI 起草本题细则</button></div>'+
      '<details><summary>个人答案库<span data-library-count></span></summary>'+field('answer','可接受译文','')+field('basis','适用条件与评分依据','')+'<button type="button" class="btn" data-save>存入个人库</button><div data-library></div></details>'+
      '<p data-sum aria-live="polite"></p><button type="button" class="btn primary" data-publish>确认并应用于全班本题</button><p class="tiny muted">修改后旧建议需重新核查，保留已确认成绩。保存不会重新调用模型。</p>';
    el.querySelector('[role=alert]').before(root);
    const get=k=>root.querySelector('[data-point="'+k+'"]'),list=root.querySelector('[data-points]');
    get('mode').value=init.mode;
    const fusion=document.createElement('input');
    fusion.type='checkbox';
    fusion.checked=['translation-points-v3','translation-points-v4','translation-points-v5'].includes(def.source_metadata?.source_version);
    const fusionLabel=document.createElement('label');
    fusionLabel.className='inline-check';
    fusionLabel.append(fusion,' 融合评分（试用） · 先核对整句含义，再按得分点判断。待核试算须手动定分。');
    root.querySelector('[data-points]').before(fusionLabel);
    const read=box=>Object.fromEntries([...box.querySelectorAll('[data-point]')].map(e=>[e.dataset.point,e.type==='number'?Math.round(e.valueAsNumber*100):e.type==='checkbox'?e.checked:e.value.trim()]));
    function settings(){
      const {mode,keyword,instructions,step,reserve,penalty,reverse,isolated}=read(root);
      return {mode,keyword,instructions,step,reserve,penalty,reverse,isolated};
    }
    function sum(){
      const n=[...list.children].reduce((n,row)=>n+read(row).amount,settings().reserve);
      root.querySelector('[data-sum]').textContent='得分点与语言分合计 '+money(n)+' / '+money(total)+' 分';
    }
    function add(p={}){
      const row=document.createElement('div');row.className='button-row';
      row.innerHTML=field('quote','原题片段',p.quote)+field('description','得分条件',p.description)+num('amount','满分',p.amount??0)+num('partial','部分分',p.partial??0)+'<label><input type="checkbox" data-point="isKeyword" '+(p.keyword===true?'checked':'')+'>指定词</label><button class="btn small" type="button">移除</button>';
      row.querySelector('button').onclick=()=>{row.remove();sum();};list.append(row);sum();
    }
    (current?.points||[{quote:source,description:'核心含义与必要信息',amount:total-init.reserve-(keyword?2*step:0),partial:0},...(keyword?[{quote:source,description:'正确使用 '+keyword,amount:2*step,partial:step,keyword:true}]:[])]).forEach(add);
    root.oninput=sum;
    root.querySelector('[data-add]').onclick=()=>add();
    const path='/api/questions/'+qid+'/',alert=el.querySelector('[role=alert]');
    const post=(url,body)=>api(path+url,{method:'POST',body});
    const action=(name,fn)=>{
      const btn=root.querySelector('[data-'+name+']');
      btn.onclick=async()=>{btn.disabled=true;alert.textContent='';try{await fn();}catch(e){alert.textContent=e.message;}finally{btn.disabled=false;}};
    };
    const expected_revision=binding.binding_revision;
    action('draft',async()=>{
      if(!confirm('发送题目、参考译文与要求起草细则，可能计费一次。已有草稿将直接读取。将替换当前编辑的得分点，确认后才应用。'))return;
      const rules=settings();
      const r=await post('points-draft',{rules,expected_revision,confirm_send:true});
      if(JSON.stringify(settings())!==JSON.stringify(rules))throw Error('设置已发生变化，请恢复原设置后读取草稿');
      list.replaceChildren();r.points.forEach(add);
      alert.textContent=[r.reused?'已读取本题历史草稿，没有重新调用。请核对当前要求。':'请核对草稿及分配。',...r.changes].join(' ');
      for(const input of list.querySelectorAll('[data-point=quote]')){input.required=true;input.placeholder='请从中文原题复制';}
    });
    action('publish',async()=>{
      if(!el.querySelector('form').reportValidity())return;
      const points=[...list.children].map(row=>{const {isKeyword,...p}=read(row);return {...p,keyword:isKeyword};});
      const result=await post('scoring-standard/classroom',{expected_revision,fusion:fusion.checked,points_rules:{...settings(),points}});
      el.close();await route();toast('已应用细则，本地重算 '+result.recalculated+' 份，已确认成绩保留');
    });
    function showLibrary(data,word){
      if(get('keyword').value.trim()!==word)return;
      root.querySelector('[data-library-count]').textContent=data.items.length?' · 同题同指定词可参考 '+data.items.length+' 条':'';
      const box=root.querySelector('[data-library]');box.textContent=data.items.length?'同题同指定词的历史译法':'暂无匹配译法';
      for(const item of data.items){
        const line=document.createElement('p'),btn=document.createElement('button');
        line.textContent=item.answer+' · '+item.basis+' ';btn.type='button';btn.className='btn small';btn.textContent='纳入本次草稿';
        const entry='可接受译法：'+item.answer+'。适用条件：'+item.basis;
        btn.onclick=()=>{
          const target=get('instructions');
          if(target.value.split('\n').includes(entry))return;
          const next=[target.value,entry].filter(Boolean).join('\n');
          if(next.length>target.maxLength){alert.textContent='超出补充要求长度，请先精简后再纳入。';return;}
          target.value=next;
        };
        line.append(btn);box.append(line);
      }
    }
    const loadLibrary=async()=>{
      const word=get('keyword').value.trim();
      root.querySelector('[data-library-count]').textContent='';
      root.querySelector('[data-library]').replaceChildren();
      try{showLibrary(await api(path+'personal-translations?keyword='+encodeURIComponent(word)),word);}catch(e){alert.textContent=e.message;}
    };
    get('keyword').onchange=loadLibrary;
    void loadLibrary();
    action('save',async()=>{
      const word=get('keyword').value.trim();
      showLibrary(await post('personal-translations',{answer:get('answer').value,basis:get('basis').value,keyword:word}),word);
    });
  }
  async function manageStandard(qid){
    const binding=await api('/api/questions/'+qid+'/scoring-standard');
    const def=binding.standard?.definition||binding.draft||{};
    const kind=def.question_type||'essay';
    const totalPts=money(def.total_score_cents);
    const dimsLabel=def.policy?.criteria?.some(c=>c.dimension==='completeness'&&c.description==='指定词汇运用')?{...dimLabels,completeness:'指定词运用'}:dimLabels;
    const dims=Object.entries(def.dimensions||{}).map(([k,v])=>`<li><strong>${escapeHTML(dimsLabel[k]||k)}</strong>：${money(v)} 分</li>`).join('');
    const currentPolicy=def.policy?.word_policy||'standard';
    const policyControl=kind==='summary'
      ?`<label class="field">概要超词扣分规则<select data-rule-word-policy><option value="standard" ${currentPolicy==='standard'?'selected':''}>${policyLabels.standard}</option><option value="lenient" ${currentPolicy==='lenient'?'selected':''}>${policyLabels.lenient}</option><option value="strict" ${currentPolicy==='strict'?'selected':''}>${policyLabels.strict}</option></select></label><div class="button-row" style="margin-bottom:10px"><button type="button" class="btn small primary" data-rule-save-policy>应用此超词规则</button></div>`:'';
    const criteria=(def.policy?.criteria||[]).length
      ?`<p><strong>评分要点</strong></p><ul>${def.policy.criteria.map(c=>`<li>${escapeHTML(c.description||'')}（${escapeHTML(dimsLabel[c.dimension]||c.dimension)} · 满分 ${money(c.max_points_cents)} 分）</li>`).join('')}</ul>`:'';
    const summaryNote=kind==='summary'?'<p class="tiny muted">按上海高考概要写作 A–F 六档规则分别评估内容（5 分）与语言（5 分），自动核对核心要点覆盖、词数与照抄改写。</p>'
      :kind==='essay'?'<p class="tiny muted">按内容、语言、组织结构三个维度综合定档评分，并生成逐句修改建议与学生版反馈单。</p>'+(def.policy?.shanghai_essay_caps?'<p>内容和语言合计低于 15 分时，组织最多 3 分。'+(def.policy.word_count_penalty_enabled?'少于 70 词时，总分最多 10 分。':'')+'</p>':'')
      :kind==='translation'?'<p class="tiny muted">按下方评分要点分项评判，支持多种合理译法得分。</p>':'';
    const el=dialog('本题评分规则',`
      <p><strong>题型与满分：</strong>${escapeHTML(labels[kind]||kind)} · 满分 ${totalPts} 分</p>
      ${summaryNote}
      ${dims?`<p><strong>分项分值分配</strong></p><ul>${dims}</ul>`:''}
      ${criteria}
      ${policyControl}
      <p class="tiny muted">所有 AI 评分结果仅作为批改建议，最终成绩以教师确认为准。</p>
    `);
    if(kind==='translation')pointsEditor(el,qid,binding,def);
    const saveBtn=el.querySelector('[data-rule-save-policy]');
    if(saveBtn){
      saveBtn.onclick=async()=>{
        saveBtn.disabled=true;
        try{
          const policy=el.querySelector('[data-rule-word-policy]').value;
          await bindClassroomStandard(qid,policy);
          toast('已更新概要超词扣分规则。');
          el.close();
          if(location.pathname.startsWith('/submissions/'))await refreshDetail();
          else if(overview)await mountAssignment(overview.assignment);
        }catch(e){el.querySelector('[role=alert]').textContent=e.message;}
        finally{saveBtn.disabled=false;}
      };
    }
  }
  async function nativeQuestion(sid,qid){
    const sub=await api('/api/submissions/'+sid),base=sub.reviews.find(q=>q.question_id===qid);
    const engine=base.scoring_mode==='translation'?'translation':'writing',data=await api('/api/submissions/'+sid+'/'+engine);
    return {q:data.questions.find(q=>q.question_id===qid),engine,sub};
  }
  async function editSlots(qid){
    const sid=state.submission.id,{q}=await nativeQuestion(sid,qid),binding=await api('/api/questions/'+qid+'/scoring-standard');
    if(!binding.standard||binding.standard.status!=='published')throw new Error('请先审核发布并绑定逐空标准。');
    const policy=binding.standard.definition.policy,answers=q.score_v2_input?.slot_answers||{};
    const el=dialog('逐空录入与核对','<p class="question-context">'+escapeHTML(policy.template)+'</p><p>逐空照录原答案，空白留空；不确定位置请先核对，不自动猜测。</p><label class="field">完整原文<textarea data-slot-transcript rows="4">'+escapeHTML(q.transcript||'')+'</textarea></label>'+policy.slots.map(s=>'<label class="field">空 '+(s.position+1)+' · '+escapeHTML(s.slot_id)+'<textarea data-slot-id="'+escapeHTML(s.slot_id)+'" rows="2">'+escapeHTML(answers[s.slot_id]||'')+'</textarea></label>').join('')+'<label class="inline-check"><input type="checkbox" data-slot-verified>我已核对空位与答案对应关系</label><button class="btn primary" type="submit">保存核对结果</button>');
    el.querySelector('form').onsubmit=async event=>{
      event.preventDefault();const submit=el.querySelector('[type=submit]');if(submit.disabled)return;submit.disabled=true;
      try{
        if(!el.querySelector('[data-slot-verified]').checked)throw new Error('请先核对每个空位。');
        const slot_answers=Object.fromEntries(Array.from(el.querySelectorAll('[data-slot-id]')).map(i=>[i.dataset.slotId,i.value]));
        await api('/api/submissions/'+sid+'/reviews/'+qid+'/writing-confirm',{method:'POST',body:{action:'transcript',expected_revision:q.revision,transcript:el.querySelector('[data-slot-transcript]').value,slot_answers,template_revision:binding.template_revision,slots_verified:true}});
        el.close();await refreshDetail();
      }catch(e){el.querySelector('[role=alert]').textContent=e.message;}finally{submit.disabled=false;}
    };
  }
  async function enqueue(scope,payload){
    const signature=JSON.stringify({scope,payload}),intent=intents.get(signature)||key();intents.set(signature,intent);
    const response=await api(scope+'/scoring-jobs',{method:'POST',body:{...payload,request_key:intent}});
    intents.delete(signature);return response;
  }
  async function grade(sid,qid,current){
    const {q}=await nativeQuestion(sid,qid),p=q.score_v2,kind=q.scoring_mode==='translation'?'translation':q.kind;
    if(!p?.scoring_standard_id&&kind==='translation')return manageStandard(qid);
    if(!p?.scoring_standard_id&&['essay','summary'].includes(kind)){
      await bindClassroomStandard(qid,kind==='summary'?'standard':'');
    }
    const body={mode:p?.execution_state==='failed'?'retry_failed':'regrade_unconfirmed',question_ids:[qid]};
    if(p?.execution_state==='unknown'||p?.execution_state==='requesting'){
      if(!confirm('上次模型请求结果未知，重试可能重复计费。请先核对历史；确定逐题重新调用吗？'))return;
      body.mode='retry_unknown';body.retry_of_attempt_id=p.attempt_id;body.expected_input_hash=current||q.current_input_hash||p.input_hash;body.acknowledge_possible_recharge=true;
    }
    if(body.mode!=='retry_unknown'&&!confirm('本题将发起 1 次评分请求，可能产生费用。继续？'))return;
    const response=await enqueue('/api/submissions/'+sid,body);toast('已排入后台，建议需教师确认。');watchDetail(response.job,sid);
  }
  function watchDetail(job,sid){
    clearTimeout(timer);if(!['queued','running'].includes(job.state))return;
    timer=setTimeout(async()=>{try{
      if(location.pathname!=='/submissions/'+sid)return;
      const data=await api('/api/grading-jobs/'+job.id);
      if(['queued','running'].includes(data.job.state))watchDetail(data.job,sid);else await refreshDetail();
    }catch(e){toast('状态读取失败，请手动刷新；不会自动重发评分请求。',true);}},1800);
  }
  async function refreshDetail(){
    if(typeof Writing!=='undefined'&&Writing.hasDirty()||typeof Translation!=='undefined'&&Translation.hasDirty())return;
    const sub=await api('/api/submissions/'+state.submission.id);
    state.submission=sub;await Promise.all([Writing.loadSubmission(sub),Translation.loadSubmission(sub)]);renderSubmission();
  }
  async function adopt(sid,qid,confirmFeedback=false,expected){
    const {q,engine}=await nativeQuestion(sid,qid);
    if(expected&&(q.revision!==expected.revision||(engine==='translation'?q.ai_result?.ai_run_id!==expected.ai_result?.ai_run_id:q.ai_result?.event_id!==expected.ai_result?.event_id)))throw Error('建议已变化，请重新查看');
    const payload=engine==='writing'?{action:'adopt',event_id:q.ai_result?.event_id,expected_revision:q.revision,confirm_feedback:confirmFeedback}:
      {action:'adopt',ai_run_id:q.ai_result?.ai_run_id,expected_revision:q.revision,request_key:key()};
    return api('/api/submissions/'+sid+'/reviews/'+qid+'/'+engine+'-confirm',{method:'POST',body:payload});
  }

  function quickScore(sid,qid,q,student,next,afterSave){
    const max=Math.round(q.points*100),ai=q.ai_result;
    const suggested=ai?.can_adopt&&!ai.stale&&q.status==='awaiting_confirmation'?q.score_v2?.suggested_score_cents:null;
    const choices=[];
    if(max<=1000){
      for(let i=0;i<max;i+=50)choices.push(i);
      choices.push(max);
    }
    const parts=(q.rubric?.criteria||[]).map(c=>{
      const part=ai?.criteria_results?.find(x=>x.criterion_id===c.id);
      const value=ai?.stale?null:part?.awarded_points_cents;
      return '<li>'+escapeHTML(c.description)+' <b>'+money(value)+' / '+money(c.max_points_cents)+'</b></li>';
    }).join('');
    const el=dialog('教师改分',`
      <p class="tiny muted">${escapeHTML(student)} · 第 ${q.number} 题 · AI 建议 ${suggested==null?'待核':money(suggested)+' 分'}</p>
      <div class="quick-answer"><strong>${escapeHTML(q.source_text)}</strong><p>${escapeHTML(q.student_answer||'未作答')}</p></div>
      <label for="teacher-total">教师总分（满分 ${money(max)}）</label>
      <div class="quick-step"><button class="btn" type="button" data-delta="-50" aria-label="减 0.5 分">−</button>
      <input id="teacher-total" name="score" type="number" inputmode="decimal" min="0" max="${money(max)}" step="0.01" required placeholder="请输入" value="${suggested==null?'':money(suggested)}">
      <button class="btn" type="button" data-delta="50" aria-label="加 0.5 分">＋</button></div>
      <div class="quick-picks">${choices.map(n=>'<button class="btn" type="button" data-pick="'+n+'">'+money(n)+'</button>').join('')}</div>
      <details><summary>详细评分项（仅供参考）</summary><p>参考译文　${escapeHTML(q.reference_answer||'—')}</p><ul>${parts}</ul></details>
      <label class="field">改分理由（选填）<textarea name="reason" rows="1" maxlength="1000"></textarea></label>
      <div class="button-row"><button class="btn ${next?'':'primary'}" type="submit">确认保存</button>
      ${next?'<button class="btn primary" type="submit" value="next">确认并下一题</button>':''}</div>`);
    el.classList.add('quick-score');
    const form=el.querySelector('form'),input=form.elements.score,close=form.querySelector('[data-score-action=close]');
    close.textContent='取消';
    form.querySelector('.button-row').prepend(close);
    const update=()=>{
      const value=input.valueAsNumber*100;
      for(const b of form.querySelectorAll('[data-pick]'))b.setAttribute('aria-pressed',value===Number(b.dataset.pick));
      for(const b of form.querySelectorAll('[data-delta]'))b.disabled=!Number.isFinite(value)||(Number(b.dataset.delta)<0?value<=0:value>=max);
    };
    form.oninput=update;
    form.onclick=e=>{
      const b=e.target.closest('[data-pick],[data-delta]');
      if(!b)return;
      const n=b.dataset.pick!=null?Number(b.dataset.pick):Math.round(input.valueAsNumber*100)+Number(b.dataset.delta);
      input.value=money(Math.max(0,Math.min(max,n)));update();
    };
    update();
    form.onsubmit=async event=>{
      event.preventDefault();
      if(form.dataset.saving)return;
      form.dataset.saving='1';
      const buttons=form.querySelectorAll('button');
      buttons.forEach(b=>b.disabled=true);
      el.oncancel=e=>e.preventDefault();
      const advance=event.submitter?.value==='next';
      try{
        await api('/api/submissions/'+sid+'/reviews/'+qid+'/translation-confirm',{method:'POST',body:{
          action:'manual',total_only:true,score:input.valueAsNumber,reason:form.elements.reason.value,
          expected_revision:q.revision,request_key:key()}});
      }catch(e){
        form.querySelector('[role=alert]').textContent=e.message;
        delete form.dataset.saving;buttons.forEach(b=>b.disabled=false);el.oncancel=null;update();return;
      }
      el.close();
      try{
        await afterSave();
        toast('教师总分已保存');
        if(advance&&next)await manual(...next);
      }catch(e){toast('本题已保存，请刷新查看。'+e.message,true);}
    };
  }
  async function manual(sid,qid){
    const {q,engine}=await nativeQuestion(sid,qid),criteria=q.rubric?.criteria||[];
    if(engine==='translation'&&q.allow_total_only){
      if(q.teacher_confirmation)throw new Error('本题已确认，请刷新后查看。');
      const rows=Array.from(document.querySelectorAll('#scoring-overview tbody [data-score-action=manual]'));
      const pos=rows.findIndex(b=>b.dataset.id===sid+':'+qid);
      const following=pos<0?null:rows.slice(pos+1).find(b=>{
        if(b.disabled)return false;
        const [student,question]=b.dataset.id.split(':').map(Number);
        const item=overview.students.find(s=>s.submission_id===student)?.questions.find(x=>x.question_id===question);
        return item?.kind==='translation'&&!item.disposition&&item.state!=='confirmed'&&!!answerText(item);
      });
      const student=overview.students.find(s=>s.submission_id===sid);
      return quickScore(sid,qid,q,[student?.student_code,student?.name].filter(Boolean).join(' '),following?.dataset.id.split(':').map(Number),()=>mountAssignment(overview.assignment));
    }
    const el=dialog('教师改判','<p>教师分数进入正式统计；原AI建议与操作历史保留。</p>'+(engine==='translation'?criteria.map(c=>'<label class="field">'+escapeHTML(c.description||c.id)+'（最多 '+money(c.max_points_cents)+'）<input type="number" min="0" step="0.01" max="'+c.max_points_cents/100+'" data-manual-criterion="'+escapeHTML(c.id)+'" value="0"></label>').join(''):'<label class="field">教师最终分<input type="number" min="0" max="'+q.points+'" step="0.01" name="score" required></label>')+'<label class="field">改判理由<textarea name="reason" required maxlength="1000"></textarea></label><button class="btn primary" type="submit">确认教师评分</button>');
    el.querySelector('form').onsubmit=async event=>{
      event.preventDefault();const control=el.querySelector('[type=submit]');if(control.disabled)return;control.disabled=true;
      try{
        const payload={action:'manual',expected_revision:q.revision,reason:el.querySelector('[name=reason]').value};
        if(engine==='translation'){
          payload.criteria=Array.from(el.querySelectorAll('[data-manual-criterion]')).map(i=>({criterion_id:i.dataset.manualCriterion,awarded_points_cents:Math.round(Number(i.value)*100)}));
          const cents={semantic:0,completeness:0,grammar:0,expression:0};
          for(const c of criteria)cents[c.dimension]+=payload.criteria.find(i=>i.criterion_id===c.id).awarded_points_cents;
          payload.components=Object.fromEntries(Object.entries(cents).map(([k,v])=>[k,v/100]));
          payload.score=Object.values(cents).reduce((a,b)=>a+b,0)/100;payload.errors=[];payload.feedback=payload.reason;payload.request_key=key();
        }else payload.score=Number(el.querySelector('[name=score]').value);
        await api('/api/submissions/'+sid+'/reviews/'+qid+'/'+engine+'-confirm',{method:'POST',body:payload});
        el.close();if(overview)await mountAssignment(overview.assignment);
      }catch(e){el.querySelector('[role=alert]').textContent=e.message;}finally{control.disabled=false;}
    };
  }
  function parseBulkText(raw){
    const text=(raw||'').replace(/\r\n?/g,'\n').trim();
    if(!text)return [];
    if(/^={2,}\s*.+?\s*={2,}\s*$/m.test(text)){
      const blocks=text.split(/^={2,}\s*(.+?)\s*={2,}\s*$/m);
      const items=[];
      for(let i=1;i<blocks.length;i+=2){
        const identifier=(blocks[i]||'').trim();
        const body=(blocks[i+1]||'').trim();
        if(identifier||body)items.push({identifier,text:body});
      }
      return items;
    }
    const items=[];
    for(const line of text.split('\n')){
      const trimmed=line.trim();
      if(!trimmed)continue;
      const tabIdx=trimmed.indexOf('\t');
      if(tabIdx>0){
        items.push({identifier:trimmed.slice(0,tabIdx).trim(),text:trimmed.slice(tabIdx+1).trim()});
        continue;
      }
      const colon=trimmed.match(/^([^\s:：]{1,32})[:：]\s*(.+)$/);
      if(colon){
        items.push({identifier:colon[1].trim(),text:colon[2].trim()});
      }
    }
    return items;
  }
  function parseCsvRows(text){
    const rows=[];let row=[],cell='',inQ=false;
    for(let i=0;i<text.length;i++){
      const ch=text[i],next=text[i+1];
      if(inQ){
        if(ch==='"'&&next==='"'){cell+='"';i++;}
        else if(ch==='"')inQ=false;
        else cell+=ch;
      }else{
        if(ch==='"')inQ=true;
        else if(ch===','||ch==='\t'){row.push(cell.trim());cell='';}
        else if(ch==='\n'||ch==='\r'){
          if(ch==='\r'&&next==='\n')i++;
          row.push(cell.trim());cell='';
          if(row.some(Boolean))rows.push(row);
          row=[];
        }else cell+=ch;
      }
    }
    row.push(cell.trim());
    if(row.some(Boolean))rows.push(row);
    return rows;
  }
  function openBulkTextImport(data){
    const activeStudents=(data.students||[]).filter(s=>!s.exempt);
    const questions=data.questions||[];
    if(!questions.length){toast('本作业暂无可导入的英语评分题。',true);return;}
    const byCode=new Map(activeStudents.map(s=>[String(s.student_code||'').trim().toLowerCase(),s]));
    const byName=new Map();
    for(const s of activeStudents){
      const k=String(s.name||'').trim().toLowerCase();
      if(!byName.has(k))byName.set(k,[]);
      byName.get(k).push(s);
    }
    function matchStudent(ident){
      const low=(ident||'').trim().toLowerCase();
      if(!low)return null;
      if(byCode.has(low))return byCode.get(low);
      const ns=byName.get(low)||[];
      if(ns.length===1)return ns[0];
      const parts=low.split(/\s+/);
      if(parts.length>=2&&byCode.has(parts[0]))return byCode.get(parts[0]);
      return null;
    }
    const qSelect=questions.length>1
      ?`<label class="field">导入到哪一题<select name="question_id">${questions.map(q=>`<option value="${q.question_id}">第 ${q.number} 题 · ${escapeHTML(labels[q.kind]||q.kind)}（${q.points}分）</option>`).join('')}</select></label>`
      :`<input type="hidden" name="question_id" value="${questions[0].question_id}"><p class="tiny muted">目标题目：第 ${questions[0].number} 题 · ${escapeHTML(labels[questions[0].kind]||questions[0].kind)}（${questions[0].points} 分）</p>`;
    const el=dialog('批量导入学生文字作答',`
      ${qSelect}
      <p class="tiny muted">支持两种格式：① 分段块（<code>=== 学号 姓名 ===</code> 换行后粘贴多行正文）；② 直接从 Excel / 问卷星复制两列（<code>学号[Tab]作答内容</code>），或上传 CSV/TSV 文件。</p>
      <div class="button-row" style="margin:6px 0">
        <label class="btn small soft" style="cursor:pointer">上传 CSV / TSV 文件<input type="file" accept=".csv,.tsv,.txt" data-bulk-csv hidden></label>
        <button type="button" class="btn small soft" data-bulk-sample>填入测试示例（前 ${Math.min(3,activeStudents.length)} 名学生）</button>
      </div>
      <label class="field">学生作答文本<textarea name="raw_text" rows="8" placeholder="=== 01 张明 ===&#10;Here is the first student's summary or essay...&#10;&#10;=== 02 李华 ===&#10;Here is the second student's answer..."></textarea></label>
      <label class="inline-check"><input type="checkbox" name="overwrite_existing">覆盖已有未确认作答（已确认成绩不会被覆盖）</label>
      <div id="bulk-import-preview" class="tiny muted" style="margin:8px 0">粘贴或上传后将自动预览匹配结果。</div>
      <div class="button-row">
        <button type="button" class="btn small" data-bulk-submit="import">仅导入文字</button>
        <button type="button" class="btn small primary" data-bulk-submit="import-and-grade">导入并立即批量 AI 批改</button>
      </div>
    `);
    const ta=el.querySelector('[name="raw_text"]'),previewEl=el.querySelector('#bulk-import-preview'),alertEl=el.querySelector('[role=alert]');
    let parsedItems=[];
    function refreshPreview(){
      parsedItems=parseBulkText(ta.value);
      if(!parsedItems.length){previewEl.innerHTML='粘贴或上传后将自动预览匹配结果。';return;}
      let matched=0,unmatched=0;
      const rows=parsedItems.slice(0,12).map(it=>{
        const m=matchStudent(it.identifier);
        if(m)matched++;else unmatched++;
        return `<tr><td>${escapeHTML(it.identifier||'—')}</td><td>${m?`<span class="badge green">${escapeHTML(m.student_code)} ${escapeHTML(m.name)}</span>`:'<span class="badge amber">未匹配</span>'}</td><td>${escapeHTML(it.text.slice(0,48))}${it.text.length>48?'…':''}</td></tr>`;
      }).join('');
      for(const it of parsedItems.slice(12)){if(matchStudent(it.identifier))matched++;else unmatched++;}
      previewEl.innerHTML=`<p>识别到 <strong>${parsedItems.length}</strong> 条 · 匹配成功 <strong>${matched}</strong> 人 · 未匹配 <strong>${unmatched}</strong> 条</p><div class="table-wrap"><table><thead><tr><th>标识</th><th>匹配学生</th><th>作答预览</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    ta.addEventListener('input',refreshPreview);
    el.querySelector('[data-bulk-csv]').addEventListener('change',async e=>{
      const f=e.target.files?.[0];if(!f)return;
      const content=await f.text();
      const rows=parseCsvRows(content);
      if(!rows.length){alertEl.textContent='文件为空。';return;}
      const startRow=/学号|姓名|student|code|name/i.test(rows[0][0]||'')?1:0;
      const lines=[];
      for(let i=startRow;i<rows.length;i++){
        const r=rows[i];
        if(r.length>=2){
          const ident=r.length>=3&&/^\d+$/.test(r[0])?`${r[0]} ${r[1]}`:r[0];
          const body=r.length>=3&&/^\d+$/.test(r[0])?r.slice(2).join(', '):r.slice(1).join(', ');
          if(body.trim())lines.push(`=== ${ident.trim()} ===\n${body.trim()}`);
        }
      }
      ta.value=lines.join('\n\n');
      refreshPreview();
    });
    el.querySelector('[data-bulk-sample]').addEventListener('click',()=>{
      const qid=Number(el.querySelector('[name="question_id"]').value);
      const q=questions.find(x=>x.question_id===qid)||questions[0];
      const samples=q.kind==='summary'
        ?['Avoiding conversations with strangers may feel safe, yet doing so repeatedly reinforces pessimistic beliefs and causes us to miss valuable encounters. Fortunately, polite exits make starting chats low-risk, and checking our expectations against reality helps break this habit.',
          'People often avoid talking to strangers because they think it will be boring. However, this habit makes us miss good stories and useful contacts. We can politely end a chat anytime, and tracking real results shows our fears are usually wrong.',
          'Talking to strangers is hard so many people do not talk on planes. They think it is awkward and boring.']
        :q.kind==='translation'
        ?['Do not forget to turn off the gas stove and unplug the electric steamer, will you?',
          'Remember to close the gas stove and pull out the steamer plug, okay?',
          'Don\'t forget turning off the gas stove and unplug the steamer.']
        :['Last spring, our class started a small vegetable garden behind the library. At first I watered the plants too much, but with our biology teacher\'s advice we made a watering chart and succeeded. This experience taught me that careful observation matters as much as hard work.',
          'Our class built a garden last spring. I was responsible for watering plants, and some leaves turned yellow because soil was too wet. After checking soil together, plants grew well and I became more patient.',
          'Last spring we plant vegetables in school garden. I water them everyday and they become weak. Teacher tell us stop watering too much. Finally we feel very happy.'];
      const picked=activeStudents.slice(0,3);
      if(!picked.length){alertEl.textContent='本班暂无应交学生，请先在班级中添加学生。';return;}
      ta.value=picked.map((s,i)=>`=== ${s.student_code} ${s.name} ===\n${samples[i%samples.length]}`).join('\n\n');
      refreshPreview();
    });
    el.querySelectorAll('[data-bulk-submit]').forEach(btn=>{
      btn.addEventListener('click',async()=>{
        if(!parsedItems.length){alertEl.textContent='请先粘贴或上传学生作答。';return;}
        const runGrade=btn.dataset.bulkSubmit==='import-and-grade';
        if(runGrade&&questions.some(q=>q.kind==='translation'&&!q.scoring_standard_id)){
          alertEl.textContent='请先逐题确认翻译细则，或选择仅导入文字。';return;
        }
        const qid=Number(el.querySelector('[name="question_id"]').value);
        const overwrite=el.querySelector('[name="overwrite_existing"]').checked;
        if(runGrade&&!confirm('导入后将批改本班缺少结果的作答，范围包括此前录入的答案。全班共 '+activeStudents.length*questions.length+' 个作答位置，每题按实际调用计费。继续？'))return;
        const buttons=el.querySelectorAll('button');
        buttons.forEach(b=>b.disabled=true);alertEl.textContent='正在导入学生作答…';
        try{
          const res=await api(`/api/assignments/${data.assignment.id}/bulk-text-import`,{
            method:'POST',
            body:{question_id:qid,overwrite_existing:overwrite,items:parsedItems.map(it=>{const m=matchStudent(it.identifier);return {identifier:it.identifier,assignment_student_id:m?.id,text:it.text};})},
          });
          let msg=`成功导入 ${res.imported_count} 份`;
          if(res.skipped_count)msg+=`，跳过 ${res.skipped_count} 份`;
          if(res.unmatched_count)msg+=`，未匹配 ${res.unmatched_count} 条`;
          if(runGrade&&res.imported_count>0){
            alertEl.textContent=msg+'，正在启动全班批量 AI 批改…';
            const unbound=(data.questions||[]).filter(q=>!q.scoring_standard_id&&['essay','summary'].includes(q.kind));
            for(const q of unbound)await bindClassroomStandard(q.question_id,q.kind==='summary'?'standard':'');
            await enqueue('/api/assignments/'+data.assignment.id,{mode:'missing'});
            toast(msg+'，已启动全班批量 AI 批改。');
          }else{
            toast(msg+'。');
          }
          el.close();
          await mountAssignment(data.assignment);
          if(typeof Workspace!=='undefined'&&Workspace.refresh)await Workspace.refresh(false).catch(()=>{});
        }catch(err){alertEl.textContent=err.message;}
        finally{buttons.forEach(b=>b.disabled=false);}
      });
    });
  }
  async function handle(control){
    const action=control.dataset.scoreAction,id=control.dataset.id;
    if(action==='standard')return manageStandard(Number(id));
    if(action==='quick-classroom'){
      await bindClassroomStandard(Number(id));toast('已一键启用新版课堂标准。');await refreshDetail();return;
    }
    if(action==='quick-classroom-task'){
      const policy=document.querySelector('[data-task-word-policy="'+id+'"]')?.value||'';
      await bindClassroomStandard(Number(id),policy);toast('已一键启用新版课堂标准。');
      if(location.pathname.startsWith('/tasks/'))await route();
      return;
    }
    if(action==='slots')return editSlots(Number(id));
    if(action==='grade-detail')return grade(state.submission.id,Number(id));
    if(action==='history-detail'){
      const history=await api('/api/submissions/'+state.submission.id+'/scoring-attempts');
      const atts=(history.attempts||[]).filter(a=>a.question_id===Number(id));
      const evs=(history.events||[]).filter(e=>e.question_id===Number(id));
      const actionNames={writing_adopt:'教师采纳 AI 建议',writing_manual:'教师人工评分',writing_transcript:'修改学生作答',writing_undo:'撤销确认',translation_adopt:'教师采纳 AI 建议',translation_manual:'教师人工评分',translation_transcript:'修改学生作答',translation_reopen:'重新开启评分',bulk_text_import:'批量导入文字作答',classroom_photo_transcription:'手写照片识图转写',scoring_review_disposition:'标记处理状态'};
      const attHtml=atts.length?'<ul>'+atts.map(a=>`<li>${escapeHTML(String(a.created_at||'').replace('T',' ').slice(0,16))} · <strong>${escapeHTML(states[a.state]||a.state||'已处理')}</strong></li>`).join('')+'</ul>':'<p class="tiny muted">暂无 AI 批改记录。</p>';
      const evHtml=evs.length?'<ul>'+evs.map(e=>{
        const snap=e.snapshot||{};
        const label=actionNames[snap.action]||'评分记录更新';
        const scorePart=snap.score!=null?` · ${numberText(snap.score)} 分`:(snap.after?.score_override!=null?` · ${numberText(snap.after.score_override)} 分`:'');
        const reasonPart=snap.reason||snap.after?.reason?`（${escapeHTML(snap.reason||snap.after?.reason)}）`:'';
        return `<li>${escapeHTML(String(e.created_at||'').replace('T',' ').slice(0,16))} · <strong>${escapeHTML(label)}</strong>${scorePart}${reasonPart}</li>`;
      }).join('')+'</ul>':'<p class="tiny muted">暂无教师操作记录。</p>';
      dialog('本题评分记录',`<p><strong>AI 批改记录</strong></p>${attHtml}<p><strong>教师核对与改分记录</strong></p>${evHtml}`);return;
    }
    if(!overview)return;
    if(action==='near'||action==='leave-group'){
      if(action==='near'){
        const [sid,qid]=id.split(':').map(Number);
        const q=overview.students.find(s=>s.submission_id===sid)?.questions.find(q=>q.question_id===qid);
        if(!q||!answerText(q))return;
        filters.near={qid,number:q.number,text:answerText(q)};
      }else delete filters.near;
      selectedKeys.clear();
      rerenderOverview();
      return;
    }
    if(action==='enter-text'){
      const created=await api('/api/assignment-students/'+id+'/submission',{method:'POST',body:{}});
      return Nav.go('/submissions/'+created.id+'?question='+overview.questions[0].question_id);
    }
    const aid=overview.assignment.id;
    if(action==='refresh')return mountAssignment(overview.assignment);
    if(action==='bulk-text-import')return openBulkTextImport(overview);
    if(action==='transcribe-photos'){
      const count=overview.students.filter(s=>s.questions?.some(q=>q.needs_photo_ocr)).length;
      if(!confirm('将把本次作业中待转写的照片发送到已配置的 AI 服务，最多 '+count+' 次转写，可能含学生信息并产生费用。确认转写？'))return;
      const res=await api('/api/assignments/'+aid+'/transcribe-photos',{method:'POST',body:{confirm_send:true}});
      toast(res.errors?.length?`已转写 ${res.transcribed} 题，已暂停。请核对原图、手动补录不清楚的题目，并检查调用记录后再继续。`:res.transcribed?`已转写 ${res.transcribed} 题，请核对后点击「一键批量 AI 批改」。`:'暂无待识图的照片。',Boolean(res.errors?.length));
      await mountAssignment(overview.assignment);return;
    }
    if(action==='batch-student-pdf')return openBatchStudentReports(overview);
    if(action==='batch-adopt'){
      const keys=[...document.querySelectorAll('#scoring-overview [data-score-select]:checked')].map(box=>box.dataset.scoreSelect).filter(k=>selectedKeys.has(k));
      const displayed=overview;
      if(!keys.length||!confirm('将采纳当前勾选的 '+keys.length+' 条建议为正式成绩。仅处理已勾选的可见正常项。确认？'))return;
      let ok=0,fail=0;
      for(const k of keys){
        const [sid,qid]=k.split(':').map(Number);
        const expected=displayed.students.find(s=>s.submission_id===sid)?.questions.find(q=>q.question_id===qid)?.native;
        if(!expected){fail++;continue;}
        try{await adopt(sid,qid,!!document.querySelector('[data-confirm-feedback="'+k+'"]')?.checked,expected);selectedKeys.delete(k);ok++;}
        catch{fail++;}
      }
      toast(fail?`已采纳 ${ok} 项建议，${fail} 项未成功（请逐项查看）。`:`已采纳 ${ok} 项 AI 建议为教师最终成绩。`,fail>0);
      await mountAssignment(overview.assignment);
      if(typeof Workspace!=='undefined'&&Workspace.refresh)await Workspace.refresh(false).catch(()=>{});
      return;
    }
    if(action==='bind-and-batch'){
      const policy=document.querySelector('#batch-summary-word-policy')?.value||'standard';
      const unbound=(overview.questions||[]).filter(q=>!q.scoring_standard_id&&['essay','summary'].includes(q.kind));
      for(const q of unbound)await bindClassroomStandard(q.question_id,q.kind==='summary'?policy:'');
      await enqueue('/api/assignments/'+aid,{mode:'missing'});
      toast('已绑定新版课堂标准并启动全班批量批改。');
      await mountAssignment(overview.assignment);return;
    }
    if(action==='batch'||action==='retry-failed'){
      const count=overview.students.filter(s=>s.submission_id&&!s.exempt).flatMap(s=>s.questions||[]).filter(q=>!q.native?.confirmed_blank&&(action==='batch'?q.state!=='confirmed':q.state==='failed')).length;
      if(!confirm('预计最多发送 '+count+' 个评分请求。每题按接口实际用量计费，建议分须教师确认。继续？'))return;
    }
    if(action==='batch'||action==='retry-failed')await enqueue('/api/assignments/'+aid,{mode:action==='batch'?'missing':'retry_failed'});
    else if(action==='resume')await api('/api/grading-jobs/'+id+'/resume',{method:'POST',body:{}});
    else{
      const [sid,qid]=id.split(':').map(Number),stu=overview.students.find(s=>s.submission_id===sid),item=stu?.questions.find(q=>q.question_id===qid);
      if(action==='student-pdf'){
        const {q,sub}=await nativeQuestion(sid,qid);
        openClassroomStudentReport(q,sub,{class_name:overview.class_name,student_code:stu?.student_code,name:stu?.name});return;
      }
      if(action==='feedback'){
        openSubmissionFeedback(sid,qid,{number:item?.number,kind:item?.kind,points:overview.questions?.find(x=>x.question_id===qid)?.points,student:[stu?.student_code,stu?.name].filter(Boolean).join(' '),ai_score_cents:item?.score_v2?.suggested_score_cents,teacher_score_cents:item?.score_v2?.teacher_final_score_cents});return;
      }
      if(action==='adopt')await adopt(sid,qid,!!document.querySelector('[data-confirm-feedback="'+id+'"]')?.checked,item?.native);
      else if(action==='manual')return manual(sid,qid);
      else if(action==='grade')await grade(sid,qid,item?.current_input_hash);
      else if(['detail','defer','ready'].includes(action))await api('/api/submissions/'+sid+'/reviews/'+qid+'/scoring-disposition',{method:'POST',body:{disposition:action==='defer'?'deferred':action,reason:{detail:'教师标记需要详细批改',defer:'教师暂缓处理',ready:'教师恢复复核'}[action]}});
    }
    await mountAssignment(overview.assignment);
  }
  function rerenderOverview(){
    const host=document.querySelector('#scoring-overview');
    if(host&&overview)host.innerHTML=overviewHTML(overview);
  }
  document.addEventListener('input',event=>{
    const el=event.target;
    if(!el.dataset?.scoreFilter||el.type!=='search'||event.isComposing)return;
    filters[el.dataset.scoreFilter]=el.value;
    rerenderOverview();
    const fresh=document.querySelector(`[data-score-filter="${el.dataset.scoreFilter}"]`);
    if(fresh){fresh.focus();fresh.setSelectionRange(fresh.value.length,fresh.value.length);}
  });
  document.addEventListener('change',event=>{
    const el=event.target;
    if(el.dataset?.scoreFilter&&el.type!=='search'){
      filters[el.dataset.scoreFilter]=el.value;rerenderOverview();return;
    }
    if(el.dataset?.scoreSelect){
      if(el.checked)selectedKeys.add(el.dataset.scoreSelect);else selectedKeys.delete(el.dataset.scoreSelect);
      rerenderOverview();return;
    }
    if(el.hasAttribute('data-score-select-all')){
      for(const box of document.querySelectorAll('[data-score-select]')){
        if(el.checked)selectedKeys.add(box.dataset.scoreSelect);else selectedKeys.delete(box.dataset.scoreSelect);
      }
      rerenderOverview();
    }
  });
  document.addEventListener('click',async event=>{
    const control=event.target.closest('[data-score-action]');
    if(!control||control.closest('[data-score-dialog]')||!enabled())return;
    const token=control.dataset.scoreAction+':'+control.dataset.id;
    if(busy.has(token)||control.disabled)return;busy.add(token);control.disabled=true;
    try{await handle(control);}catch(e){toast(e.message,true);}finally{busy.delete(token);if(control.isConnected)control.disabled=false;}
  });
  return {enabled,quickScore,questionTools,slotHTML,evidenceHTML,overviewHTML,mountAssignment,mountTask,grade,refreshDetail,adopt,enqueue,money,bindClassroomStandard,openClassroomStudentReport,openBatchStudentReports,openSubmissionFeedback};
})();
