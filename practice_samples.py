"""Anonymous batch sample grading: 1 shared prompt x N unnamed text/image samples."""
import usage_quota
import csv
import io
import json
import re
from uuid import uuid4
from hashlib import sha256

from flask import Response, abort, g, jsonify, request
from grading_jobs import active_submission_job
from practice_image import extract_inline_points_cents, parse_translation_tasks, number_error, validate_references
from scoring_snapshot import canonical
from scoring_contract import points_to_cents
from werkzeug.exceptions import HTTPException

KIND_LABELS = {
    'summary': '概要写作',
    'essay': '作文',
    'translation': '中译英',
}

MAX_SAMPLE_UPLOAD = 30 * 10 * 1024 * 1024 + 1024 * 1024

WORD_POLICY_LABELS = {
    'standard': '常规模拟（超1-5词扣0.5，超6词及以上扣1）',
    'lenient': '宽松练习（超词仅提醒，不扣分）',
    'strict': '严苛考场（超1-10词扣1，超11词及以上扣2）',
}


def _csv_safe(val):
    s = str(val if val is not None else '')
    return "'" + s if s.lstrip(' \t\r\n')[:1] in ('=', '+', '-', '@') or s[:1] in ('\t', '\r') else s


def register(app, db, row, stamp, uploads, decode_photo, *, call, dto):
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('''CREATE TABLE IF NOT EXISTS practice_sample_sets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            title TEXT NOT NULL,
            points REAL NOT NULL,
            source_type TEXT NOT NULL,
            config_json TEXT NOT NULL,
            total_count INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )''')
        conn.execute('''CREATE TABLE IF NOT EXISTS practice_sample_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            set_id INTEGER NOT NULL,
            seq INTEGER NOT NULL,
            label TEXT NOT NULL,
            source_type TEXT NOT NULL,
            practice_id INTEGER,
            image_import_id INTEGER,
            teacher_ref_score_cents INTEGER,
            created_at TEXT NOT NULL
        )''')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_practice_sample_sets_owner ON practice_sample_sets(owner_id, id)')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_practice_sample_items_set ON practice_sample_items(set_id, seq, id)')
        columns = {r[1] for r in conn.execute('PRAGMA table_info(practice_sample_items)')}
        if 'error' not in columns:
            conn.execute("ALTER TABLE practice_sample_items ADD COLUMN error TEXT NOT NULL DEFAULT ''")
        if 'sub_refs_json' not in columns:
            conn.execute("ALTER TABLE practice_sample_items ADD COLUMN sub_refs_json TEXT NOT NULL DEFAULT '{}'")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_sample_set_request ON practice_sample_sets(owner_id,json_extract(config_json,'$._request_key'))")

    def create_group(kind,title,points,source_type,cfg,rows,key):
        if not isinstance(key,str) or not 1<=len(key)<=160:abort(400,description='本批次提交标识无效，请刷新后重新提交')
        digest=sha256(canonical(dict(kind=kind,title=title,points=points,source_type=source_type,config=cfg,items=rows)).encode()).hexdigest()
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            previous=conn.execute("SELECT id,config_json FROM practice_sample_sets WHERE owner_id=? AND json_extract(config_json,'$._request_key')=?",(g.teacher_id,key)).fetchone()
            if previous:
                if json.loads(previous['config_json']).get('_payload_hash')!=digest:abort(409,description='本批提交已保存，材料已改变；请从新一批样本重新提交')
                return previous['id'],False
            saved=dict(cfg,_request_key=key,_payload_hash=digest)
            now=stamp()
            sid=conn.execute('INSERT INTO practice_sample_sets(owner_id,kind,title,points,source_type,config_json,total_count,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)',(g.teacher_id,kind,title,points,source_type,canonical(saved),len(rows),now,now)).lastrowid
            conn.executemany('INSERT INTO practice_sample_items(set_id,seq,label,source_type,teacher_ref_score_cents,created_at) VALUES(?,?,?,?,?,?)',[(sid,r['seq'],r['label'],source_type,r.get('ref_cents'),now) for r in rows])
        return sid,True

    def save_item(sid,seq,**fields):
        with db() as conn:
            conn.execute('UPDATE practice_sample_items SET '+','.join(k+'=?' for k in fields)+' WHERE set_id=? AND seq=?',(*fields.values(),sid,seq))

    def quota_stop(sid, seq, message):
        with db() as conn:
            conn.execute('UPDATE practice_sample_items SET error=? WHERE set_id=? AND seq>=?',(message,sid,seq))

    def owned_set(conn, sid):
        s = conn.execute('SELECT * FROM practice_sample_sets WHERE id=? AND owner_id=?', (sid, g.teacher_id)).fetchone()
        if s is None:
            abort(404, description='未找到该批量样本组')
        return dict(s)

    def _multi_translation_meta(kind, cfg, base_points_cents):
        if kind != 'translation':
            return None
        q_pts = cfg.get('question_points')
        q_nums = cfg.get('question_numbers')
        if isinstance(q_pts, dict) and len(q_pts) >= 2:
            nums = [str(n) for n in q_nums] if isinstance(q_nums, list) and len(q_nums) == len(q_pts) else [str(k) for k in q_pts]
            clean = {str(k): int(v) for k, v in q_pts.items()}
            return dict(numbers=nums, question_points=clean, total_points_cents=sum(clean.values()))
        try:
            tasks = parse_translation_tasks(cfg.get('source_text') or '')
        except ValueError:
            tasks = {}
        if len(tasks) >= 2:
            derived = {n: extract_inline_points_cents(txt) or base_points_cents for n, txt in tasks.items()}
            return dict(numbers=list(tasks.keys()), question_points=derived, total_points_cents=sum(derived.values()))
        return None

    def _score_fields(ai, ref):
        return dict(
            effective_score_cents=ref if ref is not None else ai,
            score_source='teacher' if ref is not None else 'ai' if ai is not None else None,
            diff_cents=ai - ref if ai is not None and ref is not None else None,
        )

    def _item_dto(conn, item_row, points_cents, kind, multi_meta=None):
        item = dict(item_row)
        out = dict(
            id=item['id'],
            kind=kind,
            seq=item['seq'],
            label=item['label'],
            source_type=item['source_type'],
            practice_id=item['practice_id'],
            image_import_id=item['image_import_id'],
            teacher_ref_score_cents=item['teacher_ref_score_cents'],
            state='queued',
            suggested_score_cents=None,
            transcript='',
            feedback='',
            priority_action='',
            component_reviews={},
            errors=[],
            error='',
            image_url=None,
            projection=None,
            native=None,
            question=None,
            binding=None,
            sub_items=[],
            recomputable=False,
        )
        alignment_error = None
        if item.get('error'):
            out.update(state='failed',error=item['error'])
        elif item['source_type'] == 'text' and item['practice_id']:
            p = dto(item['practice_id'])
            proj = p.get('projection') or {}
            native = p.get('native') or {}
            ai_res = native.get('ai_result') or {}
            out.update(
                transcript=p.get('transcript') or '',
                image_url=p.get('image_url'),
                projection=proj,
                native=native,
                question=p.get('question'),
                binding=p.get('binding'),
                component_reviews=ai_res.get('component_reviews') or {},
                errors=ai_res.get('errors') or [],
                priority_action=(ai_res.get('next_steps') or [''])[0],
                feedback=ai_res.get('feedback') or '',
                suggested_score_cents=proj.get('suggested_score_cents'),
            )
            exec_state = proj.get('execution_state') or 'not_requested'
            if proj.get('suggested_score_cents') is not None:
                out['state'] = 'succeeded'
            elif exec_state == 'succeeded':
                out['state']='failed'
                out['error']=ai_res.get('review_reason') or '部分评分依据待核查，已保留有效分项，不按零分处理。'
            elif exec_state in ('failed', 'unknown'):
                out['state'] = exec_state
                out['error'] = (p.get('validation_failure') or {}).get('message') or native.get('error') or '批改未完成'
            elif exec_state == 'requesting':
                out['state'] = 'running'
            else:
                active = active_submission_job(conn, p['submission_id'])
                if active:
                    out['state'] = active['state']
                else:
                    latest = conn.execute(
                        "SELECT state FROM grading_jobs WHERE owner_id=? AND stage='scoring' "
                        "AND (submission_id=? OR EXISTS(SELECT 1 FROM json_each(grade_ids) WHERE value=?)) "
                        "ORDER BY id DESC LIMIT 1",
                        (g.teacher_id, p['submission_id'], p['submission_id']),
                    ).fetchone()
                    if latest and latest['state'] in ('queued', 'running'):
                        out['state'] = latest['state']
                    elif latest and latest['state'] in ('failed', 'interrupted'):
                        out['state'] = 'failed'
                        out['error'] = '后台批改未完成，请重试'
                    else:
                        out['state'] = 'queued'
        elif item['source_type'] == 'image' and item['image_import_id']:
            img_view = app.extensions['practice_image_view'](item['image_import_id'])
            out['image_url'] = img_view.get('image_url')
            items = img_view.get('items') or []
            st = img_view.get('state') or 'queued'
            if multi_meta:
                q_pts_map = multi_meta['question_points']
                refs = json.loads(item['sub_refs_json'])
                sub_items = []
                for sub in items:
                    sub_native = sub.get('native') or {}
                    sub_ai = sub_native.get('ai_result') or {}
                    num = str(sub.get('number') or '')
                    ai = sub.get('suggested_score_cents')
                    ref = refs.get(num)
                    sub_items.append(dict(
                        number=num,
                        practice_id=sub.get('practice_id'),
                        suggested_score_cents=ai,
                        teacher_ref_score_cents=ref,
                        **_score_fields(ai, ref),
                        max_points_cents=q_pts_map.get(num, sub.get('max_points_cents') or points_cents),
                        source_text=sub.get('source_text') or '',
                        transcript=sub.get('transcript') or sub.get('student_answer') or '',
                        reference_answer=sub.get('reference_answer') or '',
                        feedback=sub.get('feedback') or sub_ai.get('feedback') or '',
                        priority_action=sub.get('priority_action') or (sub_ai.get('next_steps') or [''])[0],
                        component_reviews=sub.get('component_reviews') or sub_ai.get('component_reviews') or {},
                        errors=sub.get('errors') or sub_ai.get('errors') or [],
                        projection=sub.get('projection'),
                        native=sub_native,
                        question=sub.get('question'),
                        binding=sub.get('binding'),
                        error=sub.get('error') or '',
                    ))
                out['sub_items'] = sub_items
                alignment_error = number_error(multi_meta['numbers'], [s['number'] for s in sub_items])
                if st == 'requesting':
                    out['state'] = 'running'
                elif st == 'succeeded':
                    scored = [s for s in sub_items if s['suggested_score_cents'] is not None]
                    failed_subs = [s for s in sub_items if s['suggested_score_cents'] is None]
                    if sub_items and not failed_subs and not alignment_error:
                        out['state'] = 'succeeded'
                        out['suggested_score_cents'] = sum(s['suggested_score_cents'] for s in scored)
                        out['practice_id'] = scored[0].get('practice_id')
                        out['projection'] = scored[0].get('projection')
                        out['transcript'] = '\n'.join(f"{s['number']}. {s['transcript']}" for s in sub_items if s['transcript'])
                        out['feedback'] = '；'.join(f"第{s['number']}题：{s['feedback']}" for s in sub_items if s['feedback'])
                    else:
                        out['state'] = 'failed'
                        if alignment_error:
                            out['error'] = alignment_error
                        elif failed_subs:
                            out['error'] = '；'.join(f"第{s['number']}题：{s['error'] or '未出分'}" for s in failed_subs)
                        else:
                            out['error'] = img_view.get('error') or '图片已识别但未能生成建议分'
                        if img_view.get('has_raw_response'):
                            out['recomputable'] = True
                elif st in ('failed', 'unknown'):
                    out['state'] = st
                    out['error'] = img_view.get('error') or '图片批改未完成'
                    if img_view.get('can_recheck') or img_view.get('has_raw_response'):
                        out['recomputable'] = True
                else:
                    out['state'] = 'queued'
            else:
                multiple_responses = st == 'succeeded' and len(items) != 1
                first = items[0] if items else None
                if first and not multiple_responses:
                    first_native = first.get('native') or {}
                    first_ai = first_native.get('ai_result') or {}
                    out.update(
                        practice_id=first.get('practice_id') or item['practice_id'],
                        suggested_score_cents=first.get('suggested_score_cents'),
                        transcript=first.get('transcript') or first.get('student_answer') or '',
                        feedback=first.get('feedback') or first_ai.get('feedback') or '',
                        priority_action=first.get('priority_action') or (first_ai.get('next_steps') or [''])[0],
                        component_reviews=first.get('component_reviews') or first_ai.get('component_reviews') or {},
                        errors=first.get('errors') or first_ai.get('errors') or [],
                        projection=first.get('projection'),
                        native=first_native,
                        question=first.get('question'),
                        binding=first.get('binding'),
                        error=first.get('error') or '',
                    )
                if multiple_responses:
                    out['state'] = 'failed'
                    out['error'] = f'这张照片识别出 {len(items)} 份作答；每张样本照片须对应一份作答，请裁成单份后重新提交。'
                elif st == 'requesting':
                    out['state'] = 'running'
                elif st == 'succeeded':
                    if out['suggested_score_cents'] is not None:
                        out['state'] = 'succeeded'
                    else:
                        out['state'] = 'failed'
                        out['error'] = out['error'] or img_view.get('error') or '图片已识别但未能生成建议分'
                        if img_view.get('has_raw_response'):
                            out['recomputable'] = True
                elif st in ('failed', 'unknown'):
                    out['state'] = st
                    out['error'] = img_view.get('error') or out['error'] or '图片批改未完成'
                    if img_view.get('can_recheck'):
                        out['recomputable'] = True
                else:
                    out['state'] = 'queued'

        out.update(_score_fields(out['suggested_score_cents'], out['teacher_ref_score_cents']))
        if multi_meta:
            # A historical total reference is only for comparison. Require every configured question.
            subs = out['sub_items']
            overridden = any(s['score_source'] == 'teacher' for s in subs)
            complete = bool(subs) and not alignment_error and all(s['effective_score_cents'] is not None for s in subs)
            out['effective_score_cents'] = sum(s['effective_score_cents'] for s in subs) if complete else None
            out['score_source'] = ('teacher' if overridden else 'ai') if complete else None
            out['has_teacher_override'] = overridden
        else:
            out['has_teacher_override'] = out['score_source'] == 'teacher'
        out['effective_state'] = 'succeeded' if out['effective_score_cents'] is not None else out['state']
        out['max_points_cents'] = points_cents
        return out

    def _summarize(items, multi_meta=None):
        total = len(items)
        succeeded_scores = [it['suggested_score_cents'] for it in items if it['state'] == 'succeeded' and it['suggested_score_cents'] is not None]
        effective_scores = [it['effective_score_cents'] for it in items if it['effective_score_cents'] is not None]
        failed_count = sum(1 for it in items if it['state'] in ('failed', 'unknown'))
        pending_count = sum(1 for it in items if it['state'] in ('queued', 'running'))
        completed_count = total - pending_count
        diffs = [it['diff_cents'] for it in items if it.get('diff_cents') is not None]
        recomputable_count = sum(1 for it in items if it.get('recomputable'))
        band_counts = {}
        for it in items:
            for dimension, review in (it.get('component_reviews') or {}).items():
                band=review.get('band_id') if isinstance(review,dict) else None
                if band:
                    counts=band_counts.setdefault(dimension,{})
                    counts[band]=counts.get(band,0)+1
        question_stats = []
        if multi_meta:
            for num in multi_meta['numbers']:
                subs = [
                    sub
                    for it in items
                    for sub in (it.get('sub_items') or [])
                    if sub['number'] == num
                ]
                scores = [s['suggested_score_cents'] for s in subs if s['suggested_score_cents'] is not None]
                refs = [s['teacher_ref_score_cents'] for s in subs if s['teacher_ref_score_cents'] is not None]
                paired = [s['diff_cents'] for s in subs if s['diff_cents'] is not None]
                question_stats.append(dict(
                    number=num,
                    max_points_cents=multi_meta['question_points'].get(num),
                    succeeded=len(scores),
                    avg_score_cents=round(sum(scores) / len(scores)) if scores else None,
                    ref_compared_count=len(paired),
                    ref_avg_score_cents=round(sum(refs) / len(refs)) if refs else None,
                    mae_cents=round(sum(map(abs, paired)) / len(paired)) if paired else None,
                    mean_bias_cents=round(sum(paired) / len(paired)) if paired else None,
                ))
        return dict(
            total=total,
            completed=completed_count,
            succeeded=len(succeeded_scores),
            effective_succeeded=len(effective_scores),
            effective_avg_score_cents=round(sum(effective_scores) / len(effective_scores)) if effective_scores else None,
            failed=failed_count,
            pending=pending_count,
            recomputable_count=recomputable_count,
            avg_score_cents=round(sum(succeeded_scores) / len(succeeded_scores)) if succeeded_scores else None,
            min_score_cents=min(succeeded_scores) if succeeded_scores else None,
            max_score_cents=max(succeeded_scores) if succeeded_scores else None,
            ref_compared_count=len(diffs),
            mae_cents=round(sum(abs(d) for d in diffs) / len(diffs)) if diffs else None,
            mean_bias_cents=round(sum(diffs) / len(diffs)) if diffs else None,
            band_counts=band_counts,
            question_stats=question_stats,
        )

    def view_set(sid):
        with db() as conn:
            s = owned_set(conn, sid)
            rows = conn.execute('SELECT * FROM practice_sample_items WHERE set_id=? ORDER BY seq, id', (sid,)).fetchall()
            cfg = {k:v for k,v in json.loads(s['config_json'] or '{}').items() if not k.startswith('_')}
            base_pts_cents = points_to_cents(s['points'])
            multi_meta = _multi_translation_meta(s['kind'], cfg, base_pts_cents) if s['source_type']=='image' else None
            pts_cents = multi_meta['total_points_cents'] if multi_meta else base_pts_cents
            items = [_item_dto(conn, r, pts_cents, s['kind'], multi_meta=multi_meta) for r in rows]
        summary = _summarize(items, multi_meta=multi_meta)
        return dict(
            set=dict(
                id=s['id'],
                kind=s['kind'],
                kind_label=KIND_LABELS.get(s['kind'], s['kind']),
                title=s['title'],
                points=pts_cents / 100,
                question_points=multi_meta['question_points'] if multi_meta else {},
                question_numbers=multi_meta['numbers'] if multi_meta else [],
                source_type=s['source_type'],
                total_count=s['total_count'],
                created_at=s['created_at'],
                updated_at=s['updated_at'],
                config=cfg,
            ),
            items=items,
            summary=summary,
        )

    @app.get('/api/practice/sample-sets')
    def list_sample_sets():
        with db() as conn:
            rows = conn.execute(
                'SELECT * FROM practice_sample_sets WHERE owner_id=? ORDER BY id DESC LIMIT 30',
                (g.teacher_id,),
            ).fetchall()
        out = []
        for s in rows:
            try:
                v = view_set(s['id'])
                out.append(dict(
                    **v['set'],
                    completed_count=v['summary']['completed'],
                    effective_succeeded=v['summary']['effective_succeeded'],
                    effective_avg_score_cents=v['summary']['effective_avg_score_cents'],
                    succeeded_count=v['summary']['succeeded'],
                    average_score=round(v['summary']['avg_score_cents'] / 100, 2) if v['summary']['avg_score_cents'] is not None else None,
                ))
            except Exception:
                out.append(dict(
                    id=s['id'],
                    kind=s['kind'],
                    kind_label=KIND_LABELS.get(s['kind'], s['kind']),
                    title=s['title'],
                    points=s['points'],
                    source_type=s['source_type'],
                    total_count=s['total_count'],
                    completed_count=0,
                    succeeded_count=0,
                    average_score=None,
                    created_at=s['created_at'],
                ))
        return jsonify(sets=out)

    @app.get('/api/practice/sample-sets/<int:sid>')
    def get_sample_set(sid):
        return jsonify(view_set(sid))

    @app.post('/api/practice/sample-sets/<int:sid>/recompute')
    def recompute_sample_set(sid):
        requeued = 0
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            owned_set(conn, sid)
            rows = conn.execute(
                "SELECT image_import_id FROM practice_sample_items WHERE set_id=? AND source_type='image' AND image_import_id IS NOT NULL ORDER BY seq, id",
                (sid,),
            ).fetchall()
            for r in rows:
                iid = r['image_import_id']
                imp = conn.execute(
                    'SELECT id, state, result FROM practice_question_imports WHERE id=? AND owner_id=?',
                    (iid, g.teacher_id),
                ).fetchone()
                if not imp:
                    continue
                data = json.loads(imp['result'])
                if not data.get('raw_response'):
                    continue
                imp_items = data.get('items') or []
                needs = imp['state'] == 'failed' or not imp_items or any(
                    not isinstance(u, dict) or not u.get('practice_id') or u.get('error') for u in imp_items
                )
                if not needs:
                    continue
                jid = data.get('job_id')
                job = conn.execute('SELECT state FROM grading_jobs WHERE id=? AND owner_id=?', (jid, g.teacher_id)).fetchone() if jid else None
                if not job or job['state'] in ('queued', 'running'):
                    continue
                data['recompute_round'] = int(data.get('recompute_round') or 0) + 1
                data['items'] = []
                data.pop('error', None)
                data.pop('error_code', None)
                conn.execute("UPDATE practice_question_imports SET state='queued', result=? WHERE id=?", (canonical(data), iid))
                conn.execute(
                    "UPDATE grading_jobs SET state='queued', completed=0, message='本地重新解析与算分，不重复调用模型。', updated_at=? WHERE id=?",
                    (stamp(), jid),
                )
                requeued += 1
        if requeued:
            app.extensions['grading_jobs'].kick()
        return jsonify(requeued=requeued, **view_set(sid)), 202

    @app.post('/api/practice/sample-sets')
    def create_sample_set():
        if not app.config.get('PRACTICE_DIRECT_ENABLED'):abort(409,description='当前环境尚未启用普通直接批改')
        is_multipart = request.content_type and 'multipart/form-data' in request.content_type
        if is_multipart:
            # Each photo is checked against the normal 10 MB image limit below.
            request.max_content_length = max(request.max_content_length or 0, MAX_SAMPLE_UPLOAD)
            kind = str(request.form.get('kind', 'summary')).strip()
            if kind not in ('essay', 'summary', 'translation'):
                abort(400, description='请选择支持的题型（概要写作、作文或中译英）')
            default_pts = 10 if kind == 'summary' else 25 if kind == 'essay' else 5
            pts_raw = request.form.get('points', str(default_pts))
            try:
                pts_cents = points_to_cents(str(pts_raw))
            except ValueError:
                abort(400, description='请填写有效的满分分值')
            if not 0 < pts_cents <= 100000:
                abort(400, description='满分须在 0.01 到 1000 之间')
            points_val = pts_cents / 100
            title = str(request.form.get('title', '')).strip()[:120] or f"{KIND_LABELS.get(kind, kind)}批量样本"
            source_passage = str(request.form.get('source_passage', '')).strip()
            requirements = str(request.form.get('requirements', '')).strip()
            source_text = str(request.form.get('source_text', '')).strip()
            teacher_prompt = str(request.form.get('teacher_prompt', '')).strip()
            reference_answers = str(request.form.get('reference_answers', '')).strip()
            word_policy = str(request.form.get('word_policy', 'standard')).strip() or 'standard'
            key_points = [t.strip() for t in str(request.form.get('key_points', '')).splitlines() if t.strip()]
            if kind == 'summary' and (not source_passage or len(source_passage) > 4000):
                abort(400, description='概要写作须填写 4000 字以内的阅读原文')
            if kind == 'essay' and not requirements:abort(400,description='请填写全组共用的写作要求')
            if kind == 'translation' and not source_text:
                abort(400, description='中译英批量批改请填写中文原题')
            if word_policy not in WORD_POLICY_LABELS:abort(400,description='请选择有效的超词规则')
            if len(requirements) > 4000 or len(reference_answers) > 20000 or len(source_text)>4000 or len(teacher_prompt)>4000:
                abort(400, description='题目要求或参考答案字数超出限制')
            files = [f for f in request.files.getlist('images') if f and getattr(f, 'filename', '')]
            if not files:
                abort(400, description='请至少选择 1 张学生作答照片')
            if len(files) > 30:
                abort(400, description='单批最多上传 30 张手写照片')
            decoded = []
            for f in files:
                raw = f.read(10 * 1024 * 1024 + 1)
                img_obj, _ = decode_photo(raw, f.filename)
                decoded.append((raw, img_obj, f.filename))
            labels_raw = request.form.get('labels_json', '')
            custom_labels = []
            if labels_raw:
                try:
                    parsed_labels = json.loads(labels_raw)
                    if isinstance(parsed_labels, list):
                        custom_labels = [str(x or '').strip()[:60] for x in parsed_labels]
                except Exception:
                    custom_labels = []

            shared_tasks = {}
            question_points = {}
            if kind == 'translation':
                try:
                    shared_tasks = parse_translation_tasks(source_text)
                    validate_references(reference_answers, shared_tasks)
                except ValueError as err:
                    abort(400, description=str(err))
                if shared_tasks:
                    qp_raw = request.form.get('question_points_json', '').strip()
                    qp_parsed = {}
                    if qp_raw:
                        try:
                            qp_obj = json.loads(qp_raw)
                            if isinstance(qp_obj, dict):
                                qp_parsed = qp_obj
                        except Exception:
                            abort(400, description='分题满分格式无效')
                    for num, txt in shared_tasks.items():
                        raw_q_pts = qp_parsed.get(num)
                        if raw_q_pts not in (None, ''):
                            try:
                                q_cents = points_to_cents(raw_q_pts)
                            except (ValueError, TypeError):
                                abort(400, description=f'第 {num} 题的分值格式无效')
                        else:
                            q_cents = extract_inline_points_cents(txt) or pts_cents
                        if not 0 < q_cents <= 100000:
                            abort(400, description=f'第 {num} 题的分值须在 0.01 到 1000 之间')
                        question_points[num] = q_cents
                    points_val = sum(question_points.values()) / 100

            cfg = dict(
                source_text=source_text,
                source_passage=source_passage,
                requirements=requirements,
                teacher_prompt=teacher_prompt,
                reference=reference_answers,
                word_policy=word_policy,
                key_points=key_points,
            )
            if question_points:
                cfg['question_points'] = question_points
                cfg['question_numbers'] = list(shared_tasks.keys())
            rows=[dict(seq=i,label=custom_labels[i-1] if i<=len(custom_labels) and custom_labels[i-1] else f'样本 {i}',image_sha256=sha256(raw).hexdigest()) for i,(raw,_,_) in enumerate(decoded,1)]
            set_id,created=create_group(kind,title,points_val,'image',cfg,rows,request.form.get('request_key') or uuid4().hex)
            if not created:return jsonify(view_set(set_id)),202

            enqueue_image = app.extensions['practice_image_enqueue']
            for idx, (raw, img_obj, _) in enumerate(decoded, start=1):
                label = (custom_labels[idx - 1] if idx - 1 < len(custom_labels) and custom_labels[idx - 1] else f'样本 {idx}')
                try:
                    res = enqueue_image(
                    raw_bytes=raw,
                    image_obj=img_obj,
                    kind=kind,
                    points_raw=str(pts_cents / 100),
                    requirements='\n'.join(t for t in (teacher_prompt,) if t),
                    shared_task=source_text if kind=='translation' else requirements if kind=='essay' else 'Summarize the main idea and main points in no more than 60 words.',
                    reference_answers=reference_answers,
                    source_passage=source_passage,
                    key_points=key_points,
                    word_policy=word_policy if kind == 'summary' else '',
                    request_key=f'sample-img-{set_id}-{idx}',
                    check_unknown=False,
                    question_points=question_points or None,
                    )
                    save_item(set_id,idx,image_import_id=res['id'])
                except usage_quota.QuotaExceededError as error:
                    quota_stop(set_id,idx,error.message)
                    raise
                except HTTPException as error:save_item(set_id,idx,error=error.description)
            return jsonify(view_set(set_id)), 202

        # JSON text batch
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            abort(400, description='请求格式无效')
        kind = str(data.get('kind', 'summary')).strip()
        if kind not in ('essay', 'summary', 'translation'):
            abort(400, description='请选择支持的题型（概要写作、作文或中译英）')
        default_pts = 10 if kind == 'summary' else 25 if kind == 'essay' else 5
        try:
            pts_cents = points_to_cents(data.get('points', default_pts))
        except (ValueError, TypeError):
            abort(400, description='请填写有效的满分分值')
        if not 0 < pts_cents <= 100000:
            abort(400, description='满分须在 0.01 到 1000 之间')
        points_val = pts_cents / 100
        items = data.get('items')
        if not isinstance(items, list) or not items:
            abort(400, description='请至少输入 1 份学生样本作答')
        if len(items) > 50:
            abort(400, description='单批最多支持 50 份文字样本')

        source_text = str(data.get('source_text') or '').strip()
        source_passage = str(data.get('source_passage') or '').strip()
        requirements = str(data.get('requirements') or '').strip()
        reference = str(data.get('reference') or '').strip()
        teacher_prompt = str(data.get('teacher_prompt') or '').strip()
        word_policy = str(data.get('word_policy') or 'standard').strip() or 'standard'
        if word_policy not in WORD_POLICY_LABELS:abort(400,description='请选择有效的超词规则')
        if not isinstance(data.get('key_points',[]),list):abort(400,description='核心内容要点格式无效')
        key_points = [str(x).strip() for x in (data.get('key_points') or []) if str(x).strip()]
        if kind == 'summary' and (not source_passage or len(source_passage) > 4000):
            abort(400, description='概要写作须提供 4000 字以内的阅读原文')
        if kind == 'essay' and not requirements:
            abort(400, description='请填写应用文/作文的写作要求')
        if kind == 'translation':
            if not source_text:
                abort(400, description='中译英须填写中文原题')
            try:
                validate_references(reference, parse_translation_tasks(source_text))
            except ValueError as err:
                abort(400, description=str(err))
        if len(source_text) > 4000 or len(requirements) > 4000 or len(reference) > 4000 or len(teacher_prompt)>4000:
            abort(400, description='题目材料须在 4000 字以内')

        clean_items = []
        for idx, it in enumerate(items, start=1):
            if not isinstance(it, dict):
                abort(400, description=f'第 {idx} 份样本格式无效')
            text = str(it.get('text') or '').strip()
            if not text:
                abort(400, description=f'第 {idx} 份样本作答内容为空')
            if len(text) > 20000:
                abort(400, description=f'第 {idx} 份样本超过 20000 字上限')
            label = str(it.get('label') or '').strip()[:60] or f'样本 {idx}'
            ref_raw = it.get('teacher_ref_score')
            ref_cents = None
            if ref_raw not in (None, ''):
                try:
                    ref_cents = points_to_cents(ref_raw)
                except (ValueError, TypeError):
                    abort(400, description=f'第 {idx} 份样本的人工参考分无效')
                if not 0 <= ref_cents <= pts_cents:
                    abort(400, description=f'第 {idx} 份样本的人工参考分超出满分范围')
            clean_items.append(dict(seq=idx, label=label, text=text, ref_cents=ref_cents))

        title = str(data.get('title') or '').strip()[:120] or f"{KIND_LABELS.get(kind, kind)}批量样本"
        cfg = dict(
            source_text=source_text,
            source_passage=source_passage,
            requirements=requirements,
            reference=reference,
            teacher_prompt=teacher_prompt,
            word_policy=word_policy,
            key_points=key_points,
        )
        set_id,created=create_group(kind,title,points_val,'text',cfg,clean_items,data.get('request_key') or uuid4().hex)
        if not created:return jsonify(view_set(set_id)),202

        standard_mode = 'direct' if app.config.get('PRACTICE_DIRECT_ENABLED') else 'quick'
        for it in clean_items:
            create_body = dict(
                request_key=f'sample-txt-{set_id}-{it["seq"]}',
                kind=kind,
                points=points_val,
                source_text=source_text,
                reference=reference,
                requirements=requirements,
                source_passage=source_passage,
                key_points=key_points,
            )
            try:
                p = call('/api/practice', create_body)
                pid = p['id']
                save_item(set_id,it['seq'],practice_id=pid)
                p = call(f'/api/practice/{pid}/text', dict(transcript=it['text'], verified=True, revision=p['revision']))
                if teacher_prompt:
                    p = call(f'/api/practice/{pid}/prompt', dict(teacher_prompt=teacher_prompt, revision=p['revision']))
                if kind == 'summary':
                    call(f"/api/questions/{p['question_id']}/scoring-standard/classroom", dict(word_policy=word_policy, instructions=teacher_prompt))
                call(f'/api/practice/{pid}/grade', dict(
                    request_key=f'sample-grade-{set_id}-{it["seq"]}',
                    mode='missing',
                    standard_mode=standard_mode,
                ))
            except HTTPException as error:
                if error.response is not None and error.response.status_code == 429:
                    quota_stop(set_id,it['seq'],error.response.json['error'])
                    raise
                save_item(set_id,it['seq'],error=error.description)
        return jsonify(view_set(set_id)), 202

    @app.patch('/api/practice/sample-sets/<int:sid>/items/<int:item_id>')
    def update_sample_item(sid, item_id):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not data or set(data) - {'label', 'teacher_ref_score', 'sub_number'}:
            abort(400, description='请提供要修改的样本字段')
        if 'sub_number' in data and 'teacher_ref_score' not in data:
            abort(400, description='请提供该题人工参考分')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            s = owned_set(conn, sid)
            item = conn.execute('SELECT * FROM practice_sample_items WHERE id=? AND set_id=?', (item_id, sid)).fetchone()
            if item is None:
                abort(404, description='未找到该样本条目')
            label = item['label']
            if 'label' in data:
                val = str(data['label'] or '').strip()
                if not 1 <= len(val) <= 60:
                    abort(400, description='样本编号或名称须为 1 到 60 个字符')
                label = val
            ref_cents = item['teacher_ref_score_cents']
            refs = json.loads(item['sub_refs_json'])
            if 'teacher_ref_score' in data:
                base = points_to_cents(s['points'])
                meta = _multi_translation_meta(s['kind'], json.loads(s['config_json']), base) if s['source_type']=='image' else None
                max_cents = meta['total_points_cents'] if meta else base
                raw_score = data['teacher_ref_score']
                if 'sub_number' in data:
                    num = str(data['sub_number'])
                    if not meta or num not in meta['question_points']:
                        abort(400, description='该样本没有此题号')
                    max_cents = meta['question_points'][num]
                    if raw_score not in (None, '') and not re.fullmatch(r'(?:[0-9]+(?:\.[0-9]{1,2})?|\.[0-9]{1,2})', str(raw_score)):
                        abort(400, description='人工参考分须为非负数，最多两位小数')
                elif refs:
                    abort(400, description='已分题给分，请按题修改人工参考分')
                if raw_score in (None, ''):
                    ref_cents = None
                else:
                    try:
                        ref_cents = points_to_cents(raw_score)
                    except (ValueError, TypeError):
                        abort(400, description='人工参考分格式无效')
                    if not 0 <= ref_cents <= max_cents:
                        abort(400, description='人工参考分不能超出本题满分')
                if 'sub_number' in data:
                    if ref_cents is None:
                        refs.pop(num, None)
                    else:
                        refs[num] = ref_cents
                    ref_cents = sum(refs.values()) if refs.keys() == meta['question_points'].keys() else None
            conn.execute(
                'UPDATE practice_sample_items SET label=?, teacher_ref_score_cents=?, sub_refs_json=? WHERE id=?',
                (label, ref_cents, canonical(refs), item_id),
            )
            conn.execute('UPDATE practice_sample_sets SET updated_at=? WHERE id=?', (stamp(), sid))
        return jsonify(view_set(sid))

    @app.get('/api/practice/sample-sets/<int:sid>/export.csv')
    def export_sample_csv(sid):
        data = view_set(sid)
        s = data['set']
        buf = io.StringIO()
        writer = csv.writer(buf)
        q_nums = s.get('question_numbers') or []
        final_cols = ['最终分', 'effective_score_cents', *[f'第{n}题最终分' for n in q_nums]]
        if q_nums:
            writer.writerow(['样本编号', '题型', '状态', 'AI总建议分', '总满分', *[f'第{n}题' for n in q_nums], '人工参考分', '分差(AI-人工)', '学生作答', 'AI总评', *final_cols])
        else:
            writer.writerow(['样本编号', '题型', '状态', 'AI建议分', '满分', '人工参考分', '分差(AI-人工)', '分项得分', '学生作答', 'AI总评', *final_cols])
        state_names = {'succeeded': '已完成', 'failed': '批改未完成', 'unknown': '结果待核查', 'queued': '排队中', 'running': '批改中'}
        dim_names = {'content': '内容', 'language': '语言', 'organization': '组织结构', 'expression': '表达', 'semantic': '语义', 'completeness': '要点完整', 'grammar': '语法'}
        for it in data['items']:
            final = it['effective_score_cents']
            final_pts = final / 100 if final is not None else ''
            ai_pts = f"{it['suggested_score_cents'] / 100:.2f}".rstrip('0').rstrip('.') if it['suggested_score_cents'] is not None else ''
            ref_pts = f"{it['teacher_ref_score_cents'] / 100:.2f}".rstrip('0').rstrip('.') if it['teacher_ref_score_cents'] is not None else ''
            diff_pts = f"{it['diff_cents'] / 100:+.2f}".rstrip('0').rstrip('.') if it.get('diff_cents') is not None else ''
            if q_nums:
                sub_map = {str(sub.get('number')): sub for sub in (it.get('sub_items') or [])}
                sub_cols = [
                    (f"{sub_map[n]['suggested_score_cents'] / 100:.2f}".rstrip('0').rstrip('.') if n in sub_map and sub_map[n].get('suggested_score_cents') is not None else '')
                    for n in q_nums
                ]
                writer.writerow([
                    _csv_safe(it['label']),
                    s['kind_label'],
                    state_names.get(it['state'], it['state']),
                    ai_pts,
                    s['points'],
                    *sub_cols,
                    ref_pts,
                    diff_pts,
                    _csv_safe(it.get('transcript') or ''),
                    _csv_safe(it.get('feedback') or it.get('error') or ''),
                    final_pts, final,
                    *[sub_map[n]['effective_score_cents'] / 100 if sub_map.get(n, {}).get('effective_score_cents') is not None else '' for n in q_nums],
                ])
            else:
                comp_parts = []
                for k, v in (it.get('component_reviews') or {}).items():
                    if isinstance(v, dict) and v.get('score_cents') is not None:
                        sc = f"{v['score_cents'] / 100:.2f}".rstrip('0').rstrip('.')
                        comp_parts.append(f"{dim_names.get(k, k)} {sc}")
                writer.writerow([
                    _csv_safe(it['label']),
                    s['kind_label'],
                    state_names.get(it['state'], it['state']),
                    ai_pts,
                    s['points'],
                    ref_pts,
                    diff_pts,
                    _csv_safe(' / '.join(comp_parts)),
                    _csv_safe(it.get('transcript') or ''),
                    _csv_safe(it.get('feedback') or it.get('error') or ''),
                    final_pts, final,
                ])
        csv_bytes = ('\ufeff' + buf.getvalue()).encode('utf-8')
        return Response(
            csv_bytes,
            mimetype='text/csv; charset=utf-8',
            headers={'Content-Disposition': f'attachment; filename="sample-set-{sid}.csv"'},
        )
