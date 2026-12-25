"""Platform Administrator Console (/admin) — cross-teacher monitoring, feedback triage, spot-checking & account management."""
import csv
import io
import usage_quota
import json
import time
from datetime import datetime, timedelta, timezone

from flask import Response, abort, g, jsonify, render_template, request
from werkzeug.security import generate_password_hash

import teacher_auth
import settings as services
from urllib.parse import urlsplit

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

# DeepSeek official API RMB rates per 1M tokens (off-peak); peak (Mon-Fri 09:00-12:00 & 14:00-18:00 CST) is 2x.
DEEPSEEK_OFFPEAK_RATES = {
    'deepseek-flash': (0.02, 1.00, 4.00),
    'deepseek-v4-pro': (0.15, 4.50, 13.50),
    'deepseek-chat': (0.20, 2.00, 3.00),
    'deepseek-reasoner': (0.20, 2.00, 3.00),
}
CST = timezone(timedelta(hours=8))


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


def _is_cst_peak(ts):
    if not ts or not isinstance(ts, str):
        return False
    try:
        dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        cst = dt.astimezone(CST)
        return cst.weekday() < 5 and ((9 <= cst.hour < 12) or (14 <= cst.hour < 18))
    except ValueError:
        return False


def _deepseek_rates(model):
    m = str(model or '').strip().lower()
    if not m:
        return None
    if m in DEEPSEEK_OFFPEAK_RATES:
        return DEEPSEEK_OFFPEAK_RATES[m]
    for prefix, rates in DEEPSEEK_OFFPEAK_RATES.items():
        if m.startswith(prefix):
            return rates
    return None


def _usage_metrics(usage_raw, *, created_at='', fallback_model=''):
    data = _safe_json(usage_raw, {})
    if not isinstance(data, dict):
        return dict(total=0, prompt=0, cache_hit=0, cache_miss=0, completion=0, cost_rmb=0.0, priced=False)
    model = str(data.get('model') or fallback_model or '').strip()
    u = data.get('usage') if isinstance(data.get('usage'), dict) else data
    if not isinstance(u, dict):
        return dict(total=0, prompt=0, cache_hit=0, cache_miss=0, completion=0, cost_rmb=0.0, priced=False)
    pt = int(u.get('prompt_tokens') or 0) if isinstance(u.get('prompt_tokens'), (int, float)) else 0
    ct = int(u.get('completion_tokens') or 0) if isinstance(u.get('completion_tokens'), (int, float)) else 0
    tt = int(u.get('total_tokens') or 0) if isinstance(u.get('total_tokens'), (int, float)) else (pt + ct)
    if tt == 0 and (pt or ct):
        tt = pt + ct
    details = u.get('prompt_tokens_details') if isinstance(u.get('prompt_tokens_details'), dict) else {}
    hit_val = u.get('prompt_cache_hit_tokens')
    if not isinstance(hit_val, (int, float)):
        hit_val = details.get('cached_tokens')
    hit = max(0, int(hit_val or 0)) if isinstance(hit_val, (int, float)) else 0
    miss_val = u.get('prompt_cache_miss_tokens')
    miss = max(0, int(miss_val)) if isinstance(miss_val, (int, float)) else max(0, pt - hit)
    rates = _deepseek_rates(model)
    if rates and (pt or ct):
        mult = 2.0 if _is_cst_peak(created_at) else 1.0
        cost = ((hit * rates[0] + miss * rates[1] + ct * rates[2]) / 1_000_000.0) * mult
        return dict(total=max(0, tt), prompt=max(0, pt), cache_hit=hit, cache_miss=miss, completion=max(0, ct), cost_rmb=cost, priced=True)
    return dict(total=max(0, tt), prompt=max(0, pt), cache_hit=hit, cache_miss=miss, completion=max(0, ct), cost_rmb=0.0, priced=False)


def _extract_tokens(usage_raw):
    return _usage_metrics(usage_raw)['total']


