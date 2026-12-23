"""Local durable batch progress; existing routes own OCR, matching and scoring."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
import threading

from flask import abort, g, jsonify, request
from teacher_auth import internal_post


def ai_review_summary(options):
    stats = options.get('ai_metrics', {})
    used, resolved = options.get('ai_used', 0), options.get('ai_resolved', 0)
    suggestions = stats.get('suggestions', 0)
    reused = stats.get('reused_suggestions')
    if reused is None and stats.get('requests') == 0:
        reused = suggestions
    counts = (f'新生成建议 {suggestions-reused} 题，复用已有建议 {reused} 题' if reused is not None else
              f'可用建议 {suggestions} 题（历史记录未区分新增与复用）')
    requests = stats.get('requests', '未记录')
    return (f"AI 复核结束：覆盖 {used} 题，图片请求 {requests} 次，有效返回 {stats.get('valid',0)} 次，"
            f"{counts}，自动解决 {resolved} 题，本次仍待确认 {stats.get('pending',max(0,used-resolved))} 题。")


def active_submission_job(conn, sid, states=('queued', 'running'), *, except_id=None):
    return conn.execute(f'''SELECT j.* FROM grading_jobs j WHERE j.state IN ({','.join('?' for _ in states)})
        AND j.id IS NOT ?
        AND (j.submission_id=? OR EXISTS(SELECT 1 FROM json_each(j.grade_ids) WHERE value=?)
        OR EXISTS(SELECT 1 FROM json_each(j.photo_ids) ids JOIN batch_photos p ON p.id=ids.value
                  WHERE p.submission_id=?)) ORDER BY j.id DESC LIMIT 1''', (*states, except_id, sid, sid, sid)).fetchone()


def register(app, db, row, stamp):
    runner = GradingJobs(app, db, row, stamp)
    app.extensions['grading_jobs'] = runner

    def payload():
        if not isinstance(request.get_json(silent=True), dict):
            abort(400, description='任务请求必须是 JSON 对象。')

    @app.get('/api/grading-jobs/<int:jid>')
    def get_grading_job(jid):
        with db() as conn:
            return jsonify(job=runner.dto(row(conn, 'grading_jobs', jid)))

    @app.get('/api/assignments/<int:aid>/grading-jobs')
    def latest_grading_job(aid):
        with db() as conn:
            row(conn, 'assignments', aid)
            job = conn.execute('SELECT * FROM grading_jobs WHERE assignment_id=? ORDER BY id DESC LIMIT 1', (aid,)).fetchone()
        return jsonify(job=runner.dto(job) if job else None)

    @app.post('/api/assignments/<int:aid>/grading-jobs')
    def start_grading_job(aid):
        payload()
        with db() as conn:
            row(conn, 'assignments', aid)
        result = runner.enqueue(assignment_id=aid)
        runner.kick()
        return jsonify(job=result), 202

    @app.post('/api/assignments/<int:aid>/ai-review-jobs')
    def start_ai_review_job(aid):
        payload()
        with db() as conn:
            row(conn, 'assignments', aid)
        if not app.extensions['read_ai_review']()['enabled']:
            abort(409, description='请先配置并启用 AI 自动复核。')
        result = runner.enqueue(assignment_id=aid, options={'ai_review_only': True})
        runner.kick()
        return jsonify(job=result), 202

    @app.post('/api/assignments/<int:aid>/identity-review-jobs')
    def start_identity_review_job(aid):
        payload()
        corner = request.get_json() == {'mode':'signature_ocr'}
        if request.get_json() and not corner:
            abort(400, description='身份复核只接受空请求对象。')
        if corner:
            from settings import read_settings
            config = read_settings(db)
            if config['provider'] not in ('auto','paddle_cloud') or not config.get('paddle_token'):
                abort(409, description='请先配置 PaddleOCR。')
        else:
            config = app.extensions['read_ai_review']()
        if not corner and not all(config.get(k) for k in ('base_url', 'model', 'api_key')):
            abort(409, description='请先保存 AI 复核接口配置。')
        with db() as conn:
            row(conn, 'assignments', aid)
            photos=conn.execute("SELECT id,ocr_result,match_details FROM batch_photos WHERE assignment_id=? AND status='identified' AND submission_id IS NULL AND excluded=0 ORDER BY id", (aid,)).fetchall()
            if corner:
                photos = [p for p in photos if json.loads(p['match_details'] or '{}').get('method') != 'duplicate'
                          and not json.loads(p['ocr_result'] or '{}').get('identity_review')]
                if not photos:
                    abort(409, description='没有需要首次复读的签名，请核对重复照片或已有候选。')
            ids = [p['id'] for p in photos]
            retries={str(p['id']):r.get('request_id',r.get('created_at')) for p in photos
                     if (r:=json.loads(p['ocr_result'] or '{}').get('identity_review')) and r.get('status')!='requesting'}
        if not ids:
            abort(409, description='没有已完成 OCR 的待归属照片。')
        result = runner.enqueue(assignment_id=aid, photo_ids=ids, options={'identity_review_only': True,'identity_retry_requests':retries,'signature_ids':ids if corner else None})
        runner.kick()
        return jsonify(job=result), 202

    @app.post('/api/batch-photos/<int:pid>/process')
    def process_photo(pid):
        payload()
        with db() as conn:
            photo = row(conn, 'batch_photos', pid)
            if photo['excluded']:
                abort(409, description='照片已排除，请恢复后再处理。')
        result = runner.enqueue(assignment_id=photo['assignment_id'], photo_ids=[pid])
        runner.kick()
        return jsonify(job=result), 202

    @app.get('/api/submissions/<int:sid>/grading-jobs')
    def submission_job(sid):
        with db() as conn:
            row(conn, 'submissions', sid)
            job = active_submission_job(conn, sid, ('queued','running','interrupted','failed','done'))
            return jsonify(job=runner.dto(job) if job else None)

    @app.post('/api/submissions/<int:sid>/grading-jobs')
    def start_submission_job(sid):
        payload()
        options = request.get_json()
        if set(options) - {'rerun','reextract','retry_missing'} or any(type(v) is not bool for v in options.values()) or sum(options.values()) > 1:
            abort(400, description='请选择一种批改操作。')
        result = runner.enqueue(submission_id=sid, options=options)
        runner.kick()
        return jsonify(job=result), 202

    @app.post('/api/grading-jobs/<int:jid>/resume')
    def resume_grading_job(jid):
        payload()
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            job = row(conn, 'grading_jobs', jid)
            assignment = row(conn, 'assignments', job['assignment_id']) if job['assignment_id'] else None
            if not assignment and job['submission_id']:
                assignment = conn.execute('''SELECT a.* FROM assignments a JOIN assignment_students s ON s.assignment_id=a.id
                    JOIN submissions sub ON sub.assignment_student_id=s.id WHERE sub.id=?''', (job['submission_id'],)).fetchone()
            if assignment and row(conn, 'classes', assignment['class_id'])['archived']:
                abort(409, description='班级已归档，请恢复后再继续。')
            if job['state'] in ('interrupted', 'failed'):
                active = (active_submission_job(conn, job['submission_id']) if job['submission_id'] else
                    conn.execute("SELECT id FROM grading_jobs WHERE assignment_id=? AND state IN ('queued','running') AND id!=?", (job['assignment_id'], jid)).fetchone())
                if active:
                    abort(409, description='本班已有后台任务，请等待完成。')
                options=json.loads(job['options'])
                if job['stage'] in ('translation','scoring') and ('units' in options or 'scoring_units' in options):
                    total=len(options.get('scoring_units',options.get('units',[])))
                    conn.execute('UPDATE grading_jobs SET total=?,completed=? WHERE id=?',
                                 (total,min(max(job['grade_cursor'],0),total),jid))
                conn.execute("UPDATE grading_jobs SET state='queued',message='等待继续后台任务。',updated_at=? WHERE id=?", (stamp(), jid))
                job = row(conn, 'grading_jobs', jid)
            result = runner.dto(job)
        runner.kick()
        return jsonify(job=result), 202


class GradingJobs:
    def __init__(self, app, db, row, stamp):
        self.app, self.db, self.row, self.stamp = app, db, row, stamp
        self.tenant_mode = app.config.get('TEACHER_TENANT_MODE', False)
        self.lock = threading.Lock()
        self.thread_lock = threading.Lock()
        self.wake = threading.Event()
        self.thread = None
        with db() as conn:
            definition = '''CREATE TABLE IF NOT EXISTS grading_jobs (
                id INTEGER PRIMARY KEY, assignment_id INTEGER REFERENCES assignments(id),
                submission_id INTEGER REFERENCES submissions(id), options TEXT NOT NULL DEFAULT '{}',
                state TEXT NOT NULL, stage TEXT NOT NULL, message TEXT NOT NULL DEFAULT '',
                photo_ids TEXT NOT NULL, identify_cursor INTEGER NOT NULL DEFAULT 0,
                grade_ids TEXT NOT NULL DEFAULT '[]', grade_cursor INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,
                errors TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)'''
            columns = conn.execute('PRAGMA table_info(grading_jobs)').fetchall()
            if columns and 'submission_id' not in {c['name'] for c in columns}:
                conn.execute('ALTER TABLE grading_jobs RENAME TO grading_jobs_legacy')
                conn.execute(definition)
                names = ','.join(c['name'] for c in columns)
                conn.execute(f'INSERT INTO grading_jobs({names}) SELECT {names} FROM grading_jobs_legacy')
                conn.execute('DROP TABLE grading_jobs_legacy')
            else:
                conn.execute(definition)
            if self.tenant_mode:
                if 'owner_id' not in {c['name'] for c in conn.execute('PRAGMA table_info(grading_jobs)')}:
                    if conn.execute('SELECT 1 FROM grading_jobs LIMIT 1').fetchone():
                        raise ValueError('后台任务已有记录，需要先核对教师归属。')
                    conn.execute('ALTER TABLE grading_jobs ADD COLUMN owner_id INTEGER REFERENCES users(id)')
                conn.executescript('''
                    CREATE INDEX IF NOT EXISTS grading_jobs_owner ON grading_jobs(owner_id,id);
                    CREATE TRIGGER IF NOT EXISTS grading_jobs_owned_insert BEFORE INSERT ON grading_jobs
                    WHEN NEW.owner_id IS NULL OR
                        (NEW.assignment_id IS NOT NULL AND NEW.owner_id !=
                         (SELECT owner_id FROM assignments WHERE id=NEW.assignment_id)) OR
                        (NEW.submission_id IS NOT NULL AND NEW.owner_id !=
                         (SELECT owner_id FROM submissions WHERE id=NEW.submission_id))
                    BEGIN SELECT RAISE(ABORT, 'job owner mismatch'); END;
                    CREATE TRIGGER IF NOT EXISTS grading_jobs_owned_update BEFORE UPDATE ON grading_jobs
                    WHEN NEW.owner_id IS NULL OR NEW.owner_id != OLD.owner_id OR
                        (NEW.assignment_id IS NOT NULL AND NEW.owner_id !=
                         (SELECT owner_id FROM assignments WHERE id=NEW.assignment_id)) OR
                        (NEW.submission_id IS NOT NULL AND NEW.owner_id !=
                         (SELECT owner_id FROM submissions WHERE id=NEW.submission_id))
                    BEGIN SELECT RAISE(ABORT, 'job owner mismatch'); END;
                ''')
            conn.execute("UPDATE grading_jobs SET state='interrupted',message='服务已重启，请点击继续；已完成记录会保留。',updated_at=? WHERE state IN ('queued','running')", (stamp(),))
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_active_grading_job ON grading_jobs(assignment_id) WHERE state IN ('queued','running')")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_active_submission_job ON grading_jobs(submission_id) WHERE state IN ('queued','running')")

    def enqueue(self, assignment_id=None, photo_ids=None, submission_id=None, options=None, task_id=None):
        with self.db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            translation = bool((options or {}).get('translation_only') or (options or {}).get('rubric_only'))
            if task_id:
                self.row(conn, 'tasks', task_id)
                job = conn.execute("SELECT * FROM grading_jobs WHERE task_id=? AND state IN ('queued','running','interrupted') ORDER BY id DESC LIMIT 1", (task_id,)).fetchone()
                stage, ids, grades = 'translation', [], []
            elif submission_id:
                submission = self.row(conn, 'submissions', submission_id)
                if not conn.execute('SELECT 1 FROM pages WHERE submission_id=?', (submission_id,)).fetchone():
                    abort(400, description='请先上传作业照片。')
                identity = conn.execute('SELECT a.class_id FROM assignments a JOIN assignment_students s ON s.assignment_id=a.id WHERE s.id=?', (submission['assignment_student_id'],)).fetchone()
                if identity and self.row(conn, 'classes', identity['class_id'])['archived']:
                    abort(409, description='班级已归档，请恢复后再批改。')
                job = active_submission_job(conn, submission_id, ('queued','running','interrupted'))
                stage, ids, grades = ('translation' if translation else 'grading'), [], [submission_id]
            else:
                assignment = self.row(conn, 'assignments', assignment_id)
                if self.row(conn, 'classes', assignment['class_id'])['archived']:
                    abort(409, description='班级已归档，请恢复后再批改。')
                job = conn.execute("SELECT * FROM grading_jobs WHERE assignment_id=? AND state IN ('queued','running','interrupted') ORDER BY id DESC LIMIT 1", (assignment_id,)).fetchone()
                ids = ([] if ((options or {}).get('ai_review_only') or translation) else photo_ids if photo_ids is not None else
                       [p[0] for p in conn.execute('SELECT id FROM batch_photos WHERE assignment_id=? AND excluded=0 ORDER BY id', (assignment_id,))])
                if not ids and not ((options or {}).get('ai_review_only') or translation):
                    abort(400, description='请先上传未排除的作业照片。')
                if self.tenant_mode and any(self.row(conn, 'batch_photos', pid)['assignment_id'] != assignment_id for pid in ids):
                    abort(404, description='照片不属于本次作业。')
                if job and not set(ids) <= set(json.loads(job['photo_ids'])):
                    abort(409, description='本班已有后台任务，请等待完成后再处理这些照片。')
                stage, grades = ('matching' if (options or {}).get('identity_review_only') else 'identifying'), []
                if ((options or {}).get('ai_review_only') or translation):
                    if job:
                        return self.dto(job)
                    stage, ids = ('translation' if translation else 'ai_review'), []
                    grades = [r[0] for r in conn.execute('''SELECT s.id FROM submissions s
                        JOIN assignment_students ast ON ast.id=s.assignment_student_id
                        WHERE ast.assignment_id=? ORDER BY s.id''', (assignment_id,))]
                    if any(active_submission_job(conn, sid) for sid in grades):
                        abort(409, description='本作业仍有后台任务，请完成后重试。')
            if not job:
                job = self._insert_job(conn, assignment_id, submission_id, task_id, options, stage, ids, grades, translation)
            elif self.tenant_mode:
                job = self.row(conn, 'grading_jobs', job['id'])
            return self.dto(job)

    def _insert_job(self, conn, assignment_id, submission_id, task_id, options, stage, ids, grades, translation=False):
        created = self.stamp()
        total = len(options['units']) if translation and options is not None and 'units' in options else len(grades or ids)
        values = (assignment_id,submission_id,json.dumps(options or {}),stage,json.dumps(ids),json.dumps(grades),total,created,created)
        columns = 'assignment_id,submission_id,options,stage,photo_ids,grade_ids,total,created_at,updated_at'
        if task_id:
            columns += ',task_id'
            values += (task_id,)
        if self.tenant_mode:
            columns += ',owner_id'
            values += (g.teacher_id,)
        jid = conn.execute(f"INSERT INTO grading_jobs({columns},state,message) VALUES({','.join('?' for _ in values)},'queued','已交给后台，可离开页面。')", values).lastrowid
        return self.row(conn, 'grading_jobs', jid)

    def start_capture_batch(self, conn, aid, capture_id):
        # Called under the upload or completion write lock. Never change an in-flight snapshot.
        ids = [r[0] for r in conn.execute("""SELECT id FROM batch_photos WHERE assignment_id=?
            AND status='capture_waiting' AND json_extract(match_details,'$.capture.id')=?
            AND excluded=0 AND submission_id IS NULL ORDER BY id LIMIT 8""", (aid, capture_id))]
        if not ids:
            return
        conn.executemany("UPDATE batch_photos SET status='uploaded' WHERE id=?", [(pid,) for pid in ids])
        self._insert_job(conn, aid, None, None, {'capture_id':capture_id}, 'identifying', ids, [])

    def enqueue_frozen_scoring(self,conn,*,assignment_id,submission_id,options):
        """Called in the creator's transaction: attempts and frozen list commit together."""
        units=options['scoring_units']
        serialized=json.dumps(options,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        if not 1<=len(units)<=1000 or len(serialized.encode('utf-8'))>1024*1024:
            abort(400,description='评分任务上限为1000单元 / 1MiB，请缩小范围')
        created=self.stamp()
        jid=conn.execute("""INSERT INTO grading_jobs(assignment_id,submission_id,owner_id,options,
            state,stage,message,photo_ids,grade_ids,total,created_at,updated_at)
            VALUES(?,?,?,?,'queued','scoring','等待英语评分；完成不代表全部成功','[]',?,?,?,?)""",
            (assignment_id,submission_id,g.teacher_id,serialized,
             json.dumps(sorted({u['submission_id'] for u in units})),len(units),created,created)).lastrowid
        return self.dto(self.row(conn,'grading_jobs',jid))

    @staticmethod
    def dto(job):
        value = dict(job)
        options=json.loads(value.get('options') or '{}')
        if value['stage']=='practice_batch':
            value['total']=len(options['batch_units'])
            value['completed']=min(max(value['grade_cursor'],0),value['total'])
        if value['stage'] in ('translation','scoring') and ('units' in options or 'scoring_units' in options):
            value['total']=len(options.get('scoring_units',options.get('units',[])))
            value['completed']=min(max(value['grade_cursor'],0),value['total'])
        stats=options.get('ai_metrics',{})
        # Correct historical display from stored metrics without rewriting jobs or grades.
        if value['message'].startswith('AI 复核结束：'):
            value['message'] = ai_review_summary(options) + value['message'].partition('。')[2]
        counts={}
        if value['stage']=='scoring':
            for unit in options['scoring_units']:
                state=unit.get('outcome') or 'pending'
                counts[state]=counts.get(state,0)+1
        incomplete = bool(stats.get('stopped') or options.get('ai_reserved') or (
            value['stage']=='ai_review' and (value['state'] in ('interrupted','failed') or
                (value['state']=='done' and value['completed'] < value['total']))))
        failed_questions = stats.get('failed_questions')
        if failed_questions is None:
            failed_questions = sum(n for reason,n in options.get('ai_skipped',{}).items()
                                   if reason.startswith('整页接口失败：'))
        return {'outcome_counts':counts,'ai_incomplete':incomplete,
                'ai_failed_questions':failed_questions,'signature_mode':bool(options.get('signature_ids') or options.get('auto_signature_ids'))} | {key: json.loads(value[key]) if key == 'errors' else value[key]
                 for key in ('id', 'assignment_id', 'submission_id', 'state', 'stage', 'message', 'completed',
                            'total', 'errors', 'created_at', 'updated_at')}

    def kick(self):
        if not self.app.config.get('GRADING_JOBS_AUTOSTART', not self.app.testing):
            return
        with self.thread_lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self.worker, name='grading-jobs', daemon=True)
                self.thread.start()
            self.wake.set()

    def worker(self):
        # ponytail: one local worker; use an external queue only for multiple server processes.
        while True:
            self.wake.wait()
            self.wake.clear()
            try:
                self.drain()
            except Exception:
                # Even persisting a failed job can fail during a storage outage.
                # Keep this worker alive, but wait for an explicit kick rather
                # than automatically retrying a potentially paid model request.
                self.app.logger.error('后台任务状态未能保存，原记录保留；请核查存储后明确恢复。')

    def drain(self):
        while self.run_next():
            pass

    def save(self, job, **changes):
        changes['updated_at'] = self.stamp()
        with self.db() as conn:
            conn.execute('UPDATE grading_jobs SET '+','.join(f'{key}=?' for key in changes)+' WHERE id=?',
                         (*changes.values(), job['id']))
            if changes.get('state') == 'done' and job.get('assignment_id'):
                capture_id = json.loads(job['options']).get('capture_id')
                if capture_id:
                    self.start_capture_batch(conn, job['assignment_id'], capture_id)
        job.update(changes)

    def post(self, path, payload, *, environ=None):
        return internal_post(self.app, path, payload,
                             owner_id=g.teacher_id if self.tenant_mode else None, environ=environ)

    def error(self, job, message, **reference):
        errors = json.loads(job['errors'])
        errors.append(dict(stage=job['stage'], message=message, **reference))
        job['errors'] = json.dumps(errors, ensure_ascii=False)

    def run_next(self):
        """Run one durable unit, allowing deterministic restart checks without threads."""
        if not self.lock.acquire(blocking=False):
            return False
        job = None
        try:
            with self.app.app_context():
                with self.db() as conn:
                    found = conn.execute('''SELECT j.* FROM grading_jobs j WHERE j.state IN ('queued','running')
                    AND NOT EXISTS(SELECT 1 FROM assignments a JOIN classes c ON c.id=a.class_id
                        WHERE c.archived=1 AND (a.id=j.assignment_id
                        OR EXISTS(SELECT 1 FROM assignment_students ast JOIN submissions sub ON sub.assignment_student_id=ast.id
                            WHERE ast.assignment_id=a.id AND (sub.id=j.submission_id
                                OR EXISTS(SELECT 1 FROM json_each(j.grade_ids) WHERE value=sub.id)))
                        OR EXISTS(SELECT 1 FROM json_each(j.photo_ids) ids JOIN batch_photos p ON p.id=ids.value
                            WHERE p.assignment_id=a.id))) ORDER BY j.id LIMIT 1''').fetchone()
                    if not found:
                        return False
                    job = dict(found)
                    if self.tenant_mode:
                        g.teacher_id = job['owner_id']
                        if not conn.execute('SELECT 1 FROM users WHERE id=? AND role=? AND disabled_at IS NULL',
                                            (g.teacher_id, 'teacher')).fetchone():
                            raise ValueError('job owner unavailable')
                        self.row(conn, 'grading_jobs', job['id'])
                        if job.get('task_id'):
                            self.row(conn, 'tasks', job['task_id'])
                        if job['assignment_id']:
                            self.row(conn, 'assignments', job['assignment_id'])
                        if job['submission_id']:
                            self.row(conn, 'submissions', job['submission_id'])
                        for pid in json.loads(job['photo_ids']):
                            photo = self.row(conn, 'batch_photos', pid)
                            if photo['assignment_id'] != job['assignment_id']:
                                raise ValueError('job photo assignment mismatch')
                        for sid in json.loads(job['grade_ids']):
                            self.row(conn, 'submissions', sid)
                self.save(job, state='running')
                if job['stage'] == 'practice_image':
                    self.app.extensions['practice_image_step'](self,job)
                elif job['stage'] == 'practice_batch':
                    self.app.extensions['practice_batch_step'](self,job)
                elif job['stage'] == 'practice_standard':
                    self.app.extensions['practice_standard_job_step'](self,job)
                elif job['stage'] == 'scoring':
                    self.app.extensions['scoring_job_step'](self,job)
                elif job['stage'] == 'translation':
                    self.app.extensions['translation_job_step'](self, job)
                elif job['stage'] == 'identifying':
                    self.identify(job)
                elif job['stage'] == 'identity_review':
                    self.identity_review(job)
                elif job['stage'] == 'matching':
                    self.match(job)
                elif job['stage'] == 'ai_review':
                    self.ai_review(job)
                else:
                    self.grade(job)
            return True
        except Exception:
            # Provider exceptions may contain credentials: never expose the original exception.
            if job:
                self.error(job, '后台任务中断，已有记录已保留，请检查后继续。')
                self.save(job, state='failed', message='后台任务失败，请检查后继续。', errors=job['errors'])
            return True
        finally:
            try:
                if self.app.extensions.get('practice_batch_wake'):
                    self.app.extensions['practice_batch_wake']()
            finally:self.lock.release()

    def identify(self, job):
        ids = json.loads(job['photo_ids'])
        cursor = job['identify_cursor']
        if cursor >= len(ids):
            self.save(job, stage='matching', completed=0, total=1, message='全部身份识别结束，正在统一匹配。')
            return
        concurrency = max(1, int(self.app.config.get('IDENTIFY_CONCURRENCY', 1 if self.app.testing else 6)))
        options = json.loads(job['options'])
        capture = options.get('capture_id')
        if capture:
            concurrency = 1  # Share the small server with interactive uploads.

        # The cursor covers only a contiguous prefix. Keep gaps across restarts,
        # including failed attempts, without changing the matching order.
        done = set(options.get('identify_done', []))

        def record(index, response=None):
            nonlocal cursor
            if response is not None and response.status_code != 200:
                pid = ids[index]
                with self.db() as conn:
                    message = self.row(conn, 'batch_photos', pid)['error']
                self.error(job, message or '身份识别失败，原图已保留，请教师核对。', photo_id=pid)
            done.add(index)
            while cursor in done:
                done.remove(cursor)
                cursor += 1
            if done:
                options['identify_done'] = sorted(done)
            else:
                options.pop('identify_done', None)
            completed = cursor + len(done)
            self.save(job, identify_cursor=cursor, completed=completed, total=len(ids),
                      options=json.dumps(options), errors=job['errors'],
                      message=f'已处理 {completed}/{len(ids)} 张照片身份。')

        def needs_ocr(pid):
            with self.db() as conn:
                photo = self.row(conn, 'batch_photos', pid)
            if photo['excluded'] or photo['submission_id'] or photo['status'] == 'identified':
                return False
            if json.loads(photo['match_details'] or '{}').get('capture', {}).get('append_to'):
                return False
            if photo['status'] == 'error' and capture:
                self.error(job, '上次识别结果未确认，请核对原图后手动重试。', photo_id=pid)
                return False
            return True

        if concurrency == 1:
            pid = ids[cursor]
            response = self.post(f'/api/batch-photos/{pid}/identify', {'defer_link': True}) if needs_ocr(pid) else None
            record(cursor, response)
            return

        owner_id = g.teacher_id if self.tenant_mode else None

        def identify_one(pid):
            with self.app.app_context():
                return internal_post(self.app, f'/api/batch-photos/{pid}/identify',
                                     {'defer_link': True}, owner_id=owner_id)

        pending = {}
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            index = cursor
            while index < len(ids) or pending:
                while index < len(ids) and len(pending) < concurrency:
                    if index >= cursor and index not in done:
                        if needs_ocr(ids[index]):
                            pending[pool.submit(identify_one, ids[index])] = index
                        else:
                            record(index)
                    index += 1
                if pending:
                    finished, _ = wait(pending, return_when=FIRST_COMPLETED)
                    for future in finished:
                        record(pending.pop(future), future.result())

    def match(self, job):
        # A single-photo retry can finish identity OCR while another photo from the
        # same assignment is already identified. Snapshot both before matching so a
        # restart cannot leave the newly linked answer ungraded.
        options = json.loads(job['options'])
        capture_ids = set(json.loads(job['photo_ids'])) if options.get('capture_id') else None
        if job['assignment_id'] and capture_ids is None:
            with self.db() as conn:
                extra=[r[0] for r in conn.execute("""SELECT id FROM batch_photos
                    WHERE assignment_id=? AND status='identified' AND submission_id IS NULL
                    AND excluded=0 ORDER BY id""",(job['assignment_id'],))]
            ids= list(dict.fromkeys(json.loads(job['photo_ids']) + extra))
            if ids != json.loads(job['photo_ids']):
                self.save(job,photo_ids=json.dumps(ids),message='已补入同班已识别照片，正在统一匹配。')
        path = f"/api/assignments/{job['assignment_id']}/photos/match"
        response = (self.post(path, {}, environ={'moxieben.capture_photo_ids':capture_ids})
                    if capture_ids is not None else self.post(path, {}))
        if response.status_code != 200:
            self.error(job, '身份匹配未完成，请检查班级状态后继续。')
            self.save(job, state='failed', errors=job['errors'], message='统一匹配失败，请检查后继续。')
            return
        if not options.get('identity_review_done'):
            with self.db() as conn:
                rows = conn.execute("""SELECT id, json_extract(ocr_result,'$.provider') AS provider,
                        json_extract(ocr_result,'$.identity_review.status') AS reviewed
                    FROM batch_photos WHERE assignment_id=? AND status='identified'
                    AND submission_id IS NULL AND excluded=0
                    AND COALESCE(json_extract(match_details,'$.method'),'') != 'duplicate'
                    ORDER BY id""", (job['assignment_id'],)).fetchall()
            if capture_ids is not None:
                rows = [p for p in rows if p['id'] in capture_ids and not p['reviewed']]
            pending = [p['id'] for p in rows]
            if options.get('signature_ids'):
                pending = [pid for pid in pending if pid in options['signature_ids']]
            elif not options.get('identity_review_only'):
                auto_ids = [p['id'] for p in rows if p['provider'] == 'paddle_cloud' and not p['reviewed']]
                if auto_ids:
                    from settings import read_settings
                    cfg = read_settings(self.db)
                    if cfg['provider'] in ('auto','paddle_cloud') and cfg.get('paddle_token'):
                        options['auto_signature_ids'] = auto_ids
                if self.app.config.get('PRODUCTION_MODE'):
                    from settings import signature_service
                    visual = signature_service(self.db)
                    pending = [p['id'] for p in rows if not p['reviewed'] and
                               (p['id'] in options.get('auto_signature_ids', []) or visual)]
                    options['automatic_signatures'] = True
                elif not self.app.extensions['read_ai_review']()['enabled']:
                    pending = options.get('auto_signature_ids', [])
            if pending:
                options.update(identity_review_ids=pending, identity_review_cursor=0)
                label = '复读签名' if options.get('signature_ids') or options.get('auto_signature_ids') else 'AI 复核'
                self.save(job, stage='identity_review', options=json.dumps(options), completed=0,
                          total=len(pending), message=f'正在{label} {len(pending)} 张未确定归属的照片。')
                return
        ids = set(json.loads(job['photo_ids']))
        grade_ids = []
        with self.db() as conn:
            if capture_ids is not None:
                conn.execute('BEGIN IMMEDIATE')
                self.app.extensions['attach_capture_pages'](conn, job['assignment_id'], options['capture_id'], ids, job['id'])
            for photo in conn.execute('SELECT id,submission_id FROM batch_photos WHERE assignment_id=? ORDER BY id', (job['assignment_id'],)):
                if photo['id'] in ids and photo['submission_id'] and photo['submission_id'] not in grade_ids:
                    grade_ids.append(photo['submission_id'])
        self.save(job, stage='grading', grade_ids=json.dumps(grade_ids), completed=0,
                  total=len(grade_ids), message=f'身份匹配结束，等待批改 {len(grade_ids)} 份答卷。')

    def identity_review(self, job):
        options = json.loads(job['options'])
        ids = options.get('identity_review_ids', [])
        cursor = options.get('identity_review_cursor', 0)
        is_signature_batch = bool(options.get('signature_ids') or options.get('auto_signature_ids'))
        label = '批量签名复读' if is_signature_batch else 'AI 身份复核'
        if cursor >= len(ids) or not (is_signature_batch or options.get('automatic_signatures') or options.get('identity_review_only') or self.app.extensions['read_ai_review']()['enabled']):
            options['identity_review_done'] = True
            self.save(job, stage='matching', options=json.dumps(options), completed=0, total=1,
                      message=f'{label}已结束，正在按名单统一核对归属。')
            return
        pid = ids[cursor]
        with self.db() as conn:
            prior=json.loads(self.row(conn,'batch_photos',pid)['ocr_result'] or '{}').get('identity_review') or {}
        retry=(str(pid) in options.get('identity_retry_requests',{}) and
               options['identity_retry_requests'][str(pid)]==prior.get('request_id',prior.get('created_at')))
        corner = options.get('signature_ids') or pid in options.get('auto_signature_ids', [])
        body = {'mode':'signature_ocr'} if corner else {}
        response = self.post(f"/api/batch-photos/{pid}/identity-review{'/retry' if retry else ''}", body,
                             environ={'moxieben.identity_review_job': job['id']})
        review_status = ((response.json or {}).get('identity_review') or {}).get('status')
        review = (response.json or {}).get('identity_review') or {}
        verification=review.get('verification') or {}
        verification_failed=verification.get('status')=='error'
        error_code=review.get('error_code') or verification.get('error_code')
        if (response.status_code != 200 or review_status == 'error' or verification_failed) and error_code not in ('output_truncated','response_format','empty_response','image_too_large'):
            self.error(job, f'{label}未完成，请查看照片上的失败原因；原识别已保留。', photo_id=pid)
            # One provider/configuration failure pauses the batch; never fan out retries.
            options['identity_review_done'] = True
            self.save(job,stage='matching',options=json.dumps(options),completed=cursor+1,total=len(ids),errors=job['errors'],
                      message=f'{label}在第 {cursor+1}/{len(ids)} 张停止；剩余照片未请求，请检查接口后明确重试。')
            return
        if review_status == 'error' or verification_failed:
            self.error(job,f'本张{label}失败，已保留原识别并继续其余照片。',photo_id=pid)
        options['identity_review_cursor'] = cursor + 1
        self.save(job, options=json.dumps(options), completed=cursor+1, total=len(ids), errors=job['errors'],
                  message=f'已处理 {cursor+1}/{len(ids)} 张{label}；仍有歧义的照片交给教师。')

    def start_translation(self, job):
        if not self.app.extensions.get('translation_enabled'):
            return False
        ids = json.loads(job['grade_ids'])
        if not ids:
            return False
        with self.db() as conn:
            found = conn.execute("SELECT 1 FROM questions q JOIN submissions s ON s.task_id=q.task_id WHERE s.id IN (" + ','.join('?' for _ in ids) + ") AND q.scoring_mode='translation' LIMIT 1", ids).fetchone()
        if not found:
            return False
        options = json.loads(job['options'])
        options.update(translation_only=True)
        self.save(job, stage='translation', grade_cursor=0, completed=0,
                  options=json.dumps(options), message='正在分析翻译答案，最终成绩需教师确认。')
        return True

    def grade(self, job):
        ids = json.loads(job['grade_ids'])
        cursor = job['grade_cursor']
        if cursor == len(ids):
            if json.loads(job['options']).get('missing_only'):
                self.save(job, state='done', completed=cursor, message='已用保存的识别结果补批，请核对成绩。')
                return
            is_pure_writing_ai = False
            if ids:
                with self.db() as conn:
                    q_rows = conn.execute(
                        'SELECT q.kind, q.scoring_mode FROM questions q JOIN submissions s ON s.task_id=q.task_id WHERE s.id=?',
                        (ids[0],),
                    ).fetchall()
                    if q_rows and all(r['scoring_mode'] == 'translation' or r['kind'] in ('essay', 'summary') for r in q_rows):
                        is_pure_writing_ai = True
            if is_pure_writing_ai and self.app.extensions.get('classroom_photo_transcribe'):
                if json.loads(job['options']).get('manual_transcription'):
                    self.save(job, state='done', completed=cursor,
                              message='照片已保存，自动图片复核未开启。请在成绩页点击「批量识图转写照片」。')
                    return
                if json.loads(job['options']).get('capture_id'):
                    # The next photo batch may already own the assignment lock.
                    # Score only this batch's transcribed submissions, never the whole roster.
                    self.save(job, state='done', completed=len(ids), message='转写结束，按答卷派发评分。')
                    for sid in ids:
                        try:
                            self.app.extensions['scoring_enqueue'](sid=sid, value={
                                'mode':'missing', 'request_key':f"capture-score-{job['id']}-{sid}"})
                        except Exception:
                            self.error(job, '评分未派发，请核对答卷后再试。', submission_id=sid)
                    if json.loads(job['errors']):
                        self.save(job, errors=job['errors'], message='部分转写或评分未完成，请核对。')
                    return
                has_errors = bool(json.loads(job['errors']))
                self.save(job, state='done', completed=len(ids),
                          message='手写照片识图转写结束（部分失败，请核对），已自动派发可评分答卷。' if has_errors else '手写照片识图转写完成，已自动启动全班 AI 批量评分。')
                enqueue = self.app.extensions.get('scoring_enqueue')
                if enqueue and job.get('assignment_id'):
                    try:
                        enqueue(aid=job['assignment_id'], value={'mode': 'missing', 'request_key': f"auto-photo-score-{job['id']}"})
                    except Exception:
                        self.app.logger.info('Auto scoring enqueue skipped after photo transcription for job %s', job['id'])
                return
            if self.app.extensions['read_ai_review']()['enabled']:
                self.save(job, stage='ai_review', completed=0, total=len(ids),
                          message='正在 AI 复核不确定题，完成后再交给教师。')
                return
            if self.start_translation(job):
                return
            self.save(job, state='done', completed=len(ids), message='后台批改完成，请核对异常。' if json.loads(job['errors']) else '后台批改完成。')
            prepare = self.app.extensions.get('prepare_visual_suggestions')
            if prepare:
                try:
                    prepare(ids)
                except Exception:
                    # Suggestions are optional. A reread failure must not reopen completed grading.
                    self.app.logger.warning('Visual suggestions did not finish for grading job %s', job['id'])
            return
        sid = ids[cursor]
        is_pure_writing_ai = False
        with self.db() as conn:
            q_rows = conn.execute(
                'SELECT q.kind, q.scoring_mode FROM questions q JOIN submissions s ON s.task_id=q.task_id WHERE s.id=?',
                (sid,),
            ).fetchall()
            if q_rows and all(r['scoring_mode'] == 'translation' or r['kind'] in ('essay', 'summary') for r in q_rows):
                is_pure_writing_ai = True
        transcribe = self.app.extensions.get('classroom_photo_transcribe') if is_pure_writing_ai else None
        if transcribe:
            res = transcribe(sid)
            if res.get('skipped') == 'manual_required':
                options=json.loads(job['options'])
                options['manual_transcription']=True
                self.save(job, grade_cursor=cursor+1, completed=cursor+1, total=len(ids),
                          options=json.dumps(options), message='照片已保存，待教师确认转写。')
                return
            if res.get('error'):
                self.error(job, f"手写照片识图转写未完成（{res['error']}），原图已保留，可在成绩页重试。", submission_id=sid)
            self.save(job, grade_cursor=cursor+1, completed=cursor+1, total=len(ids), errors=job['errors'],
                      message=f'已识图转写 {cursor+1}/{len(ids)} 份手写答卷。')
            return
        options = json.loads(job['options'])
        if options.get('signature_ids'):
            options = {'reextract': True}
        response = self.post(f'/api/submissions/{sid}/auto-grade', options)
        if response.status_code != 200:
            self.error(job, '答卷批改失败，已有记录已保留，请教师核对或重试。', submission_id=sid)
        self.save(job, grade_cursor=cursor+1, completed=cursor+1, total=len(ids), errors=job['errors'],
                  message=f'已处理 {cursor+1}/{len(ids)} 份答卷。')

    def ai_review(self, job):
        options = json.loads(job['options'])
        ids = json.loads(job['grade_ids'])
        cursor = options.get('ai_cursor', 0)
        config = self.app.extensions['read_ai_review']()
        used, resolved = options.get('ai_used', 0), options.get('ai_resolved', 0)
        if options.get('ai_reserved'):
            self.save(job, state='done', message='上次 AI 请求中断，已停止自动重试以避免重复计费；剩余题请教师核对。')
            return
        if cursor >= len(ids) or not config['enabled'] or options.get('ai_metrics',{}).get('stopped'):
            reasons = '；'.join(f'{reason} {count} 题' for reason,count in options.get('ai_skipped', {}).items())
            stats = options.get('ai_metrics', {})
            message = (ai_review_summary(options) if used else
                       '未调用 AI：没有符合安全复核条件的题目。')
            if not config['enabled']:
                message = 'AI 自动复核已关闭。' + (f'此前已覆盖 {used} 题。' if used else '')
            if stats.get('stopped'):
                message += '接口失败，已暂停后续 AI 请求；请排查原因后再重试。'
            if self.start_translation(job):
                return
            self.save(job, state='done', message=message + (f'未自动解决：{reasons}。' if reasons else '') + '剩余异常请对照原图核对。')
            return
        # Reserve this request before calling a paid provider; interruption never repeats a charge.
        self.save(job, options=json.dumps(dict(options, ai_reserved=True)),
                  message=f'正在整批 AI 复核：第 {cursor+1}/{len(ids)} 份答卷，无需逐题打开。')
        count, accepted, skipped, metrics = self.app.extensions['automatic_ai_review'](ids[cursor], job['id'])
        stats = options.setdefault('ai_metrics', {})
        for key, amount in metrics.items():
            stats[key] = stats.get(key,0) + amount
        totals = options.setdefault('ai_skipped', {})
        for reason, amount in skipped.items():
            totals[reason] = totals.get(reason, 0) + amount
        options.update(ai_cursor=cursor+1, ai_used=used+count, ai_resolved=resolved+accepted)
        self.save(job, options=json.dumps(options), completed=cursor+1, total=len(ids),
                  message=f'AI 已覆盖 {used+count} 题，自动解决 {resolved+accepted} 题。')
