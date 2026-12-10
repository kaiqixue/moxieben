"""Platform Administrator Console (/admin) — cross-teacher monitoring, feedback triage, spot-checking & account management."""
import csv
import io
import json
import time
from datetime import datetime, timedelta, timezone

from flask import Response, abort, g, jsonify, render_template, request
from werkzeug.security import generate_password_hash

import teacher_auth

FEEDBACK_STATUSES = ('open', 'in_progress', 'resolved')
CATEGORY_LABELS = {
    'score_bias': '评分偏高/偏低',
    'missing_or_copy': '要点遗漏或抄写误判',
    'ocr_error': 'OCR 识别问题',
    'ui_or_feature': '界面或功能建议',
    'other': '其他问题',
}
KIND_LABELS = {
    'essay': '作文',
    'translation': '中译英',
    'summary': '概要写作',
    'summary_cloze': '概要填空',
}


def _has_table(conn, name):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone())


def _safe_json(text, default=None):
    if default is None:
        default = {}
    if not text:
        return default
    if isinstance(text, (dict, list)):
        return text
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


def _extract_tokens(usage_raw):
    data = _safe_json(usage_raw, {})
    if not isinstance(data, dict):
        return 0
    if isinstance(data.get('total_tokens'), int):
        return max(0, data['total_tokens'])
    inner = data.get('usage')
    if isinstance(inner, dict) and isinstance(inner.get('total_tokens'), int):
        return max(0, inner['total_tokens'])
    pt = data.get('prompt_tokens')
    ct = data.get('completion_tokens')
    if isinstance(pt, int) and isinstance(ct, int):
        return max(0, pt + ct)
    return 0


def _score_cents_from_result(kind, result):
    if not isinstance(result, dict):
        return None
    if kind == 'translation':
        val = result.get('suggested_score_cents')
        if isinstance(val, int):
            return val
        val = result.get('suggested_score')
    else:
        val = result.get('score')
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        return round(val * 100)
    return None


def _latest_ai_result(conn, kind, submission_id, question_id):
    if kind == 'translation':
        if not _has_table(conn, 'translation_ai_runs'):
            return None
        row = conn.execute(
            'SELECT state,result_json,provider_metadata,error_code,created_at FROM translation_ai_runs '
            'WHERE submission_id=? AND question_id=? ORDER BY id DESC LIMIT 1',
            (submission_id, question_id),
        ).fetchone()
        if not row:
            return None
        return _safe_json(row['result_json'], None)
    row = conn.execute(
        "SELECT snapshot FROM review_events WHERE submission_id=? AND question_id=? "
        "AND json_extract(snapshot,'$.action')='writing_ai_result' ORDER BY id DESC LIMIT 1",
        (submission_id, question_id),
    ).fetchone()
    if not row:
        return None
    snap = _safe_json(row['snapshot'], {})
    return snap.get('result') if isinstance(snap.get('result'), dict) else None


def _cutoff_iso(days=7):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec='seconds')


def _teacher_config_summary(conn, uid):
    """Return ONLY non-secret configuration flags and model/provider names; never return keys or tokens."""
    if not _has_table(conn, 'settings'):
        return dict(ai_configured=False, ai_model='', ocr_configured=False, ocr_provider='')
    prefix = f'teacher:{uid}:'
    rows = {
        r['key'][len(prefix):]: r['value']
        for r in conn.execute('SELECT key,value FROM settings WHERE key LIKE ?', (prefix + '%',))
    }
    ai_raw = _safe_json(rows.get('ai_review'), {})
    ai_ok = bool(ai_raw.get('base_url') and ai_raw.get('model') and ai_raw.get('api_key'))
    ai_model = str(ai_raw.get('model') or '') if ai_ok else ''
    provider = str(rows.get('provider') or '')
    if provider == 'paddle_cloud':
        ocr_ok = bool(rows.get('paddle_token'))
    elif provider == 'openai_compatible':
        ocr_ok = bool(rows.get('base_url') and rows.get('model') and rows.get('api_key'))
    else:
        ocr_ok = False
    return dict(ai_configured=ai_ok, ai_model=ai_model, ocr_configured=ocr_ok, ocr_provider=provider if ocr_ok else '')


