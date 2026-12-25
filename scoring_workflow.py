"""Versioned scoring stage inside the existing GradingJobs queue.

The attempt ledger owns request snapshots and receipts. AI scoring facts remain in
translation_ai_runs / review_events; teacher grades remain in reviews.
"""
from copy import deepcopy
from contextlib import nullcontext
import usage_quota
import json
import os
from uuid import uuid4

from flask import abort,g,jsonify,request
from scoring_snapshot import build,canonical,fingerprint
import scoring_standards as standards
import translation_grading
import writing_grading


class InputBlocked(ValueError):
    pass


def validation_failure(error):
    """Controlled explanations only; never echo arbitrary provider text or secrets."""
    known={
        '遗漏必须使用空片段及零宽插入位置':('omission_location_invalid','模型检测到可能漏译，但把现有文字范围当成了缺失内容的插入位置，证据未通过核验。已保存回复，未生成建议分；请核查或明确重试。'),
        '原文片段与坐标不匹配':('source_quote_mismatch','模型引用的中文原文无法与题目精确对应，已保留回复，未生成建议分。'),
        '学生片段与冻结答案坐标不匹配':('student_quote_mismatch','模型批注不能精确定位到本次学生答案，已保留回复，未生成建议分。'),
        'evidence_quote_mismatch':('student_quote_mismatch','模型的必要引文不是可验证的连续原文片段；拼接、省略或改写不能作为得分依据。回复已保存，本次未出分，不会自动重调。'),
        'evidence_ambiguous':('evidence_ambiguous','模型引文重复且未给出可验证位置，已保留回复，未生成建议分。'),
        'evidence_span_invalid':('evidence_span_invalid','模型证据位置不符合协议，已保留回复，未生成建议分。')}
    known.update({'spelling_variant_not_error':('spelling_variant_not_error','模型把可接受的英美拼写变体当作语言错误，未采纳该低档建议。原回复已保存，请复核，不会自动重调。')})
    known.update({
        'direct_score_invalid':('direct_score_invalid','模型给出了越界或非法分数，原回复已保存；未生成建议分，不会自动重试。'),
        'direct_score_unit_invalid':('direct_score_unit_invalid','模型未明确标明百分比单位，已保存回复；为避免误算暂不生成建议分，不会自动重试。'),
        'direct_total_mismatch':('direct_total_mismatch','模型总分与分项合计不一致，原回复已保存；未生成建议分，不会自动重试。'),
        'direct_scores_missing':('direct_scores_missing','模型未返回完整的评分分项，原回复已保存；未用默认分代替，不会自动重试。'),
        'semantic_points_missing':('semantic_points_missing','模型未列出独立语义点，无法确认已译对信息的保留分。回复已保存，不会自动重试。'),
        'semantic_basis_missing':('semantic_basis_missing','模型未说明语义扣分来自实际意义偏差还是仅语法或润色，回复已保存；不会猜分或自动重试。'),
        'semantic_point_invalid':('semantic_point_invalid','模型的逐点语义分或理由不完整，回复已保存，未用默认分替代。'),
        'semantic_source_invalid':('semantic_source_invalid','模型列出的语义点无法唯一对应中文原题，回复已保存，未生成建议分。'),
        'semantic_points_overlap':('semantic_points_overlap','模型把同一中文信息重复列为评分点，无法安全加总。回复已保存，不会自动重试。'),
        'semantic_budget_mismatch':('semantic_budget_mismatch','模型的语义点预算合计不等于本题固定语义满分，回复已保存，未生成建议分。'),
        'semantic_total_mismatch':('semantic_total_mismatch','模型整体语义分与逐点合计矛盾，回复已保存，未生成建议分。'),
        'content_basis_missing':('content_basis_missing','模型的内容扣分缺少可核对依据，回复已保存，不会自动重试。'),
        'language_change_not_proven_error':('language_change_not_proven_error','模型提出了特指性或表达方式替换，但不足以证明原文语法错误；未采纳该扣分，回复已保留，不会自动重调。'),
        'organization_change_not_proven':('organization_change_not_proven','模型没有给出保留原内容的具体组织调整；内容遗漏或展开不足不能转为组织扣分。回复已保留，不会自动重调。'),
        '语言扣分局部更正不可补写或删除实质内容':('language_change_not_proven_error','模型的所谓语言更正补写或删除了实质内容，不能证明原文存在独立语言错误。回复已保留，不会自动重调。'),
        '必答要点判断不完整':('required_coverage_missing','模型未逐项判断本题必答要求，不能据此确定内容分。回复已保留，不会自动重调。'),
        '作文分数与所选档位不一致':('essay_band_score_mismatch','模型给出的某项分数与其所选档位区间不一致（例如选了一档却给出二档分数），原回复已保存，未生成建议分；不会自动重发，明确重试可能计费。'),
        '作文分数必须在预算内且为0.5分单位':('essay_score_step_invalid','模型给出的分项分数超出预算或不符合 0.5 分步长，原回复已保存，未生成建议分；不会自动重发。'),
        '作文分档结果缺少内容、语言或组织':('essay_components_missing','模型未返回完整的内容、语言和组织结构分项，原回复已保存，未生成建议分；不会自动重发。'),
        '作文分档缺少理由':('essay_reason_missing','模型缺少某项评分理由，原回复已保存，未生成建议分；不会自动重发。'),
        '概要分数与所选档位不一致':('summary_band_score_mismatch','模型给出的概要分项分数与所选 A–F 档位区间不一致，原回复已保存，未生成建议分；不会自动重发。'),
        '概要分数必须在预算内且为0.5分单位':('summary_score_step_invalid','模型给出的概要分数超出预算或不符合 0.5 分步长，原回复已保存，未生成建议分；不会自动重发。'),
        '概要分档结果缺少内容或语言':('summary_components_missing','模型未返回完整的内容和语言分项，原回复已保存，未生成建议分；不会自动重发。'),
        '概要要点覆盖不完整':('summary_coverage_missing','模型未逐项判断教师给定的概要核心要点，原回复已保存，未生成建议分；不会自动重发。'),
        '概要分档缺少理由':('summary_reason_missing','模型缺少内容或语言评分理由，原回复已保存，未生成建议分；不会自动重发。'),
        '概要评分缺少中文总评':('summary_feedback_missing','模型未返回概要中文总评，原回复已保存，未生成建议分；不会自动重发。')})
    message=str(error)
    if message.startswith('missing_deduction_evidence:') and message.split(':',1)[1] in ('content','language','organization'):
        dim={'content':'内容','language':'语言','organization':'组织'}[message.split(':',1)[1]]
        return dict(code='missing_deduction_evidence_'+message.split(':',1)[1],message='模型为'+dim+'选择了较低档位，但没有提交独立、可核验的扣分依据；本次未出分，回执已保留，不会自动重调。')
    code,message=known.get(message,('model_protocol_invalid','模型回复不符合评分协议，已保存原回复，未生成建议分。请查看已保存记录；再次请求可能计费。'))
    return dict(code=code,message=message)


def review_disposition(conn,sid,qid):
    saved=conn.execute('''SELECT json_extract(snapshot,'$.disposition') FROM review_events
        WHERE submission_id=? AND question_id=? AND json_extract(snapshot,'$.action')='scoring_review_disposition'
        ORDER BY id DESC LIMIT 1''',(sid,qid)).fetchone()
    return saved[0] if saved and saved[0]!='ready' else None


def check_adoption(conn,sid,qid,result):
    if review_disposition(conn,sid,qid) or result.get('needs_teacher_review'):
        abort(409,description='该项已暂缓或需要详细复核，请刷新后逐项处理。')


def _parse_transcribe_reply(raw,questions):
    text=(raw or '').strip()
    if text.startswith('```'):
        lines=text.splitlines()
        if lines and lines[0].startswith('```'):lines=lines[1:]
        if lines and lines[-1].strip().startswith('```'):lines=lines[:-1]
        text='\n'.join(lines).strip()
    parsed=None
    try:parsed=json.loads(text)
    except Exception:
        start=text.find('{');end=text.rfind('}')
        if start>=0 and end>start:
            try:parsed=json.loads(text[start:end+1])
            except Exception:parsed=None
    mapped={}
    if isinstance(parsed,dict) and isinstance(parsed.get('items'),list):
        items=parsed['items']
        seen=set()
        for idx,item in enumerate(items):
            if not isinstance(item,dict):continue
            num=item.get('number')
            q=next((x for x in questions if str(x['number'])==str(num)),None)
            if q is None and num is None and len(questions)==1 and len(items)==1 and idx==0:
                q=questions[0]
            if not q:continue
            if q['id'] in seen:
                mapped.pop(q['id'],None)
                continue
            seen.add(q['id'])
            ans=item.get('student_answer')
            if not isinstance(ans,str) or not ans.strip() or item.get('status','readable')!='readable':continue
            if q.get('scoring_mode')=='translation':
                if item.get('status')!='readable' or item.get('note') not in ('',None):continue
                if any(mark in ans.casefold() for mark in ('划掉','涂改','看不清','模糊','无法辨认','[?]','[unclear]','[illegible]')):continue
            mapped[q['id']]=ans.strip()
    elif len(questions)==1 and questions[0].get('scoring_mode')!='translation' and text and not text.startswith('{'):
        mapped[questions[0]['id']]=text
    return mapped

