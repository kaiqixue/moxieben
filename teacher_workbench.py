"""Read-only teacher attention queue and lossless, on-demand image previews."""
import io
import json
import math
from pathlib import Path

from flask import abort, g, jsonify, request, send_file
from PIL import Image, ImageDraw
import writing_grading


def submission_attention(detail):
    """Completion describes grading; attention describes evidence still worth checking."""
    pages = detail['pages']
    if detail.get('capture_hold') == 'open' or not has_submission_content(detail) or detail['grading_state'] == 'running' or (detail.get('processing_job') or {}).get('state') in ('queued','running') or any(p['status']=='running' for p in pages):
        return {'failed':False, 'ungraded':False, 'uncertain':0, 'attention':False}
    uncertain = sum(q['uncertain'] for q in detail['reviews'])
    confirmed = all(q['confirmed'] for q in detail['reviews'])
    # Legacy supplements left error text on successfully graded pages.
    failed = detail['grading_state'] == 'failed' or any(
        p['status'] == 'error' or (p.get('error') and not (
            p['status'] == 'done' and (detail['grading_state'] == 'final' or
                (confirmed and p.get('manually_reviewed') and not p['needs_review']))))
        for p in pages)
    return {'failed': bool(failed), 'ungraded': has_submission_content(detail) and not detail['is_final'] and not failed and not uncertain,
            'uncertain': uncertain, 'attention': has_submission_content(detail) and (not detail['is_final'] or failed or bool(uncertain))}


def has_submission_content(detail):
    return bool(detail and (detail.get('pages') or detail.get('text_submission')))


def recognition_status(detail):
    attention = submission_attention(detail)
    processing = detail.get('capture_hold') == 'open' or detail['grading_state']=='running' or (detail.get('processing_job') or {}).get('state') in ('queued','running') or any(p['status']=='running' for p in detail['pages'])
    state = ('not_uploaded' if not has_submission_content(detail) else 'processing' if processing else
             'failed' if attention['failed'] else 'uncertain' if attention['uncertain'] else
             'completed' if detail['is_final'] else 'ungraded')
    return {'state':state, 'needs_attention':attention['attention'], 'uncertain_count':attention['uncertain'],
            'failed':attention['failed'], 'first_question_id': next((q['question_id'] for q in detail['reviews']
                if q['uncertain']),None) if attention['uncertain'] else None}


def task_counts(submissions):
    active = [s for s in submissions if not (s.get('identity') or {}).get('exempt')]
    return {'uploaded_count':sum(s['recognition']['state']!='not_uploaded' for s in active),
            'completed_count':sum(s['is_final'] and s['recognition']['state']!='not_uploaded' for s in active),
            'attention_count':sum(s['recognition']['needs_attention'] for s in active),
            'uncertain_submissions':sum(bool(s['recognition']['uncertain_count']) for s in active),
            'uncertain_questions':sum(s['recognition']['uncertain_count'] for s in active),
            'failed_count':sum(s['recognition']['failed'] for s in active),
            'processing_count':sum(s['recognition']['state']=='processing' for s in active)}


def processing_identity_photo_ids(conn, assignment_ids):
    """Only an active job's identity/matching snapshot is still system-owned."""
    if not assignment_ids:
        return set()
    waiting = {r[0] for r in conn.execute(f'''SELECT id FROM batch_photos WHERE status='capture_waiting'
        AND assignment_id IN ({','.join('?' for _ in assignment_ids)}) AND excluded=0''', assignment_ids)}
    return waiting | {r[0] for r in conn.execute(f'''SELECT DISTINCT p.id FROM batch_photos p
        JOIN grading_jobs j ON j.assignment_id=p.assignment_id
        JOIN json_each(j.photo_ids) ids ON ids.value=p.id
        LEFT JOIN assignment_students s ON s.id=p.suggested_student_id
        WHERE p.assignment_id IN ({','.join('?' for _ in assignment_ids)})
        AND j.state IN ('queued','running') AND j.stage IN ('identifying','matching','identity_review')
        AND p.submission_id IS NULL AND p.excluded=0 AND COALESCE(s.exempt,0)=0''', assignment_ids)}


