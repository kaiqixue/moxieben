"""Teacher-owned immutable published standards. Call migrations only for an approved database."""
from copy import deepcopy
import json
import math
import hashlib
import re
from urllib.parse import urlsplit
from uuid import uuid4

from flask import abort,g,jsonify,request
from scoring_contract import points_to_cents,cents_to_points
from scoring_snapshot import canonical

KINDS=('translation','summary_cloze','summary','essay')
TYPES=('teacher_custom','regional_exam','classroom')
ID=re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,79}\Z')
FIELDS={'standard_type','question_type','total_score_cents','dimensions','score_bands','source_metadata','policy'}


def integer(value,maximum=100000):
    if type(value) is not int or not 0<=value<=maximum:
        raise ValueError('分值必须是范围内的百分之一分整数')
    return value


def validate(value):
    if not isinstance(value,dict) or set(value)!=FIELDS:
        raise ValueError('评分标准字段无效')
    try:canonical(value)
    except (ValueError,TypeError):raise ValueError('标准必须是有限JSON数据') from None
    value=deepcopy(value)
    if value['standard_type'] not in TYPES or value['question_type'] not in KINDS:
        raise ValueError('标准类型或题型无效')
    total=integer(value['total_score_cents'])
    if not total:
        raise ValueError('满分必须大于零')
    dimensions=value['dimensions']
    if (not isinstance(dimensions,dict) or not 1<=len(dimensions)<=12
            or any(not isinstance(k,str) or not ID.fullmatch(k) for k in dimensions)):
        raise ValueError('评分维度无效')
    if sum(integer(v,total) for v in dimensions.values())!=total:
        raise ValueError('维度合计与满分不一致')
    bands=value['score_bands']
    if not isinstance(bands,dict) or set(bands)!=set(dimensions):
        raise ValueError('每个维度都须有教师评分档位')
    for dimension,maximum in dimensions.items():
        entries=bands[dimension]
        if not isinstance(entries,list) or not entries or len(entries)>30:
            raise ValueError('档位无效')
        seen=set();end=-1
        for band in sorted(entries,key=lambda b:b.get('min_score_cents',-1) if isinstance(b,dict) else -1):
            if not isinstance(band,dict) or set(band)!={'id','min_score_cents','max_score_cents','description'}:
                raise ValueError('档位字段无效')
            if not isinstance(band['id'],str) or not ID.fullmatch(band['id']) or band['id'] in seen:
                raise ValueError('档位ID无效或重复')
            seen.add(band['id'])
            low,high=integer(band['min_score_cents'],maximum),integer(band['max_score_cents'],maximum)
            if low!=end+1 or high<low or not isinstance(band['description'],str) or not band['description'].strip():
                raise ValueError('档位须无重叠、无空缺地覆盖维度分值')
            end=high
        if end!=maximum:
            raise ValueError('档位未覆盖满分')
    source=value['source_metadata']
    if not isinstance(source,dict) or set(source)-{'region','year','exam_session','issuer','file_url','source_version','scope','notes'}:
        raise ValueError('来源字段无效')
    if value['standard_type']=='regional_exam':
        if (type(source.get('year')) is not int or not 2000<=source['year']<=2100
                or any(not isinstance(source.get(k),str) or not source[k].strip()
                       for k in ('region','exam_session','issuer','file_url','source_version','scope'))):
            raise ValueError('地区考试标准须有地区、年份、场次、机构、正式文件及版本')
        url=urlsplit(source['file_url'])
        if url.scheme!='https' or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError('正式来源链接须为无凭据的HTTPS地址')
    policy=value['policy']
    if not isinstance(policy,dict) or set(policy)-{
            'requirements','special_cases','criteria','source_text','template','slots','task_prompt',
            'word_min','word_max','word_penalty_cents','copying_limit','copying_penalty_cents','subcriteria',
            'word_count_penalty_enabled','essay_prompt_template','shanghai_essay_caps','summary_word_policy','summary_prompt_template',
            'points_rules','translation_evidence_first'}:
        raise ValueError('评分规则字段无效')
    if 'points_rules' in policy:
        import translation_points
        if value['question_type']!='translation':
            raise ValueError('逐点评分只用于中译英')
        question=dict(scoring_mode='translation',source_text=policy['source_text'],points=cents_to_points(total))
        if translation_points.definition(question,policy['points_rules'],validate=False,version=source.get('source_version'))!=value:
            raise ValueError('评分档位与教师确认的细则不符')
    if 'translation_evidence_first' in policy and (value['question_type']!='translation' or policy['translation_evidence_first'] is not True):
        raise ValueError('扣分证据优先仅适用于中译英')
    if 'shanghai_essay_caps' in policy and (policy['shanghai_essay_caps'] is not True or
            value['question_type']!='essay' or dimensions!=dict(content=1000,language=1000,organization=500)
            or (policy.get('word_min'),policy.get('word_max'))!=(120,150)):
        raise ValueError('上海作文限分仅适用于120–150词、10+10+5分的作文')
    if not isinstance(policy.get('requirements',''),str) or len(policy.get('requirements',''))>10000:
        raise ValueError('评分要求无效')
    if not isinstance(policy.get('task_prompt',''),str) or len(policy.get('task_prompt',''))>4000:raise ValueError('写作题目无效')
    if 'word_count_penalty_enabled' in policy and (value['question_type'] not in ('essay','summary') or type(policy['word_count_penalty_enabled']) is not bool):raise ValueError('字数处罚开关无效')
    if 'essay_prompt_template' in policy:
        template=policy['essay_prompt_template']
        if (value['question_type']!='essay' or not isinstance(template,dict) or set(template)!={'revision','text','sha256'}
            or not isinstance(template['revision'],str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',template['revision'])
            or not isinstance(template['text'],str) or not 1<=len(template['text'])<=40000
            or template['sha256']!=hashlib.sha256(template['text'].encode()).hexdigest()):raise ValueError('作文提示词冻结信息无效')
    if 'summary_prompt_template' in policy:
        template=policy['summary_prompt_template']
        if (value['question_type']!='summary' or not isinstance(template,dict) or set(template)!={'revision','text','sha256'}
            or not isinstance(template['revision'],str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',template['revision'])
            or not isinstance(template['text'],str) or not 1<=len(template['text'])<=40000
            or template['sha256']!=hashlib.sha256(template['text'].encode()).hexdigest()):raise ValueError('概要提示词冻结信息无效')
    if 'summary_word_policy' in policy:
        swp=policy['summary_word_policy']
        if (value['question_type']!='summary' or not isinstance(swp,dict)
            or set(swp)-{'mode','label','word_max','near_over','near_penalty_cents','far_penalty_cents'}
            or swp.get('mode') not in ('lenient','standard','strict')
            or not isinstance(swp.get('label',''),str)):
            raise ValueError('概要字数策略无效')
        integer(swp.get('word_max'),2000)
        integer(swp.get('near_over'),2000)
        integer(swp.get('near_penalty_cents'),total)
        integer(swp.get('far_penalty_cents'),total)
    for field in ('word_min','word_max','word_penalty_cents','copying_penalty_cents'):
        if policy.get(field) is not None:
            integer(policy[field])
    if policy.get('word_min') and policy.get('word_max') and policy['word_min']>policy['word_max']:
        raise ValueError('字数范围无效')
    if (policy.get('copying_limit') is not None and (
            type(policy['copying_limit']) not in (int,float) or not math.isfinite(policy['copying_limit'])
            or not 0<=policy['copying_limit']<=1)):
        raise ValueError('照抄比例须在0和1之间')
    if not isinstance(policy.get('special_cases',[]),list) or any(not isinstance(t,str) for t in policy.get('special_cases',[])):
        raise ValueError('特殊情况须逐条说明')
    if policy.get('copying_penalty_cents') and (value['question_type']!='summary' or 'expression' not in dimensions
            or policy.get('copying_limit') is None or policy['copying_penalty_cents']>dimensions['expression']):
        raise ValueError('照抄扣分仅用于已明确比例和表达维度的概要标准')
    if policy.get('word_penalty_cents') and ('language' not in dimensions or policy['word_penalty_cents']>dimensions['language']
            or policy.get('word_min') is None and policy.get('word_max') is None):
        raise ValueError('字数扣分须配置语言维度及字数范围')
    if value['question_type']=='translation':
        from translation_grading import validate_rubric,DIMENSIONS
        if set(dimensions)!=set(DIMENSIONS):
            raise ValueError('翻译使用原四个评分维度')
        rubric=validate_rubric(dict(criteria=policy.get('criteria')),cents_to_points(total))
        if any(sum(c['max_points_cents'] for c in rubric['criteria'] if c['dimension']==d)!=budget
               for d,budget in dimensions.items()):
            raise ValueError('翻译细则与维度预算不一致')
        policy['criteria']=rubric['criteria']
        source_text=policy.get('source_text','')
        if not isinstance(source_text,str) or not source_text:
            raise ValueError('翻译细则须保留中文原文')
        for item in rubric['criteria']:
            span=item.get('source_span')
            if span and (source_text[span['start']:span['end']]!=span['text'] or span['start']==span['end']):
                raise ValueError('语义单元来源锚点无效')
    if value['question_type']=='summary_cloze':
        slots=policy.get('slots')
        template=policy.get('template')
        if not isinstance(template,str) or not isinstance(slots,list) or not 1<=len(slots)<=100:
            raise ValueError('概要填空须逐空配置模板和评分规则')
        ids=set();previous=-1
        for position,slot in enumerate(slots):
            required={'slot_id','position','start','end','expected_answer','acceptable_answers',
                      'total_score_cents','content_cents','language_cents','partial_content_cents','partial_language_cents'}
            if not isinstance(slot,dict) or set(slot)!=required:
                raise ValueError('空位字段无效')
            sid=slot['slot_id']
            if not isinstance(sid,str) or not ID.fullmatch(sid) or sid in ids or type(slot['position']) is not int or slot['position']!=position:
                raise ValueError('空位ID或顺序无效')
            ids.add(sid)
            start,end=integer(slot['start'],len(template)),integer(slot['end'],len(template))
            if start<previous or start>=end or template[start:end]!='{{'+sid+'}}':
                raise ValueError('空位模板锚点重叠或不匹配')
            previous=end
            maximum=integer(slot['total_score_cents'])
            if not maximum or integer(slot['content_cents'])+integer(slot['language_cents'])!=maximum:
                raise ValueError('单空预算不一致')
            integer(slot['partial_content_cents'],slot['content_cents'])
            integer(slot['partial_language_cents'],slot['language_cents'])
            if not isinstance(slot['expected_answer'],str) or not slot['expected_answer'].strip():
                raise ValueError('单空须有参考答案')
            if not isinstance(slot['acceptable_answers'],list) or any(not isinstance(a,str) or not a.strip() for a in slot['acceptable_answers']):
                raise ValueError('可接受答案无效')
        markers=re.findall(r'\{\{([A-Za-z][A-Za-z0-9_-]*)\}\}',template)
        if set(markers)!=ids or len(markers)!=len(ids):
            raise ValueError('模板空位缺失或重复')
        if sum(s['total_score_cents'] for s in slots)!=total:
            raise ValueError('各空合计与题目满分不一致')
        if dimensions!={d:sum(s[d+'_cents'] for s in slots) for d in ('content','language')}:
            raise ValueError('逐空内容语言预算与维度不一致')
    return value


def audit_translation_rubric(value):
    try:
        definition=validate(value)
        if definition['question_type']!='translation':
            raise ValueError('需要翻译标准')
    except (TypeError, ValueError, KeyError) as exc:
        return dict(errors=[str(exc)],warnings=[])
    return _audit_validated_translation(definition)


def _audit_validated_translation(definition):
    from translation_grading import audit_translation_rubric as audit, placeholder
    policy=definition['policy']
    result=audit(dict(criteria=policy['criteria']),policy['source_text'],cents_to_points(definition['total_score_cents']))
    for dimension,bands in definition['score_bands'].items():
        if any(placeholder(b['description']) for b in bands):
            result['errors'].append(f'{dimension} 发布前请替换占位档位并审核具体表现描述')
    return result


def validate_for_publish(value):
    """Publishing quality only; legacy versions and incomplete drafts remain readable."""
    value=validate(value)
    if value['question_type']=='translation':
        audit=_audit_validated_translation(value)
        if audit['errors']:
            raise ValueError('；'.join(audit['errors']))
        return value
    for entries in value['score_bands'].values():
        for band in entries:
            if any(t in band['description'] for t in ('请教师填写','待教师审核','待补充','占位')):
                raise ValueError('发布前请替换占位档位并审核具体表现描述')
    return value


def draft_for_question(question):
    kind='translation' if question.get('scoring_mode')=='translation' else question['kind']
    total=points_to_cents(question['points'])
    if kind=='translation':
        dims=dict(semantic=total,completeness=0,grammar=0,expression=0)
    elif kind=='essay':
        dims=dict(content=total*40//100,language=total*40//100)
        dims['organization']=total-sum(dims.values())
    elif kind=='summary':
        dims=dict(content=total*40//100,expression=total*20//100,language=total*30//100)
        dims['organization']=total-sum(dims.values())
    else:
        dims=dict(content=total//2,language=total-total//2)
    policy=dict(requirements='',special_cases=[])
    if kind=='translation':
        text=question.get('source_text','')
        policy.update(source_text=text,criteria=[dict(id='meaning',dimension='semantic',description='教师核对完整语义',
            source_span=dict(start=0,end=len(text),text=text),max_points_cents=total,
            allowed_levels=dict(full=total,none=0))])
    if kind=='summary_cloze':
        policy.update(template=question.get('context',''),slots=[])
    return dict(standard_type='classroom',question_type=kind,total_score_cents=total,
        dimensions=dims,score_bands={k:[dict(id='teacher_range',min_score_cents=0,max_score_cents=v,
        description='课堂练习草稿，请教师填写并审核具体档位')] for k,v in dims.items()},
        source_metadata={},policy=policy)


def migrate(conn):
    """Caller owns the transaction. Additive and safe to roll back before commit."""
    conn.execute("""CREATE TABLE IF NOT EXISTS classroom_calls(
        task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
        kind TEXT NOT NULL, unit TEXT NOT NULL, signature TEXT NOT NULL, started_at TEXT NOT NULL,
        raw TEXT, usage TEXT, PRIMARY KEY(task_id,kind,unit))""")
    conn.execute("""CREATE TABLE IF NOT EXISTS teacher_translations(
        owner INTEGER NOT NULL, source TEXT NOT NULL, keyword TEXT NOT NULL,
        answer TEXT NOT NULL, basis TEXT NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY(owner,source,keyword,answer))""")
    for table,columns in {
        'questions':(('scoring_standard_id','TEXT'),('scoring_standard_version','INTEGER'),
                     ('scoring_standard_revision','INTEGER NOT NULL DEFAULT 0')),
        'reviews':(('score_v2_input',"TEXT NOT NULL DEFAULT '{}'"),),
    }.items():
        existing={r[1] for r in conn.execute('PRAGMA table_info('+table+')')}
        for name,definition in columns:
            if name not in existing:
                conn.execute('ALTER TABLE '+table+' ADD COLUMN '+name+' '+definition)
    conn.execute("""CREATE TABLE IF NOT EXISTS scoring_standards(
      scoring_standard_id TEXT NOT NULL,version INTEGER NOT NULL,owner_teacher_id INTEGER NOT NULL,
      standard_type TEXT NOT NULL,question_type TEXT NOT NULL,total_score_cents INTEGER NOT NULL,
      definition_json TEXT NOT NULL CHECK(json_valid(definition_json)),
      status TEXT NOT NULL CHECK(status IN ('draft','pending_review','published','archived')),
      revision INTEGER NOT NULL DEFAULT 0,reviewed_by INTEGER,review_note TEXT,
      created_at TEXT NOT NULL,published_at TEXT,PRIMARY KEY(scoring_standard_id,version))""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS scoring_standard_immutable BEFORE UPDATE ON scoring_standards
      WHEN NEW.scoring_standard_id!=OLD.scoring_standard_id OR NEW.version!=OLD.version
      OR NEW.owner_teacher_id!=OLD.owner_teacher_id
      OR (OLD.status IN ('published','archived') AND (
          NEW.definition_json!=OLD.definition_json OR NEW.reviewed_by IS NOT OLD.reviewed_by
          OR NEW.published_at IS NOT OLD.published_at OR NEW.review_note IS NOT OLD.review_note
          OR NEW.created_at!=OLD.created_at OR NEW.standard_type!=OLD.standard_type
          OR NEW.question_type!=OLD.question_type OR NEW.total_score_cents!=OLD.total_score_cents
          OR NEW.status NOT IN ('published','archived') OR (OLD.status='archived' AND NEW.status!='archived')))
      BEGIN SELECT RAISE(ABORT,'published standard is immutable');END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS scoring_standard_no_delete BEFORE DELETE ON scoring_standards
      WHEN OLD.status IN ('published','archived')
      BEGIN SELECT RAISE(ABORT,'published standard history cannot be deleted');END""")
    conn.execute('CREATE INDEX IF NOT EXISTS scoring_standards_owner ON scoring_standards(owner_teacher_id,question_type,status)')


def dto(record):
    return {key:record[key] for key in ('scoring_standard_id','version','owner_teacher_id','standard_type',
        'question_type','total_score_cents','status','revision','reviewed_by','review_note','created_at','published_at')} | {
        'definition':json.loads(record['definition_json'])}


def load(conn,sid,version,owner):
    if not isinstance(sid,str) or type(version) is not int or version<1:
        abort(400,description='标准ID或版本格式无效')
    record=conn.execute('SELECT * FROM scoring_standards WHERE scoring_standard_id=? AND version=? AND owner_teacher_id=?',
                        (sid,version,owner)).fetchone()
    if record is None:
        abort(404,description='没有找到评分标准')
    return dto(record)


def classroom_call(db,stamp,task_id,kind,unit,signature,send):
    # Reserve the request before network I/O. A missing receipt never implies a free retry.
    key=(task_id,kind,unit)
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        saved=conn.execute('SELECT signature,raw,usage FROM classroom_calls WHERE task_id=? AND kind=? AND unit=?',key).fetchone()
        if saved:
            if saved[0]!=signature or saved[1] is None:
                raise ValueError('已有请求，参数变化或扣费状态未知，已暂停重发')
            return saved[1],json.loads(saved[2])
        reserve_call(conn,stamp,key,signature)
    usage={}
    try:
        raw=send(usage)
        if not isinstance(raw,str):raise ValueError()
    except Exception:
        raise ValueError('请求状态未知，已暂停该项，未自动重试') from None
    with db() as conn:
        conn.execute('UPDATE classroom_calls SET raw=?,usage=? WHERE task_id=? AND kind=? AND unit=?',
                     (raw,canonical(usage),*key))
    return raw,usage


def reserve_call(conn,stamp,key,signature):
    import os
    if str(key[0])==os.getenv('TRANSLATION_ACCEPTANCE_TASK'):
        limit={'rubric':3,'photo':23,'score':72}[key[1]]
        count=conn.execute('SELECT count(*) FROM classroom_calls WHERE task_id=? AND kind=?',key[:2]).fetchone()[0]
        if count>=limit:raise ValueError('本类调用已达验收预算上限')
    if not conn.execute('INSERT OR IGNORE INTO classroom_calls(task_id,kind,unit,signature,started_at) VALUES(?,?,?,?,?)',
                        (*key,signature,stamp())).rowcount:
        raise ValueError('已登记该项，禁止重复请求')


def register(app,db,row,stamp):
    before=set(app.view_functions)
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        migrate(conn)

    def owner():
        identity=getattr(g,'teacher_id',None)
        if type(identity) is not int or identity<1:
            abort(403,description='标准操作需要教师身份')
        return identity

    def body(allowed):
        value=request.get_json(silent=True)
        if not isinstance(value,dict) or set(value)-set(allowed):
            abort(400,description='标准操作格式无效')
        return value

    def checked(value):
        try:return validate(value)
        except (ValueError,TypeError,KeyError) as error:
            abort(400,description=str(error) if isinstance(error,ValueError) else '评分标准结构无效')

    @app.get('/api/scoring-standards')
    def scoring_standards_list():
        with db() as conn:
            return jsonify(standards=[dto(r) for r in conn.execute(
                'SELECT * FROM scoring_standards WHERE owner_teacher_id=? ORDER BY created_at DESC,version DESC',(owner(),))])

    @app.post('/api/scoring-standards')
    def scoring_standards_create():
        value=body(('definition',))
        definition=checked(value.get('definition'))
        sid='std_'+uuid4().hex
        with db() as conn:
            conn.execute("""INSERT INTO scoring_standards(scoring_standard_id,version,owner_teacher_id,
             standard_type,question_type,total_score_cents,definition_json,status,created_at)
             VALUES(?,1,?,?,?,?,?,'draft',?)""",(sid,owner(),definition['standard_type'],definition['question_type'],
                definition['total_score_cents'],canonical(definition),stamp()))
            return jsonify(standard=load(conn,sid,1,owner())),201

    @app.get('/api/scoring-standards/<sid>/<int:version>')
    def scoring_standards_get(sid,version):
        with db() as conn:return jsonify(standard=load(conn,sid,version,owner()))

    @app.post('/api/scoring-standards/<sid>/<int:version>/draft')
    def scoring_standards_edit(sid,version):
        value=body(('expected_revision','definition'))
        definition=checked(value.get('definition'))
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            record=load(conn,sid,version,owner())
            if record['status']!='draft' or value.get('expected_revision')!=record['revision']:
                abort(409,description='草稿已改变或已提交审核，请新建版本')
            conn.execute("""UPDATE scoring_standards SET definition_json=?,standard_type=?,question_type=?,
               total_score_cents=?,revision=revision+1 WHERE scoring_standard_id=? AND version=?""",
               (canonical(definition),definition['standard_type'],definition['question_type'],
                definition['total_score_cents'],sid,version))
            return jsonify(standard=load(conn,sid,version,owner()))

    @app.post('/api/scoring-standards/<sid>/<int:version>/versions')
    def scoring_standards_version(sid,version):
        body(())
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            old=load(conn,sid,version,owner())
            latest=conn.execute('SELECT MAX(version) FROM scoring_standards WHERE scoring_standard_id=?',(sid,)).fetchone()[0]
            if latest!=version:abort(409,description='请从最新版本新建草稿')
            conn.execute("""INSERT INTO scoring_standards(scoring_standard_id,version,owner_teacher_id,
             standard_type,question_type,total_score_cents,definition_json,status,created_at)
             VALUES(?,?,?,?,?,?,?,'draft',?)""",(sid,version+1,owner(),old['standard_type'],old['question_type'],
                old['total_score_cents'],canonical(old['definition']),stamp()))
            return jsonify(standard=load(conn,sid,version+1,owner())),201

    @app.post('/api/scoring-standards/<sid>/<int:version>/<action>')
    def scoring_standards_transition(sid,version,action):
        value=body(('expected_revision','review_note','acknowledged'))
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            record=load(conn,sid,version,owner())
            target={'review':('draft','pending_review'),'publish':('pending_review','published'),
                    'archive':('published','archived')}.get(action)
            if not target:abort(404)
            if record['status']!=target[0] or value.get('expected_revision')!=record['revision']:
                abort(409,description='标准状态或版本已经改变')
            checked(record['definition'])
            if action=='publish':
                try:validate_for_publish(record['definition'])
                except ValueError as error:abort(400,description=str(error))
            note=value.get('review_note','')
            if action=='publish' and (value.get('acknowledged') is not True or not isinstance(note,str) or not note.strip()):
                abort(400,description='发布前须明确审核并填写审核记录')
            conn.execute("""UPDATE scoring_standards SET status=?,revision=revision+1,
              reviewed_by=CASE WHEN ?='published' THEN ? ELSE reviewed_by END,
              review_note=CASE WHEN ?='published' THEN ? ELSE review_note END,
              published_at=CASE WHEN ?='published' THEN ? ELSE published_at END
              WHERE scoring_standard_id=? AND version=?""",
              (target[1],target[1],owner(),target[1],note,target[1],stamp(),sid,version))
            result=dict(standard=load(conn,sid,version,owner()))
            if record['question_type']=='translation' and action in ('review','publish'):
                result['audit']=audit_translation_rubric(record['definition'])
            return jsonify(result)

    def translation_question(conn,qid):
        q=dict(row(conn,'questions',qid))
        row(conn,'tasks',q['task_id'])
        if q.get('scoring_mode')!='translation':abort(400,description='仅限中译英')
        return q

    @app.post('/api/questions/<int:qid>/points-draft')
    def points_draft(qid):
        import settings,translation_points
        from scoring_snapshot import fingerprint
        data=body(('rules','expected_revision','confirm_send'))
        if data.get('confirm_send') is not True:abort(400,description='请先确认发送题目')
        with db() as conn:
            q=translation_question(conn,qid)
            if q['scoring_standard_revision']!=data.get('expected_revision'):abort(409,description='请刷新评分版本')
        rules=data.get('rules')
        import translation_grading as tr
        try:
            total=tr.points_to_cents(q['points'])
            if (not isinstance(rules,dict) or len(canonical(rules))>8000 or rules['mode'] not in ('practice','exam')
                or not isinstance(rules['keyword'],str) or not isinstance(rules['instructions'],str)
                or not isinstance(data.get('expected_revision'),int)):raise ValueError()
            step=tr._integer(rules['step'],1,total)
            if any(tr._integer(rules[k],0,total)%step for k in ('reverse','isolated','reserve','penalty')):raise ValueError()
            if not rules['penalty'] or not rules['reserve'] or rules['reserve']%rules['penalty'] or total%step or total-rules['reserve']<step*(3 if rules['keyword'] else 1):raise ValueError()
        except (ValueError,TypeError,KeyError):
            abort(400,description='请核对预算、步长和指定词部分分后再起草')
        config=settings.read_ai_review(db)
        if not all(config.get(k) for k in ('api_key','model','base_url')):abort(409,description='请先配置评分模型')
        prompt=translation_points.draft_prompt(q,rules)
        def send(usage):
            return settings._chat(config,None,prompt,timeout=60,response_metadata=usage,scoring=True).replace(config['api_key'],'[REDACTED]')
        try:
            with db() as conn:
                saved=conn.execute("SELECT raw,usage FROM classroom_calls WHERE task_id=? AND kind='rubric' AND unit=?",
                    (q['task_id'],str(qid))).fetchone()
            if saved:
                if not saved[0]:abort(409,description='原请求状态未知，已暂停重发')
                raw,usage=saved[0],json.loads(saved[1])
            else:
                raw,usage=classroom_call(db,stamp,q['task_id'],'rubric',str(qid),fingerprint(prompt),send)
            preview=translation_points.draft_preview(raw,q,rules)
        except (KeyError,TypeError,ValueError) as error:
            abort(409,description=str(error) if isinstance(error,ValueError) else '草稿结构异常，请手动填写')
        return jsonify(**preview,usage=usage,reused=bool(saved))

    @app.route('/api/questions/<int:qid>/personal-translations',methods=['GET','POST'])
    def personal_translations(qid):
        with db() as conn:
            q=translation_question(conn,qid)
            if request.method=='POST':
                data=body(('answer','basis','keyword'))
                if any(not isinstance(data.get(k),str) or len(data[k])>limit for k,limit in [('answer',4000),('basis',2000),('keyword',100)]):
                    abort(400,description='请核对译文、适用条件和指定词')
                answer,basis=data['answer'].strip(),data['basis'].strip()
                if not answer or not basis:abort(400,description='请填写译文及适用依据')
                keyword=data['keyword']
                conn.execute('INSERT OR IGNORE INTO teacher_translations VALUES(?,?,?,?,?,?)',
                    (owner(),q['source_text'],keyword.strip().casefold(),answer,basis,stamp()))
            else:keyword=request.args.get('keyword','')
            return jsonify(items=[dict(r) for r in conn.execute(
                'SELECT answer,basis FROM teacher_translations WHERE owner=? AND source=? AND keyword=? ORDER BY created_at DESC LIMIT 30',
                (owner(),q['source_text'],keyword.strip().casefold()))])

    @app.get('/api/questions/<int:qid>/scoring-standard')
    def question_scoring_standard(qid):
        with db() as conn:
            q=row(conn,'questions',qid)
            row(conn,'tasks',q['task_id'])
            standard=load(conn,q['scoring_standard_id'],q['scoring_standard_version'],owner()) if q.get('scoring_standard_id') else None
            return jsonify(standard=standard,requirements=q.get('translation_requirements',''),binding_revision=q.get('scoring_standard_revision',0),draft=draft_for_question(q),
                template_revision=__import__('scoring_snapshot').fingerprint(standard['definition']['policy']['template']) if standard and standard['question_type']=='summary_cloze' else None)

    @app.post('/api/questions/<int:qid>/scoring-standard')
    def question_bind_scoring_standard(qid):
        value=body(('scoring_standard_id','version','expected_revision'))
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            q=row(conn,'questions',qid)
            row(conn,'tasks',q['task_id'])
            if type(value.get('expected_revision')) is not int or value.get('expected_revision')!=q.get('scoring_standard_revision',0):
                abort(409,description='题目标准绑定已经改变')
            standard=load(conn,value.get('scoring_standard_id'),value.get('version'),owner())
            kind='translation' if q.get('scoring_mode')=='translation' else q['kind']
            if (standard['status']!='published' or not standard['reviewed_by']
                or standard['question_type']!=kind or standard['total_score_cents']!=points_to_cents(q['points'])):
                abort(409,description='请选择当前教师审核发布、题型和满分相符的标准')
            if kind=='translation' and standard['definition']['policy']['source_text']!=q.get('source_text'):
                abort(409,description='中文原题与标准不同，请审核新版本')
            if kind=='summary_cloze' and standard['definition']['policy']['template']!=q['context']:
                abort(409,description='模板已改变，请审核新标准版本后绑定')
            if q.get('scoring_standard_id')==standard['scoring_standard_id'] and q.get('scoring_standard_version')==standard['version']:
                return jsonify(standard=standard,binding_revision=q.get('scoring_standard_revision',0))
            if kind=='translation':
                app.extensions['translation_publish_standard'](conn,q,standard)
            conn.execute("""UPDATE questions SET scoring_standard_id=?,scoring_standard_version=?,
              scoring_standard_revision=scoring_standard_revision+1 WHERE id=?""",
              (standard['scoring_standard_id'],standard['version'],qid))
            return jsonify(standard=standard,binding_revision=q.get('scoring_standard_revision',0)+1)

    @app.post('/api/questions/<int:qid>/scoring-standard/classroom')
    def question_bind_classroom_standard(qid):
        """One-click publish & bind the latest classroom trial rubric (essay v3 / Shanghai summary A-F / translation v2)."""
        import practice_direct
        value=body(('instructions','word_policy','expected_revision','points_rules','fusion'))
        if type(value.get('fusion',False)) is not bool:
            abort(400,description='请核对融合评分选项')
        instructions=value.get('instructions','')
        word_policy=value.get('word_policy','')
        if not isinstance(instructions,str) or len(instructions)>4000:
            abort(400,description='补充要求须在4000字以内')
        if word_policy not in ('','lenient','standard','strict'):
            abort(400,description='概要超词策略无效')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            q=dict(row(conn,'questions',qid))
            row(conn,'tasks',q['task_id'])
            if 'expected_revision' in value and (type(value['expected_revision']) is not int or value['expected_revision']!=q.get('scoring_standard_revision',0)):
                abort(409,description='题目标准绑定已经改变，请刷新')
            kind='translation' if q.get('scoring_mode')=='translation' else q['kind']
            if kind not in ('essay','summary','translation'):
                abort(400,description='一键课堂新版标准仅适用于作文、概要写作与中译英')
            if kind=='translation' and 'points_rules' not in value:
                abort(409,description='中译英请逐题确认评分细则，不能自动套用旧标准')
            eff=instructions.strip()
            if kind=='summary' and word_policy:
                policy_labels=dict(
                    lenient='宽松练习（超词仅提醒，不扣分）',
                    standard='常规模拟（超1–5词扣0.5分，超6词及以上扣1分）',
                    strict='严苛考场（超1–10词扣1分，超11词及以上扣2分）',
                )
                eff='\n'.join(part for part in (policy_labels[word_policy],eff) if part)
            try:
                if 'points_rules' in value:
                    import translation_points
                    if 'expected_revision' not in value:abort(400,description='请先刷新评分版本')
                    version=translation_points.VERSION if value.get('fusion') else translation_points.V2
                    definition=translation_points.definition(q,value['points_rules'],version=version)
                else:
                    definition=practice_direct.definition(q,eff)
            except (ValueError,TypeError,KeyError) as error:
                abort(400,description=str(error))
            sid='std_'+uuid4().hex
            ver_tag=definition.get('source_metadata',{}).get('source_version','classroom')
            note=f'教师在作业管理中一键启用课堂新版标准（{ver_tag}），仅生成 AI 建议，不写入正式成绩。'
            now_ts=stamp()
            conn.execute("""INSERT INTO scoring_standards(scoring_standard_id,version,owner_teacher_id,
              standard_type,question_type,total_score_cents,definition_json,status,revision,reviewed_by,review_note,created_at,published_at)
              VALUES(?,1,?,?,?,?,?,'published',2,?,?,?,?)""",
              (sid,owner(),definition['standard_type'],definition['question_type'],
               definition['total_score_cents'],canonical(definition),owner(),note,now_ts,now_ts))
            standard=load(conn,sid,1,owner())
            if kind=='translation' and 'translation_publish_standard' in app.extensions:
                app.extensions['translation_publish_standard'](conn,q,standard)
            conn.execute("""UPDATE questions SET scoring_standard_id=?,scoring_standard_version=?,
              scoring_standard_revision=scoring_standard_revision+1 WHERE id=?""",(sid,1,qid))
            recalculated=app.extensions['translation_reweight'](conn,qid) if 'points_rules' in value else 0
            return jsonify(standard=standard,recalculated=recalculated,binding_revision=q.get('scoring_standard_revision',0)+1)


    app.extensions['scoring_endpoints']=set(app.view_functions)-before
