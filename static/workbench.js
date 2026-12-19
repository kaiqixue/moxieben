'use strict';

const Workbench = (()=>{
  let rows=[],order=[],latest=null,timer,stale=false,practiceSessions=null;
  const kindTags={word:'默写',phrase:'默写',sentence:'默写',translation:'中译英',summary:'概要写作',essay:'作文',summary_cloze:'概要填空'};
  const kindBadges=kinds=>[...new Set((kinds||[]).map(k=>kindTags[k]||k))].map(label=>badge(label)).join(' ');
  const sorted=data=>[...data].sort((a,b)=>(a.status==='unavailable')-(b.status==='unavailable')||(b.attention_items||0)-(a.attention_items||0)||String(b.created_at).localeCompare(String(a.created_at))||b.id-a.id);
  const isArchived = row => row.archived || row.class_archived;
  const visibleTodoCount = 4;
  const legacyList=()=>!new URLSearchParams(location.search).has('todos')&&
    ['class','q','attention','archived','all','view'].some(key=>new URLSearchParams(location.search).has(key));
  const isHome=()=>location.pathname==='/';
  const activeRows=()=>rows.filter(r=>!isArchived(r));
  function matchingRows() {
    const p=new URLSearchParams(location.search),query=(p.get('q')||'').toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
    const history=p.get('view')==='history';
    const byId=new Map(rows.map(r=>[r.id,r]));
    return order.map(id=>byId.get(id)).filter(Boolean).filter(r=>
      (!p.get('class')||String(r.class_id)===p.get('class'))&&(history?isArchived(r):!isArchived(r)||p.get('archived')==='1')&&
      (p.get('attention')!=='1'||r.attention_items>0||r.status==='unavailable')&&query.every(w=>`${r.class_name} ${r.task_name} ${r.term}`.toLocaleLowerCase().includes(w)));
  }
  function progress(r){
    if(stale||r.status==='unavailable'||!Number.isFinite(r.submitted)||!Number.isFinite(r.expected))return '<strong data-visual-number="submitted">—</strong><span class="tiny muted">提交状态暂不可用</span>';
    const ratio=r.expected>0?Math.min(100,Math.max(0,r.submitted/r.expected*100)):0;
    return `<strong data-visual-number="submitted">${r.submitted} / ${r.expected} 人</strong><span class="tiny muted">已交 / 应交</span><span class="workbench-progress" aria-hidden="true"><span class="workbench-progress-fill" style="--progress:${ratio}%"></span></span>`;
  }
  const todoTypes=[
    ['upload-unknown','响应待确认','张','核对上传记录','amber'],
    ['upload-failed','上传失败','张','处理上传失败','red'],
    ['grading_failed','批改失败','份','查看失败答卷','red'],
    ['ai_confirm','待确认 AI 建议','份','集中复核','blue'],
    ['identity','待归属照片','张','确认归属','amber'],
    ['question','识别不确定','题','核对题目','blue'],
    ['ungraded','待批改答卷','份','查看待批改','amber'],
    ['missing','未交学生','人','查看未交名单','']
  ];
  function todoList(){
    if(!isHome())return;
    const all=new URLSearchParams(location.search).get('todos')==='all';
    const active=activeRows();
    overview(active);
    const localIssues=new Map(active.map(r=>[r.id,Workspace.uploadIssues(r.id)]));
    const tasks=todoTypes.flatMap(([kind,label,unit,action,tone])=>active.flatMap(r=>{
      const assignment=`/assignments/${r.id}`;
      const issues=localIssues.get(r.id);
      const first=r.first_uncertain;
      const count={'upload-unknown':issues.unknown,'upload-failed':issues.failed,grading_failed:r.failed,
        ai_confirm:r.pending_ai_confirmations||0,
        identity:r.pending_identity_photos,question:r.uncertain_questions,ungraded:r.ungraded,missing:r.expected-r.submitted}[kind];
      const local=kind.startsWith('upload-');
      if(!Number.isFinite(count)||count<=0||(!local&&(stale||r.status==='unavailable')))return [];
      let href=`${assignment}?tab=attention&a.kind=${kind}`;
      if(local)href=`${assignment}?tab=upload#batch-progress`;
      else if(kind==='ai_confirm')href=`${assignment}?tab=grades#scoring-overview`;
      else if(kind==='missing')href=`${assignment}?tab=grades&g.view=not_uploaded`;
      else if(kind==='question'&&first?.submission_id&&first.question_id){
        const params=new URLSearchParams({question:first.question_id,filter:'uncertain',attention:'1',queue:'assignment'});
        href=`/submissions/${first.submission_id}?${params}`;
      }
      return [`<li class="workbench-todo" data-todo-kind="${kind}">
        <div class="workbench-todo-name">${badge(label,tone)} <strong>${escapeHTML(r.task_name)}</strong><small>${escapeHTML(r.class_name)}${local?' · 此浏览器会话':''}</small></div>
        <strong class="workbench-todo-count">${numberText(count)} ${unit}</strong>
        <a id="todo-${kind}-${r.id}" class="btn small ${kind==='question'?'primary':''}" data-nav href="${escapeHTML(href)}">${action}</a>
      </li>`];
    }));
    const unknown=stale||active.some(r=>r.status==='unavailable');
    const message=unknown?'部分状态暂不可用，请重新读取。':!rows.length?'还没有班级作业。':
      !active.length?'归档作业可在作业管理查看。':
      active.some(r=>r.processing>0)?'作业正在后台处理，完成后可查看成绩。':'当前没有待处理事项，可在作业列表查看成绩。';
    const shown=all?tasks:tasks.slice(0,visibleTodoCount);
    const html=(unknown||!shown.length?`<p class="workbench-todo-message${!unknown&&active.length&&!active.some(r=>r.processing>0)?' is-complete':''}${unknown?' notice warn':''}" role="status">${message}</p>`:'')+
      (shown.length?`<ul class="workbench-todo-list">${shown.join('')}</ul>`:'')+
      (tasks.length>visibleTodoCount?`<div class="workbench-todo-footer"><span class="muted">显示 ${shown.length} / ${tasks.length} 条</span><button class="btn small" id="workbench-toggle-todos" data-workbench-todos aria-expanded="${all}">${all?'收起待办':'查看全部待办'}</button></div>`:'');
    replaceVisualContent($('#workbench-todos'),html);
  }
  function table() {
    const p=new URLSearchParams(location.search),matching=matchingRows();
    const shown=p.get('all')==='1'?matching:matching.slice(0,20),body=$('#workbench-results');if(!body)return;
    body.innerHTML=shown.length?`<div class="workbench-cards">${shown.map(r=>`<article class="workbench-assignment" data-workbench-row="${r.id}"><span class="class-monogram" aria-hidden="true">${escapeHTML([...r.class_name].slice(0,2).join(''))}</span><div class="workbench-assignment-title"><a data-nav data-workbench-title id="assignment-title-${r.id}" href="/assignments/${r.id}?tab=grades"><strong>${escapeHTML(r.task_name)}</strong></a> ${kindBadges(r.task_kinds)}<p class="muted">${escapeHTML(r.class_name)} · ${escapeHTML(r.term||'本次作业')} · ${dateText(r.created_at)}${r.class_archived?' · 班级已归档':r.archived?' · 已归档':''}</p><div data-workbench-status>${status(r)}</div></div><div class="workbench-submitted" data-workbench-submitted>${progress(r)}</div><div data-workbench-actions>${actions(r)}</div></article>`).join('')}</div>`:empty(rows.length?'没有符合条件的作业':'还没有班级作业',rows.length?'试试清空筛选或查看全部作业。':'新建作业并布置给班级后，就会出现在这里。',rows.length?'<button class="btn" data-workbench-reset>清空筛选</button>':'<a class="btn primary" href="/tasks/new?workflow=1" data-nav>新建并布置作业</a>');
    $('#workbench-count').textContent=`显示 ${shown.length} / ${matching.length} 次班级作业${p.get('all')==='1'?'':' · 默认最多20条'}`;
    $('#workbench-all').hidden=matching.length<=20&&p.get('all')!=='1';
    $('#workbench-all').textContent=p.get('all')==='1'?'收起为最近20条':'全部作业';
    for(const link of $$('[data-workbench-view]')){
      const params=new URLSearchParams(p);
      if(link.dataset.workbenchView==='history')params.set('view','history');
      else params.delete('view');
      link.href='/assignments'+(params.size?'?'+params:'');
    }
    p.get('all')==='1'?p.delete('all'):p.set('all','1');
    $('#workbench-all').setAttribute('href','/assignments'+(p.size?'?'+p:''));
  }
  function actions(r){
    const assignment=`/assignments/${r.id}`;
    const active=!isArchived(r);
    const archive=r.class_archived?'':`<button type="button" class="btn small" data-workbench-archive="${r.id}">${r.archived?'恢复作业':'归档本次作业'}</button>`;
    return `<div class="button-row">${active?`<a class="btn small" data-nav id="assignment-upload-${r.id}" href="${assignment}?tab=upload">上传照片</a>${r.attention_items?`<a class="btn small primary" data-nav id="assignment-attention-${r.id}" href="${assignment}?tab=attention">核对异常</a>`:''}`:''}<a class="btn small ${!active||!r.attention_items?'primary':''}" data-nav id="assignment-grades-${r.id}" href="${assignment}?tab=grades">查看成绩</a><a class="btn small" data-nav id="assignment-analysis-${r.id}" href="${assignment}/analysis">班级讲评</a>${archive}</div>`;
  }
  async function toggleArchive(button){
    const row=rows.find(r=>r.id===Number(button.dataset.workbenchArchive));
    if(!row)return;
    const archived=!row.archived;
    await busyAction(button,async()=>{
      await api(`/api/assignments/${row.id}`,{method:'PATCH',body:{archived}});
      row.archived=archived;
      rows=[...rows];latest=rows;
      table();
      ($(`[data-workbench-archive="${row.id}"]`)||$('[data-home-param="archived"]'))?.focus();
      toast(archived?'本次作业已归档，可在「历史作业」中查看和恢复。':'作业已恢复。');
    });
  }
  function status(r){return stale||r.status==='unavailable'?badge('状态暂不可用','amber'):`<div class="recognition-status">${badge(`已计分 ${numberText(r.completed)} 份`)}${r.pending_ai_confirmations?badge(`AI 建议待确认 ${numberText(r.pending_ai_confirmations)} 份`,'blue'):''}${r.attention_items?badge(`${r.attention_items} 项待核对`,'amber'):r.processing?'':`<span class="tiny muted">${r.submitted===0?'尚未收到答卷':r.pending_ai_confirmations?'请核对后采纳建议分':'未发现识别异常'}</span>`}${r.processing?badge(`处理中 ${r.processing} 项`,'blue','data-processing'):''}</div>`;}
  function overview(active){
    const panel=$('#workbench-overview');
    if(stale){
      replaceVisualContent(panel,'<strong>工作概览暂不可用</strong>');
      return;
    }
    let partial=false;
    const metrics=[['ai_confirm','待确认 AI 建议','份','pending_ai_confirmations'],['question','识别不确定','题','uncertain_questions'],['identity','待确认归属','张','pending_identity_photos']];
    const html=metrics.map(([kind,label,unit,field])=>{
      const known=active.filter(r=>r.status==='ok'&&Number.isFinite(r[field]));
      const missing=known.length<active.length;
      partial ||= missing;
      const count=known.reduce((sum,r)=>sum+r[field],0);
      const text=`${label} <strong>${missing?(known.length?`已知 ${count} ${unit}`:'暂不可用'):`${count} ${unit}`}</strong>`;
      return count?`<button class="btn small" type="button" data-workbench-metric="${kind}">${text}</button>`:`<span>${text}</span>`;
    }).join('');
    replaceVisualContent(panel,html+(partial?'<small>部分作业状态暂不可用</small>':''));
  }
  function recent(){
    const recentRows=activeRows().sort((a,b)=>String(b.created_at).localeCompare(String(a.created_at))||b.id-a.id).slice(0,3);
    const html=recentRows.map(r=>`<li class="workbench-recent-row"><div><strong>${escapeHTML(r.task_name)}</strong><small>${escapeHTML(r.class_name)} · ${stale||r.status!=='ok'?'提交状态暂不可用':`${numberText(r.submitted)} / ${numberText(r.expected)} 人已交`}</small></div><div class="button-row"><a class="btn small" id="recent-grades-${r.id}" href="/assignments/${r.id}?tab=grades" data-nav>成绩</a><a class="btn small" id="recent-analysis-${r.id}" href="/assignments/${r.id}/analysis" data-nav>讲评</a></div></li>`).join('');
    replaceVisualContent($('#workbench-recent'),html?`<ul>${html}</ul>`:`<p class="workbench-todo-message">${stale?'近期作业暂不可用。':'暂无近期作业。'}</p>`);
  }
  function recentPractice(){
    const host=$('#workbench-practice');if(!host)return;
    if(!practiceSessions){replaceVisualContent(host,'<p class="workbench-todo-message">正在读取近期单独批改…</p>');return;}
    const items=practiceSessions.slice(0,3);
    const html=items.map(s=>{
      const score=s.teacher_final_score_cents!=null?`教师分 ${numberText(s.teacher_final_score_cents/100)}/${numberText(s.points)}`:s.suggested_score_cents!=null?`AI ${numberText(s.suggested_score_cents/100)}/${numberText(s.points)}`:'待评分';
      return `<li class="workbench-recent-row"><div><strong>${escapeHTML(kindTags[s.kind]||s.kind)}</strong> · ${badge(score,s.teacher_final_score_cents!=null?'green':s.suggested_score_cents!=null?'blue':'')}<small>${escapeHTML((s.title||'未填写原题').slice(0,36))} · ${dateText(s.created_at)}</small></div><div class="button-row"><a class="btn small" href="/practice?id=${s.id}" data-nav>查看</a></div></li>`;
    }).join('');
    replaceVisualContent(host,html?`<ul>${html}</ul>`:'<p class="workbench-todo-message">还没有单独批改记录，可直接粘贴文本或拍照试批作文、上海概要与中译英。</p>');
  }
  function homeShell(){
    $('#breadcrumb').textContent='工作台 / 英语智能批改';
    const hasPractice=!!$('meta[name=practice-enabled]');
    $('#main').innerHTML=heading('教师工作台','支持班级全班批改（作文、上海概要、中译英、默写）与单份文字 / 拍照速批。')+
      `<nav class="workbench-quick" aria-label="快捷操作">
        <a class="btn primary" href="/tasks/new?workflow=1" data-nav>新建作业</a>
        ${hasPractice?'<a class="btn" href="/practice" data-nav>单独文字批改</a><a class="btn" href="/practice/image" data-nav>拍照图片批改</a>':''}
        <button class="btn" id="workbench-upload" type="button" data-workbench-upload>上传班级答卷</button>
        <a class="btn" href="/classes" data-nav>管理班级</a>
      </nav>
      <div id="workbench-overview" class="workbench-overview" role="region" aria-label="工作概览"></div>
      <p id="workbench-update" class="notice" role="status" hidden></p>
      <div class="workbench-home-grid">
        <section class="card workbench-tasks" aria-labelledby="workbench-todo-title"><div class="card-header"><h2 id="workbench-todo-title">待处理任务</h2></div><div id="workbench-todos"></div></section>
        <section class="card workbench-recent" aria-labelledby="workbench-recent-title"><div class="card-header"><h2 id="workbench-recent-title">近期班级作业</h2></div><div id="workbench-recent"></div><div class="workbench-library-footer"><a class="btn small" href="/assignments" data-nav>查看全部作业</a></div></section>
      </div>
      ${hasPractice?'<section class="card workbench-recent" style="margin-top:16px" aria-labelledby="workbench-practice-title"><div class="card-header"><h2 id="workbench-practice-title">最近单独批改</h2><div class="button-row"><a class="btn small" href="/practice" data-nav>进入单独批改</a><a class="btn small" href="/practice/image" data-nav>图片批改</a></div></div><div id="workbench-practice"></div></section>':''}`;
    todoList();recent();if(hasPractice)recentPractice();
  }
  function libraryShell(){
    const p=new URLSearchParams(location.search),classes=[...new Map(rows.map(r=>[r.class_id,r.class_name])).entries()];
    const history=p.get('view')==='history';
    $('#breadcrumb').textContent='作业管理';
    $('#main').innerHTML=heading('作业管理','','<a class="btn primary" href="/tasks/new?workflow=1" data-nav>新建作业</a>')+
      `<nav class="workspace-nav" aria-label="作业视图"><a data-nav href="/assignments" data-workbench-view="all" ${history?'':'aria-current="page"'}>全部作业</a><a data-nav href="/assignments?view=history" data-workbench-view="history" ${history?'aria-current="page"':''}>历史作业</a><a href="/tasks" data-nav>试题模板与复用</a></nav>
      <p id="workbench-update" class="notice" role="status" hidden></p>
      <section class="card workbench-library" id="workbench-library"><div class="card-header"><div><h2>班级作业列表</h2><p id="workbench-count" role="status" aria-live="polite"></p></div><a class="btn small" id="workbench-all" href="/assignments?all=1" data-nav>全部作业</a></div>
      <div class="workbench-filters"><label class="field">班级<select id="workbench-class" data-home-param="class"><option value="">全部班级</option>${classes.map(([id,name])=>`<option value="${id}" ${String(id)===p.get('class')?'selected':''}>${escapeHTML(name)}</option>`).join('')}</select></label><label class="field recognition-search">搜索作业<input id="workbench-search" data-home-param="q" type="search" maxlength="120" value="${escapeHTML(p.get('q')||'')}" placeholder="班级、作业名称或学期"></label>
      <label class="inline-check"><input data-home-param="attention" type="checkbox" ${p.get('attention')==='1'?'checked':''}>只看待核对</label>
      ${history?'':`<label class="inline-check"><input data-home-param="archived" type="checkbox" ${p.get('archived')==='1'?'checked':''}>包含归档记录</label>`}</div><div id="workbench-results"></div></section>`;table();
  }
  function uploadHref(id){return `/assignments/${id}?tab=upload`;}
  async function openUpload(){
    if(document.querySelector('#choose-upload'))return;
    const button=$('#workbench-upload'),version=state.routeVersion;
    const dialog=document.createElement('dialog');
    dialog.id='choose-upload';
    dialog.setAttribute('aria-labelledby','choose-upload-title');
    dialog.innerHTML='<div class="dialog-header"><h2 id="choose-upload-title">选择本次作业</h2></div><p id="choose-upload-content" role="status">正在读取可上传作业…</p><form method="dialog"><button class="btn">关闭</button></form>';
    document.body.append(dialog);
    dialog.addEventListener('close',()=>{dialog.remove();button?.focus({preventScroll:true});},{once:true});
    dialog.showModal();
    const content=$('#choose-upload-content');
    const response=await api('/api/workbench/assignments').catch(()=>null);
    if(!dialog.open||state.routeVersion!==version)return;
    const list=response?.assignments.filter(r=>!isArchived(r)&&r.status==='ok'&&Number.isSafeInteger(r.id))||[];
    if(!response||(!list.length&&response.assignments.some(r=>!isArchived(r)&&r.status!=='ok'))){content.textContent='暂时无法读取可上传的作业，请稍后重试。';return;}
    if(list.length===1){dialog.close();await navigate(uploadHref(list[0].id));return;}
    if(!list.length){
      content.innerHTML='请先<a href="/tasks/new?workflow=1" data-upload-choice>新建并布置作业</a>。';
    }else{
      content.outerHTML=`<div id="choose-upload-content"><label class="field">班级与作业<select id="choose-upload-id">${list.map(r=>`<option value="${r.id}">${escapeHTML(r.class_name)} · ${escapeHTML(r.task_name)}</option>`).join('')}</select></label><div class="button-row"><button class="btn primary" type="button" data-upload-choice>前往上传</button></div></div>`;
    }
    dialog.addEventListener('click',async event=>{
      const choice=event.target.closest('[data-upload-choice]');
      if(!choice)return;
      event.preventDefault();
      const id=Number($('#choose-upload-id')?.value);
      if(list.length&&!list.some(row=>row.id===id))return;
      dialog.close();
      await navigate(list.length?uploadHref(id):'/tasks/new?workflow=1');
    });
  }
  function showReadError(){
    const panel=$('#workbench-update');
    panel.hidden=false;
    panel.innerHTML='状态暂不可用。 <button class="btn small" type="button" data-workbench-retry>重新读取</button>';
    if(isHome()){todoList();recent();}
    else for(const row of $$('[data-workbench-row]')){
      replaceVisualContent($('[data-workbench-status]',row),status({}));
      replaceVisualContent($('[data-workbench-submitted]',row),progress({}));
    }
  }
  function schedule(version){clearTimeout(timer);timer=setTimeout(async()=>{
    if(version!==state.routeVersion)return;
    const interacting=()=>state.busy||$('#choose-upload')?.open||document.hidden||hasListInteraction()||document.activeElement?.matches('a,button,summary');
    if(interacting()){schedule(version);return;}
    const previous=rows;
    try{
      const data=await api('/api/workbench/assignments');
      if(version!==state.routeVersion)return;
      if(previous!==rows||interacting()){schedule(version);return;}
      latest=data.assignments;rows=latest;stale=false;
      const panel=$('#workbench-update');
      if(isHome()){
        order=sorted(rows).map(r=>r.id);
        todoList();recent();panel.hidden=true;
      }else{
        const visible=matchingRows().slice(0,new URLSearchParams(location.search).get('all')==='1'?rows.length:20).map(r=>r.id);
        const displayed=$$('[data-workbench-row]').map(row=>Number(row.dataset.workbenchRow));
        if(JSON.stringify(visible)!==JSON.stringify(displayed))table();
        for(const el of $$('[data-workbench-row]')){
          const r=rows.find(r=>r.id===Number(el.dataset.workbenchRow));
          replaceVisualContent($('[data-workbench-status]',el),status(r));
          replaceVisualContent($('[data-workbench-actions]',el),actions(r));
          replaceVisualContent($('[data-workbench-submitted]',el),progress(r));
        }
        const changed=JSON.stringify(sorted(rows).map(r=>r.id))!==JSON.stringify(order);
        panel.hidden=!changed;
        panel.innerHTML=changed?'列表有更新。 <button class="btn small" type="button" data-workbench-refresh>刷新列表</button>':'';
      }
    }catch(error){
      if(version!==state.routeVersion)return;
      if(previous===rows&&!interacting()){stale=true;showReadError();}
    }
    schedule(version);
  },3000);}
  async function render(){
    if(isHome()&&legacyList())Nav.relocate('/assignments'+location.search+location.hash);
    const version=state.routeVersion;
    clearTimeout(timer);
    try{
      const data=await api('/api/workbench/assignments');if(version!==state.routeVersion)return;
      rows=data.assignments;latest=rows;stale=false;order=sorted(rows).map(r=>r.id);
    }catch(error){if(version!==state.routeVersion)return;stale=true;}
    if(isHome())homeShell();else libraryShell();
    if(isHome()&&$('meta[name=practice-enabled]')){
      api('/api/practice').then(d=>{if(version===state.routeVersion&&isHome()){practiceSessions=d.sessions||[];recentPractice();}}).catch(()=>{if(version===state.routeVersion&&isHome()){practiceSessions=[];recentPractice();}});
    }
    if(stale)showReadError();
    schedule(version);
  }
  function openQuickCreateClass(){
    let dlg=$('#quick-create-class-dialog');
    if(!dlg){
      dlg=document.createElement('dialog');dlg.id='quick-create-class-dialog';dlg.className='practice-feedback-dialog';
      dlg.innerHTML=`<div class="practice-feedback-head"><strong>快速新建班级并导入学生</strong><button type="button" class="btn small" data-qcc-close>关闭</button></div>
        <form class="practice-feedback-body" id="quick-create-class-form">
          <label class="field">班级名称（必填）<input name="name" required maxlength="120" placeholder="例如：高三(1)班 或 批量测试班"></label>
          <label class="field">学年 / 学期（选填）<input name="term" maxlength="120" placeholder="例如：2026秋"></label>
          <div class="tc-mode-tabs" role="group" aria-label="学生名单录入方式">
            <button type="button" class="tc-mode-tab" data-qcc-mode="file" aria-pressed="true">上传 Excel / CSV</button>
            <button type="button" class="tc-mode-tab" data-qcc-mode="paste" aria-pressed="false">粘贴 / 手动输入</button>
          </div>
          <div id="qcc-file-box" class="form-grid">
            <label class="field">选择 Excel（.xlsx）或 CSV 文件（≤2 MB，自动识别学号/编号与姓名列）
              <input type="file" name="file" accept=".xlsx,.csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,text/csv">
            </label>
            <label class="field" id="qcc-sheet-wrap" hidden>Excel 工作表
              <select name="sheet_name" disabled><option value="">默认首个可见工作表</option></select>
            </label>
            <details>
              <summary class="tiny muted" style="cursor:pointer">多列表格或表头设置（默认自动识别）</summary>
              <div class="class-inline-form class-spacing">
                <label class="inline-check"><input name="mapping" type="checkbox">手动指定列</label>
                <label class="field">编号在第几列<input name="code_column" type="number" value="1" min="1" max="50" step="1"></label>
                <label class="field">姓名在第几列<input name="name_column" type="number" value="2" min="1" max="50" step="1"></label>
                <label class="field">第一行处理<select name="has_header"><option value="auto">自动识别常见表头</option><option value="true">首行是标题，跳过</option><option value="false">首行就是学生，保留</option></select></label>
              </div>
            </details>
          </div>
          <div id="qcc-paste-box" hidden>
            <label class="field">学生名单（每行一位：学号 姓名，或仅填姓名）
              <textarea name="roster" rows="5" placeholder="01 张三&#10;02 李四&#10;03 王五"></textarea>
            </label>
          </div>
          <div class="button-row">
            <button type="button" class="btn small soft" data-qcc-sample hidden>填入 3 名示例学生</button>
            <button type="submit" class="btn primary small">创建班级并导入</button>
            <span id="qcc-status" class="tiny muted" role="status"></span>
          </div>
        </form>`;
      document.body.append(dlg);
      let mode='file',pendingClass=null;
      const form=dlg.querySelector('#quick-create-class-form');
      const statusEl=dlg.querySelector('#qcc-status');
      const fileBox=dlg.querySelector('#qcc-file-box');
      const pasteBox=dlg.querySelector('#qcc-paste-box');
      const sheetWrap=dlg.querySelector('#qcc-sheet-wrap');
      const sheetSelect=form.elements.sheet_name;
      const sampleBtn=dlg.querySelector('[data-qcc-sample]');
      const setMode=next=>{
        mode=next;
        dlg.querySelectorAll('[data-qcc-mode]').forEach(btn=>btn.setAttribute('aria-pressed',String(btn.dataset.qccMode===next)));
        fileBox.hidden=next!=='file';
        pasteBox.hidden=next!=='paste';
        sampleBtn.hidden=next!=='paste';
        statusEl.textContent='';
      };
      const resetSheet=()=>{
        sheetSelect.innerHTML='<option value="">默认首个可见工作表</option>';
        sheetSelect.disabled=true;
        sheetWrap.hidden=true;
      };
      const closeDialog=()=>{
        const createdId=pendingClass?.id;
        pendingClass=null;
        resetSheet();
        dlg.close();
        if(createdId)mountCreation(String(createdId));
      };
      dlg.addEventListener('click',e=>{
        const modeBtn=e.target.closest('[data-qcc-mode]');
        if(modeBtn){setMode(modeBtn.dataset.qccMode);return;}
        if(e.target.closest('[data-qcc-close]')||e.target===dlg)closeDialog();
      });
      form.elements.file.addEventListener('change',()=>{resetSheet();statusEl.textContent='';});
      sampleBtn.addEventListener('click',()=>{
        if(!form.elements.name.value.trim())form.elements.name.value='批量测试班';
        form.elements.roster.value='01 张明\n02 李华\n03 王芳';
      });
      form.addEventListener('submit',async e=>{
        e.preventDefault();
        const btn=form.querySelector('[type=submit]');
        const name=form.elements.name.value.trim(),term=form.elements.term.value.trim();
        const file=form.elements.file.files[0],raw=form.elements.roster.value.trim();
        if(!name){statusEl.textContent='请填写班级名称。';return;}
        if(mode==='file'&&file){
          if(/\.xls$/i.test(file.name)){statusEl.textContent='旧版 .xls 请在 Excel 中另存为 .xlsx 后上传。';return;}
          if(!/\.(xlsx|csv)$/i.test(file.name)||file.size>2*1024*1024){statusEl.textContent='请选择不超过 2 MB 的 Excel（.xlsx）或 CSV 文件。';return;}
        }
        btn.disabled=true;statusEl.textContent='正在创建班级…';
        try{
          if(!pendingClass||pendingClass.name!==name||pendingClass.term!==term){
            const created=await api('/api/classes',{method:'POST',body:{name,term}});
            pendingClass={id:created.id,name,term};
          }
          let added=0;
          if(mode==='file'&&file){
            statusEl.textContent='正在解析并导入名单…';
            const buildForm=commit=>{
              const fd=new FormData();
              fd.append('file',file);
              fd.append('commit',String(commit));
              if(!sheetSelect.disabled&&sheetSelect.value)fd.append('sheet_name',sheetSelect.value);
              if(form.elements.mapping.checked){
                fd.append('code_column',String(Number(form.elements.code_column.value)-1));
                fd.append('name_column',String(Number(form.elements.name_column.value)-1));
              }
              if(form.elements.has_header.value!=='auto')fd.append('has_header',form.elements.has_header.value);
              return fd;
            };
            const preview=await api(`/api/classes/${pendingClass.id}/import`,{method:'POST',body:buildForm(false)});
            if(preview.sheet_names){
              sheetSelect.innerHTML=preview.sheet_names.map(s=>`<option value="${escapeHTML(s)}">${escapeHTML(s)}</option>`).join('');
              sheetSelect.value=preview.sheet_name||'';
              sheetSelect.disabled=false;
              sheetWrap.hidden=preview.sheet_names.length<=1;
            }
            if(preview.errors?.length){
              const detail=typeof preview.errors[0]==='object'?(preview.errors[0].message||preview.errors[0].error||JSON.stringify(preview.errors[0])):preview.errors[0];
              throw new Error(`班级已建好，但名单校验未通过：${detail}`);
            }
            if(preview.new_count>0){
              const saved=await api(`/api/classes/${pendingClass.id}/import`,{method:'POST',body:buildForm(true)});
              added=saved.new_count||preview.new_count;
            }
          }else if(mode==='paste'&&raw){
            statusEl.textContent='正在导入学生…';
            const lines=raw.split(/\r?\n/).map(l=>l.trim()).filter(Boolean);
            for(let i=0;i<lines.length;i++){
              const parts=lines[i].split(/[\s,，\t]+/).filter(Boolean);
              const student_code=parts.length>=2?parts[0]:String(i+1).padStart(2,'0');
              const student_name=parts.length>=2?parts.slice(1).join(' '):parts[0];
              await api(`/api/classes/${pendingClass.id}/members`,{method:'POST',body:{student_code,name:student_name}});
              added++;
            }
          }
          const createdId=pendingClass.id;
          pendingClass=null;
          toast(added?`已创建「${name}」并导入 ${added} 名学生。`:`已创建「${name}」。`);
          form.reset();resetSheet();setMode('file');dlg.close();
          await mountCreation(String(createdId));
        }catch(err){statusEl.textContent=err.message;}
        finally{btn.disabled=false;}
      });
    }
    dlg.querySelector('#qcc-status').textContent='';
    if(typeof dlg.showModal==='function'){if(!dlg.open)dlg.showModal();}else dlg.setAttribute('open','');
  }
  async function mountCreation(forceClassId=''){
    const params=new URLSearchParams(location.search);
    const workflow=params.get('workflow')==='1',presetClass=forceClassId||params.get('class')||'';
    const version=state.routeVersion;
    const slot=$('#task-create-classes-slot')||$('#new-task-form');
    if(!slot)return;
    slot.innerHTML='<fieldset class="tc-class-box" id="new-task-classes"><legend>布置到班级</legend><span class="muted tiny">正在读取班级…</span></fieldset>';
    try{
      const data=await api('/api/classes');if(version!==state.routeVersion)return;
      const classes=data.classes.filter(c=>!c.archived);
      const legend=workflow?'布置到班级（至少选择一个）':'同时布置到班级（选填；不勾选则仅保存为试题模板）';
      const emptyGuide='<div class="notice" style="margin:0;width:100%;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap"><span>还没有班级，无法直接批量布置。可直接在此快速建班并导入测试学生，无需离开本页。</span><span class="button-row"><button type="button" class="btn small primary" data-workbench-quick-class>＋ 快速新建班级并导入学生</button><a class="btn small" href="/classes" data-nav>前往班级管理</a></span></div>';
      const addMoreBtn=classes.length?'<button type="button" class="btn small soft" data-workbench-quick-class>＋ 新建班级</button>':'';
      $('#new-task-classes').innerHTML=`<legend>${legend}</legend><div class="tc-class-choices">`+classes.map(c=>`<label class="inline-check"><input name="workflow_classes" type="checkbox" value="${c.id}" ${(presetClass?String(c.id)===presetClass:classes.length===1)?'checked':''}>${escapeHTML(c.name)}</label>`).join('')+(classes.length?addMoreBtn:emptyGuide)+'</div>';
      if(typeof TaskCreate!=='undefined'&&TaskCreate.updateSummary)TaskCreate.updateSummary();
    }
    catch(error){if(version===state.routeVersion)$('#new-task-classes').innerHTML=`<legend>班级读取失败</legend><p role="alert">${escapeHTML(error.message)}</p><button class="btn small" type="button" data-workbench-classes-retry>重新读取</button>`;}
  }
  document.addEventListener('input',e=>{const el=e.target;if(el.dataset.homeParam&&el.type==='search'&&!e.isComposing){const p=new URLSearchParams(location.search);el.value?p.set(el.dataset.homeParam,el.value):p.delete(el.dataset.homeParam);Nav.patchURL(p);table();}});
  document.addEventListener('compositionend',e=>{if(e.target.dataset.homeParam)e.target.dispatchEvent(new Event('input',{bubbles:true}));});
  document.addEventListener('change',e=>{const el=e.target;if(!el.dataset.homeParam||el.type==='search')return;const p=new URLSearchParams(location.search),value=el.type==='checkbox'?(el.checked?'1':''):el.value;value?p.set(el.dataset.homeParam,value):p.delete(el.dataset.homeParam);Nav.patchURL(p);table();});
  document.addEventListener('click',e=>{
    const b=e.target.closest('button');
    if(!b)return;
    if(b.hasAttribute('data-assignment-return')){Nav.backFromAssignment();return;}
    if(b.hasAttribute('data-workbench-upload')){openUpload();return;}
    if(b.dataset.workbenchMetric){
      const selector=`[data-todo-kind="${b.dataset.workbenchMetric}"] a`;
      if(!$(selector)){
        const p=new URLSearchParams(location.search);p.set('todos','all');Nav.patchURL(p);todoList();
      }
      $(selector)?.focus();
      return;
    }
    if(b.hasAttribute('data-workbench-archive')){toggleArchive(b);return;}
    if(b.hasAttribute('data-workbench-todos')){
      const p=new URLSearchParams(location.search);p.has('todos')?p.delete('todos'):p.set('todos','all');
      Nav.patchURL(p);todoList();$('#workbench-toggle-todos')?.focus();
    }else if(b.hasAttribute('data-workbench-retry'))render();
    else if(b.hasAttribute('data-workbench-classes-retry')){$('#new-task-classes')?.remove();mountCreation();}
    else if(b.hasAttribute('data-workbench-quick-class')){openQuickCreateClass();}
    else if(b.hasAttribute('data-workbench-reset'))navigate(location.pathname,true);
    else if(b.hasAttribute('data-workbench-refresh')){rows=latest||rows;order=sorted(rows).map(r=>r.id);table();$('#workbench-update').hidden=true;}
  });
  return {render,mountCreation,legacyList};
})();


