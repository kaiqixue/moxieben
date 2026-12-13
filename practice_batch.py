"""Teacher-owned whole-material drafts; coordination uses the existing durable queue."""
import json,re
from flask import abort,g,jsonify
from scoring_snapshot import canonical,fingerprint
from scoring_contract import points_to_cents
import task_import,writing_grading
from word_import import NUMBERED_LINE

ROLES=re.compile(r'^(题目|试题|学生作答|学生答案|我的答案|作答|参考答案|教师参考答案|参考译文)(?:\s*[:：]\s*(.*)|\s*)$')
SLOTS=re.compile(r'{{([A-Za-z][A-Za-z0-9_-]*)}}')
def slots_from_text(text,template):
    ids=SLOTS.findall(template);values={}
    for line in text.splitlines():
        m=re.fullmatch(r'\s*(?:{{)?([A-Za-z][A-Za-z0-9_-]*)(?:}})?\s*[:：=]\s*(.*)',line)
        if not m or m[1] not in ids or m[1] in values:return {}
        values[m[1]]=m[2]
    return values if set(values)==set(ids) and ids else {}
def split_combined(text):
    parts=dict(questions=[],answers=[],reference=[]);role='questions';number=None;inline=False
    for line in text.splitlines():
        if re.fullmatch(r'答案\s*[:：]?\s*',line.strip()):raise ValueError('请把“答案”标明为“学生作答”或“教师参考答案”，避免混淆')
        m=ROLES.fullmatch(line.strip())
        if m:
            role='questions' if m[1] in ('题目','试题') else 'reference' if m[1] in ('参考答案','教师参考答案','参考译文') else 'answers'
            if m[2]:parts[role].append((str(number)+'. ' if role!='questions' and number is not None else '')+m[2])
            inline=bool(m[2] and number is not None)
            continue
        n=NUMBERED_LINE.fullmatch(line.strip())
        if n and role=='questions':number=int(n[1] or n[2])
        # Inline labelled answers are followed by the next Chinese question, not another answer.
        if n and role!='questions' and inline:
            role='questions';number=int(n[1] or n[2]);inline=False
        parts[role].append(line)
    return {k:'\n'.join(v).strip() for k,v in parts.items()}

def answer_records(text,kind):
    result=[];section=None
    for line in text.splitlines():
        line=line.strip()
        if not line:continue
        heading=task_import.heading(line)
        if heading:section=heading;continue
        m=NUMBERED_LINE.fullmatch(line)
        if m:result.append(dict(number=int(m[1] or m[2]),kind=section,text=m[3]))
        elif result and (kind!='translation' or not re.search(r'[.!?。]$',result[-1]['text'])):result[-1]['text']+='\n'+line
        else:result.append(dict(number=None,kind=section,text=line))
    for i,a in enumerate(result):a['answer_id']='a_'+fingerprint(dict(i=i,**a))[:16]
    return result

def row_issues(row):
    q=row['question'];kind=q['kind'];issues=[]
    direct=__import__('practice_direct').enabled(q)
    if kind=='essay' and not direct and not q['source_passage'].strip() and not q['key_points'] and q['requirements'].strip():
        from essay_trial import task_points
        try:q['key_points']=task_points(q['requirements'])
        except ValueError as error:issues.append(str(error))
    try:
        if not 0<points_to_cents(q['points'])<=100000:raise ValueError()
    except (ValueError,TypeError):issues.append('满分须为最多两位小数的有效分值')
    if not row.get('answer_id') or not row.get('student_answer','').strip():issues.append('尚未确认对应的学生作答')
    if row.get('ambiguous'):issues.append('题号重复或对应不确定，请确认')
    if kind not in ('translation','summary','essay','summary_cloze'):issues.append('请选择本题题型')
    if kind=='translation' and not q['source_text'].strip():issues.append('请补充中文原题')
    if kind=='summary' and not q['source_passage'].strip():issues.append('请补充概要原文')
    if kind in ('essay','summary') and not q['key_points'] and not direct:issues.append('请补充本题内容要点')
    if kind=='essay' and not q['requirements'].strip():issues.append('请补充写作题目要求')
    if kind=='summary_cloze' and not q['template'].strip():issues.append('请补充逐空模板')
    if kind=='summary_cloze' and (not SLOTS.findall(q['template']) or set(row.get('slot_answers',{}))!=set(SLOTS.findall(q['template']))):issues.append('请按稳定空位ID核对逐空答案，如 s1: worked；不猜测空位对应')
    if row.get('image_unverified'):issues.append('请先核对图片识别文字')
    if row.get('parse_required'):issues.append('原始材料已变化，请重新整理对应')
    if any(len(q[k])>4000 for k in ('source_text','reference','source_passage','template','requirements')):issues.append('单题材料超过4000字，请拆分或编辑本题')
    if len(row.get('student_answer',''))>20000:issues.append('单题作答超过20000字，请拆分')
    return issues