def register(app, db, stamp):
    before = set(app.view_functions)

    @app.get('/admin')
    def admin_console():
        return render_template(
            'admin.html',
            csrf_token=teacher_auth.csrf_token(app),
            admin_name=getattr(g, 'admin_name', '平台管理员'),
            practice_enabled=bool(app.config.get('PRACTICE_ENABLED')),
        )

    @app.get('/api/admin/overview')
    def admin_overview():
        since_7d = _cutoff_iso(7)
        with db() as conn:
            teachers = conn.execute("SELECT id,disabled_at FROM users WHERE role='teacher'").fetchall()
            teachers_total = len(teachers)
            teachers_disabled = sum(1 for t in teachers if t['disabled_at'] is not None)
            teachers_active = teachers_total - teachers_disabled

            sessions_total = 0
            sessions_7d = 0
            teachers_active_7d = 0
            sessions_by_kind = {'essay': 0, 'translation': 0, 'summary': 0, 'summary_cloze': 0}
            comparisons_total = 0
            deltas = []

            if _has_table(conn, 'practice_sessions'):
                rows = conn.execute(
                    "SELECT p.id,p.owner_id,p.submission_id,p.question_id,p.created_at,p.comparison,"
                    "CASE WHEN q.scoring_mode='translation' THEN 'translation' ELSE q.kind END AS kind "
                    "FROM practice_sessions p JOIN questions q ON q.id=p.question_id"
                ).fetchall()
                sessions_total = len(rows)
                active_ids = set()
                for r in rows:
                    k = r['kind']
                    if k in sessions_by_kind:
                        sessions_by_kind[k] += 1
                    if (r['created_at'] or '') >= since_7d:
                        sessions_7d += 1
                        active_ids.add(r['owner_id'])
                    comp = _safe_json(r['comparison'], {})
                    if isinstance(comp, dict) and isinstance(comp.get('score_cents'), int):
                        comparisons_total += 1
                        ai_res = _latest_ai_result(conn, k, r['submission_id'], r['question_id'])
                        ai_cents = _score_cents_from_result(k, ai_res)
                        if ai_cents is not None:
                            deltas.append(comp['score_cents'] - ai_cents)
                teachers_active_7d = len(active_ids)

            attempts_total = attempts_succeeded = attempts_failed = attempts_unknown = 0
            tokens_total = 0
            recent_failures = []
            if _has_table(conn, 'scoring_attempts'):
                for r in conn.execute('SELECT state,COUNT(*) AS c FROM scoring_attempts GROUP BY state'):
                    attempts_total += r['c']
                    if r['state'] == 'succeeded':
                        attempts_succeeded = r['c']
                    elif r['state'] == 'failed':
                        attempts_failed = r['c']
                    elif r['state'] == 'unknown':
                        attempts_unknown = r['c']
                if _has_table(conn, 'scoring_receipts'):
                    for r in conn.execute('SELECT usage_json FROM scoring_receipts'):
                        tokens_total += _extract_tokens(r['usage_json'])
                fail_rows = conn.execute(
                    "SELECT a.id,a.owner_teacher_id,a.submission_id,a.question_id,a.state,a.error_code,a.created_at,"
                    "u.name AS teacher_name,u.email AS teacher_email,"
                    "CASE WHEN q.scoring_mode='translation' THEN 'translation' ELSE q.kind END AS kind,"
                    "p.id AS practice_id "
                    "FROM scoring_attempts a "
                    "LEFT JOIN users u ON u.id=a.owner_teacher_id "
                    "LEFT JOIN questions q ON q.id=a.question_id "
                    "LEFT JOIN practice_sessions p ON p.submission_id=a.submission_id AND p.question_id=a.question_id "
                    "WHERE a.state IN ('failed','unknown') ORDER BY a.created_at DESC LIMIT 20"
                ).fetchall()
                recent_failures = [dict(r) for r in fail_rows]

            fb_total = fb_open = fb_progress = fb_resolved = 0
            if _has_table(conn, 'practice_feedback'):
                for r in conn.execute('SELECT status,COUNT(*) AS c FROM practice_feedback GROUP BY status'):
                    fb_total += r['c']
                    if r['status'] == 'open':
                        fb_open = r['c']
                    elif r['status'] == 'in_progress':
                        fb_progress = r['c']
                    elif r['status'] == 'resolved':
                        fb_resolved = r['c']

        finished = attempts_succeeded + attempts_failed + attempts_unknown
        success_rate = round(attempts_succeeded / finished, 4) if finished else None
        avg_delta_cents = round(sum(deltas) / len(deltas)) if deltas else None
        return jsonify(
            teachers_total=teachers_total,
            teachers_active=teachers_active,
            teachers_disabled=teachers_disabled,
            teachers_active_7d=teachers_active_7d,
            sessions_total=sessions_total,
            sessions_7d=sessions_7d,
            sessions_by_kind=sessions_by_kind,
            attempts_total=attempts_total,
            attempts_succeeded=attempts_succeeded,
            attempts_failed=attempts_failed,
            attempts_unknown=attempts_unknown,
            success_rate=success_rate,
            tokens_total=tokens_total,
            comparisons_total=comparisons_total,
            avg_score_delta_cents=avg_delta_cents,
            feedback_total=fb_total,
            feedback_open=fb_open,
            feedback_in_progress=fb_progress,
            feedback_resolved=fb_resolved,
            recent_failures=recent_failures,
        )

    @app.get('/api/admin/teachers')
    def admin_teachers_list():
        since_7d = _cutoff_iso(7)
        with db() as conn:
            users = conn.execute(
                "SELECT id,name,email,disabled_at FROM users WHERE role='teacher' ORDER BY id DESC"
            ).fetchall()
            has_practice = _has_table(conn, 'practice_sessions')
            has_attempts = _has_table(conn, 'scoring_attempts')
            has_receipts = _has_table(conn, 'scoring_receipts')
            has_feedback = _has_table(conn, 'practice_feedback')

            by_owner_sessions = {}
            if has_practice:
                for r in conn.execute(
                    "SELECT p.id,p.owner_id,p.submission_id,p.question_id,p.created_at,p.comparison,"
                    "CASE WHEN q.scoring_mode='translation' THEN 'translation' ELSE q.kind END AS kind "
                    "FROM practice_sessions p JOIN questions q ON q.id=p.question_id"
                ):
                    by_owner_sessions.setdefault(r['owner_id'], []).append(dict(r))

            attempt_stats = {}
            if has_attempts:
                for r in conn.execute(
                    'SELECT owner_teacher_id,state,COUNT(*) AS c,MAX(created_at) AS last_at '
                    'FROM scoring_attempts GROUP BY owner_teacher_id,state'
                ):
                    st = attempt_stats.setdefault(
                        r['owner_teacher_id'],
                        dict(total=0, succeeded=0, failed=0, unknown=0, last_at=''),
                    )
                    st['total'] += r['c']
                    if r['state'] in ('succeeded', 'failed', 'unknown'):
                        st[r['state']] += r['c']
                    if (r['last_at'] or '') > st['last_at']:
                        st['last_at'] = r['last_at'] or ''

            tokens_by_owner = {}
            if has_attempts and has_receipts:
                for r in conn.execute(
                    'SELECT a.owner_teacher_id,rc.usage_json FROM scoring_receipts rc '
                    'JOIN scoring_attempts a ON a.id=rc.attempt_id'
                ):
                    tokens_by_owner[r['owner_teacher_id']] = tokens_by_owner.get(r['owner_teacher_id'], 0) + _extract_tokens(r['usage_json'])

            fb_by_owner = {}
            if has_feedback:
                for r in conn.execute('SELECT owner_id,status,COUNT(*) AS c FROM practice_feedback GROUP BY owner_id,status'):
                    entry = fb_by_owner.setdefault(r['owner_id'], dict(total=0, open=0))
                    entry['total'] += r['c']
                    if r['status'] == 'open':
                        entry['open'] += r['c']

            items = []
            for u in users:
                uid = u['id']
                sess = by_owner_sessions.get(uid, [])
                by_kind = {'essay': 0, 'translation': 0, 'summary': 0, 'summary_cloze': 0}
                sess_7d = 0
                last_active = ''
                deltas = []
                comp_count = 0
                for s in sess:
                    k = s['kind']
                    if k in by_kind:
                        by_kind[k] += 1
                    created = s['created_at'] or ''
                    if created >= since_7d:
                        sess_7d += 1
                    if created > last_active:
                        last_active = created
                    comp = _safe_json(s['comparison'], {})
                    if isinstance(comp, dict) and isinstance(comp.get('score_cents'), int):
                        comp_count += 1
                        ai_res = _latest_ai_result(conn, k, s['submission_id'], s['question_id'])
                        ai_cents = _score_cents_from_result(k, ai_res)
                        if ai_cents is not None:
                            deltas.append(comp['score_cents'] - ai_cents)
                ast = attempt_stats.get(uid, dict(total=0, succeeded=0, failed=0, unknown=0, last_at=''))
                if ast['last_at'] > last_active:
                    last_active = ast['last_at']
                fb = fb_by_owner.get(uid, dict(total=0, open=0))
                cfg = _teacher_config_summary(conn, uid)
                items.append(dict(
                    id=uid,
                    name=u['name'],
                    email=u['email'],
                    disabled=u['disabled_at'] is not None,
                    last_active_at=last_active or None,
                    sessions_total=len(sess),
                    sessions_7d=sess_7d,
                    by_kind=by_kind,
                    attempts_total=ast['total'],
                    attempts_succeeded=ast['succeeded'],
                    attempts_failed=ast['failed'],
                    attempts_unknown=ast['unknown'],
                    tokens_total=tokens_by_owner.get(uid, 0),
                    comparisons_count=comp_count,
                    avg_delta_cents=round(sum(deltas) / len(deltas)) if deltas else None,
                    feedback_total=fb['total'],
                    feedback_open=fb['open'],
                    **cfg,
                ))
        return jsonify(teachers=items)

    @app.post('/api/admin/teachers')
    def admin_teachers_create():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) - {'name', 'email', 'password'}:
            abort(400, description='请求字段无效')
        name = str(data.get('name') or '').strip()
        email = teacher_auth.normalized_email(str(data.get('email') or ''))
        password = str(data.get('password') or '')
        if not 1 <= len(name) <= 80 or not email:
            abort(400, description='请填写 1–80 字的老师姓名和有效邮箱')
        if not 8 <= len(password) <= 128:
            abort(400, description='初始密码长度须为 8–128 个字符')
        hashed = generate_password_hash(password)
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            cur = conn.execute(
                "INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,'teacher') ON CONFLICT(email) DO NOTHING",
                (name, email, hashed),
            )
            if cur.rowcount == 0:
                abort(409, description='该邮箱已存在，请更换邮箱')
            uid = cur.lastrowid
        return jsonify(teacher=dict(id=uid, name=name, email=email, disabled=False)), 201

    @app.patch('/api/admin/teachers/<int:uid>')
    def admin_teachers_update(uid):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data or set(data) - {'disabled', 'password', 'name'}:
            abort(400, description='请提供要修改的有效字段')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            user = conn.execute('SELECT id,name,email,role,disabled_at FROM users WHERE id=?', (uid,)).fetchone()
            if user is None or user['role'] != 'teacher':
                abort(404, description='未找到该教师账号')
            revoke = False
            new_name = user['name']
            new_disabled = user['disabled_at']
            if 'name' in data:
                val = str(data['name'] or '').strip()
                if not 1 <= len(val) <= 80:
                    abort(400, description='老师姓名须为 1–80 个字符')
                new_name = val
                conn.execute('UPDATE users SET name=? WHERE id=?', (new_name, uid))
            if 'disabled' in data:
                if type(data['disabled']) is not bool:
                    abort(400, description='disabled 须为布尔值')
                new_disabled = int(time.time()) if data['disabled'] else None
                conn.execute('UPDATE users SET disabled_at=? WHERE id=?', (new_disabled, uid))
                if data['disabled']:
                    revoke = True
            if 'password' in data:
                pwd = str(data['password'] or '')
                if not 8 <= len(pwd) <= 128:
                    abort(400, description='新密码长度须为 8–128 个字符')
                conn.execute('UPDATE users SET password_hash=? WHERE id=?', (generate_password_hash(pwd), uid))
                revoke = True
            if revoke:
                conn.execute('DELETE FROM user_sessions WHERE user_id=?', (uid,))
        return jsonify(teacher=dict(id=uid, name=new_name, email=user['email'], disabled=new_disabled is not None))

    def _query_feedback(conn):
        if not _has_table(conn, 'practice_feedback'):
            return []
        status = request.args.get('status', '').strip()
        category = request.args.get('category', '').strip()
        kind = request.args.get('kind', '').strip()
        teacher_id_raw = request.args.get('teacher_id', '').strip()
        qtext = request.args.get('q', '').strip().lower()
        try:
            limit = min(300, max(1, int(request.args.get('limit', '100'))))
        except ValueError:
            limit = 100

        clauses = []
        params = []
        if status in FEEDBACK_STATUSES:
            clauses.append('f.status=?')
            params.append(status)
        if category:
            clauses.append('f.category=?')
            params.append(category)
        if teacher_id_raw:
            try:
                clauses.append('f.owner_id=?')
                params.append(int(teacher_id_raw))
            except ValueError:
                abort(400, description='无效的教师编号')
        where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
        rows = conn.execute(
            f'SELECT f.id,f.owner_id,f.practice_id,f.category,f.message,f.teacher_score_cents,'
            f'f.context_json,f.status,f.admin_note,f.resolved_at,f.created_at,'
            f'u.name AS teacher_name,u.email AS teacher_email '
            f'FROM practice_feedback f JOIN users u ON u.id=f.owner_id {where} ORDER BY f.id DESC LIMIT ?',
            tuple(params) + (limit,),
        ).fetchall()
        items = []
        for r in rows:
            ctx = _safe_json(r['context_json'], {})
            if kind and ctx.get('kind') != kind:
                continue
            if qtext:
                hay = ' '.join([
                    str(r['message'] or ''),
                    str(r['teacher_name'] or ''),
                    str(r['teacher_email'] or ''),
                    str(ctx.get('transcript') or ''),
                    str(r['admin_note'] or ''),
                ]).lower()
                if qtext not in hay:
                    continue
            items.append(dict(
                id=r['id'],
                owner_id=r['owner_id'],
                teacher_name=r['teacher_name'],
                teacher_email=r['teacher_email'],
                practice_id=r['practice_id'],
                category=r['category'],
                message=r['message'],
                teacher_score_cents=r['teacher_score_cents'],
                status=r['status'],
                admin_note=r['admin_note'],
                resolved_at=r['resolved_at'],
                created_at=r['created_at'],
                context=ctx,
            ))
        return items

    @app.get('/api/admin/feedback')
    def admin_feedback_list():
        with db() as conn:
            items = _query_feedback(conn)
        return jsonify(items=items)

    @app.patch('/api/admin/feedback/<int:fid>')
    def admin_feedback_update(fid):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data or set(data) - {'status', 'admin_note'}:
            abort(400, description='请提供状态或处理备注')
        with db() as conn:
            if not _has_table(conn, 'practice_feedback'):
                abort(404)
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute('SELECT * FROM practice_feedback WHERE id=?', (fid,)).fetchone()
            if existing is None:
                abort(404, description='未找到该条反馈')
            status = data.get('status', existing['status'])
            if status not in FEEDBACK_STATUSES:
                abort(400, description='无效的反馈状态')
            note = data.get('admin_note', existing['admin_note'])
            if not isinstance(note, str) or len(note) > 2000:
                abort(400, description='处理备注须在 2000 字以内')
            resolved_at = stamp() if status == 'resolved' else None
            resolved_by = g.admin_id if status == 'resolved' else None
            conn.execute(
                'UPDATE practice_feedback SET status=?,admin_note=?,resolved_at=?,resolved_by=? WHERE id=?',
                (status, note.strip(), resolved_at, resolved_by, fid),
            )
        return jsonify(feedback=dict(id=fid, status=status, admin_note=note.strip(), resolved_at=resolved_at))

    @app.get('/api/admin/feedback/export')
    def admin_feedback_export():
        fmt = request.args.get('format', 'json').lower()
        if fmt not in ('json', 'csv'):
            abort(400, description='导出格式仅支持 json 或 csv')
        with db() as conn:
            items = _query_feedback(conn)
        if fmt == 'json':
            payload = json.dumps(dict(exported_at=stamp(), count=len(items), items=items), ensure_ascii=False, indent=2)
            return Response(
                payload,
                mimetype='application/json; charset=utf-8',
                headers={'Content-Disposition': 'attachment; filename="feedback-calibration-export.json"'},
            )
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            '反馈ID', '状态', '分类', '提交时间', '教师姓名', '教师邮箱',
            '试卷ID', '题型', '满分', 'AI建议分', '教师期望分', '模型', '提示词版本',
            '反馈说明', '管理员备注', '学生作答',
        ])
        for it in items:
            ctx = it['context'] or {}
            ai_c = ctx.get('ai_score_cents')
            tc = it.get('teacher_score_cents')
            writer.writerow([
                it['id'],
                it['status'],
                CATEGORY_LABELS.get(it['category'], it['category']),
                it['created_at'],
                it['teacher_name'],
                it['teacher_email'],
                it['practice_id'],
                KIND_LABELS.get(ctx.get('kind', ''), ctx.get('kind', '')),
                ctx.get('points', ''),
                '' if ai_c is None else f'{ai_c / 100:g}',
                '' if tc is None else f'{tc / 100:g}',
                ctx.get('model', ''),
                ctx.get('prompt_revision', '') or ctx.get('prompt_version', ''),
                it['message'],
                it['admin_note'],
                ctx.get('transcript', ''),
            ])
        return Response(
            '\ufeff' + buf.getvalue(),
            mimetype='text/csv; charset=utf-8',
            headers={'Content-Disposition': 'attachment; filename="feedback-calibration-export.csv"'},
        )

    @app.get('/api/admin/teachers/<int:uid>/sessions')
    def admin_teacher_sessions(uid):
        kind_filter = request.args.get('kind', '').strip()
        try:
            limit = min(100, max(1, int(request.args.get('limit', '50'))))
        except ValueError:
            limit = 50
        with db() as conn:
            user = conn.execute("SELECT id,name,email FROM users WHERE id=? AND role='teacher'", (uid,)).fetchone()
            if user is None:
                abort(404, description='未找到该教师账号')
            if not _has_table(conn, 'practice_sessions'):
                return jsonify(teacher=dict(user), sessions=[])
            rows = conn.execute(
                "SELECT p.id,p.submission_id,p.question_id,p.created_at,p.comparison,"
                "CASE WHEN q.scoring_mode='translation' THEN 'translation' ELSE q.kind END AS kind,"
                "q.points,q.source_text,q.context,r.transcript "
                "FROM practice_sessions p "
                "JOIN questions q ON q.id=p.question_id "
                "LEFT JOIN reviews r ON r.submission_id=p.submission_id AND r.question_id=p.question_id "
                "WHERE p.owner_id=? ORDER BY p.id DESC LIMIT ?",
                (uid, limit),
            ).fetchall()
            has_attempts = _has_table(conn, 'scoring_attempts')
            has_feedback = _has_table(conn, 'practice_feedback')
            sessions = []
            for r in rows:
                k = r['kind']
                if kind_filter and k != kind_filter:
                    continue
                ai_res = _latest_ai_result(conn, k, r['submission_id'], r['question_id'])
                ai_cents = _score_cents_from_result(k, ai_res)
                comp = _safe_json(r['comparison'], {})
                latest_state = 'not_requested'
                latest_error = ''
                if has_attempts:
                    att = conn.execute(
                        'SELECT state,error_code FROM scoring_attempts WHERE submission_id=? AND question_id=? '
                        'ORDER BY rowid DESC LIMIT 1',
                        (r['submission_id'], r['question_id']),
                    ).fetchone()
                    if att:
                        latest_state = att['state']
                        latest_error = att['error_code'] or ''
                fb_cnt = 0
                if has_feedback:
                    fb_cnt = conn.execute('SELECT COUNT(*) FROM practice_feedback WHERE practice_id=?', (r['id'],)).fetchone()[0]
                title = (r['source_text'] or r['context'] or '').strip()[:80]
                transcript = (r['transcript'] or '').strip()
                sessions.append(dict(
                    practice_id=r['id'],
                    kind=k,
                    points=r['points'],
                    title=title,
                    created_at=r['created_at'],
                    transcript_preview=transcript[:120],
                    ai_score_cents=ai_cents,
                    teacher_score_cents=comp.get('score_cents') if isinstance(comp, dict) else None,
                    latest_state=latest_state,
                    latest_error_code=latest_error,
                    feedback_count=fb_cnt,
                ))
        return jsonify(teacher=dict(user), sessions=sessions)

    @app.get('/api/admin/sessions/<int:pid>')
    def admin_session_detail(pid):
        with db() as conn:
            if not _has_table(conn, 'practice_sessions'):
                abort(404)
            p = conn.execute('SELECT * FROM practice_sessions WHERE id=?', (pid,)).fetchone()
            if p is None:
                abort(404, description='未找到该试批记录')
            teacher = conn.execute('SELECT id,name,email FROM users WHERE id=?', (p['owner_id'],)).fetchone()
            q = dict(conn.execute('SELECT * FROM questions WHERE id=?', (p['question_id'],)).fetchone())
            rev = conn.execute(
                'SELECT transcript,teacher_edited,confirmed,score_override FROM reviews WHERE submission_id=? AND question_id=?',
                (p['submission_id'], p['question_id']),
            ).fetchone()
            kind = 'translation' if q.get('scoring_mode') == 'translation' else q.get('kind')
            ai_res = _latest_ai_result(conn, kind, p['submission_id'], p['question_id'])
            latest_attempt = None
            if _has_table(conn, 'scoring_attempts'):
                att = conn.execute(
                    'SELECT id,state,error_code,input_snapshot,created_at,finished_at FROM scoring_attempts '
                    'WHERE submission_id=? AND question_id=? ORDER BY rowid DESC LIMIT 1',
                    (p['submission_id'], p['question_id']),
                ).fetchone()
                if att:
                    snap = _safe_json(att['input_snapshot'], {})
                    usage = {}
                    if _has_table(conn, 'scoring_receipts'):
                        rc = conn.execute(
                            'SELECT usage_json FROM scoring_receipts WHERE attempt_id=? ORDER BY id DESC LIMIT 1',
                            (att['id'],),
                        ).fetchone()
                        if rc:
                            usage = _safe_json(rc['usage_json'], {})
                    latest_attempt = dict(
                        id=att['id'],
                        state=att['state'],
                        error_code=att['error_code'] or '',
                        model=snap.get('model_identifier', ''),
                        prompt_version=snap.get('prompt_version', ''),
                        prompt_revision=snap.get('prompt_revision', ''),
                        tokens=_extract_tokens(usage),
                        created_at=att['created_at'],
                        finished_at=att['finished_at'],
                    )
            fb_items = []
            if _has_table(conn, 'practice_feedback'):
                for fr in conn.execute(
                    'SELECT id,category,message,teacher_score_cents,status,admin_note,created_at '
                    'FROM practice_feedback WHERE practice_id=? ORDER BY id DESC',
                    (pid,),
                ):
                    fb_items.append(dict(fr))
        wcfg = _safe_json(q.get('writing_config'), {})
        return jsonify(
            practice_id=pid,
            teacher=dict(teacher) if teacher else None,
            kind=kind,
            points=q.get('points'),
            created_at=p['created_at'],
            question=dict(
                source_text=q.get('source_text', ''),
                context=q.get('context', ''),
                answer=q.get('answer', ''),
                translation_requirements=q.get('translation_requirements', ''),
                source_passage=wcfg.get('source_passage', '') if isinstance(wcfg, dict) else '',
                key_points=wcfg.get('key_points', []) if isinstance(wcfg, dict) else [],
            ),
            transcript=rev['transcript'] if rev else '',
            comparison=_safe_json(p['comparison'], {}),
            latest_attempt=latest_attempt,
            ai_result=ai_res,
            ai_score_cents=_score_cents_from_result(kind, ai_res),
            feedback_items=fb_items,
        )

    app.extensions['admin_endpoints'] = set(app.view_functions) - before