def migrate(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS scoring_attempts(
      id TEXT PRIMARY KEY,owner_teacher_id INTEGER NOT NULL,submission_id INTEGER NOT NULL,
      question_id INTEGER NOT NULL,input_hash TEXT NOT NULL,input_snapshot TEXT NOT NULL CHECK(json_valid(input_snapshot)),
      state TEXT NOT NULL CHECK(state IN ('pending','requesting','succeeded','failed','unknown')),
      native_engine TEXT,native_id INTEGER,retry_of TEXT,created_at TEXT NOT NULL,started_at TEXT,finished_at TEXT,
      error_code TEXT NOT NULL DEFAULT '')""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS scoring_attempt_input_immutable BEFORE UPDATE ON scoring_attempts
      WHEN NEW.id!=OLD.id OR NEW.owner_teacher_id!=OLD.owner_teacher_id OR NEW.submission_id!=OLD.submission_id
        OR NEW.question_id!=OLD.question_id OR NEW.input_hash!=OLD.input_hash OR NEW.input_snapshot!=OLD.input_snapshot
        OR NEW.retry_of IS NOT OLD.retry_of OR NEW.created_at!=OLD.created_at
      BEGIN SELECT RAISE(ABORT,'frozen scoring input is immutable');END""")
    conn.execute('CREATE INDEX IF NOT EXISTS scoring_attempt_unit ON scoring_attempts(owner_teacher_id,submission_id,question_id,created_at)')
    conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS one_requesting_scoring_unit
      ON scoring_attempts(owner_teacher_id,submission_id,question_id) WHERE state='requesting'""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS scoring_attempt_final BEFORE UPDATE ON scoring_attempts
      WHEN OLD.state IN ('succeeded','failed','unknown')
      BEGIN SELECT RAISE(ABORT,'scoring attempt is immutable');END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS scoring_attempt_no_delete BEFORE DELETE ON scoring_attempts
      BEGIN SELECT RAISE(ABORT,'scoring attempt history is immutable');END""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scoring_receipts(
      id INTEGER PRIMARY KEY,attempt_id TEXT NOT NULL REFERENCES scoring_attempts(id),
      raw_response TEXT,usage_json TEXT NOT NULL DEFAULT '{}',error_code TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL)""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS scoring_receipt_immutable BEFORE UPDATE ON scoring_receipts
      BEGIN SELECT RAISE(ABORT,'provider receipt is immutable');END""")

    conn.execute("""CREATE TRIGGER IF NOT EXISTS scoring_receipt_no_delete BEFORE DELETE ON scoring_receipts
      BEGIN SELECT RAISE(ABORT,'provider receipt history is immutable');END""")
    conn.execute("""CREATE TABLE IF NOT EXISTS submission_feedback(
      id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL,
      submission_id INTEGER NOT NULL REFERENCES submissions(id),
      question_id INTEGER NOT NULL REFERENCES questions(id),
      category TEXT NOT NULL,message TEXT NOT NULL,
      teacher_score_cents INTEGER,context_json TEXT NOT NULL,
      status TEXT NOT NULL DEFAULT 'open',admin_note TEXT NOT NULL DEFAULT '',
      resolved_at TEXT,resolved_by INTEGER,created_at TEXT NOT NULL)""")
    conn.execute('CREATE INDEX IF NOT EXISTS submission_feedback_owner_created ON submission_feedback(owner_id,created_at DESC)')