def normalize_rows(rows):
    for r in rows:
        if r['question']['kind']=='summary_cloze' and 'slot_answers' not in r:r['slot_answers']=slots_from_text(r['student_answer'],r['question']['template'])
        r['issues']=row_issues(r);r['ready']=not r['issues']
    return rows

def parse_materials(materials,kind,points,source_mode='combined'):
    if kind not in ('translation','summary','essay','summary_cloze','mixed'):raise ValueError('请选择支持的题型')
    if type(points) not in (int,float) or not 0<points<=1000:raise ValueError('每题满分须大于0且不超过1000')
    m=validate_materials(materials)
    combined=split_combined(m['combined']);questions=(combined['questions'] if source_mode=='combined' and m['combined'] else m['questions'] or combined['questions'])
    answers=(combined['answers'] if source_mode=='combined' and m['combined'] else m['answers'] or combined['answers'])
    refs=m['reference'] or combined['reference']
    # Keep references embedded next to a question in the question stream, not student work.
    records=answer_records(answers,kind);rows=[]
    if questions.strip():
        if kind=='translation' and refs.strip():
            from practice_image import parse_translation_tasks, validate_references
            validate_references(refs, parse_translation_tasks(questions))
        draft=task_import.preview_text(questions,kind,answers_text=refs,default_points=points)
        for i,q in enumerate(draft['questions']):
            k='translation' if q.get('scoring_mode')=='translation' else q['kind'];conf=q.get('writing_config') or {}
            if isinstance(conf,str):conf=json.loads(conf)
            text=q.get('context','');keys=[]
            for line in '\n'.join((text,conf.get('source_passage',''),conf.get('requirements',''))).splitlines():
                if line.startswith(('内容要点：','内容要点:')):keys.append(line.split('：',1)[-1] if '：' in line else line.split(':',1)[1])
            keys=list(dict.fromkeys(keys))
            clean_source='\n'.join(line for line in conf.get('source_passage','').splitlines() if not line.startswith(('内容要点：','内容要点:')))
            conf=writing_grading.config(conf,k) if k in writing_grading.KINDS else conf
            row=dict(row_id='q_'+fingerprint(dict(index=i,kind=k,number=q.get('import_number',q['number']),source=q.get('source_text') or text))[:16],number=q.get('import_number',q['number']),
                question=dict(kind=k,points=q['points'],source_text=q.get('source_text',''),reference=q.get('answer',''),source_passage=clean_source,template=text if k=='summary_cloze' else '',
                    requirements=q.get('translation_requirements') or conf.get('requirements') or (text if k!='translation' else ''),key_points=keys or [p['text'] for p in conf.get('key_points',[])]),answer_id=None,student_answer='',ambiguous=False)
            rows.append(row)
        for r in rows:
            matches=[a for a in records if a['number']==r['number'] and a['kind'] in (None,r['question']['kind'])]
            duplicate=sum(x['number']==r['number'] and (x['question']['kind']==r['question']['kind'] or any(a['kind'] is None for a in matches)) for x in rows)>1
            if len(matches)==1 and not duplicate:r.update(answer_id=matches[0]['answer_id'],student_answer=matches[0]['text'])
            elif matches:r['ambiguous']=True
        if len(rows)==1 and len(records)==1 and records[0]['number'] is None:rows[0].update(answer_id=records[0]['answer_id'],student_answer=records[0]['text'])
    if len(rows)>1000:raise ValueError('一次最多1000道题')
    return dict(rows=normalize_rows(rows),answers=records)

def validate_materials(materials):
    if not isinstance(materials,dict) or set(materials)-{'questions','answers','combined','reference'}:raise ValueError('材料字段无效')
    m={k:materials.get(k,'') for k in ('questions','answers','combined','reference')}
    if any(not isinstance(t,str) or len(t)>200000 for t in m.values()):raise ValueError('单份材料最多20万字')
    return m

