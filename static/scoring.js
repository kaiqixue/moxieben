'use strict';
const Scoring = (() => {
  const labels={translation:'中译英',summary_cloze:'概要填空',summary:'概要写作',essay:'作文'};
  const states={pending:'待评分',requesting:'正在请求',succeeded:'建议已保存',failed:'失败',unknown:'结果未知',needs_review:'需要复核',confirmed:'教师已确认',stale:'建议已过期',skipped:'复用已有结果'};
  const types={teacher_custom:'教师自定义',regional_exam:'地区考试来源 · 须核验',classroom:'课堂练习'};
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
    const r=q.ai_result||{},p=q.score_v2||{};
    const kind=q.scoring_mode==='translation'?'translation':q.kind;
    const canQuick=['essay','summary','translation'].includes(kind);
    const details='<details><summary>评分标准、语义单元与分项依据</summary><p>标准 '+escapeHTML(p.scoring_standard_id||'尚未绑定')+' · v'+escapeHTML(p.scoring_standard_version??'—')+'</p><ul>'+
      (r.semantic_units||[]).map(u=>'<li>'+escapeHTML(u.unit_id)+' · '+escapeHTML(u.verdict)+' · '+escapeHTML(u.level)+'<blockquote>'+escapeHTML(u.evidence?.quote||'（无引文或遗漏锚点）')+'</blockquote><p>'+escapeHTML(u.explanation||'')+'</p></li>').join('')+
      Object.entries(r.component_reviews||{}).map(([name,item])=>'<li>'+escapeHTML(name)+' · 档位 '+escapeHTML(bandNames[item.band_id]||item.band_id||'—')+'<p>'+escapeHTML(item.reason)+'</p>'+(item.evidence||[]).map(e=>'<blockquote>['+e.start+','+e.end+') '+escapeHTML(e.quote)+'</blockquote>').join('')+'</li>').join('')+
      (r.observations||[]).map(o=>'<li>'+escapeHTML(o.kind)+' · '+escapeHTML(o.explanation)+'<blockquote>'+escapeHTML(o.student_evidence?.quote||'')+'</blockquote><p>阅读材料：'+escapeHTML(o.source_evidence?.quote||'无')+'</p></li>').join('')+
      '</ul><p>程序规则：'+escapeHTML((r.applied_rules||[]).join('、')||'无额外扣分')+'</p></details>';
    return '<div class="button-row">'+(canQuick&&!p.scoring_standard_id?'<button type="button" class="btn small primary" data-score-action="quick-classroom" data-id="'+id+'">一键启用新版课堂标准</button>':'')+button('standard','评分标准与版本',id)+(q.kind==='summary_cloze'?button('slots','逐空录入与核对',id):'')+button('grade-detail','本题评分 / 处理异常',id)+button('history-detail','请求与评分历史',id)+'</div>'+details;
  }
  function slotHTML(result){
    if(!result?.slot_results?.length)return '';
    return '<div class="table-wrap"><table><thead><tr><th>空位</th><th>学生答案</th><th>建议分 / 满分</th><th>判断与依据</th></tr></thead><tbody>'+result.slot_results.map(s=>'<tr><td>'+escapeHTML(s.slot_id)+'</td><td>'+escapeHTML(s.student_answer||'（空白）')+'</td><td>'+money(s.suggested_score_cents)+' / '+money(s.total_score_cents)+'</td><td>'+escapeHTML(s.verdict)+' · '+escapeHTML(s.explanation||'')+'</td></tr>').join('')+'</tbody></table></div>';
  }
  function evidenceHTML(item){
    const p=item.score_v2,r=item.native?.ai_result||{},text=item.native?.transcript??item.native?.student_answer??'';
    return '<details><summary>原答、分项、错误与证据</summary><div class="question-context">'+escapeHTML(text)+'</div><p>'+Object.entries(p?.component_scores_cents||{}).map(([k,v])=>escapeHTML(k)+' '+money(v)).join(' · ')+'</p><p>'+escapeHTML(r.feedback||'')+'</p><ul>'+(r.errors||[]).map(e=>'<li>'+escapeHTML(e.explanation||'')+'<blockquote>'+escapeHTML(e.quote??e.student_segment??'')+'</blockquote><p>'+escapeHTML(e.suggestion??e.suggested_correction??'')+'</p></li>').join('')+'</ul><ul>'+(p?.evidence||[]).map(e=>'<li>'+escapeHTML(e.snapshot_ref)+' ['+e.start+','+e.end+') <q>'+escapeHTML(e.quote)+'</q></li>').join('')+'</ul>'+slotHTML(r)+'<p>教师最终分 '+money(p?.teacher_final_score_cents)+'；AI 建议 '+money(p?.suggested_score_cents)+'</p></details>';
  }
  function matchesRow(s,q){
    const query=filters.q.trim().toLowerCase();
    if(query&&!`${s.student_code||''} ${s.name||''}`.toLowerCase().includes(query))return false;
    if(filters.question&&String(q.question_id)!==filters.question)return false;
    if(filters.status==='pending_confirm')return q.score_v2?.suggested_score_cents!=null&&q.state!=='confirmed';
    if(filters.status==='confirmed')return q.state==='confirmed';
    if(filters.status==='not_submitted')return !s.submission_id;
    if(filters.status==='issues')return ['failed','unknown','needs_review','stale'].includes(q.state);
    return true;
  }
  function overviewHTML(data){
    const job=data.jobs?.[0],locked=data.assignment.archived;
    const unbound=(data.questions||[]).filter(q=>!q.scoring_standard_id&&['essay','summary','translation'].includes(q.kind));
    const hasUnboundSummary=unbound.some(q=>q.kind==='summary');
    const quickBindBanner=unbound.length&&!locked?`<div class="notice" style="margin-bottom:10px"><strong>有 ${unbound.length} 道题尚未绑定评分标准</strong>：可直接一键套用新版课堂标准（作文三维定档 / 上海概要 A–F 六档 / 中译英分项）并开始全班批量批改。${hasUnboundSummary?'<label class="inline-check" style="margin-left:8px">概要超词规则 <select id="batch-summary-word-policy"><option value="standard" selected>常规模拟（超1-5词扣0.5，超6词扣1）</option><option value="lenient">宽松练习（仅提醒不扣分）</option><option value="strict">严苛考场（超1-10词扣1，超11词扣2）</option></select></label>':''} <button type="button" class="btn small primary" data-score-action="bind-and-batch">一键绑定新版标准并全班批改</button></div>`:'';
    const allUnits=[];
    for(const s of data.students||[]){
      if(s.exempt)continue;
      for(const q of s.questions||[])allUnits.push({s,q,key:s.submission_id?`${s.submission_id}:${q.question_id}`:''});
    }
    const adoptableKeys=new Set(allUnits.filter(u=>u.key&&u.q.score_v2?.suggested_score_cents!=null&&u.q.state!=='confirmed'&&!locked).map(u=>u.key));
    for(const k of [...selectedKeys])if(!adoptableKeys.has(k))selectedKeys.delete(k);
    const scoredCount=allUnits.filter(u=>u.q.score_v2?.suggested_score_cents!=null).length;
    const visibleRows=allUnits.filter(u=>matchesRow(u.s,u.q));
    const visibleAdoptable=visibleRows.filter(u=>adoptableKeys.has(u.key));
    const allChecked=visibleAdoptable.length>0&&visibleAdoptable.every(u=>selectedKeys.has(u.key));
    const filterBar=`<div class="recognition-toolbar" style="margin:10px 0"><label class="field recognition-search">搜索学生<input type="search" data-score-filter="q" value="${escapeHTML(filters.q)}" placeholder="姓名或学号"></label><label class="field">筛选状态<select data-score-filter="status"><option value="all" ${filters.status==='all'?'selected':''}>全部（${allUnits.length}）</option><option value="pending_confirm" ${filters.status==='pending_confirm'?'selected':''}>待确认 AI 建议（${adoptableKeys.size}）</option><option value="confirmed" ${filters.status==='confirmed'?'selected':''}>教师已确认</option><option value="not_submitted" ${filters.status==='not_submitted'?'selected':''}>尚未录入</option><option value="issues" ${filters.status==='issues'?'selected':''}>失败或待核查</option></select></label>${(data.questions||[]).length>1?`<label class="field">题号<select data-score-filter="question"><option value="">全部题目</option>${data.questions.map(q=>`<option value="${q.question_id}" ${filters.question===String(q.question_id)?'selected':''}>第 ${q.number} 题 · ${escapeHTML(labels[q.kind]||q.kind)}</option>`).join('')}</select></label>`:''}</div>`;
    const rowsHtml=visibleRows.length?visibleRows.map(({s,q,key:rowKey})=>{
      const canAdopt=adoptableKeys.has(rowKey),hasScore=q.score_v2?.suggested_score_cents!=null;
      const srcBadge=q.transcript_source==='photo_ocr'?' <span class="badge blue" title="来自手写照片多模态识图，复核采纳时建议对照原图">照片识图</span>':'';
      const photoLink=q.photo_page_id?`<a class="btn small" href="/api/pages/${q.photo_page_id}/image" target="_blank" rel="noopener">查看原图</a>`:'';
      const moreMenu=s.submission_id?`<details class="action-menu"><summary class="btn small">更多</summary><div class="action-menu-content">${photoLink}${button('manual','教师改判',rowKey,locked||q.state==='confirmed')}${button('grade','重新评分 / 处理异常',rowKey,locked||q.state==='confirmed')}${button('feedback','反馈问题',rowKey)}${button('defer','暂缓处理',rowKey,locked)}${button('detail','标记详细批改',rowKey,locked)}</div></details>`:'';
      return `<tr><td>${canAdopt?`<input type="checkbox" data-score-select="${rowKey}" aria-label="选择 ${escapeHTML(s.name)} 第 ${q.number} 题" ${selectedKeys.has(rowKey)?'checked':''}>`:''}</td><td><strong>${escapeHTML(s.student_code)} ${escapeHTML(s.name)}</strong>${srcBadge}<p class="tiny muted">第 ${q.number} 题 · ${labels[q.kind]}</p></td><td>${badge(states[q.state]||q.state,q.state==='confirmed'?'green':hasScore?'blue':q.state==='failed'?'red':'amber')}<p>AI <strong>${money(q.score_v2?.suggested_score_cents)}</strong> / 最终 <strong>${money(q.score_v2?.teacher_final_score_cents)}</strong></p>${q.disposition?`<span class="tiny muted">${escapeHTML(q.disposition)}</span>`:''}</td><td>${evidenceHTML(q)}</td><td><div class="button-row">${s.submission_id?`<a class="btn small" data-nav href="/submissions/${s.submission_id}?question=${q.question_id}">打开详卷</a>${canAdopt?`<button type="button" class="btn small primary" data-score-action="adopt" data-id="${rowKey}">采纳建议</button>`:''}${hasScore?button('student-pdf','学生版 PDF',rowKey):''}${moreMenu}`:`<button type="button" class="btn small primary" data-score-action="enter-text" data-id="${s.id}" ${locked?'disabled':''}>录入并核对文字</button><a class="btn small" data-nav href="/assignments/${data.assignment.id}?tab=upload&student=${s.id}">上传照片</a>`}</div>${s.submission_id&&q.kind!=='translation'&&canAdopt?`<label class="inline-check tiny muted" style="margin-top:4px"><input type="checkbox" data-confirm-feedback="${rowKey}">核对批注并用于讲评</label>`:''}</td></tr>`;
    }).join(''):'<tr><td colspan="5" class="muted">没有符合筛选条件的学生记录。</td></tr>';
    const photoOcrBtn=(data.photo_ocr_pending_count>0&&!locked)?`<button type="button" class="btn small soft" data-score-action="transcribe-photos">批量识图转写照片（${data.photo_ocr_pending_count} 份）</button>`:'';
    return '<div class="card-header"><div><h2>英语批量评分与集中复核</h2><p>'+escapeHTML(data.class_name)+' · '+escapeHTML(data.task_name)+' · '+data.student_count+' 名学生</p></div><div class="button-row">'+(locked?'':'<button type="button" class="btn small soft" data-score-action="bulk-text-import">批量导入文字作答</button>')+(scoredCount?`<button type="button" class="btn small" data-score-action="batch-student-pdf">全班学生版 PDF（${scoredCount} 份）</button>`:'')+button('refresh','刷新')+'</div></div><div class="card-content">'+quickBindBanner+'<p>'+Object.entries(data.counts||{}).filter(([k])=>k!=='total').map(([k,v])=>(states[k]||k)+' '+v).join(' · ')+'</p><div class="button-row">'+button('batch','生成缺失建议','',locked)+photoOcrBtn+button('retry-failed','重试已失败项','',locked)+(adoptableKeys.size?`<button type="button" class="btn small primary" data-score-action="batch-adopt" ${selectedKeys.size===0||locked?'disabled':''}>采纳已勾选建议（${selectedKeys.size}）</button>`:'')+(job&&['interrupted','failed'].includes(job.state)?button('resume','继续未派发项',job.id,locked):'')+'</div><p class="notice">处理完成表示清单已遍历；失败、未知和待核查项单独显示。建议分须教师逐项或勾选核对后采纳；未确认不按零分统计。</p><p role="status" aria-live="polite">'+(job?'已处理 '+job.completed+' / '+job.total+' · '+escapeHTML(({queued:'排队中',running:'处理中',done:'本轮处理结束',interrupted:'已中断',failed:'任务失败'})[job.state]||'待核查')+' · '+escapeHTML(job.message):'尚无本轮任务')+'</p>'+filterBar+'<div class="table-wrap"><p class="tiny muted">显示 '+visibleRows.length+' / '+allUnits.length+' 条记录；小屏幕可左右滑动表格。</p><table><thead><tr><th style="width:32px"><input type="checkbox" data-score-select-all aria-label="全选当前可采纳项" '+(allChecked?'checked':'')+(visibleAdoptable.length?'':' disabled')+'></th><th>学生 / 题目</th><th>状态与分数</th><th>评价</th><th>教师操作</th></tr></thead><tbody>'+rowsHtml+'</tbody></table></div><details><summary>教师已确认的教学反馈</summary><p>'+escapeHTML(data.feedback?.note||'')+'</p><p>'+Object.entries(data.feedback?.frequent_errors||{}).map(([k,v])=>escapeHTML(k)+' '+v).join(' · ')+'</p>'+(data.feedback?.evaluations||[]).map(e=>'<p>第 '+e.question_id+' 题 · '+escapeHTML(e.feedback)+'</p>').join('')+'</details></div>';
  }
  async function mountAssignment(data){
    if(!enabled())return;
    const version=state.routeVersion,result=await api('/api/assignments/'+data.id+'/scoring');
    if(version!==state.routeVersion||!result.questions.length)return;
    if(currentAid!==data.id){currentAid=data.id;selectedKeys.clear();filters={q:'',status:'all',question:''};}
    overview=result;
    let host=document.querySelector('#scoring-overview');
    if(!host){host=document.createElement('section');host.id='scoring-overview';host.className='card';document.querySelector('#assignment-students')?.before(host);}
    if(!host.contains(document.activeElement)&&!document.querySelector('[data-score-dialog]'))host.innerHTML=overviewHTML(result);
    clearTimeout(timer);
    if(result.jobs.some(j=>['queued','running'].includes(j.state)))timer=setTimeout(()=>{
      if(location.pathname==='/assignments/'+data.id)mountAssignment(data).catch(e=>toast(e.message,true));
    },1800);
  }
  async function mountTask(task){
    if(!enabled())return;
    const questions=task.questions.filter(q=>q.scoring_mode==='translation'||['essay','summary','summary_cloze'].includes(q.kind));
    if(!questions.length)return;
    let host=document.querySelector('#scoring-standards');
    if(!host){host=document.createElement('section');host.id='scoring-standards';host.className='card';document.querySelector('#task-class-panel')?.after(host);}
    host.innerHTML='<div class="card-header"><div><h2>英语评分标准</h2><p>作文、上海概要（A–F六档）和中译英支持一键启用新版课堂标准；也可进入高级编辑自定义版本。</p></div></div><div class="card-content">'+questions.map(q=>{
      const qid=q.id??q.question_id,kind=q.scoring_mode==='translation'?'translation':q.kind;
      const bound=Boolean(q.scoring_standard_id);
      const canQuick=['essay','summary','translation'].includes(kind);
      const policySel=kind==='summary'?' <select data-task-word-policy="'+qid+'"><option value="standard" selected>常规模拟（超1-5词-0.5，超6词-1）</option><option value="lenient">宽松练习（不扣分）</option><option value="strict">严苛考场（超1-10词-1，超11词-2）</option></select>':'';
      return '<p>第 '+q.number+' 题 · '+escapeHTML(labels[kind])+' '+(bound?'<span class="badge green">已绑定标准 v'+escapeHTML(q.scoring_standard_version||1)+'</span> ':'<span class="badge amber">待绑定标准</span> ')+policySel+(canQuick?' <button type="button" class="btn small primary" data-score-action="quick-classroom-task" data-id="'+qid+'">'+(bound?'切换为新版课堂标准':'一键启用新版课堂标准')+'</button> ':'')+button('standard','管理 / 自定义标准',qid)+'</p>';
    }).join('')+'</div>';
  }
  function dialog(title,html){
    const el=document.createElement('dialog');el.dataset.scoreDialog='true';el.setAttribute('aria-label',title);
    el.innerHTML='<form><h3>'+escapeHTML(title)+'</h3>'+html+'<p role="alert"></p>'+button('close','关闭')+'</form>';
    document.body.append(el);el.addEventListener('close',()=>el.remove(),{once:true});
    el.querySelector('[data-score-action=close]').onclick=()=>el.close();el.showModal();return el;
  }

  async function manageStandard(qid){
    const [binding,list]=await Promise.all([api('/api/questions/'+qid+'/scoring-standard'),api('/api/scoring-standards')]);
    let current=binding.standard;
    const el=dialog('本题评分标准与版本','<p>分数单位为百分之一分整数（1000 = 10分）。草稿可编辑；审核发布后只能新建版本。地区考试必须填写正式来源，课堂预算不是官方档位。</p><label class="field">本教师的历史版本<select data-standard-list><option value="">新建课堂草稿</option>'+list.standards.filter(s=>s.question_type===binding.draft.question_type).map(s=>'<option value="'+s.scoring_standard_id+':'+s.version+'">'+types[s.standard_type]+' · '+escapeHTML(s.scoring_standard_id)+' v'+s.version+' · '+s.status+'</option>').join('')+'</select></label><p data-standard-state></p><label class="field">维度、档位、来源和逐空规则<textarea data-standard-json rows="18" spellcheck="false"></textarea></label><label class="field">审核说明<input data-standard-note maxlength="1000"></label><label class="inline-check"><input type="checkbox" data-standard-ack>我已核对来源、适用范围、各项预算及特殊情况</label><div class="button-row">'+button('save-standard','保存草稿')+button('review-standard','提交审核')+button('publish-standard','审核发布')+button('new-version','从当前版本新建草稿')+button('archive-standard','归档当前版本')+button('bind-standard','将已发布版本用于本题')+'</div>');
    const select=el.querySelector('[data-standard-list]'),editor=el.querySelector('[data-standard-json]');
    const render=()=>{editor.value=JSON.stringify(current?.definition||binding.draft,null,2);editor.readOnly=!!current&&current.status!=='draft';el.querySelector('[data-standard-state]').textContent=current?current.status+' · v'+current.version+' · '+(current.review_note||'尚未审核'):'未保存草稿';select.value=current?current.scoring_standard_id+':'+current.version:'';};
    render();
    select.onchange=async()=>{try{if(!select.value)current=null;else{const [sid,version]=select.value.split(':');current=(await api('/api/scoring-standards/'+sid+'/'+version)).standard;}render();}catch(e){el.querySelector('[role=alert]').textContent=e.message;}};
    for(const control of el.querySelectorAll('[data-score-action]')){
      if(control.dataset.scoreAction==='close')continue;
      control.onclick=async()=>{
        if(control.disabled)return;
        const controls=Array.from(el.querySelectorAll('button'));
        controls.forEach(b=>b.disabled=true);select.disabled=true;editor.readOnly=true;
        try{
          const action=control.dataset.scoreAction,root=current?'/api/scoring-standards/'+current.scoring_standard_id+'/'+current.version:'';
          let response;
          if(action==='save-standard')response=await api(root?root+'/draft':'/api/scoring-standards',{method:'POST',body:{definition:JSON.parse(editor.value),...(current?{expected_revision:current.revision}:{})}});
          else if(action==='bind-standard'){
            if(!current)throw new Error('请先审核发布标准。');
            response=await api('/api/questions/'+qid+'/scoring-standard',{method:'POST',body:{scoring_standard_id:current.scoring_standard_id,version:current.version,expected_revision:binding.binding_revision}});
            binding.binding_revision=response.binding_revision;toast('已绑定审核版本；旧建议会失效。');
          }else{
            if(!current)throw new Error('请先保存草稿。');
            const suffix={'review-standard':'review','publish-standard':'publish','new-version':'versions','archive-standard':'archive'}[action];
            response=await api(root+'/'+suffix,{method:'POST',body:action==='new-version'?{}:{expected_revision:current.revision,review_note:el.querySelector('[data-standard-note]').value,acknowledged:el.querySelector('[data-standard-ack]').checked}});
          }
          current=response.standard;
          if(!Array.from(select.options).some(o=>o.value===current.scoring_standard_id+':'+current.version)){
            const option=document.createElement('option');option.value=current.scoring_standard_id+':'+current.version;option.textContent=current.scoring_standard_id+' v'+current.version;select.append(option);
          }
          render();el.querySelector('[role=alert]').textContent='已保存：'+current.status;
        }catch(e){el.querySelector('[role=alert]').textContent=e.message;}finally{controls.forEach(b=>b.disabled=false);select.disabled=false;editor.readOnly=!!current&&current.status!=='draft';}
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
    if(!p?.scoring_standard_id&&['essay','summary','translation'].includes(kind)){
      await bindClassroomStandard(qid,kind==='summary'?'standard':'');
    }
    const body={mode:p?.execution_state==='failed'?'retry_failed':'regrade_unconfirmed',question_ids:[qid]};
    if(p?.execution_state==='unknown'||p?.execution_state==='requesting'){
      if(!confirm('上次模型请求结果未知，重试可能重复计费。请先核对历史；确定逐题重新调用吗？'))return;
      body.mode='retry_unknown';body.retry_of_attempt_id=p.attempt_id;body.expected_input_hash=current||q.current_input_hash||p.input_hash;body.acknowledge_possible_recharge=true;
    }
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
  async function adopt(sid,qid,confirmFeedback=false){
    const {q,engine}=await nativeQuestion(sid,qid);
    const payload=engine==='writing'?{action:'adopt',event_id:q.ai_result?.event_id,expected_revision:q.revision,confirm_feedback:confirmFeedback}:
      {action:'adopt',ai_run_id:q.ai_result?.ai_run_id,expected_revision:q.revision,request_key:key()};
    return api('/api/submissions/'+sid+'/reviews/'+qid+'/'+engine+'-confirm',{method:'POST',body:payload});
  }

  async function manual(sid,qid){
    const {q,engine}=await nativeQuestion(sid,qid),criteria=q.rubric?.criteria||[];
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
        const qid=Number(el.querySelector('[name="question_id"]').value);
        const overwrite=el.querySelector('[name="overwrite_existing"]').checked;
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
            const unbound=(data.questions||[]).filter(q=>!q.scoring_standard_id&&['essay','summary','translation'].includes(q.kind));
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
      dialog('评分请求历史','<pre>'+escapeHTML(JSON.stringify({attempts:history.attempts.filter(a=>a.question_id===Number(id)),teacher_events:history.events.filter(e=>e.question_id===Number(id))},null,2))+'</pre>');return;
    }
    if(!overview)return;
    if(action==='enter-text'){
      const created=await api('/api/assignment-students/'+id+'/submission',{method:'POST',body:{}});
      return Nav.go('/submissions/'+created.id+'?question='+overview.questions[0].question_id);
    }
    const aid=overview.assignment.id;
    if(action==='refresh')return mountAssignment(overview.assignment);
    if(action==='bulk-text-import')return openBulkTextImport(overview);
    if(action==='transcribe-photos'){
      const res=await api('/api/assignments/'+aid+'/transcribe-photos',{method:'POST',body:{}});
      toast(res.transcribed?`已完成 ${res.transcribed} 题手写照片识图转写，可直接点击「生成缺失建议」。`:(res.errors?.length?`识图未完成（${res.errors[0].error}），请检查 AI 配置。`:'暂无待识图的照片。'),Boolean(res.errors?.length&&!res.transcribed));
      await mountAssignment(overview.assignment);return;
    }
    if(action==='batch-student-pdf')return openBatchStudentReports(overview);
    if(action==='batch-adopt'){
      const keys=[...selectedKeys];
      if(!keys.length)return;
      let ok=0,fail=0;
      for(const k of keys){
        const [sid,qid]=k.split(':').map(Number);
        try{await adopt(sid,qid,!!document.querySelector('[data-confirm-feedback="'+k+'"]')?.checked);selectedKeys.delete(k);ok++;}
        catch{fail++;}
      }
      toast(fail?`已采纳 ${ok} 项建议，${fail} 项未成功（请逐项查看）。`:`已采纳 ${ok} 项 AI 建议为教师最终成绩。`,fail>0);
      await mountAssignment(overview.assignment);
      if(typeof Workspace!=='undefined'&&Workspace.refresh)await Workspace.refresh(false).catch(()=>{});
      return;
    }
    if(action==='bind-and-batch'){
      const policy=document.querySelector('#batch-summary-word-policy')?.value||'standard';
      const unbound=(overview.questions||[]).filter(q=>!q.scoring_standard_id&&['essay','summary','translation'].includes(q.kind));
      for(const q of unbound)await bindClassroomStandard(q.question_id,q.kind==='summary'?policy:'');
      await enqueue('/api/assignments/'+aid,{mode:'missing'});
      toast('已绑定新版课堂标准并启动全班批量批改。');
      await mountAssignment(overview.assignment);return;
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
      if(action==='adopt')await adopt(sid,qid,!!document.querySelector('[data-confirm-feedback="'+id+'"]')?.checked);
      else if(action==='manual')return manual(sid,qid);
      else if(action==='grade')await grade(sid,qid,item?.current_input_hash);
      else if(action==='detail'||action==='defer')await api('/api/submissions/'+sid+'/reviews/'+qid+'/scoring-disposition',{method:'POST',body:{disposition:action==='detail'?'detail':'deferred',reason:action==='detail'?'教师标记需要详细批改':'教师暂缓处理'}});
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
  return {enabled,questionTools,slotHTML,evidenceHTML,overviewHTML,mountAssignment,mountTask,grade,refreshDetail,adopt,enqueue,money,bindClassroomStandard,openClassroomStudentReport,openBatchStudentReports,openSubmissionFeedback};
})();
