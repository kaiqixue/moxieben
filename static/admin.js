'use strict';
(() => {
  const csrf = document.querySelector('meta[name="csrf-token"]')?.content || '';
  const $ = s => document.querySelector(s);
  const $$ = s => [...document.querySelectorAll(s)];
  const esc = s => String(s ?? '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  const money = c => c == null ? '—' : String(Number((c / 100).toFixed(2)));
  const fmtDate = s => s ? String(s).replace('T', ' ').replace(/\+00:00|Z$/, ' UTC') : '—';
  const kindLabels = { essay: '作文', translation: '中译英', summary: '概要写作', summary_cloze: '概要填空' };
  const catLabels = {
    score_bias: '评分偏高/偏低',
    missing_or_copy: '要点遗漏或抄写误判',
    ocr_error: 'OCR 识别问题',
    ui_or_feature: '界面或功能建议',
    other: '其他问题',
  };
  const statusLabels = { open: '待处理', in_progress: '处理中', resolved: '已解决' };
  const statusPill = { open: 'is-err', in_progress: 'is-warn', resolved: 'is-ok' };
  const bandLabels = { b1: '一档', b2: '二档', b3: '三档', b4: '四档', b5: '五档', A: 'A档', B: 'B档', C: 'C档', D: 'D档', E: 'E档', F: 'F档' };
  const costEstimate = d => d.estimated_cost_rmb == null ? '费用未统计' : `¥${Number(d.estimated_cost_rmb).toFixed(4)}`;
  const usageNote = d => `已记录评分 ${d.usage_records || 0} 条 · 已估算 ${d.priced_calls || 0} 条 · 未估算 ${d.unpriced_calls || 0} 条`;
  const workKinds = by => Object.entries(by || {}).map(([k, n]) => `${esc(({...kindLabels, grammar:'语法', word:'单词', phrase:'短语', sentence:'句子'})[k] || k)} ${n}`).join(' · ') || '暂无已收答卷';

  let teachersCache = [];
  let overviewCache = null;
  let activeInspectTeacherId = null;

  async function api(url, opts = {}) {
    const headers = { ...(opts.headers || {}) };
    if (opts.method && opts.method !== 'GET') {
      headers['X-CSRF-Token'] = csrf;
    }
    let body = opts.body;
    if (body && typeof body === 'object' && !(body instanceof FormData)) {
      headers['Content-Type'] = 'application/json';
      body = JSON.stringify(body);
    }
    const res = await fetch(url, { ...opts, headers, body });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `请求失败 (${res.status})`);
    return data;
  }

  let toastTimer = null;
  function toast(msg, isError = false) {
    const el = $('#admin-toast');
    el.textContent = msg;
    el.classList.toggle('is-error', isError);
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 4000);
  }

  function renderOverview(d) {
    overviewCache = d;
    const rate = d.success_rate == null ? '—' : `${(d.success_rate * 100).toFixed(1)}%`;
    const delta = d.avg_score_delta_cents == null
      ? '—'
      : `${d.avg_score_delta_cents > 0 ? '+' : ''}${money(d.avg_score_delta_cents)} 分`;
    const work = d.work || {};
    const ocr = d.ocr || {};
    $('#admin-kpi-grid').innerHTML = `
      <article class="kpi-card">
        <span>教师账号</span>
        <strong>${d.teachers_active} / ${d.teachers_total}</strong>
        <small>近 7 日活跃 ${d.teachers_active_7d} 位 · 禁用 ${d.teachers_disabled}</small>
      </article>
      <article class="kpi-card">
        <span>正式作业已收答卷</span>
        <strong>${work.submissions_total || 0} 份</strong>
        <small>任务 ${work.tasks_total || 0} · 班级作业 ${work.assignments_total || 0} · 近 7 日新增 ${work.submissions_7d || 0}<br>批改完成 ${work.completed_total || 0} · 待核对答卷 ${work.attention_submissions || 0}<br>处理中 ${work.processing_total || 0} · 待归属照片 ${work.identity_photos || 0}</small>
      </article>
      <article class="kpi-card">
        <span>独立试批</span>
        <strong>${d.sessions_total} 份</strong>
        <small>近 7 日 ${d.sessions_7d} · ${workKinds(d.sessions_by_kind)}</small>
      </article>
      <article class="kpi-card">
        <span>已记录 AI 评分成功率</span>
        <strong>${rate}</strong>
        <small>成功 ${d.attempts_succeeded} · 失败 ${d.attempts_failed} · 未知 ${d.attempts_unknown}</small>
      </article>
      <article class="kpi-card">
        <span>教师反馈工单</span>
        <strong>${d.feedback_open} 待处理</strong>
        <small>处理中 ${d.feedback_in_progress} · 已解决 ${d.feedback_resolved} · 共 ${d.feedback_total}</small>
      </article>
      <article class="kpi-card">
        <span>教师 − AI 平均分差</span>
        <strong>${delta}</strong>
        <small>基于 ${d.comparisons_total} 份教师调分记录</small>
      </article>
      <article class="kpi-card">
        <span>已记录评分估算费用</span>
        <strong>${costEstimate(d)}</strong>
        <small>${Number(d.tokens_total || 0).toLocaleString()} 已记录 tokens<br>${usageNote(d)}<br>用量缺失 ${d.missing_usage_records || 0} 条 · 统计范围有限</small>
      </article>
      <article class="kpi-card">
        <span>已保存 OCR 识别记录</span>
        <strong>${ocr.records_total || 0} 条</strong>
        <small>成功 ${ocr.succeeded || 0} · 失败 ${ocr.failed || 0}<br>云服务 ${ocr.cloud_records || 0} · 本地 ${ocr.local_records || 0} · 来源未知 ${ocr.unknown_records || 0}<br>费用未统计 · 含复用记录</small>
      </article>
    `;

    const openBadge = $('#tab-open-badge');
    openBadge.textContent = String(d.feedback_open || 0);
    openBadge.hidden = !d.feedback_open;

    const failCount = (d.recent_failures || []).length;
    const failBadge = $('#tab-fail-badge');
    failBadge.textContent = String(failCount);
    failBadge.hidden = !failCount;

    const tbody = $('#admin-failures-tbody');
    tbody.innerHTML = failCount ? d.recent_failures.map(f => `
      <tr>
        <td>${esc(fmtDate(f.created_at))}</td>
        <td><strong>${esc(f.teacher_name || '—')}</strong><br><span class="muted small-text">${esc(f.teacher_email || '')}</span></td>
        <td>${esc(kindLabels[f.kind] || f.kind || '—')}</td>
        <td><span class="pill ${f.state === 'failed' ? 'is-err' : 'is-warn'}">${esc(f.state)}</span></td>
        <td><code>${esc(f.error_code || '—')}</code></td>
        <td>${f.practice_id ? `<button type="button" class="adm-btn small" data-inspect-session="${f.practice_id}">查看试卷 #${f.practice_id}</button>` : '<span class="muted small-text">非试批记录</span>'}</td>
      </tr>
    `).join('') : '<tr><td colspan="6" class="muted">近期没有失败或未知状态的评分任务。</td></tr>';
  }

  function renderTeachers() {
    const q = ($('#teacher-search')?.value || '').trim().toLowerCase();
    const list = teachersCache.filter(t => !q || t.name.toLowerCase().includes(q) || t.email.toLowerCase().includes(q));
    const tbody = $('#admin-teachers-tbody');
    tbody.innerHTML = list.length ? list.map(t => {
      const work = t.work || {};
      const ocr = t.ocr || {};
      const delta = t.avg_delta_cents == null ? '—' : `${t.avg_delta_cents > 0 ? '+' : ''}${money(t.avg_delta_cents)} 分 (${t.comparisons_count})`;
      const aiTag = serviceTag('AI', t.ai_source, t.ai_configured, t.ai_model, t.ai_check);
      const ocrTag = serviceTag('OCR', t.ocr_source, t.ocr_configured, t.ocr_provider, t.ocr_check);
      return `
        <tr>
          <td>
            <strong>${esc(t.name)}</strong> ${t.disabled ? '<span class="pill is-err">已禁用</span>' : '<span class="pill is-ok">正常</span>'}
            <br><span class="muted small-text">${esc(t.email)}</span>
            ${t.feedback_open ? `<br><span class="pill is-warn">${t.feedback_open} 条待处理反馈</span>` : ''}
          </td>
          <td>${esc(fmtDate(t.last_active_at))}</td>
          <td>
            <strong>${work.submissions_total || 0} 份正式答卷</strong> <span class="muted">/ 近7日 ${work.submissions_7d || 0}</span>
            <br><span class="muted small-text">任务 ${work.tasks_total || 0} · 班级作业 ${work.assignments_total || 0}<br>完成 ${work.completed_total || 0} · 待核对 ${work.attention_submissions || 0} · 处理中 ${work.processing_total || 0}<br>待归属照片 ${work.identity_photos || 0}<br>${workKinds(work.by_kind)}<br>独立试批 ${t.sessions_total} / 近7日 ${t.sessions_7d}</span>
          </td>
          <td>
            <span class="pill is-ok">${t.attempts_succeeded}</span>
            ${t.attempts_failed ? `<span class="pill is-err">失败 ${t.attempts_failed}</span>` : ''}
            ${t.attempts_unknown ? `<span class="pill is-warn">未知 ${t.attempts_unknown}</span>` : ''}
          </td>
          <td>${esc(delta)}</td>
          <td><strong>${costEstimate(t)}</strong><br><span class="muted small-text">${Number(t.tokens_total || 0).toLocaleString()} 已记录 tokens<br>${usageNote(t)}<br>用量缺失 ${t.missing_usage_records || 0} 条<br>OCR 记录 ${ocr.records_total || 0} · 成功 ${ocr.succeeded || 0} / 失败 ${ocr.failed || 0}<br>OCR 费用未统计</span></td>
          <td>${aiTag}<div class="muted small-text">姓名核验 · ${t.signature_policy==='platform'?'平台统一开启':t.signature_policy==='off'?'统一关闭':t.ai_enabled?'教师开启':'教师关闭'}</div><div class="muted small-text">批改复核${t.ai_enabled ? '已开启' : '已关闭'}</div><br>${ocrTag}</td>
          <td class="admin-actions-cell">
            <button type="button" class="adm-btn small primary" data-inspect-teacher="${t.id}" data-teacher-name="${esc(t.name)}">抽查记录</button>
            <button type="button" class="adm-btn small" data-reset-pwd="${t.id}" data-teacher-name="${esc(t.name)}">重置密码</button>
            <button type="button" class="adm-btn small ${t.disabled ? '' : 'danger'}" data-toggle-disable="${t.id}" data-disabled="${t.disabled ? '1' : '0'}">${t.disabled ? '启用' : '禁用'}</button>
          </td>
        </tr>
      `;
    }).join('') : '<tr><td colspan="8" class="muted">暂无匹配的教师账号。</td></tr>';

    const select = $('#fb-filter-teacher');
    if (select) {
      const prev = select.value;
      select.innerHTML = '<option value="">全部老师</option>' + teachersCache.map(t => `<option value="${t.id}">${esc(t.name)} (${esc(t.email)})</option>`).join('');
      select.value = prev;
    }
  }

  function feedbackFilterQuery() {
    const params = new URLSearchParams();
    const status = $('#fb-filter-status').value;
    const category = $('#fb-filter-category').value;
    const kind = $('#fb-filter-kind').value;
    const teacher = $('#fb-filter-teacher').value;
    const q = $('#fb-filter-q').value.trim();
    if (status) params.set('status', status);
    if (category) params.set('category', category);
    if (kind) params.set('kind', kind);
    if (teacher) params.set('teacher_id', teacher);
    if (q) params.set('q', q);
    return params.toString();
  }

  function syncExportLinks() {
    const qs = feedbackFilterQuery();
    $('#fb-export-json').href = '/api/admin/feedback/export?format=json' + (qs ? '&' + qs : '');
    $('#fb-export-csv').href = '/api/admin/feedback/export?format=csv' + (qs ? '&' + qs : '');
  }

  async function loadFeedback() {
    syncExportLinks();
    const qs = feedbackFilterQuery();
    const data = await api('/api/admin/feedback' + (qs ? '?' + qs : ''));
    const items = data.items || [];
    const host = $('#admin-feedback-list');
    host.innerHTML = items.length ? items.map(f => {
      const ctx = f.context || {};
      const q = ctx.question || {};
      const wcfg = (() => { try { return typeof q.writing_config === 'string' ? JSON.parse(q.writing_config || '{}') : (q.writing_config || {}); } catch { return {}; } })();
      const aiScore = ctx.ai_score_cents != null ? `${money(ctx.ai_score_cents)} / ${ctx.points ?? '—'} 分` : '未出分';
      const tScore = f.teacher_score_cents != null ? `${money(f.teacher_score_cents)} / ${ctx.points ?? '—'} 分` : '未填写';
      const isClassroom = f.source === 'classroom';
      const refBadge = f.source==='site' ? '<span class="pill">网站反馈</span>' : isClassroom
        ? `<span class="pill is-ok">作业答卷 #${f.submission_id}${ctx.student_name ? ' · ' + esc(ctx.student_name) : ''}</span>`
        : `<span class="pill">单独试批 #${f.practice_id}</span>`;
      return `
        <article class="fb-card" data-fb-id="${f.id}">
          <div class="fb-card-head">
            <div class="fb-card-tags">
              <span class="pill ${statusPill[f.status] || ''}">${esc(statusLabels[f.status] || f.status)}</span>
              <span class="pill is-accent">${esc(catLabels[f.category] || f.category)}</span>
              <span class="pill">${esc(kindLabels[ctx.kind] || ctx.kind || '未知题型')}</span>
              ${refBadge}
              <strong>${esc(f.teacher_name)}</strong>
              <span class="muted small-text">${esc(f.teacher_email)}</span>
            </div>
            <div class="fb-card-meta">
              反馈 #${f.id} · ${esc(fmtDate(f.created_at))}
            </div>
          </div>
          <div class="fb-score-strip" ${f.source==='site'?'hidden':''}>
            <span><strong>AI 建议：</strong>${esc(aiScore)}</span>
            <span><strong>教师期望：</strong>${esc(tScore)}</span>
            <span><strong>模型：</strong>${esc(ctx.model || '—')}</span>
            <span><strong>规则版本：</strong>${esc(ctx.prompt_revision || ctx.prompt_version || '—')}</span>
            ${f.practice_id ? `<button type="button" class="adm-btn small" data-inspect-session="${f.practice_id}">抽查完整试卷 #${f.practice_id}</button>` : ''}
          </div>
          <p class="fb-card-message">${esc(f.message)}</p>
          <details class="fb-context-fold" ${f.source==='site'?'hidden':''}>
            <summary>展开自动绑定的试卷快照（原题 / 学生作答 / AI 评语）</summary>
            <div class="fb-context-grid">
              ${q.source_text ? `<div><strong>中文原题：</strong><pre class="fb-pre">${esc(q.source_text)}</pre></div>` : ''}
              ${wcfg.source_passage ? `<div><strong>阅读原文：</strong><pre class="fb-pre">${esc(wcfg.source_passage)}</pre></div>` : ''}
              ${q.context ? `<div><strong>题目要求：</strong><pre class="fb-pre">${esc(q.context)}</pre></div>` : ''}
              <div><strong>学生作答：</strong><pre class="fb-pre">${esc(ctx.transcript || '（空）')}</pre></div>
              ${ctx.ai_feedback ? `<div><strong>AI 总评：</strong><pre class="fb-pre">${esc(ctx.ai_feedback)}</pre></div>` : ''}
            </div>
          </details>
          <form class="fb-triage-form" data-triage-form="${f.id}" data-fb-source="${esc(f.source || 'practice')}">
            <select name="status" aria-label="更新状态">
              <option value="open" ${f.status === 'open' ? 'selected' : ''}>待处理</option>
              <option value="in_progress" ${f.status === 'in_progress' ? 'selected' : ''}>处理中</option>
              <option value="resolved" ${f.status === 'resolved' ? 'selected' : ''}>已解决</option>
            </select>
            <input type="text" name="admin_note" maxlength="2000" value="${esc(f.admin_note || '')}" placeholder="填写管理员处理备注（如：已纳入下版 Prompt 校准集）">
            <button type="submit" class="adm-btn small primary">保存处理</button>
          </form>
        </article>
      `;
    }).join('') : '<p class="muted">当前筛选条件下暂无教师反馈。</p>';
  }

  async function openTeacherSessions(uid, name) {
    activeInspectTeacherId = uid;
    $('#sessions-dialog-title').textContent = `抽查教师试批记录（只读）· ${name || '#' + uid}`;
    const kind = $('#sessions-kind-filter').value;
    const host = $('#admin-teacher-sessions-body');
    host.innerHTML = '<p class="muted">正在读取试批记录…</p>';
    const dialog = $('#admin-teacher-sessions-dialog');
    if (!dialog.open) dialog.showModal();
    try {
      const data = await api(`/api/admin/teachers/${uid}/sessions` + (kind ? `?kind=${encodeURIComponent(kind)}` : ''));
      const rows = data.sessions || [];
      host.innerHTML = rows.length ? `
        <div class="admin-table-wrap">
          <table class="admin-table">
            <thead>
              <tr>
                <th>试卷</th>
                <th>题型</th>
                <th>时间</th>
                <th>AI 建议 / 教师调分</th>
                <th>状态</th>
                <th>作答摘要</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              ${rows.map(s => `
                <tr>
                  <td><strong>#${s.practice_id}</strong>${s.feedback_count ? ` <span class="pill is-warn">${s.feedback_count}反馈</span>` : ''}</td>
                  <td>${esc(kindLabels[s.kind] || s.kind)}</td>
                  <td>${esc(fmtDate(s.created_at))}</td>
                  <td>${s.ai_score_cents != null ? `${money(s.ai_score_cents)}/${s.points}` : '—'}${s.teacher_score_cents != null ? `<br><span class="pill is-ok">师 ${money(s.teacher_score_cents)}</span>` : ''}</td>
                  <td><span class="pill ${s.latest_state === 'succeeded' ? 'is-ok' : s.latest_state === 'failed' ? 'is-err' : 'is-warn'}">${esc(s.latest_state)}</span></td>
                  <td class="small-text">${esc(s.transcript_preview || s.title || '—')}</td>
                  <td><button type="button" class="adm-btn small primary" data-inspect-session="${s.practice_id}">查看详情</button></td>
                </tr>
              `).join('')}
            </tbody>
          </table>
        </div>
      ` : '<p class="muted">该教师暂无匹配的试批记录。</p>';
    } catch (e) {
      host.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
    }
  }

  async function openSessionDetail(pid) {
    const dialog = $('#admin-session-detail-dialog');
    const host = $('#admin-session-detail-body');
    $('#session-detail-title').textContent = `试卷 #${pid} 详情（只读审计）`;
    host.innerHTML = '<p class="muted">正在读取试卷详情…</p>';
    if (!dialog.open) dialog.showModal();
    try {
      const d = await api(`/api/admin/sessions/${pid}`);
      const ai = d.ai_result || {};
      const comps = ai.component_reviews || {};
      const compHtml = Object.keys(comps).length ? Object.entries(comps).map(([k, v]) =>
        `<p><strong>${esc(k)} ${money(v.score_cents)} 分${v.band_id ? `（${esc(bandLabels[v.band_id] || v.band_id)}）` : ''}：</strong>${esc(v.reason || '')}</p>`
      ).join('') : '';
      const covHtml = (ai.coverage || []).length ? ai.coverage.map(c =>
        `<p><span class="pill">${esc(c.verdict)}</span> <strong>${esc(c.requirement || '')}</strong>${c.evidence ? ` — <span class="muted">${esc(c.evidence)}</span>` : ''}</p>`
      ).join('') : '';
      const copyHtml = (ai.copying_checks || []).length ? ai.copying_checks.map(c =>
        `<p><span class="pill is-warn">${esc(c.classification)}</span> <strong>${esc(c.student_quote || '')}</strong>${c.paraphrase_suggestion ? ` → 建议改写：${esc(c.paraphrase_suggestion)}` : ''}</p>`
      ).join('') : '';
      const fbHtml = (d.feedback_items || []).length ? d.feedback_items.map(f =>
        `<p><span class="pill ${statusPill[f.status] || ''}">${esc(statusLabels[f.status] || f.status)}</span> <strong>${esc(catLabels[f.category] || f.category)}：</strong>${esc(f.message)}</p>`
      ).join('') : '<p class="muted small-text">本题暂无教师反馈。</p>';

      host.innerHTML = `
        <div class="audit-section">
          <div class="audit-kv">
            <span><strong>教师：</strong>${esc(d.teacher?.name || '—')} (${esc(d.teacher?.email || '')})</span>
            <span><strong>题型：</strong>${esc(kindLabels[d.kind] || d.kind)} · 满分 ${esc(d.points)} 分</span>
            <span><strong>创建时间：</strong>${esc(fmtDate(d.created_at))}</span>
          </div>
          <div class="audit-kv">
            <span><strong>AI 建议分：</strong>${d.ai_score_cents != null ? money(d.ai_score_cents) + ' 分' : '未出分'}</span>
            <span><strong>教师调分：</strong>${d.comparison?.score_cents != null ? money(d.comparison.score_cents) + ' 分（' + esc(d.comparison.reason || '') + '）' : '未调分'}</span>
            <span><strong>模型：</strong>${esc(d.latest_attempt?.model || '—')}</span>
            <span><strong>版本：</strong>${esc(d.latest_attempt?.prompt_revision || ai.prompt_revision || ai.prompt_version || '—')}</span>
          </div>
        </div>
        <div class="audit-section">
          <h3>题目与材料</h3>
          ${d.question.source_text ? `<p><strong>中文原题：</strong>${esc(d.question.source_text)}</p>` : ''}
          ${d.question.context ? `<p><strong>写作要求：</strong>${esc(d.question.context)}</p>` : ''}
          ${d.question.source_passage ? `<pre class="fb-pre">${esc(d.question.source_passage)}</pre>` : ''}
        </div>
        <div class="audit-section">
          <h3>学生作答</h3>
          <pre class="fb-pre">${esc(d.transcript || '（空白）')}</pre>
        </div>
        <div class="audit-section">
          <h3>AI 批改详情</h3>
          <p>${esc(ai.feedback || '（暂无 AI 评语）')}</p>
          ${compHtml}
          ${covHtml ? `<h4>核心要点覆盖</h4>${covHtml}` : ''}
          ${copyHtml ? `<h4>照抄与改写检查</h4>${copyHtml}` : ''}
        </div>
        <div class="audit-section">
          <h3>关联反馈</h3>
          ${fbHtml}
        </div>
      `;
    } catch (e) {
      host.innerHTML = `<p class="muted">${esc(e.message)}</p>`;
    }
  }

  function checkText(check) {
    if (!check) return '尚未测试';
    const mode = check.mode === 'text' ? '文本' : '图片';
    return `${check.platform ? '平台' : '个人'}${mode}测试${check.ok ? '通过' : '失败'} · ${new Date(check.at).toLocaleString('zh-CN')}`;
  }

  function serviceTag(label, source, configured, model, check) {
    const style = !configured || !check ? 'is-warn' : check.ok ? 'is-ok' : 'is-err';
    return `<span class="pill ${style}">${label} · ${source === 'platform' ? '平台' : '个人'} · ${configured ? esc(model) : '配置不完整'}</span>
      <div class="muted small-text">${configured ? esc(checkText(check)) : ''}</div>`;
  }

  const ocrForm = $('#admin-ocr-form');
  async function loadAdminOcrSettings() {
    const cfg = await api('/api/admin/ocr-settings');
    ocrForm.elements.paddle_url.value = cfg.paddle_url;
    ocrForm.elements.paddle_model.value = cfg.paddle_model;
    ocrForm.elements.paddle_token.value = '';
    $('#ocr-key-status').textContent = cfg.paddle_token_configured ? '已配置' : '待填写';
    $('#ocr-status').textContent = checkText(cfg.check);
  }

  async function updateOcr(action) {
    const status = $('#ocr-status');
    const testing = action === 'test';
    if (testing && !confirm('将用已保存的配置识别系统样例图，可能产生费用。继续吗？')) return;
    if (action === 'restore' && !confirm('删除平台 OCR 覆盖配置，沿用服务器默认凭据和模型？')) return;
    const buttons = ocrForm.querySelectorAll('button');
    buttons.forEach(b => b.disabled = true);
    status.textContent = testing ? '正在识别样例图…' : '正在保存…';
    try {
      const body = action === 'restore' ? {restore:true} : {
        paddle_model:ocrForm.elements.paddle_model.value.trim(),
        paddle_token:ocrForm.elements.paddle_token.value.trim()
      };
      await api('/api/admin/ocr-settings' + (testing ? '/test' : ''), {method:'POST', body:testing ? {} : body});
      await refreshAll();
      if (!testing) status.textContent = '已保存。' + status.textContent;
    } catch (err) {
      status.textContent = err.message;
    } finally {
      buttons.forEach(b => b.disabled = false);
    }
  }

  ocrForm.addEventListener('submit', e => { e.preventDefault(); updateOcr('save'); });
  $('#test-platform-ocr').addEventListener('click', () => updateOcr('test'));
  $('#restore-platform-ocr').addEventListener('click', () => updateOcr('restore'));

  async function loadAdminAiSettings() {
    const form = $('#admin-ai-settings-form');
    if (!form) return;
    try {
      const cfg = await api('/api/admin/ai-settings');
      $('#admin-ai-status').textContent = checkText(cfg.check);
      form.elements.signature_policy.value = cfg.signature_policy;
      form.elements.enabled.checked = Boolean(cfg.enabled);
      form.elements.base_url.value = cfg.base_url || '';
      form.elements.model.value = cfg.model || '';
      form.elements.api_key.value = '';
      form.elements.clear_key.checked = false;
      const keyBadge = $('#admin-ai-key-status');
      if (keyBadge) keyBadge.textContent = cfg.api_key_configured ? '（已配置密钥，不展示明文）' : '（尚未配置密钥）';
    } catch (e) {
      const st = $('#admin-ai-status');
      if (st) st.textContent = e.message;
    }
  }

  async function refreshAll() {
    try {
      const [ov, ts] = await Promise.all([api('/api/admin/overview'), api('/api/admin/teachers')]);
      teachersCache = ts.teachers || [];
      renderOverview(ov);
      renderTeachers();
      await Promise.all([loadFeedback(), loadAdminAiSettings(), loadAdminOcrSettings()]);
    } catch (e) {
      toast(e.message, true);
    }
  }

  // Tab switching
  $$('.admin-tab').forEach(btn => {
    btn.addEventListener('click', () => {
      const tab = btn.dataset.tab;
      $$('.admin-tab').forEach(b => {
        const active = b.dataset.tab === tab;
        b.classList.toggle('is-active', active);
        b.setAttribute('aria-selected', String(active));
      });
      $$('.admin-panel').forEach(p => { p.hidden = p.id !== 'panel-' + tab; });
    });
  });

  // Feedback filters
  ['#fb-filter-status', '#fb-filter-category', '#fb-filter-kind', '#fb-filter-teacher'].forEach(sel => {
    $(sel)?.addEventListener('change', () => loadFeedback().catch(e => toast(e.message, true)));
  });
  let searchTimer = null;
  $('#fb-filter-q')?.addEventListener('input', () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => loadFeedback().catch(e => toast(e.message, true)), 250);
  });
  $('#fb-refresh-btn')?.addEventListener('click', () => refreshAll());
  $('#teachers-refresh-btn')?.addEventListener('click', () => refreshAll());
  $('#failures-refresh-btn')?.addEventListener('click', () => refreshAll());
  $('#teacher-search')?.addEventListener('input', renderTeachers);
  $('#sessions-kind-filter')?.addEventListener('change', () => {
    if (activeInspectTeacherId) openTeacherSessions(activeInspectTeacherId);
  });

  // Invitation codes are shown once, never placed in URLs or browser storage.
  async function loadInvitations() {
    const { invitations } = await api('/api/admin/invitations');
    const labels = { unused: '未使用', used: '已使用', revoked: '已撤销', expired: '已过期' };
    $('#invitations-tbody').innerHTML = invitations.length ? invitations.map(i => `
      <tr><td>#${i.id} ${esc(i.code_hint)}</td><td>${labels[i.status] || '未知'}</td>
      <td>${esc(new Date(i.expires_at * 1000).toLocaleString('zh-CN'))}</td>
      <td>${i.status === 'unused' ? `<button type="button" class="adm-btn small" data-revoke-invitation="${i.id}">撤销</button>` : '—'}</td></tr>
    `).join('') : '<tr><td colspan="4">尚未生成邀请码。</td></tr>';
  }
  $('#open-invitations-btn')?.addEventListener('click', async () => {
    $('#invitation-code').value = '';
    $('#invitation-result').hidden = true;
    $('#invitation-status').textContent = '正在读取…';
    $('#admin-invitations-dialog').showModal();
    try { await loadInvitations(); $('#invitation-status').textContent = ''; }
    catch (error) { $('#invitation-status').textContent = error.message; }
  });
  $('#admin-invitations-dialog')?.addEventListener('close', () => {
    $('#invitation-code').value = '';
    $('#invitation-result').hidden = true;
  });
  $('#generate-invitation-btn')?.addEventListener('click', async e => {
    const btn = e.currentTarget;
    btn.disabled = true;
    $('#invitation-status').textContent = '正在生成…';
    $('#invitation-code').value = '';
    $('#invitation-result').hidden = true;
    try {
      const { invitation } = await api('/api/admin/invitations', { method: 'POST', body: {} });
      $('#invitation-code').value = invitation.code;
      $('#invitation-result').hidden = false;
      $('#invitation-status').textContent = '已生成。请先复制并保存，关闭窗口后不会再次显示完整邀请码。';
      await loadInvitations();
    } catch (error) { $('#invitation-status').textContent = error.message; }
    finally { btn.disabled = false; }
  });
  $('#copy-invitation-btn')?.addEventListener('click', async () => {
    const code = $('#invitation-code').value;
    if (!code) return;
    try {
      await navigator.clipboard.writeText(`教师注册链接：${location.origin}/teacher/register\n邀请码：${code}\n7 天有效，仅限一位教师注册。`);
      $('#invitation-status').textContent = '已复制邀请码和注册链接，可发送给老师。';
    } catch (_) {
      $('#invitation-code').select();
      $('#invitation-status').textContent = '自动复制失败，请手动复制上方邀请码，并发送本站 /teacher/register 链接。';
    }
  });
  $('#invitations-tbody')?.addEventListener('click', async e => {
    const btn = e.target.closest('[data-revoke-invitation]');
    if (!btn || !confirm('确认撤销这个尚未使用的邀请码吗？')) return;
    btn.disabled = true;
    try {
      await api(`/api/admin/invitations/${btn.dataset.revokeInvitation}/revoke`, { method: 'POST', body: {} });
      await loadInvitations();
      $('#invitation-status').textContent = '邀请码已撤销。';
    } catch (error) { $('#invitation-status').textContent = error.message; btn.disabled = false; }
  });

  // Create teacher modal
  $('#open-create-teacher-btn')?.addEventListener('click', () => {
    $('#admin-create-teacher-form').reset();
    $('#create-teacher-status').textContent = '';
    $('#admin-create-teacher-dialog').showModal();
  });
  $('#admin-create-teacher-form')?.addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target, st = $('#create-teacher-status'), btn = f.querySelector('[type=submit]');
    btn.disabled = true; st.textContent = '创建中…';
    try {
      await api('/api/admin/teachers', {
        method: 'POST',
        body: { name: f.elements.name.value, email: f.elements.email.value, password: f.elements.password.value },
      });
      $('#admin-create-teacher-dialog').close();
      toast('教师账号已创建。');
      await refreshAll();
    } catch (err) {
      st.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  // Admin self-service password change
  $('#admin-change-pwd-btn')?.addEventListener('click', () => {
    $('#admin-change-pwd-form').reset();
    $('#admin-change-pwd-status').textContent = '';
    $('#admin-change-pwd-dialog').showModal();
  });
  $('#admin-change-pwd-form')?.addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target, st = $('#admin-change-pwd-status'), btn = f.querySelector('[type=submit]');
    btn.disabled = true; st.textContent = '保存中…';
    try {
      const res = await api('/api/account/password', {
        method: 'POST',
        body: {
          current_password: f.elements.current_password.value,
          new_password: f.elements.new_password.value,
          confirm_password: f.elements.confirm_password.value,
        },
      });
      $('#admin-change-pwd-dialog').close();
      toast(res.message || '管理员密码已修改。');
    } catch (err) {
      st.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  // Reset password modal
  $('#admin-reset-password-form')?.addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target, st = $('#reset-pwd-status'), btn = f.querySelector('[type=submit]');
    const uid = Number(f.elements.uid.value);
    btn.disabled = true; st.textContent = '保存中…';
    try {
      await api(`/api/admin/teachers/${uid}`, {
        method: 'PATCH',
        body: { password: f.elements.password.value },
      });
      $('#admin-reset-password-dialog').close();
      toast('密码已重置，原登录会话已退出。');
    } catch (err) {
      st.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  // Delegated clicks & triage submit
  document.addEventListener('click', async e => {
    if (e.target.closest('[data-close-dialog]')) {
      e.target.closest('dialog')?.close();
      return;
    }
    const inspectTeacher = e.target.closest('[data-inspect-teacher]');
    if (inspectTeacher) {
      $('#sessions-kind-filter').value = '';
      await openTeacherSessions(Number(inspectTeacher.dataset.inspectTeacher), inspectTeacher.dataset.teacherName);
      return;
    }
    const inspectSession = e.target.closest('[data-inspect-session]');
    if (inspectSession) {
      await openSessionDetail(Number(inspectSession.dataset.inspectSession));
      return;
    }
    const resetBtn = e.target.closest('[data-reset-pwd]');
    if (resetBtn) {
      const f = $('#admin-reset-password-form');
      f.reset();
      f.elements.uid.value = resetBtn.dataset.resetPwd;
      $('#reset-pwd-title').textContent = `重置密码 · ${resetBtn.dataset.teacherName}`;
      $('#reset-pwd-status').textContent = '';
      $('#admin-reset-password-dialog').showModal();
      return;
    }
    const toggleBtn = e.target.closest('[data-toggle-disable]');
    if (toggleBtn) {
      const uid = Number(toggleBtn.dataset.toggleDisable);
      const currentlyDisabled = toggleBtn.dataset.disabled === '1';
      if (!confirm(currentlyDisabled ? '确认重新启用该教师账号吗？' : '确认禁用该教师账号并强制踢下线吗？')) return;
      toggleBtn.disabled = true;
      try {
        await api(`/api/admin/teachers/${uid}`, { method: 'PATCH', body: { disabled: !currentlyDisabled } });
        toast(currentlyDisabled ? '账号已启用。' : '账号已禁用。');
        await refreshAll();
      } catch (err) {
        toast(err.message, true);
      } finally {
        toggleBtn.disabled = false;
      }
    }
  });

  document.addEventListener('submit', async e => {
    const form = e.target.closest('[data-triage-form]');
    if (!form) return;
    e.preventDefault();
    const fid = Number(form.dataset.triageForm);
    const btn = form.querySelector('[type=submit]');
    btn.disabled = true;
    try {
      await api(`/api/admin/feedback/${fid}`, {
        method: 'PATCH',
        body: { status: form.elements.status.value, admin_note: form.elements.admin_note.value, source: form.dataset.fbSource || 'practice' },
      });
      toast(`反馈 #${fid} 处理状态已更新。`);
      await refreshAll();
    } catch (err) {
      toast(err.message, true);
    } finally {
      btn.disabled = false;
    }
  });

  $('#admin-ai-settings-form')?.addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target, st = $('#admin-ai-status'), btn = f.querySelector('[type=submit]');
    btn.disabled = true; st.textContent = '正在保存…';
    try {
      const body = {
        enabled: f.elements.enabled.checked,
        signature_policy: f.elements.signature_policy.value,
        base_url: f.elements.base_url.value.trim(),
        model: f.elements.model.value.trim(),
        clear_key: f.elements.clear_key.checked,
      };
      if (f.elements.api_key.value.trim()) body.api_key = f.elements.api_key.value.trim();
      const saved = await api('/api/admin/ai-settings', { method: 'POST', body });
      f.elements.api_key.value = '';
      f.elements.clear_key.checked = false;
      const keyBadge = $('#admin-ai-key-status');
      if (keyBadge) keyBadge.textContent = saved.api_key_configured ? '（已配置密钥，不展示明文）' : '（尚未配置密钥）';
      await refreshAll();
      toast('平台共享 AI 配置已保存。');
    } catch (err) {
      st.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  $('#admin-ai-test-btn')?.addEventListener('click', async e => {
    const btn = e.currentTarget, st = $('#admin-ai-status');
    btn.disabled = true; st.textContent = '正在测试模型连通性…';
    try {
      const res = await api('/api/admin/ai-settings/test', { method: 'POST', body: {} });
      await refreshAll();
      st.textContent = `连通成功（模型：${res.model || '—'}）`;
      toast('平台 AI 服务连通测试成功。');
    } catch (err) {
      st.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });

  refreshAll();
})();