def register(app,db,row,stamp,*,call,dto,payload,serialized):
    runner=app.extensions['grading_jobs']
    with db() as conn:conn.execute('''CREATE TABLE IF NOT EXISTS practice_batches(
        id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL,request_key TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 0,draft_json TEXT NOT NULL,job_id INTEGER,
        created_at TEXT NOT NULL,UNIQUE(owner_id,request_key))''')
    def owned(conn,bid):
        r=conn.execute('SELECT * FROM practice_batches WHERE id=? AND owner_id=?',(bid,g.teacher_id)).fetchone()
        if r is None:abort(404)
        return dict(r)
    def document(conn,b):
        d=dict(json.loads(b['draft_json']),id=b['id'],owner_id=b['owner_id'],revision=b['revision'],created_at=b['created_at'],job=None,results=[])
        if b['job_id']:
            j=row(conn,'grading_jobs',b['job_id']);d['job']=runner.dto(j)
            options=json.loads(j['options']);d['units']=options['batch_units']
            child=conn.execute('SELECT state FROM grading_jobs WHERE id=?',(options.get('waiting_job'),)).fetchone()
            d['job']['waiting_for_child']=bool(child and child['state'] in ('queued','running'))
        else:d['units']=[]
        return d
    def view(bid):
        with db() as conn:d=document(conn,owned(conn,bid))
        for u in d['units']:
            if u.get('practice_id'):
                p=dto(u['practice_id']);d['results'].append(dict(row_id=u['row_id'],number=u['number'],practice_id=p['id'],projection=p['projection'],native=p['native'],outcome=u.get('outcome'),message=u.get('message'),validation_failure=p.get('validation_failure')))
            elif u.get('outcome'):
                d['results'].append(dict(row_id=u['row_id'],number=u['number'],practice_id=None,projection=dict(execution_state='not_requested',suggested_score_cents=None),native=dict(error=u.get('message','请核对本题材料')),outcome=u['outcome']))
        return d
    def idle(conn,b):
        if b['job_id'] and row(conn,'grading_jobs',b['job_id'])['state'] in ('queued','running','interrupted'):abort(409,description='本组正在后台处理，请完成或核查原任务后再修改')
    @app.post('/api/practice/batches')
    def create_batch():
        v=payload(('request_key',));key=v.get('request_key')
        if not isinstance(key,str) or not 1<=len(key)<=160:abort(400,description='请提供草稿请求编号')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            existing=conn.execute('SELECT id FROM practice_batches WHERE owner_id=? AND request_key=?',(g.teacher_id,key)).fetchone()
            bid=existing[0] if existing else conn.execute('INSERT INTO practice_batches(owner_id,request_key,draft_json,created_at) VALUES(?,?,?,?)',(g.teacher_id,key,canonical(dict(materials=dict(questions='',answers='',combined='',reference=''),rows=[],answers=[],kind='translation',points=5,source_mode='questions',teacher_prompt='',image_ids=[],images_verified=False)),stamp())).lastrowid
        return jsonify(view(bid)),201
    @app.get('/api/practice/batches')
    def list_batches():
        with db() as conn:items=[dict(r) for r in conn.execute('SELECT id,revision,created_at,job_id FROM practice_batches WHERE owner_id=? ORDER BY id DESC LIMIT 100',(g.teacher_id,))]
        return jsonify(batches=items,owner_id=g.teacher_id)
    @app.get('/api/practice/batches/<int:bid>')
    def get_batch(bid):return jsonify(view(bid))
    @app.put('/api/practice/batches/<int:bid>')
    @serialized
    def save_batch(bid):
        v=payload(('revision','materials','kind','points','source_mode','teacher_prompt','parse','row_id','answer_id','confirm','question','student_answer','slot_answers','image_ids','images_verified'))
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE');b=owned(conn,bid);idle(conn,b)
            if type(v.get('revision')) is not int or v['revision']!=b['revision']:abort(409,description='草稿已变化，请刷新核对')
            d=json.loads(b['draft_json'])
            before_materials=fingerprint(dict(materials=d['materials'],kind=d['kind'],points=d['points']))
            for key in ('materials','kind','points','source_mode','teacher_prompt','image_ids','images_verified'):
                if key in v:d[key]=v[key]
            if not isinstance(d['teacher_prompt'],str) or len(d['teacher_prompt'])>8000:abort(400,description='补充要求最多8000字')
            if d['source_mode'] not in ('questions','answers','combined'):abort(400,description='材料入口无效')
            if type(d['images_verified']) is not bool or not isinstance(d['image_ids'],list) or any(type(i) is not int for i in d['image_ids']):abort(400,description='图片核对信息无效')
            for iid in d['image_ids']:
                if not conn.execute("SELECT 1 FROM practice_question_imports WHERE id=? AND owner_id=? AND state='succeeded'",(iid,g.teacher_id)).fetchone():abort(404)
            try:
                validate_materials(d['materials'])
                if v.get('parse') is True:d.update(parse_materials(d['materials'],d['kind'],d['points'],d['source_mode']))
                elif fingerprint(dict(materials=d['materials'],kind=d['kind'],points=d['points']))!=before_materials:
                    for r in d['rows']:r['parse_required']=True
                if v.get('row_id'):
                    selected=next((r for r in d['rows'] if r['row_id']==v['row_id']),None)
                    if selected is None:abort(404)
                    if 'question' in v:
                        q=v['question']
                        if not isinstance(q,dict) or set(q)!=set(selected['question']):abort(400,description='题目字段无效')
                        if type(q['points']) not in (int,float) or not 0<q['points']<=1000 or not isinstance(q['key_points'],list) or len(q['key_points'])>40 or any(not isinstance(t,str) or not t.strip() or len(t)>500 for t in q['key_points']):abort(400,description='分值或内容要点无效')
                        if any(not isinstance(q[k],str) or len(q[k])>4000 for k in ('kind','source_text','reference','source_passage','template','requirements')):abort(400,description='题目材料最多4000字')
                        selected['question']=q
                        selected.pop('slot_answers',None)
                    if 'student_answer' in v:
                        if not isinstance(v['student_answer'],str) or len(v['student_answer'])>20000:abort(400,description='作答最多20000字')
                        selected['student_answer']=v['student_answer'];selected['answer_id']='manual_'+fingerprint(dict(row=selected['row_id'],text=v['student_answer']))[:16]
                        selected.pop('slot_answers',None)
                    if 'answer_id' in v:
                        a=next((a for a in d['answers'] if a['answer_id']==v['answer_id']),None)
                        if a is None:abort(400,description='请选择实际导入的学生作答')
                        if any(r['row_id']!=selected['row_id'] and r.get('answer_id')==a['answer_id'] for r in d['rows']):abort(409,description='该作答已对应其他题目，请先调整原对应')
                        selected.update(answer_id=a['answer_id'],student_answer=a['text'])
                        selected.pop('slot_answers',None)
                    if 'slot_answers' in v:
                        slots=v['slot_answers'];ids=SLOTS.findall(selected['question']['template'])
                        if not isinstance(slots,dict) or set(slots)!=set(ids) or any(not isinstance(t,str) or len(t)>4000 for t in slots.values()):abort(400,description='逐空答案须恰好对应模板空位ID')
                        selected['slot_answers']=slots
                    if v.get('confirm') is True:selected['ambiguous']=False
                for r in d['rows']:r['image_unverified']=bool(d['image_ids'] and not d['images_verified'])
                normalize_rows(d['rows'])
            except (ValueError,TypeError,KeyError) as e:abort(400,description=str(e))
            if len(canonical(d).encode())>1024*1024:abort(400,description='整组材料超过1MiB，请拆分导入')
            conn.execute('UPDATE practice_batches SET draft_json=?,revision=revision+1 WHERE id=?',(canonical(d),bid))
        return jsonify(view(bid))
    @app.post('/api/practice/batches/<int:bid>/grade')
    @serialized
    def grade_batch(bid):
        v=payload(('revision','request_key','row_ids'));key=v.get('request_key')
        if not isinstance(key,str) or not 1<=len(key)<=160:abort(400,description='评分请求编号无效')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE');b=owned(conn,bid)
            signature=fingerprint(v)
            saved=conn.execute("SELECT * FROM grading_jobs WHERE owner_id=? AND stage='practice_batch' AND json_extract(options,'$.batch_id')=? AND json_extract(options,'$.request_key')=?",(g.teacher_id,bid,key)).fetchone()
            if saved:
                if json.loads(saved['options'])['payload_hash']!=signature:abort(409,description='请求编号不能用于不同内容')
                return jsonify(job=runner.dto(saved)),202
            idle(conn,b);d=json.loads(b['draft_json']);ids=v.get('row_ids')
            if type(v.get('revision')) is not int or v['revision']!=b['revision']:abort(409,description='草稿已变化，请重新核对')
            if not isinstance(ids,list) or not ids or len(ids)>1000 or any(not isinstance(x,str) for x in ids) or len(set(ids))!=len(ids):abort(400,description='请选择要批改的题目')
            units=[dict(r,phase='new',outcome=None) for r in d['rows'] if r['row_id'] in ids]
            if len(units)!=len(ids) or any(not r['ready'] or row_issues(r) for r in units):abort(409,description='所选题目仍待核对或缺少评分资料')
            options=dict(batch_id=bid,batch_units=units,teacher_prompt=d['teacher_prompt'],request_key=key,payload_hash=signature)
            if len(canonical(options).encode())>1024*1024:abort(400,description='任务清单超过1MiB，请拆分')
            jid=conn.execute("INSERT INTO grading_jobs(owner_id,options,state,stage,message,photo_ids,grade_ids,total,created_at,updated_at) VALUES(?,?,'queued','practice_batch','整组已提交，等待批改','[]','[]',?,?,?)",(g.teacher_id,canonical(options),len(units),stamp(),stamp())).lastrowid
            conn.execute('UPDATE practice_batches SET job_id=? WHERE id=?',(jid,bid));job=runner.dto(row(conn,'grading_jobs',jid))
        runner.kick();return jsonify(job=job),202

    def wake():
        # Same durable queue: parent yields while its one child is being processed.
        with app.app_context(),db() as conn:
            for r in conn.execute("SELECT * FROM grading_jobs WHERE stage='practice_batch' AND state='interrupted'").fetchall():
                o=json.loads(r['options']);waiting=o.get('waiting_job')
                child=conn.execute('SELECT state FROM grading_jobs WHERE id=?',(waiting,)).fetchone() if waiting else None
                if child and child['state']=='interrupted':
                    conn.execute("UPDATE grading_jobs SET state='queued',message='恢复原任务，已派发请求不会自动重发',updated_at=? WHERE id=?",(stamp(),waiting));continue
                if not child or child['state'] not in ('queued','running'):
                    conn.execute("UPDATE grading_jobs SET state='queued',updated_at=? WHERE id=?",(stamp(),r['id']))
    def content_key(bid,u,prompt):return dict(u['question'],request_key='batch-unit-'+str(bid)+'-'+fingerprint(dict(question=u['question'],answer=u['student_answer'],slots=u.get('slot_answers'),prompt=prompt)))
    @app.post('/api/practice/batches/<int:bid>/rows/<string:rid>/detail')
    @serialized
    def detail(bid,rid):
        value=payload(('revision',))
        with db() as conn:
            b=owned(conn,bid);idle(conn,b);d=json.loads(b['draft_json'])
            if type(value.get('revision')) is not int or value['revision']!=b['revision']:abort(409,description='草稿已变化，请刷新')
            u=next((u for u in d['rows'] if u['row_id']==rid),None)
            if not u or row_issues(u):abort(409,description='请先完成本题对应及材料核对')
        p=call('/api/practice',content_key(bid,u,d['teacher_prompt']))
        root='/api/practice/'+str(p['id'])
        if p['transcript']!=u['student_answer'] or not p['transcript_verified']:p=call(root+'/text',dict(transcript=u['student_answer'],verified=True,revision=p['revision']))
        if d['teacher_prompt'] and not p['prompt_settings']['teacher_prompt']:p=call(root+'/prompt',dict(teacher_prompt=d['teacher_prompt'],revision=p['revision']))
        return jsonify(practice_id=p['id'])
    def step(worker,job):
        options=json.loads(job['options']);units=options['batch_units'];cursor=job['grade_cursor']
        def save(**kw):worker.save(job,options=canonical(options),**kw)
        if cursor>=len(units):
            save(state='done',completed=len(units),total=len(units),message='本组处理结束；请查看逐题建议及需复核项目。');return
        if options.get('waiting_job'):
            with db() as conn:child=conn.execute('SELECT state FROM grading_jobs WHERE id=?',(options['waiting_job'],)).fetchone()
            if child and child['state'] in ('queued','running'):
                save(state='interrupted',message='本题仍在后台处理，无需重复点击继续。');return
        u=units[cursor]
        def post(path,data):
            r=worker.post(path,data)
            if r.status_code>=400:raise ValueError((r.json or {}).get('error','本题尚未完成'))
            return r.json
        def wait(child,phase):
            options['waiting_job']=child['id'];u['phase']=phase
            save(state='interrupted',message='正在处理第 '+str(cursor+1)+' 题；关闭页面也会继续。')
        try:
            if u['phase']=='new':
                content=content_key(options['batch_id'],u,options['teacher_prompt'])
                p=post('/api/practice',content);u['practice_id']=p['id'];save()
                root='/api/practice/'+str(p['id'])
                if p['transcript'] and p['transcript']!=u['student_answer']:raise ValueError('本题详细作答已经改变，请重新核对整组，不会覆盖已有修改')
                if p['transcript']!=u['student_answer'] or not p['transcript_verified']:p=post(root+'/text',dict(transcript=u['student_answer'],verified=True,revision=p['revision']))
                if options['teacher_prompt'] and not p['prompt_settings']['teacher_prompt']:p=post(root+'/prompt',dict(teacher_prompt=options['teacher_prompt'],revision=p['revision']))
                u['phase']='prepare';save()
            p=dto(u['practice_id']);root='/api/practice/'+str(p['id'])
            if u['phase'] in ('prepare','standard'):
                standard=p['binding']['standard']
                legacy_quick=bool(standard and standard['definition'].get('source_metadata',{}).get('source_version')=='practice-translation-quick-v1')
                if p['projection'].get('review_status')=='confirmed' or p['native'].get('status')=='confirmed':
                    u.update(outcome='confirmed',message='教师成绩已确认，本轮不改写、不调用模型')
                elif (not standard or legacy_quick) and not p.get('natural_scoring') and not (u['question']['kind']=='essay' and not u['question'].get('source_passage')):
                    request=p['standard_request']
                    if not request:
                        wait(post(root+'/standard-requests',dict(request_key='batch-standard-'+str(p['id']),revision=p['revision']))['job'],'standard');return
                    if request['state']=='succeeded' and not request['stale']:
                        p=post(root+'/accept-standard',dict(request_id=request['id'],revision=p['revision'],acknowledged=True,authorization_mode='automatic_trial'))
                    elif request['state'] in ('pending','requesting'):
                        child=request['job']
                        if child['state'] in ('queued','running'):wait(child,'standard');return
                        u.update(outcome='needs_review',message='本题细则准备尚未完成，原任务保留；不会自动重发')
                    else:u.update(outcome='needs_review',message='本题细则准备未取得有效结果，请核查已保存记录；不会自动重发')
                if not u['outcome']:
                    if u['question']['kind']=='summary_cloze':
                        definition=p['binding']['standard']['definition']
                        if set(u.get('slot_answers',{}))!={s['slot_id'] for s in definition['policy']['slots']}:raise ValueError('生成细则的空位与已核对答案不一致，请详细复核')
                        p=post(root+'/text',dict(transcript=u['student_answer'],verified=True,revision=p['revision'],slot_answers=u['slot_answers']))
                    wait(post(root+'/grade',dict(request_key='batch-grade-'+str(p['id'])+'-'+fingerprint(p['binding']['standard'])[:12],mode='missing',standard_mode='direct' if p.get('natural_scoring') and not standard else 'generated'))['job'],'grading');return
            elif u['phase']=='grading':
                projection=p['projection'];u['outcome']='succeeded' if projection['suggested_score_cents'] is not None else projection['execution_state'] if projection['execution_state'] in ('failed','unknown') else 'needs_review'
        except ValueError as e:u.update(outcome='needs_review',message=str(e))
        options.pop('waiting_job',None)
        save(state='queued',completed=cursor+1,grade_cursor=cursor+1,total=len(units),message='已处理 '+str(cursor+1)+'/'+str(len(units))+' 题，教师成绩未确认。')
    app.extensions.update(practice_batch_step=step,practice_batch_wake=wake)
    wake()