def pending_identity_photos(conn, assignment_ids):
    """Use the same population for dashboard counts and actionable identity items."""
    result = []
    processing = processing_identity_photo_ids(conn, assignment_ids)
    for aid in assignment_ids:
        result.extend(dict(p) for p in conn.execute('''SELECT p.* FROM batch_photos p
            LEFT JOIN assignment_students s ON s.id=p.suggested_student_id
            WHERE p.assignment_id=? AND p.submission_id IS NULL AND p.excluded=0
            AND p.status NOT IN ('confirmed','identifying') AND COALESCE(s.exempt,0)=0 ORDER BY p.id''', (aid,)) if p['id'] not in processing)
    return result


def attention_snapshot(conn, assignment_ids, submissions, include_items=False):
    """One read-only evaluator for queue items and grouped dashboard counts."""
    keys = ('identity_photos', 'processing_photos', 'failed_submissions', 'ungraded_submissions',
            'uncertain_questions', 'uncertain_submissions', 'attention_count')
    summary = dict.fromkeys(keys, 0)
    grouped = {aid: dict.fromkeys((*keys, 'attention_submissions', 'processing_submissions'), 0) | {'first_uncertain': None}
               for aid in assignment_ids}
    items = []

    def add(aid, key, amount=1):
        if key in summary:
            summary[key] += amount
        if aid in grouped:
            grouped[aid][key] += amount

    def item(kind, identity, sid=None, question=None, reason='', photo_id=None, aid=None):
        question = question or {}
        qid = question.get('question_id')
        entry = {'id': f'{kind}:{photo_id or sid}' + (f':{qid}' if qid else ''),
            'kind': kind, 'student_name': identity.get('name') or '',
            'student_code': identity.get('student_code') or '', 'submission_id': sid,
            'question_id': qid, 'number': question.get('number'), 'reason': reason,
            'photo_id': photo_id, 'assignment_id': aid or identity.get('assignment_id')}
        if kind == 'question':
            entry.update(question_number=question['number'], answer=question['answer'],
                         points=question['points'], transcript=question['transcript'],
                         ai_transcript=None, ai_suggested_score=None,
                         crop_url=f'/api/submissions/{sid}/questions/{qid}/crop',
                         quick_review=question['kind'] not in writing_grading.KINDS
                                      and question.get('scoring_mode') != 'translation')
        items.append(entry)

    if assignment_ids:
        processing = processing_identity_photo_ids(conn, assignment_ids)
        fields = ',p.error,p.match_details,s.name,s.student_code' if include_items else ''
        for photo in conn.execute(f'''SELECT p.id,p.assignment_id,p.status{fields} FROM batch_photos p
                LEFT JOIN assignment_students s ON s.id=p.suggested_student_id
                WHERE p.assignment_id IN ({','.join('?' for _ in assignment_ids)})
                AND p.submission_id IS NULL AND p.excluded=0 AND COALESCE(s.exempt,0)=0
                ORDER BY p.id''', assignment_ids):
            aid = photo['assignment_id']
            if photo['id'] in processing:
                add(aid, 'processing_photos')
            elif photo['status'] not in ('confirmed', 'identifying'):
                add(aid, 'identity_photos')
                add(aid, 'attention_count')
                if include_items:
                    details = json.loads(photo['match_details'] or '{}')
                    item('identity', dict(photo), reason=photo['error'] or details.get('reason') or
                         '照片身份尚未确定，请对照姓名和名单。', photo_id=photo['id'], aid=aid)
    for detail in submissions:
        identity = detail.get('identity') or {'student_code': detail['student_code']}
        if identity.get('exempt'):
            continue
        aid = identity.get('assignment_id')
        attention = submission_attention(detail)
        add(aid, 'attention_submissions', int(attention['attention']))
        add(aid, 'processing_submissions', int(detail['recognition']['state'] == 'processing'))
        add(aid, 'failed_submissions', int(attention['failed']))
        add(aid, 'ungraded_submissions', int(attention['ungraded']))
        add(aid, 'uncertain_questions', attention['uncertain'])
        add(aid, 'uncertain_submissions', int(bool(attention['uncertain'])))
        add(aid, 'attention_count', int(attention['failed']) + int(attention['ungraded']) + attention['uncertain'])
        if attention['uncertain'] and aid in grouped and grouped[aid]['first_uncertain'] is None:
            grouped[aid]['first_uncertain'] = {'submission_id': detail['id'],
                                               'question_id': detail['recognition']['first_question_id']}
        if include_items:
            sid = detail['id']
            if attention['failed']:
                item('grading_failed', identity, sid, reason=detail['grading_error'] or '照片识别或批改失败，请重试。')
            elif attention['ungraded'] and not attention['uncertain']:
                item('ungraded', identity, sid, reason='答卷尚未完成计分。')
            if attention['uncertain']:
                for question in detail['reviews']:
                    if question['uncertain']:
                        item('question', identity, sid, question,
                             (question['auto_result'] or {}).get('reason') or '作答识别存在不确定，请对照原图。')
    if include_items:
        priority = {'grading_failed': 0, 'question': 1, 'identity': 2, 'ungraded': 3}
        items.sort(key=lambda i: (priority[i['kind']], i['student_code'] or '', i['submission_id'] or 0,
                                  i['number'] or 0, i['photo_id'] or 0))
    return {'summary': summary, 'assignments': grouped, 'items': items}


