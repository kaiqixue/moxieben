"""Teacher-owned trial contexts; all scoring stays in the existing engines/queue."""
import io
import usage_quota
import json
from uuid import uuid4
from functools import wraps
from threading import RLock

from flask import abort, g, jsonify, request, send_file
import scoring_standards as standards
from scoring_contract import points_to_cents
from scoring_snapshot import fingerprint
import teacher_auth
import writing_grading

def register(app,db,row,stamp,uploads,decode_photo):
    before=set(app.view_functions)
    # ponytail: serialize this small single-worker trial surface; per-session locks if throughput matters.
    lock=RLock()
    def serialized(func):
        @wraps(func)
        def run(*args,**kwargs):
            with lock:return func(*args,**kwargs)
        return run
    with db() as conn:
        conn.executescript('''CREATE TABLE IF NOT EXISTS practice_sessions(
          id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL REFERENCES users(id),
          task_id INTEGER NOT NULL UNIQUE REFERENCES tasks(id),submission_id INTEGER NOT NULL UNIQUE REFERENCES submissions(id),
          question_id INTEGER NOT NULL UNIQUE REFERENCES questions(id),request_key TEXT NOT NULL,payload_hash TEXT NOT NULL,
          revision INTEGER NOT NULL DEFAULT 0,ocr_state TEXT NOT NULL DEFAULT 'not_requested',
          image_id INTEGER,ocr_request_key TEXT,ocr_result TEXT NOT NULL DEFAULT '{}',
          comparison TEXT NOT NULL DEFAULT '{}',created_at TEXT NOT NULL,
          UNIQUE(owner_id,request_key));''')
        conn.execute("UPDATE practice_sessions SET ocr_state='unknown' WHERE ocr_state='requesting'")
        conn.executescript('''CREATE TABLE IF NOT EXISTS practice_question_imports(
          id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL REFERENCES users(id),
          request_key TEXT NOT NULL,image_hash TEXT NOT NULL,image TEXT NOT NULL,
          state TEXT NOT NULL,result TEXT NOT NULL DEFAULT '{}',created_at TEXT NOT NULL,
          UNIQUE(owner_id,request_key));''')
        conn.execute("UPDATE practice_question_imports SET state='unknown' WHERE state='requesting' AND (COALESCE(json_extract(result,'$.purpose'),'')!='translation_image' OR json_extract(result,'$.raw_response') IS NULL)")
        conn.executescript('''CREATE TABLE IF NOT EXISTS practice_feedback(
          id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL REFERENCES users(id),
          practice_id INTEGER NOT NULL REFERENCES practice_sessions(id),
          category TEXT NOT NULL,message TEXT NOT NULL,
          teacher_score_cents INTEGER,context_json TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'open',admin_note TEXT NOT NULL DEFAULT '',
          resolved_at TEXT,resolved_by INTEGER REFERENCES users(id),
          created_at TEXT NOT NULL);
          CREATE INDEX IF NOT EXISTS practice_feedback_owner_created ON practice_feedback(owner_id,created_at DESC);''')
        fb_cols = {c['name'] for c in conn.execute('PRAGMA table_info(practice_feedback)')}
        if 'status' not in fb_cols:
            conn.execute("ALTER TABLE practice_feedback ADD COLUMN status TEXT NOT NULL DEFAULT 'open'")
        if 'admin_note' not in fb_cols:
            conn.execute("ALTER TABLE practice_feedback ADD COLUMN admin_note TEXT NOT NULL DEFAULT ''")
        if 'resolved_at' not in fb_cols:
            conn.execute('ALTER TABLE practice_feedback ADD COLUMN resolved_at TEXT')
        if 'resolved_by' not in fb_cols:
            conn.execute('ALTER TABLE practice_feedback ADD COLUMN resolved_by INTEGER REFERENCES users(id)')

    def call(path,value=None,method='POST',data=None):
        # Reuse the same server-only identity boundary as grading_jobs.
        with app.test_client() as client:
            response=client.open(path,method=method,json=value if data is None else None,data=data,
                headers={'X-CSRF-Token':app.config['CSRF_TOKEN']},environ_overrides={
                    'moxieben.internal_request':teacher_auth._INTERNAL_REQUEST,'moxieben.internal_owner_id':g.teacher_id})
        if response.status_code == 429 and (response.json or {}).get('code') == 'daily_quota_exceeded':
            abort(response)
        if response.status_code>=400:abort(response.status_code,description=(response.json or {}).get('error','试批操作未完成'))
        return response.json
    def payload(allowed):
        value=request.get_json(silent=True)
        if not isinstance(value,dict) or set(value)-set(allowed):abort(400,description='试批请求字段无效')
        return value
    def owned(conn,pid):
        p=conn.execute('SELECT * FROM practice_sessions WHERE id=? AND owner_id=?',(pid,g.teacher_id)).fetchone()
        if p is None:abort(404)
        return dict(p)
    def idle(conn,p):
        from grading_jobs import active_submission_job
        if active_submission_job(conn,p['submission_id']) or p['ocr_state']=='requesting':abort(409,description='本次试批仍在处理中，请等待完成')
    def dto(pid):
        with db() as conn:
            p=owned(conn,pid);q=dict(row(conn,'questions',p['question_id']))
            review=dict(conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(p['submission_id'],p['question_id'])).fetchone())
            prompt_settings=app.extensions['practice_prompt_settings'](conn,p)
            standard_request=app.extensions['practice_standard_request'](conn,p)
        engine='translation' if q['scoring_mode']=='translation' else 'writing'
        native=call(f"/api/submissions/{p['submission_id']}/{engine}",method='GET')['questions'][0]
        history=call(f"/api/submissions/{p['submission_id']}/scoring-attempts",method='GET')
        binding=call(f"/api/questions/{p['question_id']}/scoring-standard",method='GET')
        image_import=next((e['snapshot'].get('image_input',{}).get('import_id') for e in reversed(history['events']) if e['snapshot'].get('action')=='practice_image_transcription' and isinstance(e['snapshot'].get('image_input'),dict)),None)
        return {**p,'question':q,'natural_scoring':__import__('practice_direct').enabled(q),'transcript':review['transcript'],'transcript_verified':bool(review['teacher_edited']),'native':native,'projection':native.get('score_v2'),
                'prompt_settings':prompt_settings,'standard_request':standard_request,
                'validation_failure':history['attempts'][0].get('validation_failure') if history['attempts'] else None,
                'binding':binding,
                'ocr_result':json.loads(p['ocr_result']),'comparison':json.loads(p['comparison']),
                'history':history['attempts'],'ocr_history':[e['snapshot'] for e in history['events'] if e['snapshot'].get('action')=='practice_ocr'],
                'source_import_id':image_import,
                'image_url':f"/api/pages/{p['image_id']}/image" if p['image_id'] else (f"/api/practice/import-images/{image_import}" if image_import else None)}

    @app.before_request
    def protect_practice_records():
        if not request.view_args:return
        sid=request.view_args.get('sid') if '/submissions/' in request.path else None
        tid=request.view_args.get('tid') if '/tasks/' in request.path else None
        with db() as conn:
            if '/questions/' in request.path and request.view_args.get('qid'):
                q=conn.execute('SELECT task_id FROM questions WHERE id=?',(request.view_args['qid'],)).fetchone()
                tid=q[0] if q else tid
            if request.path.startswith('/api/pages/') and request.view_args.get('pid'):
                page=conn.execute('SELECT submission_id FROM pages WHERE id=?',(request.view_args['pid'],)).fetchone()
                sid=page[0] if page else sid
            p=conn.execute('SELECT * FROM practice_sessions WHERE submission_id=? OR task_id=?',(sid,tid)).fetchone()
        if p is None:return
        if p['owner_id']!=g.teacher_id:abort(404)
        path=request.path
        if (path.endswith(('/assignments','/grades.csv','/report','/sheet','/answer-card')) or '/answer-card/' in path
            or request.method=='DELETE' or request.endpoint=='link_submission'):
            abort(409,description='这是独立试批记录，不可布置、导出为正式成绩或关联学生')
        if request.method!='GET' and not teacher_auth.is_internal_request():
            abort(409,description='请从试批工作台操作；试批不可确认正式教师成绩')

    @app.post('/api/practice/import-document')
    def practice_import_document():
        from word_import import WORD_LIMIT, word_paragraphs
        incoming = request.files.get('file')
        if not incoming or not incoming.filename.lower().endswith('.docx'):
            abort(400, description='请选择可编辑的 DOCX 文件')
        try:
            text = '\n'.join(word_paragraphs(incoming.read(WORD_LIMIT + 1)))
            if not text.strip():
                raise ValueError('文档没有可提取的文字，请使用图片识别或粘贴文字')
        except ValueError as error:
            abort(400, description=str(error))
        return jsonify(text=text)

    @app.get('/api/practice')
    def practice_list():
        with db() as conn:
            rows=conn.execute('''SELECT p.id,p.task_id,p.question_id,p.submission_id,p.created_at,p.revision,p.ocr_state,
                q.points,r.confirmed,r.score_override,
                CASE WHEN q.scoring_mode='translation' THEN 'translation' ELSE q.kind END AS kind,
                substr(CASE WHEN q.source_text!='' THEN q.source_text ELSE q.context END,1,80) AS title,
                (SELECT COALESCE(json_extract(tr.result_json,'$.suggested_score'), json_extract(tr.result_json,'$.total_score')) FROM translation_ai_runs tr
                  WHERE tr.submission_id=p.submission_id AND tr.question_id=p.question_id AND tr.state='succeeded'
                  ORDER BY tr.id DESC LIMIT 1) AS trans_score,
                (SELECT json_extract(ev.snapshot,'$.result.score') FROM review_events ev
                  WHERE ev.submission_id=p.submission_id AND ev.question_id=p.question_id
                    AND json_extract(ev.snapshot,'$.action')='writing_ai_result'
                  ORDER BY ev.id DESC LIMIT 1) AS writing_score
                FROM practice_sessions p JOIN questions q ON q.id=p.question_id
                LEFT JOIN reviews r ON r.submission_id=p.submission_id AND r.question_id=p.question_id
                WHERE p.owner_id=? ORDER BY p.id DESC LIMIT 100''',(g.teacher_id,)).fetchall()
            records=[]
            for row in rows:
                d=dict(row)
                raw_ai=d.pop('trans_score') if d['kind']=='translation' else d.pop('writing_score')
                d.pop('trans_score',None);d.pop('writing_score',None)
                confirmed=d.pop('confirmed',0);override=d.pop('score_override',None)
                d['suggested_score_cents']=round(float(raw_ai)*100) if isinstance(raw_ai,(int,float)) else None
                d['teacher_final_score_cents']=round(float(override)*100) if confirmed and isinstance(override,(int,float)) else None
                records.append(d)
        return jsonify(sessions=records)

    def import_dto(record):
        return dict(id=record['id'],state=record['state'],**json.loads(record['result']),
                    image_url=f"/api/practice/import-images/{record['id']}",requires_confirmation=True)

    @app.get('/api/practice/import-images/<int:iid>')
    def practice_question_image(iid):
        with db() as conn:
            record=conn.execute('SELECT * FROM practice_question_imports WHERE id=? AND owner_id=?',(iid,g.teacher_id)).fetchone()
            if record is None:abort(404)
        return send_file(uploads/record['image'],mimetype='image/png',max_age=0)

    @app.get('/api/practice/import-images')
    def practice_question_imports():
        with db() as conn:
            records=conn.execute('SELECT * FROM practice_question_imports WHERE owner_id=? ORDER BY id DESC LIMIT 10',(g.teacher_id,)).fetchall()
        return jsonify(imports=[import_dto(r) for r in records])

    @app.post('/api/practice/import-image')
    @serialized
    def practice_import_image():
        from hashlib import sha256
        import settings
        key=request.form.get('request_key','')
        if not 1<=len(key)<=160:abort(400,description='请提供题图识别请求编号')
        incoming=request.files.get('image')
        if not incoming:abort(400,description='请选择题目的 JPG 或 PNG 图片')
        raw=incoming.read(10*1024*1024+1)
        image,_=decode_photo(raw,incoming.filename)
        digest=sha256(raw).hexdigest()
        with db() as conn:
            existing=conn.execute('SELECT * FROM practice_question_imports WHERE owner_id=? AND request_key=?',(g.teacher_id,key)).fetchone()
            if existing:
                if existing['image_hash']!=digest:abort(409,description='同一请求编号不能识别不同题图')
                return jsonify(import_dto(existing))
            unknown=conn.execute('''SELECT i.id,i.image_hash FROM practice_question_imports i
                WHERE i.owner_id=? AND i.state IN ('requesting','unknown') AND NOT EXISTS(
                    SELECT 1 FROM practice_question_imports retry WHERE retry.owner_id=i.owner_id
                    AND json_extract(retry.result,'$.retry_of')=i.id) ORDER BY i.id DESC LIMIT 1''',(g.teacher_id,)).fetchone()
            if unknown and not (request.form.get('acknowledge_possible_recharge')=='true' and request.form.get('retry_of')==str(unknown['id']) and digest==unknown['image_hash']):
                abort(409,description='上一题图请求结果未知，请保留原图、先核查后明确重试，避免重复计费')
            name='practice-question-'+uuid4().hex+'.png'
            image.save(uploads/name,format='PNG')
            retry_of=unknown['id'] if unknown else None
            iid=conn.execute("INSERT INTO practice_question_imports(owner_id,request_key,image_hash,image,state,result,created_at) VALUES(?,?,?,?,'requesting',?,?)",(g.teacher_id,key,digest,name,json.dumps(dict(retry_of=retry_of)),stamp())).lastrowid
        try:
            result=settings.recognize_selected(db,uploads/name,lambda *_:abort(409,description='题图导入请配置云端 OCR'))
            text='\n'.join(b['text'] for b in result.get('blocks',[]))
            if not text.strip() or len(text)>200000:raise ValueError('Unusable transcription')
            state='succeeded';saved=dict(text=text,note='原始题图转录，尚未创建题目；请区分题干、参考答案与学生作答后核对。')
        except usage_quota.QuotaExceededError:
            with db() as conn:
                conn.execute("DELETE FROM practice_question_imports WHERE id=?", (iid,))
            (uploads/name).unlink(missing_ok=True)
            raise
        except Exception as error:
            state='unknown' if isinstance(error,(TimeoutError,ConnectionError)) or any(t in str(error).lower() for t in ('超时','timeout','无法连接')) else 'failed'
            saved=dict(error='题图识别未完成，原图保留；结果未知时请先核查，重新请求可能计费。')
        with db() as conn:
            saved['retry_of']=retry_of
            conn.execute('UPDATE practice_question_imports SET state=?,result=? WHERE id=?',(state,json.dumps(saved),iid))
            record=conn.execute('SELECT * FROM practice_question_imports WHERE id=?',(iid,)).fetchone()
        return jsonify(import_dto(record))

    @app.post('/api/practice')
    @serialized
    def practice_create():
        value=payload(('request_key','kind','points','source_text','reference','requirements','source_passage','key_points','template','anchor_papers'))
        return create(value)

    def create(value,reuse=None,initial_text=None):
        key=value.get('request_key');kind=value.get('kind')
        if not isinstance(key,str) or not 1<=len(key)<=160 or kind not in standards.KINDS:abort(400,description='请选择题型并提供请求编号')
        try:
            total=points_to_cents(value.get('points'))
            if total<=0 or total>100000:raise ValueError('满分须大于0且不超过1000分')
            texts={k:value.get(k,'') for k in ('source_text','reference','requirements','source_passage','template')}
            if any(not isinstance(v,str) or len(v)>4000 for v in texts.values()):raise ValueError('单项材料须在4000字以内')
            points=value.get('key_points',[])
            if not isinstance(points,list) or len(points)>40 or any(not isinstance(t,str) or not t.strip() or len(t)>500 for t in points):raise ValueError('内容要点无效')
            direct=bool(app.config.get('PRACTICE_DIRECT_ENABLED') and kind in ('translation','essay','summary'))
            if kind=='translation':
                if not texts['source_text'].strip():raise ValueError('翻译须有中文原题')
                if texts['reference'].strip():
                    practice_image.validate_references(texts['reference'],practice_image.parse_translation_tasks(texts['source_text']))
            if kind=='summary' and not texts['source_passage'].strip():raise ValueError('概要写作须有原文材料')
            if kind=='essay' and not direct and not texts['source_passage'].strip() and not points:
                from essay_trial import task_points
                points=task_points(texts['requirements'])
            if kind in ('summary','essay') and not points and not (direct and (kind=='summary' or not texts['source_passage'].strip())):raise ValueError('请先填写本题内容要点')
            if kind=='essay' and not texts['requirements'].strip():raise ValueError('应用文写作须有题目要求')
            config=writing_grading.config(dict(profile='custom',source_passage=texts['source_passage'],requirements=texts['requirements'],key_points=[dict(requirement_id='p'+str(i+1),text=t) for i,t in enumerate(points)]),kind) if kind!='translation' else {}
            if 'anchor_papers' in value:
                config=writing_grading.config(dict(config,anchor_papers=value['anchor_papers']),kind,total/100)
        except (ValueError,TypeError) as e:abort(400,description=str(e))
        digest=fingerprint(value)
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            existing=conn.execute('SELECT id,payload_hash FROM practice_sessions WHERE owner_id=? AND request_key=?',(g.teacher_id,key)).fetchone()
            if existing:
                if existing['payload_hash']!=digest:abort(409,description='同一请求编号不能创建不同内容')
                pid=existing['id']
            else:
                now=stamp()
                tid=conn.execute('INSERT INTO tasks(name,created_at,rules,owner_id) VALUES(?,?,?,?)',('独立试批 · '+kind,now,'{}',g.teacher_id)).lastrowid
                qid=conn.execute('''INSERT INTO questions(task_id,number,kind,answer,variants,points,context,writing_config,scoring_mode,source_text,translation_requirements)
                  VALUES(?,1,?,?,?,?,?,?,?,?,?)''',(tid,'sentence' if kind=='translation' else kind,texts['reference'],'[]',total/100,texts['template'] if kind=='summary_cloze' else texts['requirements'],json.dumps(config), 'translation' if kind=='translation' else 'strict',texts['source_text'],texts['requirements'])).lastrowid
                if reuse:
                    fields=('answer','variants','hint','context','writing_config','source_text','translation_requirements',
                            'scoring_standard_id','scoring_standard_version','scoring_standard_revision')
                    conn.execute('UPDATE questions SET '+','.join(name+'=?' for name in fields)+' WHERE id=?',tuple(reuse[name] for name in fields)+(qid,))
                    if kind=='translation' and reuse['scoring_standard_id']:
                        std=standards.load(conn,reuse['scoring_standard_id'],reuse['scoring_standard_version'],g.teacher_id)
                        app.extensions['translation_publish_standard'](conn,dict(row(conn,'questions',qid)),std)
                sid=conn.execute('INSERT INTO submissions(task_id,student_code,created_at,updated_at,owner_id) VALUES(?,?,?,?,?)',(tid,'practice',now,now,g.teacher_id)).lastrowid
                conn.execute('INSERT INTO reviews(submission_id,question_id) VALUES(?,?)',(sid,qid))
                pid=conn.execute('INSERT INTO practice_sessions(owner_id,task_id,submission_id,question_id,request_key,payload_hash,created_at) VALUES(?,?,?,?,?,?,?)',(g.teacher_id,tid,sid,qid,key,digest,now)).lastrowid
                if reuse:
                    source=owned(conn,value['reuse_from'])
                    app.extensions['practice_prompt_reuse'](conn,source,owned(conn,pid))
        if not existing and initial_text is not None:
            new=dto(pid)
            call(f'/api/practice/{pid}/text',dict(transcript=initial_text,verified=True,revision=new['revision']))
        return jsonify(dto(pid)),201

    @app.post('/api/practice/<int:pid>/upgrade')
    @app.post('/api/practice/<int:pid>/reuse')
    @serialized
    def practice_reuse(pid):
        value=payload(('request_key','revision'))
        with db() as conn:
            p=owned(conn,pid);idle(conn,p)
            if type(value.get('revision')) is not int or value['revision']!=p['revision']:abort(409,description='题目或标准已改变，请刷新后复用')
            q=dict(row(conn,'questions',p['question_id']))
        upgrade=request.path.endswith('/upgrade')
        if upgrade and q['kind']!='essay':abort(400,description='新版规则对照仅适用于文字作文')
        if upgrade:
            source=dto(pid)
            if source['image_id'] or not source['transcript_verified'] or not source['transcript'].strip():abort(409,description='请先保存并核对文字作答后创建对照')
            q.update(scoring_standard_id=None,scoring_standard_version=None,scoring_standard_revision=0)
        kind='translation' if q['scoring_mode']=='translation' else q['kind']
        config=writing_grading.config(q['writing_config'],kind) if kind!='translation' else {}
        material=dict(request_key=value.get('request_key'),kind=kind,points=q['points'],source_text=q['source_text'],
            reference=q['answer'],requirements=q['translation_requirements'] if kind=='translation' else config['requirements'],
            source_passage=config.get('source_passage',''),template=q['context'] if kind=='summary_cloze' else '',
            key_points=[r['text'] for r in config.get('key_points',[])],reuse_from=pid,
            standard_id=q['scoring_standard_id'],standard_version=q['scoring_standard_version'])
        material['upgrade_rules']=upgrade
        return create(material,q,source['transcript'] if upgrade else None)

    @app.get('/api/practice/<int:pid>')
    def practice_get(pid):return jsonify(dto(pid))

    @app.post('/api/practice/<int:pid>/text')
    @serialized
    def practice_text(pid):
        value=payload(('transcript','verified','revision','slot_answers'))
        if value.get('verified') is not True:abort(400,description='请先核对学生答案；图片中的题干、姓名等不能算入作答')
        p=dto(pid)
        with db() as conn:
            current=owned(conn,pid);idle(conn,current)
            if type(value.get('revision')) is not int or current['revision']!=value['revision']:abort(409,description='试批已改变，请刷新')
        native=p['native'];qid=p['question_id'];sid=p['submission_id']
        body=dict(action='transcript',expected_revision=native.get('revision'),transcript=value.get('transcript'),confirmed_blank=False)
        if p['question']['scoring_mode']=='translation':
            body.update(expected_revision=native['revision'],request_key='practice-text-'+uuid4().hex)
            endpoint='translation-confirm'
        else:
            endpoint='writing-confirm'
            if p['question']['kind']=='summary_cloze':
                binding=call(f'/api/questions/{qid}/scoring-standard',method='GET')
                if binding['standard']:body.update(slot_answers=value.get('slot_answers'),slots_verified=True,template_revision=binding.get('template_revision'))
        call(f'/api/submissions/{sid}/reviews/{qid}/{endpoint}',body)
        with db() as conn:conn.execute('UPDATE practice_sessions SET revision=revision+1 WHERE id=?',(pid,))
        return jsonify(dto(pid))

    @app.post('/api/practice/<int:pid>/standard')
    @serialized
    def practice_standard(pid):
        value=payload(('definition','acknowledged','review_note','revision'))
        if value.get('acknowledged') is not True:abort(400,description='请明确审核本次课堂自定义标准')
        try:definition=standards.validate_for_publish(value.get('definition'))
        except (ValueError,TypeError) as e:abort(400,description=str(e))
        if definition['standard_type']!='teacher_custom':abort(400,description='试批编辑器仅发布教师自定义标准，不冒充地区考试标准')
        note=value.get('review_note')
        if not isinstance(note,str) or not note.strip() or len(note)>2000:abort(400,description='请填写2000字以内的审核记录')
        with db() as conn:
            p=owned(conn,pid);idle(conn,p)
            if p['revision']!=value.get('revision'):abort(409,description='试批已改变，请刷新')
            q=row(conn,'questions',p['question_id'])
            kind='translation' if q['scoring_mode']=='translation' else q['kind']
            if definition['question_type']!=kind or definition['total_score_cents']!=points_to_cents(q['points']):abort(400,description='标准题型和预算必须与本题一致')
            if kind=='translation' and definition['policy']['source_text']!=q['source_text']:abort(400,description='标准中文原题必须与本题一致')
            if kind=='summary_cloze' and definition['policy']['template']!=q['context']:abort(400,description='标准模板必须与本题一致')
        standard=call('/api/scoring-standards',dict(definition=definition))['standard']
        root=f"/api/scoring-standards/{standard['scoring_standard_id']}/{standard['version']}"
        standard=call(root+'/review',dict(expected_revision=standard['revision']))['standard']
        standard=call(root+'/publish',dict(expected_revision=standard['revision'],acknowledged=True,review_note=value.get('review_note','')))['standard']
        binding=call(f"/api/questions/{p['question_id']}/scoring-standard",method='GET')
        call(f"/api/questions/{p['question_id']}/scoring-standard",dict(scoring_standard_id=standard['scoring_standard_id'],version=standard['version'],expected_revision=binding['binding_revision']))
        with db() as conn:conn.execute('UPDATE practice_sessions SET revision=revision+1 WHERE id=?',(pid,))
        return jsonify(dto(pid))

    @app.post('/api/practice/<int:pid>/grade')
    @serialized
    def practice_grade(pid):
        value=payload(('request_key','mode','retry_of_attempt_id','expected_input_hash','acknowledge_possible_recharge','standard_mode'))
        standard_mode=value.pop('standard_mode','direct' if app.config.get('PRACTICE_DIRECT_ENABLED') else 'quick')
        if standard_mode not in ('quick','generated','direct'):abort(400,description='请选择有效的试批方式')
        if standard_mode=='direct' and not app.config.get('PRACTICE_DIRECT_ENABLED'):abort(400,description='当前服务未启用普通直接评分')
        with db() as conn:
            p=owned(conn,pid)
            if p['ocr_state']=='requesting':abort(409,description='请等识别完成，核对学生作答后再评分')
        with db() as conn:q=dict(row(conn,'questions',p['question_id']));cfg=writing_grading.config(q['writing_config'],q['kind']) if q['kind']=='essay' else {}
        if standard_mode=='direct' or standard_mode=='quick' or q['kind']=='essay' and not cfg.get('source_passage'):app.extensions['practice_ensure_quick_standard'](pid,natural=standard_mode=='direct')
        return jsonify(call(f"/api/submissions/{p['submission_id']}/scoring-jobs",dict(value,question_ids=[p['question_id']]))),202

    @app.post('/api/practice/<int:pid>/recheck-translation-result')
    @serialized
    def recheck_translation_result(pid):
        import translation_grading
        value=payload(('attempt_id','expected_input_hash','revision'))
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE');p=owned(conn,pid);idle(conn,p)
            q=dict(row(conn,'questions',p['question_id']))
            if q['scoring_mode']!='translation':abort(409,description='本地翻译复核只适用于翻译题')
            review=dict(conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(p['submission_id'],p['question_id'])).fetchone())
            a=conn.execute('SELECT * FROM scoring_attempts WHERE owner_teacher_id=? AND submission_id=? AND question_id=? ORDER BY rowid DESC LIMIT 1',(g.teacher_id,p['submission_id'],p['question_id'])).fetchone()
            if not a or a['id']!=value.get('attempt_id') or a['native_engine']!='translation' or a['state'] not in ('failed','succeeded'):abort(409,description='没有可复核的当前翻译回执；未知请求不会重发')
            if a['state']=='failed' and a['error_code']!='invalid_model_response':abort(409,description='本次失败没有可复核的评分回复')
            if review['confirmed'] or type(value.get('revision')) is not int or value['revision']!=p['revision']:abort(409,description='教师成绩或试批版本已改变，未作任何修改')
            if value.get('expected_input_hash')!=a['input_hash'] or app.extensions['scoring_current_hash'](conn,q,review)!=a['input_hash']:abort(409,description='评分输入已变化，旧回复不能用于当前答案')
            receipt=conn.execute('SELECT * FROM scoring_receipts WHERE attempt_id=? ORDER BY id DESC LIMIT 1',(a['id'],)).fetchone()
            if not receipt or receipt['error_code'] or not receipt['raw_response']:abort(409,description='没有完整的已保存回复；不会重新请求')
            old=conn.execute('SELECT * FROM translation_ai_runs WHERE id=?',(a['native_id'],)).fetchone()
            if not old:abort(409,description='原翻译记录缺失')
            prior=conn.execute("SELECT id FROM translation_ai_runs WHERE submission_id=? AND question_id=? AND json_extract(provider_metadata,'$.receipt_recheck.receipt_id')=?",(p['submission_id'],p['question_id'],receipt['id'])).fetchone()
            if not prior:
                context=json.loads(a['input_snapshot'])
                if fingerprint(context)!=a['input_hash'] or context['question_type']!='translation':abort(409,description='历史评分快照无法核验')
                try:result=translation_grading.score_v2_response(receipt['raw_response'],context['scoring_standard'],context['student_answer'],context['question']['source_text'])
                except (ValueError,TypeError,KeyError):abort(409,description='原回复仍缺少有效证据，未出分、未重复调用模型')
                audit=dict(method='translation-literal-unique-v1',attempt_id=a['id'],receipt_id=receipt['id'],original_native_id=old['id'],original_state=a['state'])
                metadata=json.loads(old['provider_metadata']);metadata.update(receipt_recheck=audit,scoring_contract=dict(schema_version='score-v2-1',execution_state='succeeded'))
                result.update(receipt_recheck=audit,question_id=q['id'],submission_id=p['submission_id'],input_hash=a['input_hash'],prompt_version=context['prompt_version'],model_name=context['model_identifier'],rubric_version=metadata['rubric_version'])
                number=conn.execute('SELECT MAX(attempt_no)+1 FROM translation_ai_runs WHERE submission_id=? AND question_id=?',(p['submission_id'],p['question_id'])).fetchone()[0]
                conn.execute("""INSERT INTO translation_ai_runs(submission_id,question_id,rubric_id,attempt_no,request_key,input_hash,answer_snapshot,input_snapshot,state,result_json,provider_metadata,created_at,finished_at)
                    VALUES(?,?,?,?,?,?,?,?,'succeeded',?,?,?,?)""",(p['submission_id'],p['question_id'],old['rubric_id'],number,'local-recheck:'+str(receipt['id']),a['input_hash'],old['answer_snapshot'],old['input_snapshot'],json.dumps(result,ensure_ascii=False),json.dumps(metadata,ensure_ascii=False),stamp(),stamp()))
                conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',(p['submission_id'],p['question_id'],stamp(),json.dumps(dict(action='translation_receipt_recheck',receipt_recheck=audit),ensure_ascii=False)))
                # Append a derived view only. The original attempt/receipt/final grade stay untouched.
        return jsonify(dto(pid))

    @app.post('/api/practice/<int:pid>/recheck-writing-result')
    @serialized
    def recheck_writing_result(pid):
        value=payload(('attempt_id','expected_input_hash','revision'))
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE');p=owned(conn,pid);idle(conn,p)
            q=dict(row(conn,'questions',p['question_id']))
            if q['scoring_mode']=='translation' or q['kind'] not in ('essay','summary'):abort(409,description='本地作文复核不适用于本题型')
            review=dict(conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(p['submission_id'],p['question_id'])).fetchone())
            a=conn.execute('SELECT * FROM scoring_attempts WHERE owner_teacher_id=? AND submission_id=? AND question_id=? ORDER BY rowid DESC LIMIT 1',(g.teacher_id,p['submission_id'],p['question_id'])).fetchone()
            partial=None
            if a and a['state']=='succeeded':
                prior_result=conn.execute("SELECT snapshot FROM review_events WHERE submission_id=? AND question_id=? AND json_extract(snapshot,'$.action')='writing_ai_result' AND json_extract(snapshot,'$.request_id')=? ORDER BY id DESC LIMIT 1",(p['submission_id'],p['question_id'],a['id'])).fetchone()
                partial=json.loads(prior_result['snapshot']).get('result',{}) if prior_result else {}
            band_partial=partial and partial.get('prompt_version')=='practice-essay-bands-v2' and (partial.get('partial_result') or partial.get('receipt_recheck'))
            if not a or a['id']!=value.get('attempt_id') or a['native_engine']!='writing' or not (a['state']=='failed' and a['error_code']=='invalid_model_response' or band_partial):abort(409,description='没有可本地复核的当前作文回执')
            if review['confirmed'] or type(value.get('revision')) is not int or value['revision']!=p['revision']:abort(409,description='教师成绩或试批版本已改变，未作任何修改')
            if value.get('expected_input_hash')!=a['input_hash'] or app.extensions['scoring_current_hash'](conn,q,review)!=a['input_hash']:abort(409,description='评分输入已变化，不能把旧回复用于当前答案')
            receipt=conn.execute('SELECT * FROM scoring_receipts WHERE attempt_id=? ORDER BY id DESC LIMIT 1',(a['id'],)).fetchone()
            if not receipt or receipt['error_code'] or not receipt['raw_response']:abort(409,description='没有完整的已保存模型回复；不会重新请求')
            prior=conn.execute("SELECT id FROM review_events WHERE submission_id=? AND question_id=? AND json_extract(snapshot,'$.receipt_recheck.receipt_id')=?",(p['submission_id'],p['question_id'],receipt['id'])).fetchone()
            if not prior:
                context=json.loads(a['input_snapshot'])
                if fingerprint(context)!=a['input_hash'] or context['question_type']!=q['kind']:abort(409,description='历史输入快照无法核验')
                frozen=dict(context['question'],writing_config=context['writing_config'],scoring_standard=dict(definition=context['scoring_standard']))
                try:result=writing_grading.score_v2_response(receipt['raw_response'],frozen,context['student_answer'],reanchor_unique=True)
                except (ValueError,TypeError,KeyError) as error:
                    from scoring_workflow import validation_failure
                    abort(409,description=validation_failure(error)['message'])
                audit=dict(method='essay-band-protocol-v2' if result.get('prompt_version')=='practice-essay-bands-v2' else 'literal-unique-offset-v1',attempt_id=a['id'],receipt_id=receipt['id'],original_native_event_id=a['native_id'],original_state=a['state'])
                result['receipt_recheck']=audit
                if result.get('score') is None:result['review_reason']=result.get('review_reason') or '已从原回复恢复分项评价和原文批注；仍有无法可靠判断的项目，请结合具体原因核查。'
                event=dict(action='writing_ai_result',request_id=a['id'],input_hash=a['input_hash'],model=context['model_identifier'],
                    prompt_version=context['prompt_version'],result=result,error=None,scoring_context=context,score_attempt_id=a['id'],
                    scoring_contract=dict(schema_version='score-v2-1',execution_state='succeeded'),usage=json.loads(receipt['usage_json']),receipt_recheck=audit)
                conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',(p['submission_id'],p['question_id'],stamp(),json.dumps(event,ensure_ascii=False,allow_nan=False)))
                # The original attempt and receipt are immutable; append only a derived local result.
        return jsonify(dto(pid))

    @app.post('/api/practice/<int:pid>/image')
    @serialized
    def practice_image(pid):
        with db() as conn:p=owned(conn,pid);idle(conn,p)
        file=request.files.get('image')
        if not file:abort(400,description='请选择单题 JPG 或 PNG 图片')
        result=call(f"/api/submissions/{p['submission_id']}/pages",data={'image':(io.BytesIO(file.read(10*1024*1024+1)),file.filename),'auto_grade':'false'})
        with db() as conn:conn.execute("UPDATE practice_sessions SET image_id=?,ocr_state='not_requested',ocr_request_key=NULL,ocr_result='{}',revision=revision+1 WHERE id=?",(result['id'],pid))
        with db() as conn:conn.execute('UPDATE reviews SET teacher_edited=0 WHERE submission_id=? AND question_id=?',(p['submission_id'],p['question_id']))
        result=dict(image_id=result['id'],url=result['url'])
        return jsonify(result),201

    @app.post('/api/practice/<int:pid>/ocr')
    @serialized
    def practice_ocr(pid):
        value=payload(('request_key','image_id','acknowledge_possible_recharge'))
        if not isinstance(value.get('request_key'),str) or not 1<=len(value['request_key'])<=160:abort(400,description='请提供识别请求编号')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE');p=owned(conn,pid)
            if p['ocr_request_key']==value['request_key']:
                if value.get('image_id')!=p['image_id']:abort(409,description='同一识别请求编号不能用于不同图片')
                return jsonify(id=pid,ocr_state=p['ocr_state'],ocr_result=json.loads(p['ocr_result']))
            prior=conn.execute("""SELECT snapshot FROM review_events WHERE submission_id=? AND question_id=?
                AND json_extract(snapshot,'$.action')='practice_ocr' AND json_extract(snapshot,'$.request_key')=?
                ORDER BY id DESC LIMIT 1""",(p['submission_id'],p['question_id'],value['request_key'])).fetchone()
            if prior:
                saved=json.loads(prior['snapshot'])
                if value.get('image_id')!=saved['image_id']:abort(409,description='同一识别请求编号不能用于不同图片')
                return jsonify(id=pid,ocr_state=saved['state'],ocr_result=saved['result'])
            idle(conn,p)
            if not p['image_id'] or value.get('image_id')!=p['image_id']:abort(409,description='图片已改变，请刷新')
            if p['ocr_state']=='unknown' and value.get('acknowledge_possible_recharge') is not True:abort(409,description='上次识别结果未知，请先核对，不自动重发')
            page=row(conn,'pages',p['image_id'])
            conn.execute("UPDATE practice_sessions SET ocr_state='requesting',ocr_request_key=? WHERE id=?",(value['request_key'],pid))
        import settings
        try:
            result=settings.recognize_selected(db,uploads/page['image'],lambda *_:abort(409,description='试批图片请配置云端 OCR'))
            blocks=result.get('blocks',[])
            transcript='\n'.join(b['text'] for b in blocks)
            saved=dict(text=transcript,blocks=blocks,note='这是整张图的原始识别；请只保留学生答案，核对后才能评分。')
            state='succeeded'
        except usage_quota.QuotaExceededError:
            with db() as conn:
                conn.execute('UPDATE practice_sessions SET ocr_state=?,ocr_request_key=? WHERE id=?',
                             (p['ocr_state'],p['ocr_request_key'],pid))
            raise
        except (TimeoutError,ConnectionError):state='unknown';saved=dict(error='请求结果未知，图片保留；请先核查，避免重复计费。')
        except Exception as error:
            state='unknown' if any(t in str(error).lower() for t in ('超时','timeout','无法连接')) else 'failed'
            saved=dict(error='识别未完成，原图保留；请求未知时请先核查，重试可能重复计费。')
        with db() as conn:
            conn.execute('UPDATE practice_sessions SET ocr_state=?,ocr_result=?,revision=revision+1 WHERE id=?',(state,json.dumps(saved),pid))
            conn.execute('UPDATE reviews SET teacher_edited=0 WHERE submission_id=? AND question_id=?',(p['submission_id'],p['question_id']))
            conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                (p['submission_id'],p['question_id'],stamp(),json.dumps(dict(action='practice_ocr',image_id=p['image_id'],request_key=value['request_key'],state=state,result=saved))))
        return jsonify(id=pid,ocr_state=state,ocr_result=saved)

    @app.post('/api/practice/<int:pid>/comparison')
    @serialized
    def practice_comparison(pid):
        value=payload(('score','reason','revision'))
        try:score=points_to_cents(value.get('score'))
        except (ValueError,TypeError):abort(400,description='请填写有效分数')
        reason=value.get('reason')
        if not isinstance(reason,str) or not reason.strip() or len(reason)>2000:abort(400,description='请填写2000字以内的比较说明')
        projected=dto(pid)['projection'] or {}
        with db() as conn:
            p=owned(conn,pid);q=row(conn,'questions',p['question_id'])
            if value.get('revision')!=p['revision']:abort(409,description='试批已改变，请刷新')
            if not 0<=score<=points_to_cents(q['points']):abort(400,description='对照分不能超出本题满分')
            conn.execute('UPDATE practice_sessions SET comparison=?,revision=revision+1 WHERE id=?',
                (json.dumps(dict(score_cents=score,reason=reason,recorded_at=stamp(),input_hash=projected.get('input_hash'),attempt_id=projected.get('attempt_id'))),pid))
        return jsonify(dto(pid))

    FEEDBACK_CATEGORIES=('score_bias','missing_or_copy','ocr_error','ui_or_feature','other')

    @app.post('/api/practice/<int:pid>/feedback')
    @serialized
    def practice_feedback_create(pid):
        value=payload(('category','message','teacher_score'))
        category=value.get('category')
        if category not in FEEDBACK_CATEGORIES:
            abort(400,description='请选择有效的反馈类型')
        msg=value.get('message')
        if not isinstance(msg,str) or not msg.strip() or len(msg)>2000:
            abort(400,description='请填写 2000 字以内的具体反馈说明')
        item=dto(pid)
        q=item['question']
        teacher_score_cents=None
        if value.get('teacher_score') not in (None,''):
            try:
                teacher_score_cents=points_to_cents(value['teacher_score'])
            except (ValueError,TypeError):
                abort(400,description='期望分数格式无效')
            if not 0<=teacher_score_cents<=points_to_cents(q['points']):
                abort(400,description='期望分数不能超出本题满分')
        elif isinstance(item.get('comparison'),dict) and item['comparison'].get('score_cents') is not None:
            teacher_score_cents=item['comparison']['score_cents']
        proj=item.get('projection') or {}
        ai_res=(item.get('native') or {}).get('ai_result') or {}
        latest=item['history'][0] if item.get('history') else {}
        std=(item.get('binding') or {}).get('standard') or {}
        now=stamp()
        ctx=dict(
            practice_id=pid,
            kind='translation' if q.get('scoring_mode')=='translation' else q.get('kind'),
            points=q.get('points'),
            question=dict(
                source_text=q.get('source_text',''),
                context=q.get('context',''),
                answer=q.get('answer',''),
                translation_requirements=q.get('translation_requirements',''),
                writing_config=q.get('writing_config',''),
            ),
            transcript=item.get('transcript',''),
            ai_score_cents=proj.get('suggested_score_cents'),
            ai_components=proj.get('component_scores_cents'),
            ai_feedback=ai_res.get('feedback',''),
            comparison=item.get('comparison') or {},
            teacher_score_cents=teacher_score_cents,
            prompt_version=ai_res.get('prompt_version',''),
            prompt_revision=ai_res.get('prompt_revision',''),
            model=(latest.get('input_snapshot') or {}).get('model_identifier',''),
            standard_id=std.get('scoring_standard_id'),
            standard_version=std.get('version'),
            captured_at=now,
        )
        with db() as conn:
            owned(conn,pid)
            fid=conn.execute(
                'INSERT INTO practice_feedback(owner_id,practice_id,category,message,teacher_score_cents,context_json,created_at) VALUES(?,?,?,?,?,?,?)',
                (g.teacher_id,pid,category,msg.strip(),teacher_score_cents,json.dumps(ctx,ensure_ascii=False),now),
            ).lastrowid
        return jsonify(feedback=dict(id=fid,practice_id=pid,category=category,message=msg.strip(),teacher_score_cents=teacher_score_cents,context=ctx,created_at=now)),201

    @app.get('/api/practice/feedback')
    def practice_feedback_list():
        pid_raw=request.args.get('practice_id')
        with db() as conn:
            if pid_raw is not None:
                try:pid=int(pid_raw)
                except ValueError:abort(400,description='无效的试批编号')
                rows=conn.execute(
                    'SELECT id,practice_id,category,message,teacher_score_cents,context_json,created_at FROM practice_feedback WHERE owner_id=? AND practice_id=? ORDER BY id DESC LIMIT 50',
                    (g.teacher_id,pid),
                ).fetchall()
            else:
                rows=conn.execute(
                    'SELECT id,practice_id,category,message,teacher_score_cents,context_json,created_at FROM practice_feedback WHERE owner_id=? ORDER BY id DESC LIMIT 50',
                    (g.teacher_id,),
                ).fetchall()
        items=[dict(id=r['id'],practice_id=r['practice_id'],category=r['category'],message=r['message'],
                    teacher_score_cents=r['teacher_score_cents'],context=json.loads(r['context_json']),created_at=r['created_at']) for r in rows]
        return jsonify(items=items)

    import practice_prompt
    practice_prompt.register(app,db,row,stamp,owned=owned,idle=idle,payload=payload,call=call,dto=dto,serialized=serialized)
    import practice_batch
    practice_batch.register(app,db,row,stamp,call=call,dto=dto,payload=payload,serialized=serialized)
    import practice_image
    practice_image.register(app,db,row,stamp,uploads,decode_photo,call=call,dto=dto)
    import practice_samples
    practice_samples.register(app,db,row,stamp,uploads,decode_photo,call=call,dto=dto)
    app.extensions['practice_endpoints']=set(app.view_functions)-before
    app.extensions['grading_jobs'].kick()