def _collect_usage_by_owner(conn):
    """Aggregate token usage & estimated DeepSeek RMB cost across text receipts and image grading imports."""
    totals = dict(total=0, prompt=0, cache_hit=0, cache_miss=0, completion=0, cost_rmb=0.0,
                  records_total=0, priced_calls=0, unpriced_calls=0, missing_usage=0)
    per_owner = {}

    def add(uid, m):
        bucket = per_owner.setdefault(uid, dict.fromkeys(totals, 0))
        for target in (totals, bucket):
            target['records_total'] += 1
            target['priced_calls' if m['priced'] else 'unpriced_calls'] += 1
            target['missing_usage'] += int(m['total'] <= 0)
        for k in ('total', 'prompt', 'cache_hit', 'cache_miss', 'completion'):
            totals[k] += m[k]
            bucket[k] += m[k]
        totals['cost_rmb'] += m['cost_rmb']
        bucket['cost_rmb'] += m['cost_rmb']

    if _has_table(conn, 'scoring_receipts') and _has_table(conn, 'scoring_attempts'):
        for r in conn.execute(
            'SELECT a.owner_teacher_id,a.input_snapshot,rc.usage_json,rc.created_at '
            'FROM scoring_receipts rc JOIN scoring_attempts a ON a.id=rc.attempt_id'
        ):
            snap = _safe_json(r['input_snapshot'], {})
            add(r['owner_teacher_id'], _usage_metrics(
                r['usage_json'], created_at=r['created_at'] or '', fallback_model=snap.get('model_identifier', ''),
            ))
    if _has_table(conn, 'practice_question_imports'):
        for r in conn.execute(
            "SELECT owner_id,result,created_at FROM practice_question_imports "
            "WHERE json_extract(result,'$.purpose') IN ('translation_image','practice_image')"
        ):
            res = _safe_json(r['result'], {})
            add(r['owner_id'], _usage_metrics(
                dict(model=res.get('model', ''), usage=res.get('usage')),
                created_at=r['created_at'] or '', fallback_model=res.get('model', ''),
            ))
    return totals, per_owner


def _cost_summary(usage):
    """A partial estimate is never a statement of the account's total bill."""
    return dict(
        estimated_cost_rmb=round(usage['cost_rmb'], 4) if usage.get('priced_calls') else None,
        usage_records=usage.get('records_total', 0),
        priced_calls=usage.get('priced_calls', 0),
        unpriced_calls=usage.get('unpriced_calls', 0),
        missing_usage_records=usage.get('missing_usage', 0),
    )


