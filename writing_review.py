"""Audited writing suggestions; teachers alone confirm final scores."""
import hashlib
import usage_quota
import json
import math
import threading
from uuid import uuid4
from flask import g,jsonify,request
import writing_grading as grading
import scoring_contract as contract


def register(app,db,row,detail,stamp):
    from app import fail
    import settings
    # ponytail: process-local request keys suit the single local server.
    active_requests=set()
    request_lock=threading.Lock()

    def encode(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,allow_nan=False)
    def digest(value):return hashlib.sha256(encode(value).encode()).hexdigest()
    def input_hash(q,review,conn=None):
        if conn is not None and app.config.get('SCORE_V2_ENABLED') and q.get('scoring_standard_id'):
            return app.extensions['scoring_current_hash'](conn,q,review)
        return digest(dict(question=q,prompt_version=grading.PROMPT_VERSION,transcript=review['transcript'],confirmed_blank=bool(review['confirmed_blank']),regions=review['regions']))

    def records(conn,sid,qid=None):
        sub=row(conn,'submissions',sid)
        question=row(conn,'questions',qid) if qid else None
        if question and (question['task_id']!=sub['task_id'] or question['kind'] not in grading.KINDS):
            fail('这不是当前答卷的写作题。',404)
        return sub,question

    def snapshot(conn,sid,qid):
        sub,q=records(conn,sid,qid);q=dict(q)
        q['variants']=json.loads(q['variants']);q['writing_config']=grading.config(q.get('writing_config'),q['kind'])
        review=dict(conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(sid,qid)).fetchone())
        if app.config.get('SCORE_V2_ENABLED') and q.get('scoring_standard_id'):
            q['scoring_standard']=app.extensions['scoring_selected_standard'](conn,q,require_published=False)

        value=dict(input_hash=input_hash(q,review,conn),teacher_state={k:review[k] for k in
                   ('confirmed','score_override','reason','teacher_edited','teacher_decision')})
        return sub,q,review,digest(value)

    def latest(conn,sid,qid):
        record=conn.execute("""SELECT * FROM review_events WHERE submission_id=? AND question_id=?
            AND json_extract(snapshot,'$.action') IN ('writing_ai_request','writing_ai_result') ORDER BY id DESC LIMIT 1""",(sid,qid)).fetchone()
        return (dict(record),json.loads(record['snapshot'])) if record else (None,None)

    def dto(conn,sid):
        # Keep the native feedback and unified score on the same read snapshot
        # when a queue result commits between their SELECTs.
        if not conn.in_transaction:conn.execute('BEGIN')
        sub,_=records(conn,sid);questions=[]
        for entry in conn.execute('SELECT id FROM questions WHERE task_id=? ORDER BY number',(sub['task_id'],)):
            qid=entry[0];question=row(conn,'questions',qid)
            if question['kind'] not in grading.KINDS:continue
            _,q,review,revision=snapshot(conn,sid,qid)
            record,saved=latest(conn,sid,qid)
            state='not_run';result=None;error=''
            if saved:
                if saved.get('input_hash')!=input_hash(q,review,conn):state='stale'
                elif saved['action']=='writing_ai_request':state='unknown';error='上次请求尚无完成记录，请等待正在运行的请求；中断后需明确重试。'
                elif saved.get('error'):state='failed';error=saved['error']
                else:state='completed';result=dict(saved['result'],event_id=record['id'])
            q['question_revision']=digest(q)
            if app.config.get('SCORE_V2_ENABLED'):
                q['score_v2_input']=json.loads(review.get('score_v2_input') or '{}')
                q['current_input_hash']=input_hash(q,review,conn)
            q.pop('id');q.update(question_id=qid,transcript=review['transcript'],confirmed=bool(review['confirmed']),
                confirmed_blank=bool(review['confirmed_blank']),score=review['score_override'] if review['confirmed'] else None,
                word_count=grading.word_count(review['transcript']),revision=revision,ai_state=state,ai_result=result,error=error,
                component_maximum={k:v/100 for k,v in grading.limits(q).items()})
            q['score_v2']=contract_question(conn,sid,qid,q)
            questions.append(q)
        return dict(questions=questions)

    def payload(allowed):
        value=request.get_json(silent=True)
        if not isinstance(value,dict) or set(value)-set(allowed):fail('写作操作格式无效。')
        return value

    def idle(conn,sub):
        import grading_jobs
        task_busy=False
        if 'task_id' in {c[1] for c in conn.execute('PRAGMA table_info(grading_jobs)')}:
            task_busy=conn.execute("SELECT 1 FROM grading_jobs WHERE state IN ('queued','running') AND task_id=?",(sub['task_id'],)).fetchone()
        if (sub['grading_state']=='running' or conn.execute("SELECT 1 FROM pages WHERE submission_id=? AND status='running'",(sub['id'],)).fetchone()
                or grading_jobs.active_submission_job(conn,sub['id']) or task_busy
                or conn.execute("SELECT 1 FROM grading_jobs WHERE state IN ('queued','running') AND assignment_id IN (SELECT assignment_id FROM assignment_students WHERE id=?)",
                                (sub.get('assignment_student_id'),)).fetchone()):
            fail('答卷正在处理，请完成后再操作写作评分。',409)

    def revision_check(expected,current):
        if not isinstance(expected,str) or expected!=current:fail('题目或转录已改变，请刷新后重新核对。',409)

    def event(conn,sid,qid,value):
        return conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                            (sid,qid,stamp(),encode(value))).lastrowid

    def pages(conn,sid):
        return [list(r) for r in conn.execute('''SELECT id,status,needs_review,error,
             (SELECT MAX(id) FROM ocr_runs WHERE page_id=pages.id) FROM pages WHERE submission_id=? ORDER BY id''',(sid,))]

    def response(conn,sid,undo=None):
        value=dict(submission=detail(conn,sid),writing=dto(conn,sid))
        if undo:value['undo']={'event_id':undo}
        return jsonify(value)

    def wants_contract():
        try:
            return contract.requested_schema(request.args)
        except contract.ContractError:
            fail('评分契约版本无效。')

    def contract_question(conn,sid,qid,native):
        _,q,review,revision=snapshot(conn,sid,qid)
        record,saved=latest(conn,sid,qid)
        request_event=None
        if saved and saved.get('request_id'):
            original=conn.execute('''SELECT * FROM review_events WHERE submission_id=? AND question_id=?
                AND json_extract(snapshot,'$.action')='writing_ai_request'
                AND json_extract(snapshot,'$.request_id')=? ORDER BY id DESC LIMIT 1''',
                (sid,qid,saved['request_id'])).fetchone()
            request_event=dict(original) if original else None
        if saved and saved.get('action')=='writing_ai_request':
            request_event,record=record,None
        events=[dict(e) for e in conn.execute(
            'SELECT * FROM review_events WHERE submission_id=? AND question_id=? ORDER BY id DESC',(sid,qid))]
        confirmation=contract.matching_confirmation(events,review,'writing')
        with request_lock:
            running=(sid,qid) in active_requests or bool(saved and saved.get('request_id') in app.extensions.get('scoring_active_attempts',set()))
        return contract.project_writing(q,review,event=record,request_event=request_event,
            view=native,confirmation=confirmation,requesting=running,revision=revision,
            current_input_hash=input_hash(q,review,conn))

    def contract_dto(conn,sid):
        legacy=dto(conn,sid)
        return dict(schema_version=contract.SCHEMA_VERSION,
                    questions=[q['score_v2'] for q in legacy['questions']],legacy=legacy)

    @app.get('/api/submissions/<int:sid>/writing')
    def get_writing(sid):
        with db() as conn:
            return jsonify(contract_dto(conn,sid) if wants_contract() else dto(conn,sid))

    @app.post('/api/submissions/<int:sid>/reviews/<int:qid>/writing-anchors')
    def save_writing_anchors(sid,qid):
        data=payload(('expected_revision','anchor_papers'))
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            sub,q,_,_=snapshot(conn,sid,qid)
            row(conn,'tasks',sub['task_id'])
            revision_check(data.get('expected_revision'),digest(q))
            if q['kind']!='essay' or 'anchor_papers' not in data:fail('请提交本题的脱敏作文标杆卷。')
            changed=dict(q['writing_config'])
            if data['anchor_papers']==[]:
                changed.pop('anchor_papers',None)
            else:
                changed['anchor_papers']=data['anchor_papers']
            try:changed=grading.config(changed,'essay',q['points'])
            except ValueError as exc:fail(str(exc))
            if changed!=q['writing_config']:
                conn.execute('UPDATE questions SET writing_config=? WHERE id=?',(encode(changed),qid))
                event(conn,sid,qid,dict(action='writing_anchors_updated',before=digest(q['writing_config']),after=digest(changed)))
            return response(conn,sid)

    @app.post('/api/submissions/<int:sid>/reviews/<int:qid>/writing-points')
    def save_writing_points(sid,qid):
        data=payload(('expected_revision','key_points'))
        items=data.get('key_points')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            sub,q,_,_=snapshot(conn,sid,qid)
            row(conn,'tasks',sub['task_id'])
            revision_check(data.get('expected_revision'),digest(q))
            if not isinstance(items,list) or not 1<=len(items)<=30:
                fail('请保存 1 至 30 个本题内容要点。')
            configuration=q['writing_config']
            current=configuration['key_points']
            known={p['requirement_id'] for p in current}
            points=[]
            for item in items:
                if not isinstance(item,dict) or set(item) not in ({'text'},{'text','requirement_id'}):
                    fail('内容要点格式无效。')
                if 'requirement_id' in item:
                    rid=item['requirement_id']
                    if not isinstance(rid,str) or rid not in known:
                        fail('本题没有这个要点编号。')
                else:
                    rid=uuid4().hex
                points.append(dict(requirement_id=rid,text=item['text']))
            try:
                changed=grading.config(dict(configuration,key_points=points),q['kind'])
            except ValueError as exc:
                fail(str(exc))
            if changed['key_points']!=current:
                changed['points_version']=configuration.get('points_version',0)+1
                conn.execute('UPDATE questions SET writing_config=? WHERE id=?',(encode(changed),qid))
                event(conn,sid,qid,dict(action='writing_points_updated',before=configuration,after=changed))
            return response(conn,sid)

    @app.post('/api/submissions/<int:sid>/reviews/<int:qid>/writing-grade')
    def grade_writing(sid,qid):
        if app.config.get('SCORE_V2_ENABLED'):
            data=payload(('expected_revision','retry'))
            with db() as conn:
                _,_,_,revision=snapshot(conn,sid,qid)
                revision_check(data.get('expected_revision'),revision)
            return jsonify(app.extensions['scoring_enqueue'](sid=sid,value=dict(
                request_key='writing_'+uuid4().hex,question_ids=[qid],
                mode='retry_failed' if data.get('retry') else 'missing'))),202
        with request_lock:
            if (sid,qid) in active_requests:fail('本题的 AI 请求仍在运行，请等待，未重复提交。',409)
            active_requests.add((sid,qid))
        try:return run_grade(sid,qid)
        finally:
            with request_lock:active_requests.discard((sid,qid))

    def run_grade(sid,qid):
        data=payload(('expected_revision','retry'))
        if type(data.get('retry',False)) is not bool:fail('重试标记须为布尔值。')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            sub,q,review,revision=snapshot(conn,sid,qid);idle(conn,sub)
            revision_check(data.get('expected_revision'),revision)
            fingerprint=input_hash(q,review,conn)
            if review['confirmed']:fail('本题已有教师成绩，请先保存新转录或继续使用教师成绩。',409)
            if not review['teacher_edited'] or not review['transcript'].strip() or review['confirmed_blank']:
                fail('请先核对并保存英文转录；识别为空不代表未作答。',409)
            if q['kind'] in ('summary','summary_cloze') and not q['writing_config']['source_passage'].strip():
                fail('概要评分需要原始阅读材料，请补充材料后再生成建议。',409)
            if q['kind']=='summary_cloze' and not q['context'].strip():
                fail('概要填空需要保留原始填空模板，请补充题干后再评分。',409)
            if not q['writing_config']['key_points']:
                fail('请先补充本题内容要点，再生成 AI 建议；仍可人工评分。',409)
            record,saved=latest(conn,sid,qid)
            if saved and saved['input_hash']==fingerprint and not data.get('retry'):
                if saved['action']=='writing_ai_result' and not saved.get('error'):return response(conn,sid)
                fail('上次请求未成功或是否完成未知；本次未重复请求，请明确重试。',409)
            config=settings.read_ai_review(db)
            if not all(config.get(k) for k in ('base_url','model','api_key')):fail('请先配置当前账号的 AI 服务。')
            usage_quota.check_and_consume(conn, getattr(g,'teacher_id',None), 'ai_grade')
            token=uuid4().hex
            event(conn,sid,qid,dict(action='writing_ai_request',input_hash=fingerprint,request_id=token,
                  model=config['model'],prompt_version=grading.PROMPT_VERSION,
                  input_snapshot=dict(question=q,answer_snapshot=review['transcript']),
                  scoring_contract=dict(schema_version=contract.SCHEMA_VERSION,execution_state='requesting')))
        result=None;error=None;provider_returned=False
        try:
            raw=settings._chat(config,None,grading.prompt(q,review['transcript']),8192,timeout=90)
            provider_returned=True
            result=grading.score_response(raw,q,review['transcript'])
            result=contract.result_for_storage(q['kind'],result,q['points'])
        except Exception:
            error='写作建议未完成或未通过原文与分项校验，未生成成绩；可核对转录和服务后明确重试。'
        execution_state='succeeded' if error is None else 'failed' if provider_returned else 'unknown'
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            sub,_,_,current=snapshot(conn,sid,qid)
            record,saved=latest(conn,sid,qid)
            if not saved or saved.get('request_id')!=token:fail('写作请求已被新操作替代，请刷新。',409)
            receipt=dict(action='writing_ai_result',input_hash=fingerprint,request_id=token,
                model=config['model'],prompt_version=grading.PROMPT_VERSION,result=result,error=error,
                scoring_contract=dict(schema_version=contract.SCHEMA_VERSION,execution_state=execution_state))
            incoming=dict(submission_id=sid,question_id=qid,snapshot=receipt)
            projected=contract.project_writing(q,review,event=incoming,request_event=record,view=result)
            receipt['result']=contract.projection_to_legacy(projected)
            event(conn,sid,qid,receipt)
            if current!=revision:
                answer=response(conn,sid);answer.status_code=409
                value=answer.get_json();value['error']='转录或教师评分已改变，本次建议仅留作记录，请刷新核对。'
                return jsonify(value),409
            # Return failure normally: raising abort would roll back the audit result.
            answer=response(conn,sid)
            if error:
                value=answer.get_json();value['error']=error
                return jsonify(value),502
            return answer

    @app.post('/api/submissions/<int:sid>/reviews/<int:qid>/writing-confirm')
    def confirm_writing(sid,qid):
        data=payload(('expected_revision','action','transcript','confirmed_blank','event_id','score','reason','regions','slot_answers','template_revision','slots_verified','confirm_feedback','teacher_components'))
        action=data.get('action')
        if action not in ('transcript','adopt','manual'):fail('请选择保存转录、采纳建议或教师评分。')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            sub,q,before,revision=snapshot(conn,sid,qid);idle(conn,sub)
            revision_check(data.get('expected_revision'),revision)
            score=None;reason='';adopted=None
            transcript=before['transcript'];blank=bool(before['confirmed_blank'])
            regions=json.loads(before['regions'])
            slot_input=json.loads(before.get('score_v2_input') or '{}')
            if action=='transcript':
                transcript=data.get('transcript');blank=data.get('confirmed_blank',False)
                if not isinstance(transcript,str) or len(transcript)>20000 or type(blank) is not bool or (blank and transcript.strip()):
                    fail('转录格式无效；确认未作答时必须清空文字。')
                if 'regions' in data:
                    regions=data['regions']
                    if not isinstance(regions,list) or len(regions)>100:fail('写作区域格式无效。')
                    for region in regions:
                        if not isinstance(region,dict) or set(region)!={'page_id','box','block_ids'} or type(region['page_id']) is not int:fail('写作区域格式无效。')
                        page=row(conn,'pages',region['page_id']);box=region['box']
                        if (page['submission_id']!=sid or not isinstance(box,list) or len(box)!=4
                                or any(type(n) not in (int,float) or not math.isfinite(n) for n in box)
                                or not 0<=box[0]<box[2]<=page['width'] or not 0<=box[1]<box[3]<=page['height']):
                            fail('写作区域不属于当前答卷或超出原图。')
                        ids=region['block_ids'];known={b['id'] for b in json.loads(page['blocks'])}
                        if not isinstance(ids,list) or any(type(n) is not int or n not in known for n in ids):fail('写作文字块无效。')
                if any(k in data for k in ('slot_answers','template_revision','slots_verified')):
                    if not app.config.get('SCORE_V2_ENABLED') or q['kind']!='summary_cloze' or not q.get('scoring_standard'):
                        fail('请先为概要填空绑定已审核标准。',409)
                    from scoring_snapshot import fingerprint
                    policy=q['scoring_standard']['definition']['policy']
                    answers=data.get('slot_answers')
                    if (data.get('slots_verified') is not True or data.get('template_revision')!=fingerprint(policy['template'])
                            or not isinstance(answers,dict) or set(answers)!={s['slot_id'] for s in policy['slots']}
                            or any(not isinstance(a,str) or len(a)>2000 for a in answers.values())):
                        fail('请逐空核对答案、模板和编号；空白请保存为空字符串。',409)
                    slot_input=dict(slot_answers=answers,template_revision=data['template_revision'],slots_verified=True)
                if (before['teacher_edited'] and transcript==before['transcript'] and blank==bool(before['confirmed_blank'])
                        and regions==json.loads(before['regions']) and slot_input==json.loads(before.get('score_v2_input') or '{}')):return response(conn,sid)
            elif action=='adopt':
                record,saved=latest(conn,sid,qid)
                if (type(data.get('event_id')) is not int or not record or record['id']!=data['event_id'] or saved['action']!='writing_ai_result'
                        or saved.get('error') or saved['input_hash']!=input_hash(q,before,conn)):fail('写作建议已失效，请重新生成。',409)
                from scoring_workflow import check_adoption
                check_adoption(conn,sid,qid,saved['result'])
                if before['confirmed'] or saved['result']['score'] is None:
                    fail('已有教师成绩或内容要点需要人工复核，不能采纳建议。',409)
                if app.config.get('SCORE_V2_ENABLED'):
                    projection=next(item['score_v2'] for item in dto(conn,sid)['questions'] if item['question_id']==qid)
                    if projection['suggested_score_cents'] is None or projection['applicability']!='valid':
                        fail('统一评分校验未通过，请核查原始记录。',409)
                score=saved['result']['score'];adopted=record['id'];reason='教师核对原文后采纳写作建议。'
            else:
                try:score=grading.cents(data.get('score'))/100
                except ValueError as exc:fail(str(exc))
                reason=data.get('reason','')
                if not isinstance(reason,str) or not reason.strip() or len(reason)>1000:fail('请填写教师评分理由。')
                if not transcript.strip() and not blank and not (q['kind']=='summary_cloze' and slot_input.get('slots_verified')):fail('请先保存转录，或明确确认未作答。')
            if score is not None and (score>q['points'] or (blank and score!=0)):fail('教师评分超出范围，未作答只能为零分。')
            conn.execute('''UPDATE reviews SET transcript=?,confirmed_blank=?,score_override=?,confirmed=?,regions=?,
                teacher_edited=1,teacher_decision='',reason=? WHERE submission_id=? AND question_id=?''',
                (transcript,int(blank),score,int(action!='transcript'),encode(regions),reason,sid,qid))
            if app.config.get('SCORE_V2_ENABLED'):
                conn.execute('UPDATE reviews SET score_v2_input=? WHERE submission_id=? AND question_id=?',
                             (encode(slot_input),sid,qid))
            conn.execute('UPDATE submissions SET updated_at=? WHERE id=?',(stamp(),sid))
            if action!='transcript' and not conn.execute('SELECT 1 FROM reviews WHERE submission_id=? AND confirmed=0',(sid,)).fetchone():
                conn.execute("UPDATE submissions SET grading_state='final',grading_error='' WHERE id=?",(sid,))
            after=dict(conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(sid,qid)).fetchone())
            confirmed_evaluation=None
            teacher_components=None
            if data.get('confirm_feedback') is True and adopted is not None and q.get('scoring_standard'):
                confirmed_evaluation=dict(source_ai_event_id=adopted,reviewed_by=q['scoring_standard']['owner_teacher_id'],
                                          reviewed_at=stamp())
            if 'teacher_components' in data:
                if not app.config.get('SCORE_V2_ENABLED') or action=='transcript':
                    fail('分项成绩仅适用于当前教师评分。')
                teacher_components=data['teacher_components']
                budgets=grading.limits(q)
                if (not isinstance(teacher_components,dict) or set(teacher_components)!=set(budgets)
                        or any(type(v) is not int or not 0<=v<=budgets[k] for k,v in teacher_components.items())
                        or sum(teacher_components.values())!=grading.cents(score)):
                    fail('教师分项须为百分之一分整数，合计等于最终分。')
            eid=event(conn,sid,qid,dict(action='writing_teacher_'+action,before=before,review_after=after,
                      pages=pages(conn,sid),ai_event_id=adopted,question=q,
                      confirmed_evaluation=confirmed_evaluation,teacher_components_cents=teacher_components))
            return response(conn,sid,eid)

    @app.post('/api/submissions/<int:sid>/reviews/<int:qid>/writing-undo')
    def undo_writing(sid,qid):
        data=payload(('event_id',));eid=data.get('event_id')
        if type(eid) is not int or eid<1:fail('撤销操作编号无效。')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            sub,q,current,_=snapshot(conn,sid,qid);idle(conn,sub)
            record=conn.execute('SELECT * FROM review_events WHERE id=? AND submission_id=? AND question_id=?',(eid,sid,qid)).fetchone()
            if not record:fail('没有找到当前题目的记录。',404)
            saved=json.loads(record['snapshot'])
            last=conn.execute('SELECT MAX(id) FROM review_events WHERE submission_id=? AND question_id=?',(sid,qid)).fetchone()[0]
            saved_question=saved.get('question')
            if saved_question:
                saved_question=dict(saved_question,writing_config=grading.config(saved_question.get('writing_config'),q['kind']))
            if (last!=eid or not saved.get('action','').startswith('writing_teacher_')
                    or saved.get('review_after')!=current or saved.get('pages')!=pages(conn,sid) or saved_question!=q):
                fail('本题已有后续操作或照片变化，不能撤销旧操作。',409)
            before=saved['before'];columns=[k for k in before if k not in ('submission_id','question_id')]
            conn.execute('UPDATE reviews SET '+','.join(k+'=?' for k in columns)+' WHERE submission_id=? AND question_id=?',
                         [before[k] for k in columns]+[sid,qid])
            event(conn,sid,qid,dict(action='writing_undo',event_id=eid))
            return response(conn,sid)


    app.extensions['writing_submission_dto']=dto