def reviewed_page_ids(conn, page_ids):
    if not page_ids:
        return set()
    return {r[0] for r in conn.execute(f'''SELECT p.id FROM pages p WHERE p.id IN ({','.join('?' for _ in page_ids)})
        AND EXISTS(SELECT 1 FROM review_events e WHERE e.submission_id=p.submission_id
        AND json_extract(e.snapshot,'$.action')='page_manual_review' AND json_extract(e.snapshot,'$.page_id')=p.id
        AND e.id>COALESCE((SELECT MAX(id) FROM review_events WHERE submission_id=e.submission_id
            AND json_extract(snapshot,'$.action')='automatic_decision'),0)
        AND e.created_at>=COALESCE((SELECT MAX(created_at) FROM ocr_runs WHERE page_id=p.id),'') LIMIT 1)''',page_ids)}


def preview_info(conn, pid):
    page = conn.execute('SELECT submission_id,region_supplement_attempted FROM pages WHERE id=?', (pid,)).fetchone()
    if page is None:
        abort(404)
    reviewed = pid in reviewed_page_ids(conn,[pid])
    runs = []
    for run in conn.execute('SELECT id,success,result FROM ocr_runs WHERE page_id=? ORDER BY id DESC', (pid,)):
        try:
            result = json.loads(run['result'])
        except (ValueError, TypeError):
            continue
        if isinstance(result, dict):
            runs.append((run['id'], run['success'], result))
    latest_full = next((rid for rid, _, r in runs if r.get('source') != 'automatic_region_supplement'), 0)
    candidates = [(rid, r) for rid, success, r in runs if success and (
        r.get('source') != 'automatic_region_supplement' or (page['region_supplement_attempted'] == 1 and rid > latest_full))]
    for _, result in candidates:
        if result.get('source') == 'automatic_region_supplement' and result.get('input_rotation'):
            continue  # An upright crop's orientation does not describe the original full page.
        raw = result.get('raw') or {}
        pruned = raw.get('pruned_result', raw) if isinstance(raw, dict) else {}
        preprocessor = pruned.get('doc_preprocessor_res') if isinstance(pruned, dict) else None
        angle = preprocessor.get('angle') if isinstance(preprocessor, dict) else None
        if type(angle) is int and angle in (0, 90, 180, 270):
            return {'display_rotation': angle, 'manually_reviewed': reviewed}
        # A newer full-page result without orientation must not inherit an old angle.
        if result.get('source') != 'automatic_region_supplement':
            break
    return {'display_rotation': 0, 'manually_reviewed': reviewed}


def question_region(pages, review, suggestion):
    """Use original pixel coordinates for both the queue hint and the crop."""
    def valid(region):
        if not isinstance(region, dict) or type(region.get('page_id')) is not int:
            return False
        page, box = pages.get(region['page_id']), region.get('box')
        return (page and isinstance(box, list) and len(box) == 4
                and all(type(v) in (int, float) for v in box)
                and 0 <= box[0] < box[2] <= page['width']
                and 0 <= box[1] < box[3] <= page['height'])

    pid, boxes = None, []
    for raw in (review['automatic'], review['regions']):
        if not isinstance(raw, str) or not raw.lstrip().startswith('['):
            continue
        regions = json.loads(raw)
        for region in regions:
            if valid(region) and pid in (None, region['page_id']):
                pid = region['page_id']
                boxes.append(region['box'])
        if boxes:
            break
    bounds = [op(coords) for op, coords in zip((min, min, max, max), zip(*boxes))]
    crop = suggestion.get('crop')
    if (suggestion.get('status') == 'readable' and not suggestion.get('error_code')
            and suggestion.get('scope', 'question') == 'question' and valid(crop)
            and pid in (None, crop['page_id'])):
        box = crop['box']
        page = pages[crop['page_id']]
        if (not bounds or (bounds[0] <= box[0] and bounds[1] <= box[1]
                           and bounds[2] >= box[2] and bounds[3] >= box[3] and box != bounds)):
            if (box[2]-box[0])*(box[3]-box[1]) < page['width']*page['height']:
                pid, boxes, bounds = page['id'], [box], box
    if not boxes:
        return next(iter(pages.values()), None), [], None, 'page'
    page = pages[pid]
    x, y, right, bottom = bounds
    large = (right-x)*(bottom-y) > .15*page['width']*page['height']
    pad = max(4, round(min(.35*min(right-x, bottom-y), .025*min(page['width'], page['height']))))
    rect = (max(0, math.floor(x)-pad), max(0, math.floor(y)-pad),
            min(page['width'], math.ceil(right)+pad), min(page['height'], math.ceil(bottom)+pad))
    return page, boxes, rect, 'large' if large else 'local'