def _collect_work_by_owner(conn, submission_summaries, since):
    import teacher_workbench

    totals = dict(tasks_total=0, assignments_total=0, submissions_total=0, submissions_7d=0,
                  completed_total=0, attention_submissions=0, processing_total=0, identity_photos=0)
    per_owner = {}

    def bucket(uid):
        return per_owner.setdefault(uid, dict.fromkeys(totals, 0) | {'last_active_at': '', 'by_kind': {}})

    def touch(uid, ts):
        if ts:
            # Normalize legacy timestamps before comparing UTC activity dates.
            try:
                dt = datetime.fromisoformat(ts.replace('Z', '+00:00'))
            except (ValueError, AttributeError):
                return
            ts = dt.replace(tzinfo=dt.tzinfo or timezone.utc).astimezone(timezone.utc).isoformat(timespec='seconds')
            bucket(uid)['last_active_at'] = max(bucket(uid)['last_active_at'], ts)

    practice_filter = ('WHERE NOT EXISTS(SELECT 1 FROM practice_sessions p WHERE p.task_id=t.id)'
                       if _has_table(conn, 'practice_sessions') else '')
    tasks = {}
    for r in conn.execute(f'SELECT t.id,t.owner_id,t.created_at FROM tasks t {practice_filter}'):
        tasks[r['id']] = r['owner_id']
        bucket(r['owner_id'])['tasks_total'] += 1
        touch(r['owner_id'], r['created_at'])
    assignments = {}
    for r in conn.execute('SELECT id,task_id,owner_id,created_at FROM assignments'):
        if r['task_id'] in tasks:
            assignments[r['id']] = r['owner_id']
            bucket(r['owner_id'])['assignments_total'] += 1
            touch(r['owner_id'], r['created_at'])
    ids = [r['id'] for r in conn.execute('SELECT id,task_id FROM submissions') if r['task_id'] in tasks]
    # Reuse the teacher workbench's scoring and attention rules, including capture holds.
    for start in range(0, len(ids), 400):
        for s in submission_summaries(conn, ids[start:start + 400]).values():
            uid = s['owner_id']
            touch(uid, s['updated_at'])
            if (s.get('identity') or {}).get('exempt') or not teacher_workbench.has_submission_content(s):
                continue
            b = bucket(uid)
            b['submissions_total'] += 1
            b['submissions_7d'] += int(s['created_at'] >= since)
            b['completed_total'] += int(s['is_final'])
            b['attention_submissions'] += int(s['recognition']['needs_attention'])
            b['processing_total'] += int(s['recognition']['state'] == 'processing')
            for kind in {('translation' if q.get('scoring_mode') == 'translation' else q['kind']) for q in s['reviews']}:
                b['by_kind'][kind] = b['by_kind'].get(kind, 0) + 1
    for p in teacher_workbench.pending_identity_photos(conn, list(assignments)):
        bucket(assignments[p['assignment_id']])['identity_photos'] += 1

    # Business activity includes uploads, marking and background work, independently of trial scoring.
    for table, time_column in (('batch_photos', 'updated_at'), ('grading_jobs', 'updated_at'),
                               ('practice_sessions', 'created_at'), ('submissions', 'updated_at'),
                               ('practice_feedback', 'created_at'),
                               ('submission_feedback', 'created_at'), ('site_feedback','created_at')):
        if _has_table(conn, table):
            for r in conn.execute(f'SELECT owner_id,MAX({time_column}) AS at FROM {table} GROUP BY owner_id'):
                touch(r['owner_id'], r['at'])
    for r in conn.execute('SELECT s.owner_id,MAX(e.created_at) AS at FROM review_events e '
                          'JOIN submissions s ON s.id=e.submission_id GROUP BY s.owner_id'):
        touch(r['owner_id'], r['at'])
    if _has_table(conn, 'scoring_attempts'):
        for r in conn.execute('SELECT owner_teacher_id,MAX(created_at) AS at FROM scoring_attempts GROUP BY owner_teacher_id'):
            touch(r['owner_teacher_id'], r['at'])
    for b in per_owner.values():
        for key in totals:
            totals[key] += b[key]
    return totals, per_owner


