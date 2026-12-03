'use strict';
const Scoring = (() => {
  const labels={translation:'中译英',summary_cloze:'概要填空',summary:'概要写作',essay:'作文'};
  const states={pending:'待评分',requesting:'正在请求',succeeded:'建议已保存',failed:'失败',unknown:'结果未知',needs_review:'需要复核',confirmed:'教师已确认',stale:'建议已过期',skipped:'复用已有结果'};
  const types={teacher_custom:'教师自定义',regional_exam:'地区考试来源 · 须核验',classroom:'课堂练习'};
  const busy=new Set(),intents=new Map();
  let overview=null,timer=null;
  const enabled=()=>document.querySelector('meta[name=scoring-v2]')?.content==='enabled';
  const key=()=>crypto.randomUUID();
  const money=n=>n==null?'—':String(n/100);
  const button=(action,label,id='',disabled=false)=>'<button type="button" class="btn small" data-score-action="'+action+'" data-id="'+id+'" '+(disabled?'disabled':'')+'>'+label+'</button>';
  function questionTools(q){
    if(!enabled())return '';
    const id=q.question_id??q.id;
    const r=q.ai_result||{},p=q.score_v2||{};
    const details='<details><summary>评分标准、语义单元与分项依据</summary><p>标准 '+escapeHTML(p.scoring_standard_id||'尚未绑定')+' · v'+escapeHTML(p.scoring_standard_version??'—')+'</p><ul>'+
      (r.semantic_units||[]).map(u=>'<li>'+escapeHTML(u.unit_id)+' · '+escapeHTML(u.verdict)+' · '+escapeHTML(u.level)+'<blockquote>'+escapeHTML(u.evidence?.quote||'（无引文或遗漏锚点）')+'</blockquote><p>'+escapeHTML(u.explanation||'')+'</p></li>').join('')+
      Object.entries(r.component_reviews||{}).map(([name,item])=>'<li>'+escapeHTML(name)+' · 档位 '+escapeHTML(item.band_id)+'<p>'+escapeHTML(item.reason)+'</p>'+(item.evidence||[]).map(e=>'<blockquote>['+e.start+','+e.end+') '+escapeHTML(e.quote)+'</blockquote>').join('')+'</li>').join('')+
      (r.observations||[]).map(o=>'<li>'+escapeHTML(o.kind)+' · '+escapeHTML(o.explanation)+'<blockquote>'+escapeHTML(o.student_evidence?.quote||'')+'</blockquote><p>阅读材料：'+escapeHTML(o.source_evidence?.quote||'无')+'</p></li>').join('')+
      '</ul><p>程序规则：'+escapeHTML((r.applied_rules||[]).join('、')||'无额外扣分')+'</p></details>';
    return '<div class="button-row">'+button('standard','评分标准与版本',id)+(q.kind==='summary_cloze'?button('slots','逐空录入与核对',id):'')+button('grade-detail','本题评分 / 处理异常',id)+button('history-detail','请求与评分历史',id)+'</div>'+details;
  }
  function slotHTML(result){
    if(!result?.slot_results?.length)return '';
    return '<div class="table-wrap"><table><thead><tr><th>空位</th><th>学生答案</th><th>建议分 / 满分</th><th>判断与依据</th></tr></thead><tbody>'+result.slot_results.map(s=>'<tr><td>'+escapeHTML(s.slot_id)+'</td><td>'+escapeHTML(s.student_answer||'（空白）')+'</td><td>'+money(s.suggested_score_cents)+' / '+money(s.total_score_cents)+'</td><td>'+escapeHTML(s.verdict)+' · '+escapeHTML(s.explanation||'')+'</td></tr>').join('')+'</tbody></table></div>';
  }
  function evidenceHTML(item){
    const p=item.score_v2,r=item.native?.ai_result||{},text=item.native?.transcript??item.native?.student_answer??'';
    return '<details><summary>原答、分项、错误与证据</summary><div class="question-context">'+escapeHTML(text)+'</div><p>'+Object.entries(p?.component_scores_cents||{}).map(([k,v])=>escapeHTML(k)+' '+money(v)).join(' · ')+'</p><p>'+escapeHTML(r.feedback||'')+'</p><ul>'+(r.errors||[]).map(e=>'<li>'+escapeHTML(e.explanation||'')+'<blockquote>'+escapeHTML(e.quote??e.student_segment??'')+'</blockquote><p>'+escapeHTML(e.suggestion??e.suggested_correction??'')+'</p></li>').join('')+'</ul><ul>'+(p?.evidence||[]).map(e=>'<li>'+escapeHTML(e.snapshot_ref)+' ['+e.start+','+e.end+') <q>'+escapeHTML(e.quote)+'</q></li>').join('')+'</ul>'+slotHTML(r)+'<p>教师最终分 '+money(p?.teacher_final_score_cents)+'；AI 建议 '+money(p?.suggested_score_cents)+'</p></details>';
  }
  function overviewHTML(data){
    const job=data.jobs?.[0],locked=data.assignment.archived;
    return '<div class="card-header"><div><h2>英语批量评分与集中复核</h2><p>'+escapeHTML(data.class_name)+' · '+escapeHTML(data.task_name)+' · '+data.student_count+' 名学生</p></div>'+button('refresh','刷新')+'</div><div class="card-content"><p>'+Object.entries(data.counts||{}).filter(([k])=>k!=='total').map(([k,v])=>(states[k]||k)+' '+v).join(' · ')+'</p><div class="button-row">'+button('batch','生成缺失建议','',locked)+button('retry-failed','重试已失败项','',locked)+(job&&['interrupted','failed'].includes(job.state)?button('resume','继续未派发项',job.id,locked):'')+'</div><p class="notice">处理完成表示清单已遍历；失败、未知和待核查项单独显示。建议分需教师确认；未确认不按零分统计。</p><p role="status" aria-live="polite">'+(job?'已处理 '+job.completed+' / '+job.total+' · '+escapeHTML(({queued:'排队中',running:'处理中',done:'本轮处理结束',interrupted:'已中断',failed:'任务失败'})[job.state]||'待核查')+' · '+escapeHTML(job.message):'尚无本轮任务')+'</p><div class="table-wrap"><p class="tiny muted">小屏幕可左右滑动表格，查看评价及教师操作。</p><table><thead><tr><th>学生 / 题目</th><th>状态与分数</th><th>评价</th><th>教师操作</th></tr></thead><tbody>'+data.students.map(s=>s.exempt?'<tr><td>'+escapeHTML(s.name)+'</td><td colspan="3">免交</td></tr>':s.questions.map(q=>'<tr><td>'+escapeHTML(s.student_code)+' '+escapeHTML(s.name)+'<p>第 '+q.number+' 题 · '+labels[q.kind]+'</p></td><td>'+states[q.state]+'<p>AI '+money(q.score_v2?.suggested_score_cents)+' / 最终 '+money(q.score_v2?.teacher_final_score_cents)+'</p>'+escapeHTML(q.disposition||'')+'</td><td>'+evidenceHTML(q)+'</td><td>'+(s.submission_id?(q.kind!=='translation'?'<label class="inline-check"><input type="checkbox" data-confirm-feedback="'+s.submission_id+':'+q.question_id+'">已核对批注，可用于讲评</label>':'')+button('adopt','采纳建议',s.submission_id+':'+q.question_id,locked||q.score_v2?.suggested_score_cents==null||q.state==='confirmed')+button('manual','教师改判',s.submission_id+':'+q.question_id,locked||q.state==='confirmed')+button('grade','重新评分 / 处理异常',s.submission_id+':'+q.question_id,locked||q.state==='confirmed')+button('defer','暂缓处理',s.submission_id+':'+q.question_id,locked)+button('detail','标记详细批改',s.submission_id+':'+q.question_id,locked)+'<a class="btn small" data-nav href="/submissions/'+s.submission_id+'">打开详细答卷</a>':button('enter-text','录入并核对文字',s.id,locked))+'</td></tr>').join('')).join('')+'</tbody></table></div><details><summary>教师已确认的教学反馈</summary><p>'+escapeHTML(data.feedback?.note||'')+'</p><p>'+Object.entries(data.feedback?.frequent_errors||{}).map(([k,v])=>escapeHTML(k)+' '+v).join(' · ')+'</p>'+(data.feedback?.evaluations||[]).map(e=>'<p>第 '+e.question_id+' 题 · '+escapeHTML(e.feedback)+'</p>').join('')+'</details></div>';
  }
  async function mountAssignment(data){
    if(!enabled())return;
    const version=state.routeVersion,result=await api('/api/assignments/'+data.id+'/scoring');
    if(version!==state.routeVersion||!result.questions.length)return;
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
    host.innerHTML='<div class="card-header"><div><h2>英语评分标准</h2><p>审核发布后再绑定题目，历史版本保留。没有正式来源的规则属于课堂练习或教师自定义。</p></div></div><div class="card-content">'+questions.map(q=>'<p>第 '+q.number+' 题 · '+escapeHTML(labels[q.scoring_mode==='translation'?'translation':q.kind])+' '+button('standard','管理 / 选择标准',q.id??q.question_id)+'</p>').join('')+'</div>';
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
    const {q}=await nativeQuestion(sid,qid),p=q.score_v2,body={mode:p?.execution_state==='failed'?'retry_failed':'regrade_unconfirmed',question_ids:[qid]};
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
  async function handle(control){
    const action=control.dataset.scoreAction,id=control.dataset.id;
    if(action==='standard')return manageStandard(Number(id));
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
    if(action==='batch'||action==='retry-failed')await enqueue('/api/assignments/'+aid,{mode:action==='batch'?'missing':'retry_failed'});
    else if(action==='resume')await api('/api/grading-jobs/'+id+'/resume',{method:'POST',body:{}});
    else{
      const [sid,qid]=id.split(':').map(Number),item=overview.students.find(s=>s.submission_id===sid)?.questions.find(q=>q.question_id===qid);
      if(action==='adopt')await adopt(sid,qid,!!document.querySelector('[data-confirm-feedback="'+id+'"]')?.checked);
      else if(action==='manual')return manual(sid,qid);
      else if(action==='grade')await grade(sid,qid,item?.current_input_hash);
      else if(action==='detail'||action==='defer')await api('/api/submissions/'+sid+'/reviews/'+qid+'/scoring-disposition',{method:'POST',body:{disposition:action==='detail'?'detail':'deferred',reason:action==='detail'?'教师标记需要详细批改':'教师暂缓处理'}});
    }
    await mountAssignment(overview.assignment);
  }
  document.addEventListener('click',async event=>{
    const control=event.target.closest('[data-score-action]');
    if(!control||control.closest('[data-score-dialog]')||!enabled())return;
    const token=control.dataset.scoreAction+':'+control.dataset.id;
    if(busy.has(token)||control.disabled)return;busy.add(token);control.disabled=true;
    try{await handle(control);}catch(e){toast(e.message,true);}finally{busy.delete(token);if(control.isConnected)control.disabled=false;}
  });
  return {enabled,questionTools,slotHTML,evidenceHTML,overviewHTML,mountAssignment,mountTask,grade,refreshDetail,adopt,enqueue,money};
})();