def quick_rotation(angle, blocks):
    # A mistaken quarter turn makes horizontal paragraphs vertical. Only override
    # with a strong page-wide consensus, using reading order for the direction.
    lines = []
    for block in blocks:
        box = block.get('box') if isinstance(block, dict) else None
        if isinstance(box, list) and len(box) == 4 and all(type(v) in (int, float) for v in box):
            x, y, r, b = box
            if 0 < 2*(b-y) <= r-x:
                lines.append((False, y+b))
            elif 0 < 2*(r-x) <= b-y:
                lines.append((True, x+r))
    sideways = angle in (90, 270)
    positions = [pos for vertical, pos in lines if vertical != sideways]
    if len(positions) >= max(3, .75*len(lines)):
        forward = positions[-1] > positions[0]
        return (0 if forward else 180) if sideways else (270 if forward else 90)
    return angle


def quick_image(source, boxes, rect, angle, full):
    if full or not boxes:
        image = source
        if not full:
            image.thumbnail((960, 960))
    else:
        image = source.crop(rect).convert('RGB')
        draw = ImageDraw.Draw(image, 'RGBA')
        stroke = max(2, round(max(image.size)/175))
        for x, y, r, b in boxes:
            draw.rectangle((x-rect[0]-stroke, y-rect[1]-stroke, r-rect[0]+stroke-1, b-rect[1]+stroke-1),
                           outline=(0, 125, 235, 195), width=stroke)
    if angle:
        image = image.rotate(angle, expand=True)
    image.info.clear()
    return image


def recoverable(detail):
    return (detail['grading_state'] == 'idle' and not detail.get('processing_job')
            and not detail.get('capture_hold') and bool(detail['pages'])
            and not (detail.get('identity') or {}).get('exempt')
            and all(p['status'] == 'done' and not p['error'] for p in detail['pages'])
            and all(q['kind'] not in writing_grading.KINDS and q.get('scoring_mode') != 'translation'
                    and not (q['confirmed'] or q['teacher_edited'] or q['auto_result'])
                    for q in detail['reviews']))