def _collect_ocr_by_owner(conn):
    """Saved page OCR records can include reused results; these are not billable call counts."""
    totals = dict(records_total=0, succeeded=0, failed=0, cloud_records=0, local_records=0, unknown_records=0)
    per_owner = {}
    for r in conn.execute('SELECT s.owner_id,o.success,o.result FROM ocr_runs o '
                          'JOIN pages p ON p.id=o.page_id JOIN submissions s ON s.id=p.submission_id'):
        result = _safe_json(r['result'], {})
        provider = result.get('provider') if isinstance(result, dict) else None
        category = ('cloud_records' if provider in ('paddle_cloud', 'openai_compatible', 'vlm_direct') else
                    'local_records' if provider == 'local' else 'unknown_records')
        b = per_owner.setdefault(r['owner_id'], dict.fromkeys(totals, 0))
        for target in (totals, b):
            target['records_total'] += 1
            target['succeeded' if r['success'] else 'failed'] += 1
            target[category] += 1
    return totals, per_owner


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
    from contextlib import nullcontext
    def db():
        return nullcontext(conn)

    ai = services.read_ai_review(db, owner=uid)
    ocr = services.read_settings(db, owner=uid)
    ai_ok = all(ai.get(k) for k in ('base_url', 'model', 'api_key'))
    paddle = all(ocr.get(k) for k in ('paddle_url', 'paddle_model', 'paddle_token'))
    vision = all(ocr.get(k) for k in ('base_url', 'model', 'api_key'))
    provider = ocr['provider']
    ocr_ok = {'paddle_cloud': paddle, 'openai_compatible': vision, 'vlm_direct': ai_ok,
              'auto': paddle or vision or ai_ok, 'local': ocr.get('local_available', False)}.get(provider, False)
    return dict(signature_policy=services.signature_policy(conn), ai_configured=ai_ok, ai_enabled=bool(ai.get('enabled')), ai_model=ai['model'] if ai_ok else '', ai_source=ai['configuration_source'],
                ai_check=services.last_check(conn, 'ai', ai, uid),
                ocr_configured=ocr_ok, ocr_provider=provider, ocr_source=ocr['configuration_source'],
                ocr_check=services.last_check(conn, 'ocr', ocr, uid, ai))