def register(app,db,row,stamp,uploads=None):
    import hashlib
    import settings
    tenant_mode=bool(app.config.get('TEACHER_TENANT_MODE',False))
    before=set(app.view_functions)
    runner=app.extensions['grading_jobs']
    active_attempts=set()
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        migrate(conn)

    def unit(conn,sid,qid):
        sub=row(conn,'submissions',sid);q=row(conn,'questions',qid)
        if sub['task_id']!=q['task_id']:
            abort(404)
        row(conn,'tasks',q['task_id'])
        review=conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(sid,qid)).fetchone()
        if review is None:abort(409,description='请先保存答卷文字')
        q['variants']=json.loads(q.get('variants') or '[]')
        q['writing_config']=writing_grading.config(q.get('writing_config'),q['kind']) if q['kind'] in writing_grading.KINDS else {}
        return sub,q,dict(review)

    def selected(conn,q,owner):
        if not q.get('scoring_standard_id'):
            raise InputBlocked('standard_unpublished')
        standard=standards.load(conn,q['scoring_standard_id'],q['scoring_standard_version'],owner)
        if standard['status']!='published' or not standard['reviewed_by']:
            raise InputBlocked('standard_unpublished')
        kind='translation' if q.get('scoring_mode')=='translation' else q['kind']
        if standard['question_type']!=kind or standard['total_score_cents']!=translation_grading.points_to_cents(q['points']):
            raise InputBlocked('standard_unpublished')
        if kind=='translation' and standard['definition']['policy']['source_text']!=q.get('source_text'):
            raise InputBlocked('standard_unpublished')
        if kind=='summary_cloze' and standard['definition']['policy']['template']!=q.get('context'):
            raise InputBlocked('slot_mapping_uncertain')
        return standard

    def snapshot(conn,q,review,config=None):
        owner=row(conn,'tasks',q['task_id'])['owner_id']
        standard=selected(conn,q,owner)
        kind=standard['question_type']
        revisions=[dict(page_id=r['id'],ocr_run_id=r['ocr_run_id'],image_revision=r['image'])
            for r in conn.execute("""SELECT p.id,p.image,(SELECT MAX(id) FROM ocr_runs WHERE page_id=p.id) AS ocr_run_id
              FROM pages p WHERE p.submission_id=? ORDER BY p.id""",(review['submission_id'],))]
        # Reuse the snapshot's connection: a second reader can wait behind a
        # committing writer that is itself waiting for this read transaction.
        result=build(q,review,standard,config if config is not None else settings.read_ai_review(lambda:nullcontext(conn)),
            prompt_version=translation_grading.V2_PROMPT_VERSION if kind=='translation' else writing_grading.V2_PROMPT_VERSION,
            ocr_revision=revisions)
        if kind=='translation':result['model_parameters'].update(max_tokens=4000,timeout_seconds=60)
        image_event=conn.execute(
            "SELECT snapshot FROM review_events WHERE submission_id=? AND question_id=? "
            "AND json_extract(snapshot,'$.action') IN ('practice_image_transcription','classroom_photo_transcription') "
            "ORDER BY id DESC LIMIT 1",
            (review['submission_id'],q['id'])
        ).fetchone()
        origin=json.loads(image_event[0]) if image_event else None
        if origin and not review['teacher_edited'] and origin.get('student_answer')==review['transcript']:
            if origin.get('action')=='practice_image_transcription':
                result.update(prompt_version=origin.get('prompt_version',result['prompt_version']),prompt_hash=origin.get('prompt_hash'),image_input=origin.get('image_input'))
                result['verification']['source']='image_model'
                if kind=='translation':
                    result.pop('rendered_prompt',None)
                    if result.get('scoring_standard',{}).get('source_metadata',{}).get('deduction_evidence_version'):
                        result['scoring_standard']['source_metadata'].pop('deduction_evidence_version',None)
                    result['model_parameters'].update(max_tokens=8192,timeout_seconds=90)
            else:
                result['verification']['source']='photo_ocr'
                result['verification']['page_id']=origin.get('page_id')
        return result

    def has_photo_ocr(conn,sid,qid,review):
        if review.get('teacher_edited') or not (review.get('transcript') or '').strip():
            return False
        ev=conn.execute(
            "SELECT snapshot FROM review_events WHERE submission_id=? AND question_id=? "
            "AND json_extract(snapshot,'$.action')='classroom_photo_transcription' ORDER BY id DESC LIMIT 1",
            (sid,qid),
        ).fetchone()
        if not ev:return False
        try:data=json.loads(ev[0])
        except Exception:return False
        return data.get('student_answer')==review.get('transcript')

    def current_hash(conn,q,review):
        try:return fingerprint(snapshot(conn,q,review))
        except InputBlocked:return None

    def bound_standard(conn,q,require_published=True):
        owner=row(conn,'tasks',q['task_id'])['owner_id']
        if require_published:return selected(conn,q,owner)
        return standards.load(conn,q['scoring_standard_id'],q['scoring_standard_version'],owner)

    def verified(context):
        if not context['verification']['teacher_edited'] and context['verification'].get('source')!='photo_ocr':
            raise InputBlocked('input_unverified')
        if context['question_type']=='summary_cloze':
            slots=context['scoring_standard']['policy']['slots']
            answers=context.get('slot_answers')
            if (context.get('slots_verified') is not True or context.get('template_revision')!=fingerprint(context['scoring_standard']['policy']['template'])
                    or not isinstance(answers,dict) or set(answers)!={s['slot_id'] for s in slots}):
                raise InputBlocked('slot_mapping_uncertain')
        elif not context['student_answer'].strip():
            raise InputBlocked('input_unverified')
        if context['question_type']=='summary' and not context['reading_material'].strip():
            raise InputBlocked('input_unverified')

    def parse_payload():
        try:value=translation_grading.parse_json(request.get_data(as_text=True))
        except ValueError:abort(400,description='评分任务须为完整JSON对象')
        fields={'request_key','mode','question_ids','retry_of_attempt_id','expected_input_hash','acknowledge_possible_recharge'}
        if set(value)-fields or not isinstance(value.get('request_key'),str) or not 1<=len(value['request_key'])<=160:
            abort(400,description='评分请求编号或字段无效')
        return value

    def legacy_unknown(conn,sid,qid,kind):
        if kind=='translation':
            saved=conn.execute('SELECT id,state,input_hash FROM translation_ai_runs WHERE submission_id=? AND question_id=? ORDER BY id DESC LIMIT 1',(sid,qid)).fetchone()
            if saved and saved['state'] in ('unknown','requesting'):
                return dict(id='tr:'+str(saved['id']),input_hash=saved['input_hash'])
        else:
            saved=conn.execute("""SELECT id,snapshot FROM review_events WHERE submission_id=? AND question_id=?
              AND json_extract(snapshot,'$.action') IN ('writing_ai_request','writing_ai_result') ORDER BY id DESC LIMIT 1""",(sid,qid)).fetchone()
            if saved:
                data=json.loads(saved['snapshot'])
                if data.get('action')=='writing_ai_request' or data.get('scoring_contract',{}).get('execution_state')=='unknown':
                    return dict(id='wr:'+data['request_id'] if data.get('request_id') else 'wr-event:'+str(saved['id']),
                                input_hash=data.get('input_hash'))
        return None

    def enqueue(sid=None,aid=None,value=None):
        value=value or parse_payload()
        if not isinstance(value.get('request_key'),str) or not 1<=len(value['request_key'])<=160:
            abort(400,description='评分请求编号无效')
        mode=value.get('mode','missing')
        if mode not in ('missing','regrade_unconfirmed','retry_failed','retry_unknown'):
            abort(400,description='请选择有效的评分范围')
        config=settings.read_ai_review(db)
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            owner=g.teacher_id
            if aid:
                assignment=row(conn,'assignments',aid)
                if assignment['archived'] or row(conn,'classes',assignment['class_id'])['archived']:abort(409,description='班级或作业已归档')
                task_id=assignment['task_id']
                sids=[r[0] for r in conn.execute("""SELECT sub.id FROM submissions sub
                    JOIN assignment_students ast ON ast.id=sub.assignment_student_id
                    WHERE ast.assignment_id=? AND ast.exempt=0 ORDER BY sub.id""",(aid,))]
            else:
                sub=row(conn,'submissions',sid);task_id=sub['task_id'];sids=[sid]
                assignment=conn.execute("""SELECT a.* FROM assignments a JOIN assignment_students ast ON ast.assignment_id=a.id
                    WHERE ast.id=?""",(sub['assignment_student_id'],)).fetchone()
                if assignment and (assignment['archived'] or row(conn,'classes',assignment['class_id'])['archived']):
                    abort(409,description='班级或作业已归档')
            questions=[dict(q) for q in conn.execute("""SELECT * FROM questions WHERE task_id=?
                AND (scoring_mode='translation' OR kind IN ('summary_cloze','summary','essay')) ORDER BY number""",(task_id,))]
            ids={q['id'] for q in questions}
            chosen=value.get('question_ids',sorted(ids))
            if not isinstance(chosen,list) or not chosen or any(type(i) is not int or i not in ids for i in chosen) or len(chosen)!=len(set(chosen)):
                abort(400,description='请选择本作业的英语评分题')
            def needs_rubric(q):
                if q['id'] not in chosen or q['scoring_mode']!='translation' or q.get('scoring_standard_id'):
                    return False
                if aid or not sids:
                    return True
                return bool(conn.execute('SELECT 1 FROM reviews WHERE submission_id=? AND question_id=? AND confirmed=0',(sid,q['id'])).fetchone())
            if any(needs_rubric(q) for q in questions):
                abort(409,description='请先逐题确认翻译评分细则')
            signature=fingerprint(dict(scope=dict(submission_id=sid,assignment_id=aid),payload=value))
            for saved in conn.execute("SELECT * FROM grading_jobs WHERE owner_id=? AND stage='scoring' ORDER BY id DESC",(owner,)):
                options=json.loads(saved['options'])
                if options.get('request_key')==value['request_key']:
                    if options.get('payload_hash')!=signature:abort(409,description='同一请求编号不能用于不同内容')
                    return dict(job=runner.dto(saved))
            import grading_jobs
            if any(grading_jobs.active_submission_job(conn,i,('queued','running','interrupted')) for i in sids):
                abort(409,description='已有交叠的后台任务，请继续或完成原任务')
            if mode=='retry_unknown' and (len(sids)!=1 or len(chosen)!=1 or value.get('acknowledge_possible_recharge') is not True):
                abort(409,description='未知请求只允许逐题明确确认可能重复计费后重试')
            units=[]
            for submission in sids:
                for qid in chosen:
                    _,q,review=unit(conn,submission,qid)
                    kind='translation' if q['scoring_mode']=='translation' else q['kind']
                    item=dict(submission_id=submission,question_id=qid,kind=kind,attempt_id=None,
                              expected_input_hash=None,outcome=None,reason_code=None)
                    units.append(item)
                    if review['confirmed']:
                        item['outcome']='confirmed';continue
                    try:
                        context=snapshot(conn,q,review,config);verified(context)
                    except InputBlocked as error:
                        item.update(outcome='needs_review',reason_code=str(error));continue
                    digest=fingerprint(context);item['expected_input_hash']=digest
                    previous=conn.execute("""SELECT rowid,* FROM scoring_attempts WHERE owner_teacher_id=? AND
                      submission_id=? AND question_id=? ORDER BY rowid DESC LIMIT 1""",(owner,submission,qid)).fetchone()
                    previous=dict(previous) if previous else None
                    unknown=previous if previous and previous['state']=='unknown' else (
                        legacy_unknown(conn,submission,qid,kind) if previous is None else None)
                    if unknown and mode!='retry_unknown':
                        item.update(outcome='unknown',attempt_id=unknown['id'],reason_code='unknown_outcome');continue
                    retry=None
                    if mode=='retry_unknown':
                        target=value.get('retry_of_attempt_id','')
                        target=target[3:] if target.startswith('sc:') else target
                        if not unknown or target!=unknown['id'] or value.get('expected_input_hash')!=digest:
                            abort(409,description='未知尝试或当前输入已改变，请刷新并逐题确认')
                        retry=target
                    elif previous and previous['state']=='requesting':
                        item.update(outcome='unknown',attempt_id=previous['id'],reason_code='unknown_outcome');continue
                    elif previous and previous['input_hash']==digest:
                        if previous['state']=='succeeded' and mode!='regrade_unconfirmed':
                            item.update(outcome='skipped',attempt_id=previous['id']);continue
                        if previous['state']=='failed' and mode!='retry_failed':
                            item.update(outcome='failed',attempt_id=previous['id']);continue
                    if mode=='retry_failed' and (not previous or previous['state']!='failed'):
                        item.update(outcome='skipped');continue
                    if previous and previous['state']=='pending':
                        abort(409,description='原评分单元尚未完成，请恢复原任务')
                    attempt='attempt_'+uuid4().hex
                    conn.execute("""INSERT INTO scoring_attempts(id,owner_teacher_id,submission_id,question_id,
                      input_hash,input_snapshot,state,retry_of,created_at) VALUES(?,?,?,?,?,?,'pending',?,?)""",
                      (attempt,owner,submission,qid,digest,canonical(context),retry,stamp()))
                    item['attempt_id']=attempt
            usage_quota.check_and_consume(conn, owner, 'ai_grade', sum(u['outcome'] is None for u in units))
            options=dict(scoring_only=True,task_id=task_id,scoring_units=units,request_key=value['request_key'],payload_hash=signature)
            result=runner.enqueue_frozen_scoring(conn,assignment_id=aid,submission_id=sid,options=options)
        runner.kick()
        return dict(job=result)

    def new_native(conn,attempt,context,q,review):
        metadata=dict(scoring_context=context,score_attempt_id=attempt['id'],model_name=context['model_identifier'],
            prompt_version=context['prompt_version'],scoring_contract=dict(schema_version='score-v2-1',execution_state='requesting'))
        if context['question_type']=='translation':
            rubric=app.extensions['translation_current_rubric'](conn,q['id'])
            if not rubric:
                rubric=app.extensions['translation_publish_standard'](conn,q,bound_standard(conn,q))
            metadata['rubric_version']=rubric['version']
            maximum=conn.execute('SELECT COALESCE(MAX(attempt_no),0)+1 FROM translation_ai_runs WHERE submission_id=? AND question_id=?',
                                (attempt['submission_id'],q['id'])).fetchone()[0]
            native=conn.execute("""INSERT INTO translation_ai_runs(submission_id,question_id,rubric_id,attempt_no,
              request_key,input_hash,answer_snapshot,input_snapshot,state,provider_metadata,created_at,started_at)
              VALUES(?,?,?,?,?,?,?,?,'requesting',?,?,?)""",
              (attempt['submission_id'],q['id'],rubric['id'],maximum,attempt['id'],attempt['input_hash'],
               context['student_answer'],canonical(dict(question=context['question'],answer=context['student_answer'])),
               canonical(metadata),stamp(),stamp())).lastrowid
            engine='translation'
        else:
            data=dict(action='writing_ai_request',request_id=attempt['id'],input_hash=attempt['input_hash'],
                model=context['model_identifier'],prompt_version=context['prompt_version'],
                input_snapshot=dict(question=q,answer_snapshot=context['student_answer']),**{
                    k:v for k,v in metadata.items() if k in ('scoring_context','score_attempt_id','scoring_contract')})
            native=conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                (attempt['submission_id'],q['id'],stamp(),canonical(data))).lastrowid
            engine='writing'
        conn.execute("UPDATE scoring_attempts SET state='requesting',native_engine=?,native_id=?,started_at=? WHERE id=?",
                     (engine,native,stamp(),attempt['id']))

    def parse_result(context,raw):
        definition=context['scoring_standard']
        if context['question_type']=='translation':
            return translation_grading.score_v2_response(raw,definition,context['student_answer'],context['question']['source_text'])
        q=dict(context['question'],writing_config=context['writing_config'],
               scoring_standard=dict(definition=definition))
        return writing_grading.score_v2_response(raw,q,context['student_answer'],context.get('slot_answers'))

    def finish(attempt_id,receipt,transaction=None):
        with (nullcontext(transaction) if transaction is not None else db()) as conn:
            attempt=dict(conn.execute('SELECT * FROM scoring_attempts WHERE id=?',(attempt_id,)).fetchone())
        context=json.loads(attempt['input_snapshot'])
        state=('failed' if receipt['error_code']=='invalid_provider_response' else 'unknown') if receipt['error_code'] else 'succeeded'
        code=receipt['error_code'];result=None;failure=None
        if not code:
            try:result=parse_result(context,receipt['raw_response'])
            except (ValueError,KeyError,TypeError) as error:
                state,code='failed','invalid_model_response'
                failure=validation_failure(error)
        with (nullcontext(transaction) if transaction is not None else db()) as conn:
            if transaction is None:conn.execute('BEGIN IMMEDIATE')
            current=dict(conn.execute('SELECT * FROM scoring_attempts WHERE id=?',(attempt_id,)).fetchone())
            if current['state'] in ('succeeded','failed','unknown'):
                return current['state']
            if failure:
                conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                    (attempt['submission_id'],attempt['question_id'],stamp(),canonical(dict(action='scoring_validation_failure',attempt_id=attempt_id,validation_failure=failure))))
            _,q,review=unit(conn,attempt['submission_id'],attempt['question_id'])
            stale=current_hash(conn,q,review)!=attempt['input_hash']
            metadata=dict(scoring_context=context,score_attempt_id=attempt_id,model_name=context['model_identifier'],
                prompt_version=context['prompt_version'],scoring_contract=dict(schema_version='score-v2-1',execution_state=state),
                usage=json.loads(receipt['usage_json']))
            if result and stale:
                result.update(can_adopt=False,risk_flags=list(result.get('risk_flags',[]))+['input_changed'])
            if attempt['native_engine']=='translation':
                run=conn.execute('SELECT * FROM translation_ai_runs WHERE id=?',(attempt['native_id'],)).fetchone()
                old=json.loads(run['provider_metadata']);old.update(metadata)
                result=result or {}
                if result:
                    result.update(question_id=q['id'],submission_id=attempt['submission_id'],
                        prompt_version=context['prompt_version'],model_name=context['model_identifier'],
                        rubric_version=old['rubric_version'],input_hash=attempt['input_hash'])
                conn.execute("""UPDATE translation_ai_runs SET state=?,result_json=?,provider_metadata=?,error_code=?,
                    finished_at=? WHERE id=? AND state='requesting'""",
                    (state,canonical(result),canonical(old),code,stamp(),attempt['native_id']))
            else:
                data=dict(action='writing_ai_result',request_id=attempt_id,input_hash=attempt['input_hash'],
                    model=context['model_identifier'],prompt_version=context['prompt_version'],result=result,
                    error=None if state=='succeeded' else '本次评分未取得可采纳结果，请核对后明确处理。',
                    **{k:v for k,v in metadata.items() if k in ('scoring_context','score_attempt_id','scoring_contract','usage')})
                native=conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                    (attempt['submission_id'],q['id'],stamp(),canonical(data))).lastrowid
                conn.execute('UPDATE scoring_attempts SET native_id=? WHERE id=?',(native,attempt_id))
            conn.execute('UPDATE scoring_attempts SET state=?,error_code=?,finished_at=? WHERE id=?',
                         (state,code,stamp(),attempt_id))
            return 'stale' if stale and state=='succeeded' else 'needs_review' if result and result.get('can_adopt') is False else state

    def reweight(conn,qid):
        """Replay only unchanged judgments. Never enqueue a provider request here."""
        candidates=conn.execute("""SELECT a.*,r.raw_response FROM scoring_attempts a
            JOIN scoring_receipts r ON r.attempt_id=a.id
            JOIN reviews v ON v.submission_id=a.submission_id AND v.question_id=a.question_id
            JOIN submissions s ON s.id=a.submission_id
            LEFT JOIN assignment_students ast ON ast.id=s.assignment_student_id
            LEFT JOIN assignments asg ON asg.id=ast.assignment_id
            LEFT JOIN classes cls ON cls.id=asg.class_id
            WHERE a.question_id=? AND a.owner_teacher_id=? AND a.state='succeeded' AND v.confirmed=0
              AND COALESCE(asg.archived,0)=0 AND COALESCE(cls.archived,0)=0
              AND a.rowid=(SELECT max(t.rowid) FROM scoring_attempts t WHERE t.submission_id=a.submission_id
                AND t.question_id=a.question_id)""",(qid,g.teacher_id)).fetchall()
        count=0
        for old in candidates:
            prior=json.loads(old['input_snapshot'])
            previous=prior['scoring_standard']['policy'].get('points_rules')
            if not previous:continue
            sid=old['submission_id']
            _,q,review=unit(conn,sid,qid)
            context=snapshot(conn,q,review)
            if any(context[k]!=prior[k] for k in ('question','student_answer','verification','ocr_revision','prompt_version','model_identifier','model_parameters')):continue
            if context['scoring_standard']['source_metadata']['source_version'] != prior['scoring_standard']['source_metadata']['source_version']:
                continue
            rules=context['scoring_standard']['policy']['points_rules']
            import translation_points
            if not translation_points.same_judgments(previous,rules):continue
            try:
                verified(context)
                parse_result(context,old['raw_response'])
            except (ValueError,KeyError,TypeError):continue
            key='attempt_'+uuid4().hex
            conn.execute("""INSERT INTO scoring_attempts(id,owner_teacher_id,submission_id,question_id,input_hash,input_snapshot,state,created_at)
                VALUES(?,?,?,?,?,?,'pending',?)""",(key,g.teacher_id,sid,qid,fingerprint(context),canonical(context),stamp()))
            new_native(conn,dict(id=key,submission_id=sid,input_hash=fingerprint(context)),context,q,review)
            usage=canonical(dict(recalculated_from=old['id'],provider_calls=0))
            conn.execute("INSERT INTO scoring_receipts(attempt_id,raw_response,usage_json,created_at) VALUES(?,?,?,?)",
                         (key,old['raw_response'],usage,stamp()))
            finish(key,dict(raw_response=old['raw_response'],error_code='',usage_json=usage),conn)
            count+=1
        return count

    app.extensions['translation_reweight']=reweight

    def process(attempt_id):
        with db() as conn:
            attempt=dict(conn.execute('SELECT * FROM scoring_attempts WHERE id=?',(attempt_id,)).fetchone())
            receipt=conn.execute('SELECT * FROM scoring_receipts WHERE attempt_id=? ORDER BY id DESC LIMIT 1',(attempt_id,)).fetchone()
            if attempt['state'] in ('succeeded','failed','unknown'):
                return attempt['state']
        if receipt:
            return finish(attempt_id,dict(receipt))
        if attempt['state']=='requesting':
            with db() as conn:
                conn.execute('BEGIN IMMEDIATE')
                if attempt['native_engine']=='translation':
                    conn.execute("UPDATE translation_ai_runs SET state='unknown',error_code='interrupted',finished_at=? WHERE id=? AND state='requesting'",
                                 (stamp(),attempt['native_id']))
                conn.execute("UPDATE scoring_attempts SET state='unknown',error_code='interrupted',finished_at=? WHERE id=? AND state='requesting'",
                             (stamp(),attempt_id))
            return 'unknown'
        context=json.loads(attempt['input_snapshot'])
        if fingerprint(context)!=attempt['input_hash']:
            with db() as conn:
                conn.execute("UPDATE scoring_attempts SET state='failed',error_code='input_snapshot_corrupt',finished_at=? WHERE id=?",
                             (stamp(),attempt_id))
            return 'failed'
        config=settings.read_ai_review(db)
        if not all(config.get(k) for k in ('base_url','model','api_key')):
            with db() as conn:
                conn.execute("UPDATE scoring_attempts SET state='failed',error_code='configuration_missing',finished_at=? WHERE id=?",(stamp(),attempt_id))
            return 'failed'
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            _,q,review=unit(conn,attempt['submission_id'],attempt['question_id'])
            skip='confirmed' if review['confirmed'] else 'stale' if current_hash(conn,q,review)!=attempt['input_hash'] else None
            if skip:
                conn.execute("UPDATE scoring_attempts SET state='failed',error_code=?,finished_at=? WHERE id=?",
                             ('skipped_'+skip,stamp(),attempt_id))
                return skip
            if str(q['task_id'])==os.getenv('TRANSLATION_ACCEPTANCE_TASK'):
                if not context['scoring_standard']['policy'].get('points_rules'):
                    conn.execute("UPDATE scoring_attempts SET state='failed',error_code='points_required',finished_at=? WHERE id=?",(stamp(),attempt_id))
                    return 'failed'
                try:
                    standards.reserve_call(conn,stamp,(q['task_id'],'score',str(attempt['submission_id'])+':'+str(q['id'])),attempt_id)
                except ValueError:
                    conn.execute("UPDATE scoring_attempts SET state='failed',error_code='call_budget_blocked',finished_at=? WHERE id=?",(stamp(),attempt_id))
                    return 'failed'
            new_native(conn,attempt,context,q,review)
        # No SQLite write transaction spans this provider call.
        raw=None;error='';usage={}
        active_attempts.add(attempt_id)
        try:
            if context['question_type']=='translation':
                model=app.extensions['translation_model']
                prompt=context.get('rendered_prompt') or translation_grading.prompt_v2(context['question'],context['scoring_standard'],context['student_answer'])
                raw=model(prompt,response_metadata=usage,config=config) if model is app.extensions['translation_default_model'] else model(prompt)
            else:
                question=dict(context['question'],writing_config=context['writing_config'])
                prompt=context.get('rendered_prompt') or writing_grading.prompt_v2(question,context['scoring_standard'],
                    context['student_answer'],context.get('slot_answers'))
                raw=settings._chat(config,None,prompt,8192,timeout=90,response_metadata=usage,scoring=True)
            if config['api_key'] and config['api_key'] in raw:
                raw=raw.replace(config['api_key'],'[REDACTED]');error='sensitive_model_response'
        except settings.ModelResponseError:
            error='invalid_provider_response'
        except Exception:
            error='provider_unconfirmed'
        # Commit the returned receipt before input validity, OCR idleness or scoring validation.
        with db() as conn:
            conn.execute('INSERT INTO scoring_receipts(attempt_id,raw_response,usage_json,error_code,created_at) VALUES(?,?,?,?,?)',
                         (attempt_id,raw,canonical(usage),error,stamp()))
            receipt=conn.execute('SELECT * FROM scoring_receipts WHERE attempt_id=? ORDER BY id DESC LIMIT 1',(attempt_id,)).fetchone()
        try:return finish(attempt_id,dict(receipt))
        finally:active_attempts.discard(attempt_id)

    def step(runner,job):
        options=json.loads(job['options']);units=options['scoring_units'];cursor=job['grade_cursor']
        if cursor>=len(units):
            warnings=any(u.get('outcome') in ('failed','unknown','needs_review','stale') for u in units)
            runner.save(job,state='done',total=len(units),completed=len(units),
                        message='本轮英语评分处理结束；存在需核查项目。' if warnings else '本轮英语评分处理结束，等待教师确认。')
            return
        item=units[cursor]
        outcome=item.get('outcome')
        if outcome is None:
            outcome=process(item['attempt_id'])
            item['outcome']=outcome
        changes=dict(options=canonical(options),grade_cursor=cursor+1,completed=cursor+1,total=len(units))
        acceptance=str(options.get('task_id'))==os.getenv('TRANSLATION_ACCEPTANCE_TASK')
        if acceptance and outcome in ('failed','unknown') and cursor and units[cursor-1].get('outcome') in ('failed','unknown') and cursor+1<len(units):
            changes.update(state='interrupted',message='连续两次接口或校验异常，暂停本批，请核查回执及费用。')
        elif outcome=='unknown' and cursor+1<len(units) and not acceptance:
            changes.update(state='interrupted',message='存在未知请求，可明确继续其他未派发项；未知单元不会自动重发。')
        runner.save(job,**changes)

    @app.post('/api/submissions/<int:sid>/scoring-jobs')
    def scoring_submission_job(sid):
        return jsonify(enqueue(sid=sid)),202

    @app.post('/api/assignments/<int:aid>/scoring-jobs')
    def scoring_assignment_job(aid):
        return jsonify(enqueue(aid=aid)),202

    @app.get('/api/submissions/<int:sid>/scoring-attempts')
    def scoring_attempt_history(sid):
        with db() as conn:
            row(conn,'submissions',sid)
            attempts=[dict(r) for r in conn.execute('SELECT * FROM scoring_attempts WHERE submission_id=? AND owner_teacher_id=? ORDER BY rowid DESC',(sid,g.teacher_id))]
            for attempt in attempts:
                attempt['input_snapshot']=json.loads(attempt['input_snapshot'])
                attempt['receipts']=[dict(r) for r in conn.execute('SELECT * FROM scoring_receipts WHERE attempt_id=? ORDER BY id',(attempt['id'],))]
            events=[dict(r) for r in conn.execute('SELECT * FROM review_events WHERE submission_id=? ORDER BY id DESC LIMIT 100',(sid,))]
            for event in events:event['snapshot']=json.loads(event['snapshot'])
            failures={e['snapshot']['attempt_id']:e['snapshot']['validation_failure'] for e in reversed(events) if e['snapshot'].get('action')=='scoring_validation_failure'}
            for attempt in attempts:
                if attempt['id'] in failures:attempt['validation_failure']=failures[attempt['id']]
                elif attempt['state']=='failed' and attempt['error_code']=='invalid_model_response' and attempt['receipts']:
                    receipt=attempt['receipts'][-1]
                    if not receipt['error_code'] and receipt['raw_response']:
                        try:parse_result(attempt['input_snapshot'],receipt['raw_response'])
                        except (ValueError,KeyError,TypeError) as error:attempt['validation_failure']=validation_failure(error)
                        else:attempt['validation_failure']=dict(code='historical_reply_recheckable',message='历史失败回复现已可解析；原失败和缓存保留，未自动重新评分或计费，请先人工核查。')
            return jsonify(attempts=attempts,events=events)


    def feedback(conn,aid):
        assignment=row(conn,'assignments',aid);items=[]
        rows=conn.execute("""SELECT r.*,s.assignment_student_id FROM reviews r JOIN submissions s ON s.id=r.submission_id
             JOIN assignment_students ast ON ast.id=s.assignment_student_id WHERE ast.assignment_id=? AND ast.exempt=0 AND r.confirmed=1""",(aid,)).fetchall()
        import scoring_contract
        for review in rows:
            review=dict(review);q=row(conn,'questions',review['question_id'])
            kind='translation' if q['scoring_mode']=='translation' else q['kind']
            if kind not in ('translation',*writing_grading.KINDS):continue
            events=[dict(r) for r in conn.execute('SELECT * FROM review_events WHERE submission_id=? AND question_id=? ORDER BY id DESC',
                (review['submission_id'],q['id']))]
            confirmed=scoring_contract.matching_confirmation(events,review,'translation' if kind=='translation' else 'writing')
            if not confirmed:continue
            saved=json.loads(confirmed['snapshot']);evaluation=None
            if kind=='translation':
                meta=json.loads(review['translation_meta'])
                evaluation=dict(errors=meta.get('final_errors',[]),feedback=meta.get('feedback',''))
            elif saved.get('confirmed_evaluation') and saved.get('ai_event_id'):
                record=conn.execute('SELECT snapshot FROM review_events WHERE id=? AND submission_id=? AND question_id=?',
                    (saved['ai_event_id'],review['submission_id'],q['id'])).fetchone()
                if record:evaluation=json.loads(record[0]).get('result')
            if evaluation:
                items.append(dict(submission_id=review['submission_id'],question_id=q['id'],kind=kind,
                    confirmation_event_id=confirmed['id'],errors=evaluation.get('errors',[]),feedback=evaluation.get('feedback','')))
        frequent={}
        for item in items:
            for error in item['errors']:
                kind=error.get('error_type',error.get('type','other'))
                frequent[kind]=frequent.get(kind,0)+1
        return dict(evaluations=items,frequent_errors=frequent,
            note='仅使用教师明确确认的评价；教师只确认总分时，不推定其接受全部AI批注。')

    def overview(conn,aid):
        assignment=row(conn,'assignments',aid);klass=row(conn,'classes',assignment['class_id'])
        task=row(conn,'tasks',assignment['task_id'])
        questions=[dict(q) for q in conn.execute("""SELECT * FROM questions WHERE task_id=?
             AND (scoring_mode='translation' OR kind IN ('summary_cloze','summary','essay')) ORDER BY number""",(task['id'],))]
        roster=[dict(r) for r in conn.execute("""SELECT ast.*,sub.id AS submission_id FROM assignment_students ast
             LEFT JOIN submissions sub ON sub.assignment_student_id=ast.id WHERE ast.assignment_id=? ORDER BY ast.student_code,ast.id""",(aid,))]
        students=[];counts=dict.fromkeys(('total','pending','requesting','succeeded','failed','unknown','needs_review','confirmed','stale'),0)
        photo_ocr_pending_count=0
        for member in roster:
            member['questions']=[];sid=member['submission_id']
            if member['exempt']:
                students.append(member);continue
            native=[]
            photo_page_id=None
            if sid:
                native=app.extensions['translation_submission_dto'](conn,sid)['questions']+app.extensions['writing_submission_dto'](conn,sid)['questions']
                p_row=conn.execute('SELECT id FROM pages WHERE submission_id=? ORDER BY id LIMIT 1',(sid,)).fetchone()
                photo_page_id=p_row['id'] if p_row else None
            member['photo_page_id']=photo_page_id
            mapped={q['question_id']:q for q in native}
            for q in questions:
                data=mapped.get(q['id'])
                counts['total']+=1
                state='pending';projection=data.get('score_v2') if data else None;digest=None
                transcript_source='';needs_photo_ocr=False
                if data:
                    _,current,review=unit(conn,sid,q['id'])
                    photo_ocr_ok=has_photo_ocr(conn,sid,q['id'],review)
                    transcript_source='teacher' if review['teacher_edited'] else ('photo_ocr' if photo_ocr_ok else '')
                    needs_photo_ocr=bool(photo_page_id and not review['confirmed'] and not review['confirmed_blank'] and not (review.get('transcript') or '').strip())
                    if needs_photo_ocr:photo_ocr_pending_count+=1
                    digest=current_hash(conn,current,review)
                    if projection['review_status']=='confirmed':state='confirmed'
                    elif review['confirmed_blank']:state='needs_review'
                    elif projection['applicability'] in ('stale','needs_review'):state=projection['applicability']
                    elif projection['execution_state']!='not_requested':state=projection['execution_state']
                    elif not digest:state='needs_review'
                    elif not review['teacher_edited'] and not photo_ocr_ok:state='needs_review'
                if sid and state=='pending':
                    last=conn.execute('SELECT state FROM scoring_attempts WHERE owner_teacher_id=? AND submission_id=? AND question_id=? ORDER BY rowid DESC LIMIT 1',
                                      (g.teacher_id,sid,q['id'])).fetchone()
                    if last:state='pending' if last['state']=='pending' else last['state']
                counts[state]+=1
                disposition=review_disposition(conn,sid,q['id']) if sid and not review['confirmed'] else None
                member['questions'].append(dict(question_id=q['id'],number=q['number'],
                    kind='translation' if q['scoring_mode']=='translation' else q['kind'],state=state,
                    native=data,score_v2=projection,current_input_hash=digest,disposition=disposition,
                    transcript_source=transcript_source,photo_page_id=photo_page_id,needs_photo_ocr=needs_photo_ocr))
            students.append(member)
        jobs=[runner.dto(j) for j in conn.execute("""SELECT * FROM grading_jobs WHERE owner_id=? AND stage='scoring'
              AND (assignment_id=? OR EXISTS(SELECT 1 FROM json_each(grade_ids) u JOIN submissions sub ON sub.id=u.value
                 JOIN assignment_students ast ON ast.id=sub.assignment_student_id WHERE ast.assignment_id=?))
              ORDER BY id DESC LIMIT 20""",(g.teacher_id,aid,aid))]
        return dict(assignment=assignment,class_name=klass['name'],task_name=task['name'],student_count=len(roster),
            photo_ocr_pending_count=photo_ocr_pending_count,
            questions=[dict(question_id=q['id'],number=q['number'],kind='translation' if q['scoring_mode']=='translation' else q['kind'],points=q['points'],scoring_standard_id=q.get('scoring_standard_id'),scoring_standard_version=q.get('scoring_standard_version'),scoring_standard_revision=q.get('scoring_standard_revision',0)) for q in questions],
            counts=counts,students=students,jobs=jobs,feedback=feedback(conn,aid))

    @app.get('/api/assignments/<int:aid>/scoring')
    def scoring_overview(aid):
        with db() as conn:return jsonify(overview(conn,aid))

    @app.post('/api/assignments/<int:aid>/bulk-text-import')
    def bulk_text_import(aid):
        value=request.get_json(silent=True)
        if not isinstance(value,dict) or not isinstance(value.get('items'),list) or not value['items']:
            abort(400,description='请提供要导入的学生作答列表')
        if len(value['items'])>200:
            abort(400,description='单次最多批量导入 200 份学生作答')
        overwrite=bool(value.get('overwrite_existing',False))
        qid=value.get('question_id')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            assignment=row(conn,'assignments',aid)
            klass=row(conn,'classes',assignment['class_id'])
            if assignment['archived'] or klass['archived']:
                abort(409,description='班级或作业已归档，不能导入作答')
            questions=[dict(q) for q in conn.execute(
                "SELECT * FROM questions WHERE task_id=? AND (scoring_mode='translation' OR kind IN ('summary_cloze','summary','essay')) ORDER BY number",
                (assignment['task_id'],),
            )]
            if not questions:
                abort(409,description='本作业没有可导入文字的英语评分题')
            if qid is None:
                target_q=questions[0]
            else:
                target_q=next((q for q in questions if q['id']==qid),None)
                if not target_q:abort(400,description='指定的题目不属于本作业的英语评分题')
            roster=[dict(r) for r in conn.execute(
                'SELECT ast.*, sub.id AS submission_id FROM assignment_students ast '
                'LEFT JOIN submissions sub ON sub.assignment_student_id=ast.id '
                'WHERE ast.assignment_id=? AND ast.exempt=0 ORDER BY ast.student_code, ast.id',
                (aid,),
            )]
            by_id={r['id']:r for r in roster}
            by_code={str(r['student_code']).strip().lower():r for r in roster if str(r.get('student_code','')).strip()}
            name_buckets={}
            for r in roster:
                nm=str(r.get('name','')).strip().lower()
                if nm:name_buckets.setdefault(nm,[]).append(r)
            imported=[];skipped=[];unmatched=[]
            now_ts=stamp()
            for idx,item in enumerate(value['items']):
                if not isinstance(item,dict):
                    unmatched.append(dict(index=idx,identifier='',reason='条目格式无效'));continue
                text=str(item.get('text') or '').strip()
                ident=str(item.get('identifier') or item.get('student_code') or item.get('student_name') or '').strip()
                if not text:
                    skipped.append(dict(index=idx,identifier=ident,reason='作答内容为空'));continue
                if len(text)>20000:
                    skipped.append(dict(index=idx,identifier=ident,reason='作答内容超过 20000 字上限'));continue
                member=None
                if isinstance(item.get('assignment_student_id'),int):
                    member=by_id.get(item['assignment_student_id'])
                if member is None and item.get('student_code'):
                    member=by_code.get(str(item['student_code']).strip().lower())
                if member is None and ident:
                    low=ident.lower()
                    member=by_code.get(low)
                    if member is None:
                        cand=name_buckets.get(low,[])
                        if len(cand)==1:member=cand[0]
                        elif len(cand)>1:
                            unmatched.append(dict(index=idx,identifier=ident,reason='班内有重名学生，请改用学号匹配'));continue
                    if member is None:
                        # Try splitting "code name" e.g. "01 张三"
                        parts=low.split()
                        if len(parts)>=2 and parts[0] in by_code:
                            member=by_code[parts[0]]
                if member is None:
                    unmatched.append(dict(index=idx,identifier=ident,reason='未匹配到本班应交学生'));continue
                sid=member['submission_id']
                if not sid:
                    if tenant_mode:
                        sid=conn.execute(
                            'INSERT INTO submissions(task_id,student_code,created_at,updated_at,assignment_student_id,owner_id) VALUES(?,?,?,?,?,?)',
                            (assignment['task_id'],member['student_code'],now_ts,now_ts,member['id'],g.teacher_id),
                        ).lastrowid
                    else:
                        sid=conn.execute(
                            'INSERT INTO submissions(task_id,student_code,created_at,updated_at,assignment_student_id) VALUES(?,?,?,?,?)',
                            (assignment['task_id'],member['student_code'],now_ts,now_ts,member['id']),
                        ).lastrowid
                    conn.execute('INSERT INTO reviews(submission_id,question_id) SELECT ?,id FROM questions WHERE task_id=?',(sid,assignment['task_id']))
                    member['submission_id']=sid
                review=conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(sid,target_q['id'])).fetchone()
                if review['confirmed']:
                    skipped.append(dict(index=idx,assignment_student_id=member['id'],student_code=member['student_code'],name=member['name'],reason='教师已确认成绩，未覆盖'));continue
                if (review['transcript'] or '').strip() and not overwrite:
                    skipped.append(dict(index=idx,assignment_student_id=member['id'],student_code=member['student_code'],name=member['name'],reason='已有作答文字（勾选覆盖可替换）'));continue
                conn.execute(
                    'UPDATE reviews SET transcript=?,teacher_edited=1 WHERE submission_id=? AND question_id=?',
                    (text,sid,target_q['id']),
                )
                conn.execute(
                    'INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                    (sid,target_q['id'],now_ts,canonical(dict(action='bulk_text_import',actor=getattr(g,'teacher_id',None),student_code=member['student_code'],name=member['name'],length=len(text)))),
                )
                imported.append(dict(index=idx,assignment_student_id=member['id'],submission_id=sid,question_id=target_q['id'],student_code=member['student_code'],name=member['name']))
        return jsonify(
            question_id=target_q['id'],
            imported=imported,skipped=skipped,unmatched=unmatched,
            imported_count=len(imported),skipped_count=len(skipped),unmatched_count=len(unmatched),
        )

    def _transcribe_prompt(questions):
        q_desc='\n'.join(f"- 第 {q['number']} 题（{q['kind'] if q['scoring_mode']!='translation' else 'translation'}）" for q in questions)
        return (
            '你是英语手写试卷逐字转写助手。请严格忠实于图片中学生手写的英文作答，逐字转写学生原文。'
            '绝对不要帮学生修改任何拼写错误、语法错误、标点或用词，必须保留学生原始书写。\n'
            '只保留学生最终作答，忽略明确划掉的文字，按插入符将补写放回对应位置。'
            '无法辨认最终取舍或插入位置时，写unclear，不得猜测、重复抄写或混入旁注。'
            f'本次试卷包含以下题目：\n{q_desc}\n'
            '请仅输出严格合法的 JSON 对象，不要包含 markdown 代码块标记或其他说明：\n'
            '{"items":[{"number":1,"status":"readable","student_answer":"学生完整手写英文作答","note":""}]}\n'
            '若整页或某题完全空白/模糊不可辨认，将 status 设为 "unclear" 并在 note 中简要说明。'
        )

    def transcribe_submission_photos(sid,*,overwrite=False,manual=False):
        if uploads is None:
            return dict(submission_id=sid,transcribed=0,error='uploads_not_configured')
        with db() as conn:
            sub=row(conn,'submissions',sid)
            pages=[dict(p) for p in conn.execute('SELECT * FROM pages WHERE submission_id=? ORDER BY id',(sid,))]
            questions=[dict(q) for q in conn.execute(
                "SELECT * FROM questions WHERE task_id=? AND (scoring_mode='translation' OR kind IN ('summary','essay')) ORDER BY number",
                (sub['task_id'],),
            )]
            if not pages or not questions:
                return dict(submission_id=sid,transcribed=0,skipped='no_pages_or_questions')
            if any(q['scoring_mode']=='translation' and not q.get('scoring_standard_id') for q in questions):
                return dict(submission_id=sid,transcribed=0,error='照片已保存，请先逐题确认翻译细则，再转写')
            pending_qs=[]
            for q in questions:
                rev=conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(sid,q['id'])).fetchone()
                if not rev or rev['confirmed'] or rev['confirmed_blank'] or rev['teacher_edited']:continue
                if not overwrite and (rev['transcript'] or '').strip():continue
                pending_qs.append(q)
            if not pending_qs:
                return dict(submission_id=sid,transcribed=0,skipped='already_transcribed')
            config=settings.read_ai_review(lambda:nullcontext(conn))
        if not all(config.get(k) for k in ('base_url','model','api_key')):
            return dict(submission_id=sid,transcribed=0,error='ai_not_configured')
        if not manual and not config.get('enabled'):
            return dict(submission_id=sid,transcribed=0,skipped='manual_required')
        images=[];digests=[]
        for p in pages:
            img_path=uploads/p['image']
            if img_path.exists():
                b=img_path.read_bytes()
                images.append(b)
                digests.append(hashlib.sha256(b).hexdigest())
        if not images:
            return dict(submission_id=sid,transcribed=0,error='image_file_missing')
        prompt=_transcribe_prompt(pending_qs)
        signature=fingerprint([digests,prompt])
        acceptance=str(sub['task_id'])==os.getenv('TRANSLATION_ACCEPTANCE_TASK')
        unit=str(sid) if acceptance else str(sid)+':'+fingerprint(digests)
        def send(usage):
            return settings._chat(config,images if len(images)>1 else images[0],prompt,4096,timeout=90,response_metadata=usage).replace(config['api_key'],'[REDACTED]')
        try:
            raw,usage=standards.classroom_call(db,stamp,sub['task_id'],'photo',unit,signature,send)
        except ValueError as exc:
            return dict(submission_id=sid,transcribed=0,error=str(exc),uncertain='未知' in str(exc))
        mapped=_parse_transcribe_reply(raw,pending_qs)
        if not mapped:
            return dict(submission_id=sid,transcribed=0,error='no_readable_text')
        now_ts=stamp();written=0
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            current=[tuple(r) for r in conn.execute('SELECT id,image FROM pages WHERE submission_id=? ORDER BY id',(sid,))]
            if current!=[(p['id'],p['image']) for p in pages]:
                return dict(submission_id=sid,transcribed=0,error='照片已变化，请人工核查')
            for q in pending_qs:
                ans=mapped.get(q['id'])
                if not ans:continue
                rev=conn.execute('SELECT * FROM reviews WHERE submission_id=? AND question_id=?',(sid,q['id'])).fetchone()
                if not rev or rev['confirmed'] or rev['confirmed_blank'] or rev['teacher_edited']:continue
                if not overwrite and (rev['transcript'] or '').strip():continue
                conn.execute('UPDATE reviews SET transcript=?,machine_text=? WHERE submission_id=? AND question_id=?',(ans,ans,sid,q['id']))
                conn.execute(
                    'INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                    (sid,q['id'],now_ts,canonical(dict(
                        action='classroom_photo_transcription',call_unit=unit,
                        student_answer=ans,
                        page_id=pages[0]['id'],
                        image_sha256=digests[0] if digests else '',
                        model=usage.get('model',config.get('model','')),
                        usage=usage.get('usage','unavailable'),
                    ))),
                )
                written+=1
            if written:
                conn.execute("UPDATE submissions SET grading_state='final',grading_error='',updated_at=? WHERE id=?",(now_ts,sid))
        if len(mapped)<len(pending_qs):
            return dict(submission_id=sid,transcribed=written,error='部分作答未能可靠辨认，请对照原图手动录入')
        return dict(submission_id=sid,transcribed=written)

    @app.post('/api/assignments/<int:aid>/transcribe-photos')
    def transcribe_assignment_photos(aid):
        payload=request.get_json(silent=True) or {}
        overwrite=bool(payload.get('overwrite',False))
        with db() as conn:
            assignment=row(conn,'assignments',aid)
            if assignment['archived'] or row(conn,'classes',assignment['class_id'])['archived']:
                abort(409,description='班级或作业已归档')
            sids=[r[0] for r in conn.execute(
                'SELECT DISTINCT sub.id FROM submissions sub '
                'JOIN assignment_students ast ON ast.id=sub.assignment_student_id '
                'JOIN pages p ON p.submission_id=sub.id '
                'WHERE ast.assignment_id=? AND ast.exempt=0 ORDER BY sub.id',
                (aid,),
            )]
        results=[];total_written=0;errors=[]
        for sid in sids:
            res=transcribe_submission_photos(sid,overwrite=overwrite,manual=payload.get('confirm_send') is True)
            results.append(res)
            total_written+=res.get('transcribed',0)
            if res.get('skipped')=='manual_required':
                res['error']='请确认发送照片后再转写'
            if res.get('error'):
                errors.append(res)
                break
        return jsonify(processed=len(results),transcribed=total_written,errors=errors,results=results)

    @app.post('/api/submissions/<int:sid>/reviews/<int:qid>/feedback')
    def submission_feedback_create(sid,qid):
        value=request.get_json(silent=True)
        allowed_cats=('score_bias','missing_or_copy','ocr_error','ui_or_feature','other')
        if not isinstance(value,dict) or set(value)-{'category','message','teacher_score'}:
            abort(400,description='反馈请求字段无效')
        category=value.get('category')
        if category not in allowed_cats:
            abort(400,description='请选择有效的反馈类型')
        msg=value.get('message')
        if not isinstance(msg,str) or not msg.strip() or len(msg)>2000:
            abort(400,description='请填写 2000 字以内的具体反馈说明')
        with db() as conn:
            sub,q,review=unit(conn,sid,qid)
            kind='translation' if q.get('scoring_mode')=='translation' else q['kind']
            teacher_score_cents=None
            if value.get('teacher_score') not in (None,''):
                try:teacher_score_cents=translation_grading.points_to_cents(value['teacher_score'])
                except (ValueError,TypeError):abort(400,description='期望分数格式无效')
                if not 0<=teacher_score_cents<=translation_grading.points_to_cents(q['points']):
                    abort(400,description='期望分数不能超出本题满分')
            elif review.get('confirmed') and review.get('score_override') is not None:
                teacher_score_cents=translation_grading.points_to_cents(review['score_override'])
            identity=None
            if sub.get('assignment_student_id'):
                id_row=conn.execute(
                    'SELECT a.id AS assignment_id,a.class_name,ast.student_code,ast.name FROM assignment_students ast '
                    'JOIN assignments a ON a.id=ast.assignment_id WHERE ast.id=?',
                    (sub['assignment_student_id'],),
                ).fetchone()
                identity=dict(id_row) if id_row else None
            ai_res=None
            if kind=='translation':
                tr=conn.execute('SELECT result_json FROM translation_ai_runs WHERE submission_id=? AND question_id=? ORDER BY id DESC LIMIT 1',(sid,qid)).fetchone()
                ai_res=json.loads(tr['result_json']) if tr and tr['result_json'] else {}
            else:
                ev=conn.execute("SELECT snapshot FROM review_events WHERE submission_id=? AND question_id=? AND json_extract(snapshot,'$.action')='writing_ai_result' ORDER BY id DESC LIMIT 1",(sid,qid)).fetchone()
                ai_res=(json.loads(ev['snapshot']).get('result') or {}) if ev else {}
            att=conn.execute('SELECT input_snapshot FROM scoring_attempts WHERE submission_id=? AND question_id=? ORDER BY rowid DESC LIMIT 1',(sid,qid)).fetchone()
            snap=json.loads(att['input_snapshot']) if att and att['input_snapshot'] else {}
            ai_cents=None
            if isinstance(ai_res,dict):
                raw_s=ai_res.get('suggested_score_cents') if kind=='translation' else None
                if isinstance(raw_s,int):ai_cents=raw_s
                else:
                    s_val=ai_res.get('suggested_score') if kind=='translation' else ai_res.get('score')
                    if isinstance(s_val,(int,float)) and not isinstance(s_val,bool):ai_cents=round(s_val*100)
            now_ts=stamp()
            ctx=dict(
                source='classroom',
                submission_id=sid,
                question_id=qid,
                task_id=q['task_id'],
                assignment_id=identity['assignment_id'] if identity else None,
                class_name=identity['class_name'] if identity else '',
                student_name=identity['name'] if identity else '',
                student_code=identity['student_code'] if identity else '',
                kind=kind,
                points=q['points'],
                question=dict(
                    source_text=q.get('source_text',''),
                    context=q.get('context',''),
                    answer=q.get('answer',''),
                    translation_requirements=q.get('translation_requirements',''),
                    writing_config=q.get('writing_config') if isinstance(q.get('writing_config'),dict) else {},
                ),
                transcript=review.get('transcript',''),
                ai_score_cents=ai_cents,
                ai_components=ai_res.get('components') if isinstance(ai_res,dict) else None,
                ai_feedback=ai_res.get('feedback','') if isinstance(ai_res,dict) else '',
                teacher_score_cents=teacher_score_cents,
                prompt_version=ai_res.get('prompt_version','') if isinstance(ai_res,dict) else '',
                prompt_revision=ai_res.get('prompt_revision','') if isinstance(ai_res,dict) else '',
                model=snap.get('model_identifier',''),
                standard_id=q.get('scoring_standard_id'),
                standard_version=q.get('scoring_standard_version'),
                captured_at=now_ts,
            )
            fid=conn.execute(
                'INSERT INTO submission_feedback(owner_id,submission_id,question_id,category,message,teacher_score_cents,context_json,created_at) VALUES(?,?,?,?,?,?,?,?)',
                (g.teacher_id,sid,qid,category,msg.strip(),teacher_score_cents,json.dumps(ctx,ensure_ascii=False),now_ts),
            ).lastrowid
        return jsonify(feedback=dict(id=fid,source='classroom',submission_id=sid,question_id=qid,category=category,message=msg.strip(),teacher_score_cents=teacher_score_cents,context=ctx,created_at=now_ts)),201

    @app.post('/api/submissions/<int:sid>/reviews/<int:qid>/scoring-disposition')
    def scoring_disposition(sid,qid):
        value=request.get_json(silent=True)
        if (not isinstance(value,dict) or set(value)!={'disposition','reason'}
                or value['disposition'] not in ('detail','deferred','ready') or not isinstance(value['reason'],str)
                or len(value['reason'])>1000):
            abort(400,description='请选择详细批改、暂缓或返回复核，并填写简短说明')
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            _,_,review=unit(conn,sid,qid)
            if review['confirmed']:abort(409,description='成绩已经确认，请刷新后核对。')
            conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                (sid,qid,stamp(),canonical(dict(action='scoring_review_disposition',actor=g.teacher_id,**value))))
        return jsonify(saved=True)


    def accept_image_receipt(sid,qid,key,raw,usage):
        """Server-only adoption of one row from a saved page reply, through the native scorer."""
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE');_,q,review=unit(conn,sid,qid)
            if review['confirmed']:raise ValueError('教师成绩已确认，图片建议未覆盖')
            existing=conn.execute('SELECT id FROM scoring_attempts WHERE id=? AND owner_teacher_id=?',(key,g.teacher_id)).fetchone()
            if not existing:
                context=snapshot(conn,q,review)
                if context['verification'].get('source')!='image_model':raise ValueError('图片作答来源无法核验')
                conn.execute("INSERT INTO scoring_attempts(id,owner_teacher_id,submission_id,question_id,input_hash,input_snapshot,state,created_at) VALUES(?,?,?,?,?,?,'pending',?)",(key,g.teacher_id,sid,qid,fingerprint(context),canonical(context),stamp()))
                attempt=dict(conn.execute('SELECT * FROM scoring_attempts WHERE id=?',(key,)).fetchone())
                new_native(conn,attempt,context,q,review)
                conn.execute('INSERT INTO scoring_receipts(attempt_id,raw_response,usage_json,created_at) VALUES(?,?,?,?)',(key,raw,canonical(usage),stamp()))
            receipt=dict(conn.execute('SELECT * FROM scoring_receipts WHERE attempt_id=? ORDER BY id DESC LIMIT 1',(key,)).fetchone())
        finish(key,receipt)
        return key

    app.extensions.update(scoring_accept_image_receipt=accept_image_receipt,scoring_job_step=step,scoring_enqueue=enqueue,
        scoring_current_hash=current_hash,scoring_selected_standard=bound_standard,
        scoring_snapshot=snapshot,scoring_active_attempts=active_attempts,scoring_confirmed_feedback=feedback,
        classroom_photo_transcribe=transcribe_submission_photos)
    app.extensions['scoring_endpoints'].update(set(app.view_functions)-before)