def register(app, db, row, submission_detail, uploads, submission_summaries):
    def attention_response(conn, assignment_ids, submissions):
        conn.execute('BEGIN')
        details = submission_summaries(conn, submissions).values()
        snapshot = attention_snapshot(conn, assignment_ids, details, True)
        pending = {}
        for item in snapshot['items']:
            if item['kind'] == 'question':
                pending.setdefault(item['submission_id'], {})[item['question_id']] = item
        if pending:
            # Only full reviews can verify a suggestion against the current page and review history.
            marks = ','.join('?' for _ in pending)
            current = {}
            for sid, in conn.execute(f'SELECT DISTINCT submission_id FROM visual_suggestions WHERE submission_id IN ({marks})',
                                     list(pending)):
                suggestions = submission_detail(conn, sid).get('visual_suggestions', {})
                current[sid] = suggestions
                for qid, item in pending[sid].items():
                    suggestion = suggestions.get(qid, {})
                    if suggestion.get('status') == 'readable' and not suggestion.get('error_code'):
                        item.update(ai_transcript=suggestion['transcript'],
                                    ai_suggested_score=suggestion.get('suggested_score'))
            pages = {sid: {} for sid in pending}
            for p in conn.execute(f'SELECT id,submission_id,width,height FROM pages WHERE submission_id IN ({marks}) ORDER BY id', list(pending)):
                pages[p['submission_id']][p['id']] = p
            for r in conn.execute(f"""SELECT submission_id,question_id,regions,json_extract(auto_result,'$.regions') AS automatic
                                      FROM reviews WHERE submission_id IN ({marks})""", list(pending)):
                sid, qid = r['submission_id'], r['question_id']
                if qid in pending[sid]:
                    pending[sid][qid]['crop_kind'] = question_region(pages[sid], r, current.get(sid, {}).get(qid, {}))[3]
        return jsonify(summary=snapshot['summary'], items=snapshot['items'],
                       recoverable=sum(1 for d in details if recoverable(d)))

    @app.get('/api/workbench/assignments')
    def workbench_assignments():
        with db() as conn:
            conn.execute('BEGIN')
            tenant_mode = app.config.get('TEACHER_TENANT_MODE', False)
            query = '''SELECT a.id,a.class_id,a.class_name,
                c.archived AS class_archived,a.archived,a.task_id,t.name AS task_name,a.term,a.created_at
                FROM assignments a JOIN classes c ON c.id=a.class_id JOIN tasks t ON t.id=a.task_id
                ''' + ('WHERE a.owner_id=? ' if tenant_mode else '') + 'ORDER BY a.created_at DESC,a.id DESC'
            assignments = [dict(r) for r in conn.execute(query, (g.teacher_id,) if tenant_mode else ())]
            aids = [a['id'] for a in assignments]
            roster_counts = {r['assignment_id']: r['expected'] for r in conn.execute('''SELECT assignment_id,
                SUM(CASE WHEN exempt=0 THEN 1 ELSE 0 END) AS expected FROM assignment_students GROUP BY assignment_id''')}
            ids = {aid: [] for aid in aids}
            query = '''SELECT s.id,a.assignment_id FROM submissions s
                    JOIN assignment_students a ON a.id=s.assignment_student_id
                    JOIN assignments assigned ON assigned.id=a.assignment_id WHERE a.exempt=0'''
            query += ' AND assigned.owner_id=?' if tenant_mode else ''
            for r in conn.execute(query, (g.teacher_id,) if tenant_mode else ()):
                ids[r['assignment_id']].append(r['id'])
            unavailable = set()
            try:
                summaries = submission_summaries(conn, [sid for group in ids.values() for sid in group])
            except (ValueError, TypeError, KeyError):
                # A damaged record must not hide healthy assignments or invent zero counts.
                summaries = {}
                for aid, group in ids.items():
                    try:
                        summaries.update(submission_summaries(conn, group))
                    except (ValueError, TypeError, KeyError):
                        unavailable.add(aid)
            snapshot = attention_snapshot(conn, aids, summaries.values())['assignments']
            totals = {aid: {'submitted': 0, 'completed': 0} for aid in aids}
            for detail in summaries.values():
                aid = detail['identity']['assignment_id']
                totals[aid]['submitted'] += bool(has_submission_content(detail))
                totals[aid]['completed'] += has_submission_content(detail) and detail['is_final']
            task_ids = sorted({a['task_id'] for a in assignments})
            task_kinds = {tid: [] for tid in task_ids}
            if task_ids:
                for qrow in conn.execute(
                    f"SELECT task_id, kind, scoring_mode FROM questions WHERE task_id IN ({','.join('?' for _ in task_ids)}) ORDER BY number",
                    task_ids,
                ):
                    k = 'translation' if qrow['scoring_mode'] == 'translation' else qrow['kind']
                    if k not in task_kinds[qrow['task_id']]:
                        task_kinds[qrow['task_id']].append(k)
            pending_ai = {aid: 0 for aid in aids}
            if aids:
                for prow in conn.execute(
                    f'''SELECT ast.assignment_id, COUNT(*) AS cnt
                        FROM reviews r
                        JOIN submissions s ON s.id=r.submission_id
                        JOIN assignment_students ast ON ast.id=s.assignment_student_id
                        JOIN questions q ON q.id=r.question_id
                        WHERE ast.assignment_id IN ({','.join('?' for _ in aids)})
                          AND ast.exempt=0
                          AND r.confirmed=0
                          AND (
                            (q.scoring_mode='translation' AND EXISTS(
                              SELECT 1 FROM translation_ai_runs tr
                              WHERE tr.submission_id=r.submission_id AND tr.question_id=r.question_id
                                AND tr.state='succeeded'
                                AND COALESCE(json_extract(tr.result_json,'$.suggested_score'), json_extract(tr.result_json,'$.total_score')) IS NOT NULL
                            ))
                            OR (q.kind IN ('essay','summary','summary_cloze') AND EXISTS(
                              SELECT 1 FROM review_events ev
                              WHERE ev.submission_id=r.submission_id AND ev.question_id=r.question_id
                                AND json_extract(ev.snapshot,'$.action')='writing_ai_result'
                                AND json_extract(ev.snapshot,'$.result.score') IS NOT NULL
                            ))
                          )
                        GROUP BY ast.assignment_id''',
                    aids,
                ):
                    pending_ai[prow['assignment_id']] = prow['cnt']
            for assignment in assignments:
                aid = assignment['id']
                counts = snapshot[aid]
                assignment['class_archived'] = bool(assignment['class_archived'])
                assignment['archived'] = bool(assignment['archived'])
                assignment['task_kinds'] = task_kinds.get(assignment['task_id'], [])
                assignment['pending_ai_confirmations'] = pending_ai.get(aid, 0)
                assignment.update(expected=roster_counts.get(aid, 0), **totals[aid],
                    attention_items=counts['attention_count'], attention_submissions=counts['attention_submissions'],
                    pending_identity_photos=counts['identity_photos'],
                    processing=counts['processing_submissions'] + counts['processing_photos'],
                    failed=counts['failed_submissions'], ungraded=counts['ungraded_submissions'],
                    uncertain_questions=counts['uncertain_questions'], first_uncertain=counts['first_uncertain'], status='ok')
                if aid in unavailable:
                    assignment.update({key: None for key in ('expected', 'submitted', 'completed', 'attention_items',
                        'attention_submissions', 'pending_identity_photos', 'processing', 'failed', 'ungraded', 'uncertain_questions', 'first_uncertain', 'pending_ai_confirmations')})
                    assignment['status'] = 'unavailable'
            return jsonify(assignments=assignments)

    def submitted_ids(conn, aid):
        return [r['id'] for r in conn.execute('SELECT s.id FROM submissions s JOIN assignment_students a ON a.id=s.assignment_student_id WHERE a.assignment_id=? AND a.exempt=0',(aid,))]

    @app.post('/api/assignments/<int:aid>/grade-missing')
    def grade_missing(aid):
        runner = app.extensions['grading_jobs']
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            assignment = row(conn, 'assignments', aid)
            if assignment['archived'] or row(conn, 'classes', assignment['class_id'])['archived']:
                abort(409, description='请先恢复已归档的班级或作业。')
            if conn.execute("SELECT 1 FROM grading_jobs WHERE assignment_id=? AND state IN ('queued','running','interrupted')", (aid,)).fetchone():
                abort(409, description='请先完成当前后台任务。')
            details = submission_summaries(conn, submitted_ids(conn, aid))
            ids = [sid for sid, d in details.items() if recoverable(d)]
            if not ids:
                abort(409, description='没有可补批的已识别答卷，请刷新列表。')
            job = runner._insert_job(conn, aid, None, None, {'missing_only': True, 'reextract': True}, 'grading', [], ids)
        runner.kick()
        return jsonify(job=runner.dto(job)), 202

    @app.get('/api/assignments/<int:aid>/attention')
    def assignment_attention(aid):
        with db() as conn:
            row(conn,'assignments',aid)
            sids = submitted_ids(conn, aid)
            return attention_response(conn,[aid],sids)

    @app.get('/api/tasks/<int:tid>/attention')
    def task_attention(tid):
        with db() as conn:
            row(conn,'tasks',tid)
            aids = [r['id'] for r in conn.execute('SELECT id FROM assignments WHERE task_id=?',(tid,))]
            sids = [r['id'] for r in conn.execute('SELECT id FROM submissions WHERE task_id=?',(tid,))]
            return attention_response(conn,aids,sids)

    @app.get('/api/pages/<int:pid>/preview')
    def page_preview(pid):
        rotation = request.args.get('rotation')
        if rotation is not None and rotation not in ('0', '90', '180', '270'):
            abort(400, description='旋转角度须为 0、90、180 或 270。')
        with db() as conn:
            page = row(conn, 'pages', pid)
            angle = int(rotation) if rotation is not None else preview_info(conn, pid)['display_rotation']
        output = io.BytesIO()
        with Image.open(Path(uploads) / page['image']) as image:
            if angle:
                image = image.transpose({90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}[angle])
            image.save(output, format='PNG')
        output.seek(0)
        return send_file(output, mimetype='image/png')