def register(app, db, stamp, submission_summaries):
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS site_feedback(
            id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL REFERENCES users(id),
            message TEXT NOT NULL,page TEXT NOT NULL,created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',admin_note TEXT NOT NULL DEFAULT '',
            resolved_at TEXT,resolved_by INTEGER REFERENCES users(id))""")

    @app.route('/api/site-feedback', methods=['GET','POST'])
    @app.patch('/api/site-feedback/<int:fid>')
    def site_feedback(fid=None):
        with db() as conn:
            if request.method=='GET':
                rows=conn.execute('SELECT id,message,page,status,created_at FROM site_feedback WHERE owner_id=? ORDER BY id DESC LIMIT 50',(g.teacher_id,))
                return jsonify(items=[dict(r) for r in rows])
            data=request.get_json(silent=True)
            if not isinstance(data,dict) or set(data)!=({'message'} if fid is not None else {'message','page'}):
                abort(400,description='反馈字段无效')
            msg=data['message']
            if not isinstance(msg,str) or not msg.strip() or len(msg)>2000:
                abort(400,description='请填写 2000 字以内的反馈')
            if fid is not None:
                changed=conn.execute("UPDATE site_feedback SET message=? WHERE id=? AND owner_id=? AND status='open'",
                                     (msg.strip(),fid,g.teacher_id))
                if not changed.rowcount:
                    abort(409,description='反馈已处理或不存在，请重新查看。')
                return jsonify(id=fid)
            page=data['page']
            if page not in ('工作台','班级管理','作业管理','新建作业','上传照片','成绩复核','识别与归属','讲评','答卷详情','单独批改','设置','其他页面'):
                abort(400,description='反馈页面无效')
            row=conn.execute('INSERT INTO site_feedback(owner_id,message,page,created_at) VALUES(?,?,?,?)',
                             (g.teacher_id,msg.strip(),page,stamp()))
            return jsonify(id=row.lastrowid),201

    before = set(app.view_functions)

    @app.get('/admin')
    def admin_console():
        return render_template(
            'admin.html',
            csrf_token=teacher_auth.csrf_token(app),
            admin_name=getattr(g, 'admin_name', '平台管理员'),
            can_teach=bool(getattr(g, 'teacher_id', None)),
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
                for r in rows:
                    k = r['kind']
                    if k in sessions_by_kind:
                        sessions_by_kind[k] += 1
                    if (r['created_at'] or '') >= since_7d:
                        sessions_7d += 1
                    comp = _safe_json(r['comparison'], {})
                    if isinstance(comp, dict) and isinstance(comp.get('score_cents'), int):
                        comparisons_total += 1
                        ai_res = _latest_ai_result(conn, k, r['submission_id'], r['question_id'])
                        ai_cents = _score_cents_from_result(k, ai_res)
                        if ai_cents is not None:
                            deltas.append(comp['score_cents'] - ai_cents)

            attempts_total = attempts_succeeded = attempts_failed = attempts_unknown = 0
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

            usage_totals, _ = _collect_usage_by_owner(conn)
            tokens_total = usage_totals['total']
            work, activity = _collect_work_by_owner(conn, submission_summaries, since_7d)
            teacher_ids = {t['id'] for t in teachers}
            teachers_active_7d = sum(b['last_active_at'] >= since_7d for uid, b in activity.items() if uid in teacher_ids)
            ocr, _ = _collect_ocr_by_owner(conn)

            fb_total = fb_open = fb_progress = fb_resolved = 0
            for tbl in ('practice_feedback', 'submission_feedback', 'site_feedback'):
                if _has_table(conn, tbl):
                    for r in conn.execute(f'SELECT status,COUNT(*) AS c FROM {tbl} GROUP BY status'):
                        fb_total += r['c']
                        if r['status'] == 'open':
                            fb_open += r['c']
                        elif r['status'] == 'in_progress':
                            fb_progress += r['c']
                        elif r['status'] == 'resolved':
                            fb_resolved += r['c']

        finished = attempts_succeeded + attempts_failed + attempts_unknown
        success_rate = round(attempts_succeeded / finished, 4) if finished else None
        avg_delta_cents = round(sum(deltas) / len(deltas)) if deltas else None
        cache_hit_rate = round(usage_totals['cache_hit'] / usage_totals['prompt'], 4) if usage_totals['prompt'] else None
        return jsonify(
            daily_quota_limits=usage_quota.get_limits(),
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
            tokens_prompt=usage_totals['prompt'],
            tokens_cache_hit=usage_totals['cache_hit'],
            tokens_cache_miss=usage_totals['cache_miss'],
            tokens_completion=usage_totals['completion'],
            cache_hit_rate=cache_hit_rate,
            **_cost_summary(usage_totals),
            work=work,
            ocr=ocr,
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

            _, usage_by_owner = _collect_usage_by_owner(conn)
            _, work_by_owner = _collect_work_by_owner(conn, submission_summaries, since_7d)
            _, ocr_by_owner = _collect_ocr_by_owner(conn)

            fb_by_owner = {}
            for tbl in ('practice_feedback', 'submission_feedback', 'site_feedback'):
                if _has_table(conn, tbl):
                    for r in conn.execute(f'SELECT owner_id,status,COUNT(*) AS c FROM {tbl} GROUP BY owner_id,status'):
                        entry = fb_by_owner.setdefault(r['owner_id'], dict(total=0, open=0))
                        entry['total'] += r['c']
                        if r['status'] == 'open':
                            entry['open'] += r['c']

            items = []
            today = usage_quota.get_today_usage_by_owner(conn)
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
                u_usage = usage_by_owner.get(uid, dict(total=0, cost_rmb=0.0))
                work = work_by_owner.get(uid, {})
                last_active = max(last_active, work.get('last_active_at', ''))
                items.append(dict(
                    id=uid,
                    today_ai_grade_calls=today.get(uid, {}).get('ai_grade', 0),
                    today_ocr_calls=today.get(uid, {}).get('ocr', 0),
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
                    tokens_total=u_usage['total'],
                    **_cost_summary(u_usage),
                    work={k: v for k, v in work.items() if k != 'last_active_at'},
                    ocr=ocr_by_owner.get(uid, {}),
                    comparisons_count=comp_count,
                    avg_delta_cents=round(sum(deltas) / len(deltas)) if deltas else None,
                    feedback_total=fb['total'],
                    feedback_open=fb['open'],
                    **cfg,
                ))
        return jsonify(teachers=items, daily_quota_limits=usage_quota.get_limits())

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

    @app.get('/api/admin/invitations')
    def admin_invitations_list():
        now=int(time.time())
        with db() as conn:
            rows=conn.execute('SELECT id,code_hint,created_at,expires_at,revoked_at,used_at FROM teacher_invitations ORDER BY id DESC LIMIT 100').fetchall()
        records=[]
        for row in rows:
            item=dict(row)
            item['status']='used' if row['used_at'] else 'revoked' if row['revoked_at'] else 'expired' if row['expires_at']<=now else 'unused'
            records.append(item)
        return jsonify(invitations=records)

    @app.post('/api/admin/invitations')
    def admin_invitations_create():
        if request.get_json(silent=True)!={}:
            abort(400,description='生成邀请码不接受额外字段')
        with db() as conn:
            invitation=teacher_auth.issue_invitation(conn,g.admin_id)
        response=jsonify(invitation=invitation)
        response.headers['Cache-Control']='no-store'
        return response,201

    @app.post('/api/admin/invitations/<int:iid>/revoke')
    def admin_invitations_revoke(iid):
        if request.get_json(silent=True)!={}:
            abort(400,description='撤销邀请码不接受额外字段')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            invite=conn.execute('SELECT used_at FROM teacher_invitations WHERE id=?',(iid,)).fetchone()
            if invite is None:abort(404,description='未找到该邀请码')
            if invite['used_at'] is not None:abort(409,description='已使用的邀请码不可撤销；如需停止账号访问，请禁用对应教师账号')
            conn.execute('UPDATE teacher_invitations SET revoked_at=COALESCE(revoked_at,?) WHERE id=?',(int(time.time()),iid))
        return jsonify(ok=True)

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

        def collect(sql, src):
            out = []
            for r in conn.execute(sql, tuple(params) + (limit,)):
                ctx = _safe_json(r['context_json'], {})
                if kind and ctx.get('kind') != kind:
                    continue
                if qtext:
                    hay = ' '.join([
                        str(r['message'] or ''),
                        str(r['teacher_name'] or ''),
                        str(r['teacher_email'] or ''),
                        str(ctx.get('transcript') or ''),
                        str(ctx.get('student_name') or ''),
                        str(r['admin_note'] or ''),
                    ]).lower()
                    if qtext not in hay:
                        continue
                out.append(dict(
                    id=r['id'],
                    source=src,
                    owner_id=r['owner_id'],
                    teacher_name=r['teacher_name'],
                    teacher_email=r['teacher_email'],
                    practice_id=r['practice_id'] if src == 'practice' else None,
                    submission_id=r['submission_id'] if src == 'classroom' else None,
                    question_id=r['question_id'] if src == 'classroom' else None,
                    category=r['category'],
                    message=r['message'],
                    teacher_score_cents=r['teacher_score_cents'],
                    status=r['status'],
                    admin_note=r['admin_note'],
                    resolved_at=r['resolved_at'],
                    created_at=r['created_at'],
                    context=ctx,
                ))
            return out

        items = []
        if _has_table(conn, 'practice_feedback'):
            items.extend(collect(
                f'SELECT f.id,f.owner_id,f.practice_id,f.category,f.message,f.teacher_score_cents,'
                f'f.context_json,f.status,f.admin_note,f.resolved_at,f.created_at,'
                f'u.name AS teacher_name,u.email AS teacher_email '
                f'FROM practice_feedback f JOIN users u ON u.id=f.owner_id {where} ORDER BY f.id DESC LIMIT ?',
                'practice',
            ))
        if _has_table(conn, 'submission_feedback'):
            items.extend(collect(
                f'SELECT f.id,f.owner_id,f.submission_id,f.question_id,f.category,f.message,f.teacher_score_cents,'
                f'f.context_json,f.status,f.admin_note,f.resolved_at,f.created_at,'
                f'u.name AS teacher_name,u.email AS teacher_email '
                f'FROM submission_feedback f JOIN users u ON u.id=f.owner_id {where} ORDER BY f.id DESC LIMIT ?',
                'classroom',
            ))
        items.extend(collect(
            f"SELECT f.id,f.owner_id,f.category,f.message,f.status,f.admin_note,f.resolved_at,f.created_at,NULL AS teacher_score_cents,json_object('kind',f.page) AS context_json,"
            f"u.name AS teacher_name,u.email AS teacher_email FROM (SELECT *, 'ui_or_feature' AS category FROM site_feedback) f "
            f"JOIN users u ON u.id=f.owner_id {where} ORDER BY f.id DESC LIMIT ?", 'site'))
        items.sort(key=lambda x: (x['created_at'] or '', x['id']), reverse=True)
        return items[:limit]

    @app.get('/api/admin/feedback')
    def admin_feedback_list():
        with db() as conn:
            items = _query_feedback(conn)
        return jsonify(items=items)

    @app.patch('/api/admin/feedback/<int:fid>')
    def admin_feedback_update(fid):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data or set(data) - {'status', 'admin_note', 'source'}:
            abort(400, description='请提供状态或处理备注')
        src = data.get('source', 'practice')
        tables={'practice':'practice_feedback','classroom':'submission_feedback','site':'site_feedback'}
        if not isinstance(src,str) or src not in tables:
            abort(400, description='无效的反馈来源')
        tbl = tables[src]
        with db() as conn:
            if not _has_table(conn, tbl):
                abort(404)
            conn.execute('BEGIN IMMEDIATE')
            existing = conn.execute(f'SELECT * FROM {tbl} WHERE id=?', (fid,)).fetchone()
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
                f'UPDATE {tbl} SET status=?,admin_note=?,resolved_at=?,resolved_by=? WHERE id=?',
                (status, note.strip(), resolved_at, resolved_by, fid),
            )
        return jsonify(feedback=dict(id=fid, source=src, status=status, admin_note=note.strip(), resolved_at=resolved_at))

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

    @app.get('/api/admin/ocr-settings')
    def admin_get_ocr_settings():
        cfg = services.platform_ocr(db)
        with db() as conn:
            check = services.last_check(conn, 'ocr', cfg)
        return jsonify(services.public_settings(cfg) | {'check': check})

    @app.post('/api/admin/ocr-settings')
    def admin_save_ocr_settings():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or set(data) - {'paddle_model','paddle_token','restore'}:
            abort(400, description='OCR 配置参数无效')
        if data == {'restore': True}:
            with db() as conn:
                conn.execute("DELETE FROM settings WHERE key='platform:ocr'")
            return admin_get_ocr_settings()
        model, token = data.get('paddle_model'), data.get('paddle_token', '')
        if not isinstance(model, str) or not 1 <= len(model.strip()) <= 120 or not isinstance(token, str) or len(token)>4096:
            abort(400, description='请检查模型名称和 Token。')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("SELECT value FROM settings WHERE key='platform:ocr'").fetchone()
            cfg = json.loads(row['value']) if row else {}
            cfg.update(provider='paddle_cloud', paddle_url=services.JOB_URL, paddle_model=model.strip())
            if token.strip():
                cfg['paddle_token'] = token.strip()
            if not (cfg.get('paddle_token') or (app.config.get('OCR_CONFIG') or {}).get('paddle_token')):
                abort(400, description='请先配置 PaddleOCR Token。')
            conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('platform:ocr',?)", (json.dumps(cfg),))
        return admin_get_ocr_settings()

    @app.post('/api/admin/ocr-settings/test')
    def admin_test_ocr_settings():
        from paddle_cloud import test_connection
        cfg = services.platform_ocr(db)
        try:
            result = test_connection(cfg)
        except Exception:
            services.record_check(db, 'ocr', cfg, False, 'image', platform=True)
            abort(502, description='识别测试失败，请检查 Token、模型、额度与结果下载配置。')
        services.record_check(db, 'ocr', cfg, True, 'image', platform=True)
        return jsonify(result)

    @app.get('/api/admin/ai-settings')
    def admin_get_ai_settings():
        import settings as settings_mod
        cfg = services.read_platform_ai_review(db)
        with db() as conn:
            check = services.last_check(conn, 'ai', cfg)
            policy = services.signature_policy(conn)
        return jsonify(services.public_ai_review(cfg) | {'check': check, 'signature_policy':policy})

    @app.post('/api/admin/ai-settings')
    def admin_save_ai_settings():
        import settings as settings_mod
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict) or set(payload) - (set(settings_mod.AI_DEFAULTS) | {'clear_key','signature_policy'}):
            abort(400, description='AI 配置参数无效')
        if 'signature_policy' in payload and payload['signature_policy'] not in ('platform','teacher','off'):
            abort(400, description='请选择有效的姓名核验方式。')
        config = settings_mod.read_platform_ai_review(db)
        if 'enabled' in payload:
            if type(payload['enabled']) is not bool:
                abort(400, description='启用状态须为布尔值')
            config['enabled'] = payload['enabled']
        if 'base_url' in payload:
            url = str(payload['base_url'] or '').strip()
            if len(url) > 500 or (url and not url.startswith(('http://', 'https://'))):
                abort(400, description='接口地址须以 http:// 或 https:// 开头')
            if app.config.get('PRODUCTION_MODE') and url:
                from production import hostname, validate_outbound_url
                try:
                    parsed = urlsplit(url)
                    if not hostname(parsed.hostname or '') or parsed.query:
                        raise ValueError()
                    validate_outbound_url(url, [parsed.hostname], resolve=False)
                except ValueError:
                    abort(400, description='请输入有效的公网 HTTPS 接口地址。')
            if url != config['base_url'] and config['api_key'] and not (payload.get('clear_key') or str(payload.get('api_key') or '').strip()):
                abort(400, description='更换接口地址时须重新填写密钥。')
            config['base_url'] = url
        if 'model' in payload:
            model = str(payload['model'] or '').strip()
            if len(model) > 120:
                abort(400, description='模型名称过长')
            config['model'] = model
        if payload.get('clear_key'):
            config['api_key'] = ''
        elif 'api_key' in payload and str(payload['api_key'] or '').strip():
            key_val = str(payload['api_key']).strip()
            if len(key_val) > 500:
                abort(400, description='API Key 过长')
            config['api_key'] = key_val
        stored = {k: config[k] for k in settings_mod.AI_DEFAULTS}
        with db() as conn:
            conn.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', ('platform:ai_review', json.dumps(stored)))
            if 'signature_policy' in payload:
                conn.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('platform:signature_policy',?)",
                             (payload['signature_policy'],))
        return admin_get_ai_settings()

    @app.post('/api/admin/ai-settings/test')
    def admin_test_ai_settings():
        import settings as settings_mod
        cfg = settings_mod.read_platform_ai_review(db)
        if not all(cfg.get(k) for k in ('base_url', 'model', 'api_key')):
            abort(400, description='请先填写并保存接口地址、模型名称和 API Key')
        usage = {}
        try:
            if app.config.get('PRODUCTION_MODE'):
                cfg['outbound_hosts'] = [urlsplit(cfg['base_url']).hostname]
            settings_mod._chat(cfg, None, 'Reply with OK.', 64, timeout=25, response_metadata=usage, scoring=True)
        except Exception:
            services.record_check(db, 'ai', cfg, False, 'text', platform=True)
            abort(502, description='模型接口测试失败，请核对接口地址、模型名称与 API Key')
        services.record_check(db, 'ai', cfg, True, 'text', platform=True)
        return jsonify(ok=True, model=cfg['model'])

    app.extensions['admin_endpoints'] = set(app.view_functions) - before
