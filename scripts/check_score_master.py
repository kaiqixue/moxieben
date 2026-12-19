"""SCORE-MASTER-02 synthetic rehearsal; --live is explicit and bounded to 3 calls."""
import argparse
from contextlib import ExitStack,closing
from datetime import datetime,timezone
import io,json,os
from pathlib import Path
import sqlite3,sys
from unittest.mock import patch
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
BASE=ROOT/'outputs/v2-score-master-02'
import scoring_contract,settings,translation_grading,writing_grading
from scoring_standards import draft_for_question,validate
from scripts import check_scoring_integration as previous
VERSIONS=dict(translation_rubric=translation_grading.RUBRIC_PROMPT_VERSION,
              translation_grade=translation_grading.V2_PROMPT_VERSION,writing_grade=writing_grading.V2_PROMPT_VERSION)

def create_isolated_app(directory=None,*,testing=True,autostart=False):
    from app import create_app
    target=Path(directory or BASE/'rehearsal').resolve()
    if not target.is_relative_to(BASE.resolve()) or target==BASE.resolve():raise ValueError('outside_isolated_directory')
    tenant=target/'tenant';marker=tenant/'synthetic-only.json'
    purpose=dict(purpose='SCORE-MASTER-02-synthetic-only')
    if tenant.exists() and any(tenant.iterdir()) and not marker.exists():raise ValueError('unmarked_database_directory')
    tenant.mkdir(parents=True,exist_ok=True)
    if marker.exists() and json.loads(marker.read_text(encoding='utf-8'))!=purpose:raise ValueError('invalid_isolation_marker')
    marker.write_text(json.dumps(purpose),encoding='utf-8')
    os.environ['MOXIEBEN_TENANT_DIR']=str(tenant)
    return create_app(dict(DATA_DIR=str(tenant),TESTING=testing,TEACHER_TENANT_MODE=True,
        SCORE_V2_ENABLED=True,GRADING_JOBS_AUTOSTART=autostart))

def create_teacher_trial_app():
    """Interactive loopback trial with a separate empty tenant and existing AI settings UI."""
    return create_isolated_app(BASE/'teacher-trial',testing=False,autostart=True)


def post(client,path,payload,status=200):
    response=client.post(path,json=payload,headers=previous.csrf_headers(client))
    if response.status_code!=status:
        raise ValueError('business_route_rejected:'+path+':'+str(response.status_code))
    return response.get_json()

def publish(client,definition):
    record=post(client,'/api/scoring-standards',dict(definition=definition),201)['standard']
    root=f"/api/scoring-standards/{record['scoring_standard_id']}/{record['version']}"
    record=post(client,root+'/review',dict(expected_revision=record['revision']))['standard']
    return post(client,root+'/publish',dict(expected_revision=record['revision'],acknowledged=True,
        review_note='合成演练操作员审核课堂测试规则；不代表真实教师评分效度验收。'))['standard']

def bind(client,qid,standard):
    return post(client,f'/api/questions/{qid}/scoring-standard',dict(
        scoring_standard_id=standard['scoring_standard_id'],version=standard['version'],expected_revision=0))

def standard_from_rubric(question,rubric):
    standard=draft_for_question(question)
    standard['policy']['criteria']=rubric['criteria']
    standard['dimensions']={d:sum(c['max_points_cents'] for c in rubric['criteria'] if c['dimension']==d) for d in translation_grading.DIMENSIONS}
    standard['score_bands']={d:[dict(id='teacher_range',min_score_cents=0,max_score_cents=n,
        description='本题课堂预算；具体给分档位见criteria.allowed_levels，不是官方统一档位。')] for d,n in standard['dimensions'].items()}
    return validate(standard)

def mock_body(prompt):
    if '题目数据：' in prompt:
        from copy import deepcopy
        rubric=deepcopy(previous.MOCK_RUBRIC)
        for c,text in zip(rubric['criteria'],('尽管天气很冷','他还是决定步行去学校','决定')):
            start=previous.SOURCE.index(text)
            c['source_span']=dict(start=start,end=start+len(text),text=text)
        return rubric
    data=json.loads(prompt.split('数据：',1)[1])
    if 'source_text' in data:
        answer=data['student_answer']
        return dict(semantic_units=[dict(unit_id=c['id'],verdict='correct',level='full',root_cause_id=None,
            evidence=dict(quote=answer,start=0,end=len(answer)),explanation='合成HTTP Mock：语义完整') for c in data['standard']['policy']['criteria']],
            language_errors=[],acceptable_variants=[answer],overall_feedback='合成HTTP Mock，同义表达可接受。',uncertainty=[],needs_teacher_review=False)
    text=data['student_answer']
    if data['question_type']=='summary_cloze':
        return dict(slots=[dict(slot_id=s['slot_id'],verdict='correct' if data['slot_answers'][s['slot_id']] else 'blank',
            evidence=dict(quote=data['slot_answers'][s['slot_id']],start=0,end=len(data['slot_answers'][s['slot_id']])) if data['slot_answers'][s['slot_id']] else None,
            explanation='合成HTTP Mock逐空结果') for s in data['standard']['policy']['slots']],
            feedback='逐空合成核对。',uncertainty=[],needs_teacher_review=False)
    return dict(components={k:dict(score_cents=v,band_id=data['standard']['score_bands'][k][-1]['id'],
            evidence=[dict(quote=text,start=0,end=len(text))],reason='合成HTTP Mock分项') for k,v in data['standard']['dimensions'].items()},
        coverage=[dict(requirement_id=p['requirement_id'],verdict='met',evidence=text) for p in data['key_points']],
        errors=[],feedback='合成HTTP Mock，未评估真实模型质量。',strengths=['任务完整'],next_steps=['补充细节'],
        observations=[],uncertainty=[],needs_teacher_review=False,sample_expressions=[])

def mock_open(request,**kwargs):
    data=json.loads(request.data);prompt=data['messages'][0]['content'][0]['text']
    content=json.dumps(mock_body(prompt),ensure_ascii=False)
    return io.BytesIO(json.dumps(dict(model='synthetic-provider-revision',usage=dict(prompt_tokens=10,completion_tokens=20,total_tokens=30),
        choices=[dict(message=dict(content=content),finish_reason='stop')]),ensure_ascii=False).encode('utf-8'))

def borrow_test_config():
    """Authorized exception: read ONLY the selected account's settings row, no student tables."""
    pinned=Path((ROOT/'local-data-dir.txt').read_text(encoding='utf-8-sig').strip())
    if not pinned.is_absolute():pinned=ROOT/pinned
    database=(pinned/'dictation.sqlite3').resolve()
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as conn:
        record=conn.execute('SELECT value FROM settings WHERE key=?',('teacher:3:ai_review',)).fetchone()
    result=dict(settings.AI_DEFAULTS,**json.loads(record[0])) if record else {}
    if not all(result.get(k) for k in ('base_url','model','api_key')):raise ValueError('selected_test_account_not_configured')
    return result

def run_rehearsal(*,live=False,use_test_account=False,continue_remaining=False,directory=None):
    base=Path(directory or BASE/('live-results/rehearsal' if live else 'mock-rehearsal')).resolve()
    if not base.is_relative_to(BASE.resolve()):raise ValueError('outside_isolated_directory')
    path=BASE/('live-results/live.json' if live else 'test-results/mock-rehearsal.json')
    prior=json.loads(path.read_text(encoding='utf-8')) if live and path.exists() else None
    if prior and prior.get('requests'):
        eligible=(continue_remaining and len(prior['requests'])==1 and not prior.get('results')
                  and prior['requests'][0]['stage']=='translation_rubric')
        if not eligible:raise ValueError('live_round_already_attempted_no_automatic_retry')
    elif continue_remaining:
        raise ValueError('no_eligible_first_failure_to_continue')
    report=dict(mode='live' if live else 'mock',status='starting',request_limit=3,requests=[],results={},
        synthetic_only=True,versions=VERSIONS,teacher_quality='NOT_VALIDATED',report_path=str(path))
    if continue_remaining:
        report=prior
        report.update(status='continuing_remaining_stages',report_path=str(path),versions=VERSIONS,
                      rubric_generation='FAILED_NO_RETRY',continuation_is_explicit=True)
    probe=previous.RequestProbe(report,path,settings._chat)
    previous_versions=dict(previous.VERSIONS);previous.VERSIONS.update(VERSIONS)
    try:
        app=create_isolated_app(base);client=previous.demo_client(app)
        config=borrow_test_config() if live and use_test_account else None
        if live and config is None:
            # Existing settings are allowed only in the marked isolated teacher database.
            with app.test_request_context():
                from flask import g
                with closing(sqlite3.connect(base/'tenant/dictation.sqlite3')) as conn:
                    g.teacher_id=conn.execute('SELECT id FROM users WHERE email=?',(previous.DEMO_EMAIL,)).fetchone()[0]
                config=settings.read_ai_review(app.extensions['grading_jobs'].db)
        if live and not all((config or {}).get(k) for k in ('base_url','model','api_key')):
            report.update(status='BLOCKED',error_code='isolated_ai_configuration_missing');return probe.public()
        report['configuration_source']='authorized_test_account_3_settings_read_only_in_memory' if live and use_test_account else 'isolated_teacher' if live else 'mock'
        if config and config.get('api_key'):probe.secrets.add(config['api_key'])
        with ExitStack() as stack:
            stack.enter_context(patch('settings.read_ai_review',return_value=config if live else dict(
                settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='mock-model',api_key='mock-only')))
            if not live:stack.enter_context(patch('settings._open',side_effect=mock_open))
            stack.enter_context(patch('settings._chat',probe))
            # The only three eligible provider stages. No batch loop and no retries.
            task=post(client,'/api/tasks',dict(name='SYNTHETIC MASTER translation',questions=[
                dict(number=1,kind='sentence',scoring_mode='translation',source_text=previous.SOURCE,answer=previous.REFERENCE,points=5)]),201)
            q=task['questions'][0]
            if continue_remaining:
                rubric=translation_grading.validate_rubric(mock_body('题目数据：'),5)
                report['rubric_source']='preexisting_synthetic_classroom_fixture'
                report['rubric_note']='首项未生成有效细则，未重发；后两项使用事先存在的合成课堂标准，不冒充AI生成或官方标准。'
            else:
                probe.stage='translation_rubric'
                with app.test_request_context():
                    from flask import g
                    g.teacher_id=1
                    raw=app.extensions['translation_model'](translation_grading.rubric_prompt(q))
                rubric=translation_grading.validate_rubric(raw,5)
                report['generated_rubric']=rubric;report['raw_rubric_preserved']=True
            standard=publish(client,standard_from_rubric(q,rubric));bind(client,q['id'],standard)
            sid=post(client,f"/api/tasks/{task['id']}/submissions",dict(student_code='SYNTHETIC-TR'),201)['id']
            native=client.get(f'/api/submissions/{sid}/translation').json['questions'][0]
            post(client,f"/api/submissions/{sid}/reviews/{q['id']}/translation-confirm",dict(
                action='transcript',transcript=previous.TRANSLATION,expected_revision=native['revision'],request_key=uuid4().hex))
            probe.stage='translation_grade'
            started=post(client,f'/api/submissions/{sid}/scoring-jobs',dict(request_key=uuid4().hex,question_ids=[q['id']]),202)
            runner=app.extensions['grading_jobs'];runner.run_next();runner.run_next()
            translated=client.get(f'/api/submissions/{sid}/translation').json['questions'][0]
            report['results']['translation']=translated
            scoring_contract.validate_projection(translated['score_v2'])
            # Writing is an independent single synthetic item; never substitute a mocked result in live mode.
            task=post(client,'/api/tasks',dict(name='SYNTHETIC MASTER writing',questions=[
                dict(number=1,kind='essay',answer='',points=25,context=previous.WRITING_PROMPT,
                     writing_config=dict(key_points=previous.KEY_POINTS,requirements='邮件；介绍活动并解释喜欢原因。'))]),201)
            q=task['questions'][0]
            definition=draft_for_question(q)
            for dimension,entries in definition['score_bands'].items():
                entries[0]['description']={'content':'说明活动并解释原因，缺项或发展不足应降低本维建议分。',
                    'language':'语言准确自然且有适当变化；根据错误对理解的影响给分。',
                    'organization':'邮件符合目标读者与交际目的，组织清楚，衔接有效。'}[dimension]
            standard=publish(client,definition);bind(client,q['id'],standard)
            sid=post(client,f"/api/tasks/{task['id']}/submissions",dict(student_code='SYNTHETIC-WR'),201)['id']
            native=client.get(f'/api/submissions/{sid}/writing').json['questions'][0]
            post(client,f"/api/submissions/{sid}/reviews/{q['id']}/writing-confirm",dict(
                action='transcript',transcript=previous.WRITING_ANSWER,expected_revision=native['revision']))
            probe.stage='writing_grade'
            started=post(client,f'/api/submissions/{sid}/scoring-jobs',dict(request_key=uuid4().hex,question_ids=[q['id']]),202)
            runner.run_next();runner.run_next()
            written=client.get(f'/api/submissions/{sid}/writing').json['questions'][0]
            report['results']['writing']=written;scoring_contract.validate_projection(written['score_v2'])
            valid=all(q['score_v2']['execution_state']=='succeeded' and q['score_v2']['applicability']=='valid'
                      and q['score_v2']['suggested_score_cents'] is not None for q in report['results'].values())
            report['status']=('scoring_passed_rubric_failed' if continue_remaining else 'passed_structure') if valid and len(report['requests'])==3 else 'PARTIAL'
            report['paraphrase']=dict(accepted_without_deduction=translated['score_v2']['suggested_score_cents']==500,
                                     note='仅一个合成同义改写；不是教师一致性准确率。')
    except Exception as error:
        # Never store exception repr, configuration, environment or provider credentials.
        report.update(status='failed',error_code='rehearsal_incomplete')
    finally:
        previous.VERSIONS.clear();previous.VERSIONS.update(previous_versions)
        report['finished_at']=datetime.now(timezone.utc).isoformat()
        probe.save()
    return probe.public()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--use-test-account',action='store_true',help='只读借用已授权 test 账号配置，仅内存，不复制数据库或凭据')
    parser.add_argument('--continue-remaining',action='store_true',help='明确继续未执行的翻译/作文两项；保留失败记录，不重发细则，合计仍最多3次')
    args=parser.parse_args()
    if args.continue_remaining and not args.live:parser.error('--continue-remaining requires --live')
    if args.use_test_account and not args.live:parser.error('--use-test-account requires --live')
    try:report=run_rehearsal(live=args.live,use_test_account=args.use_test_account,continue_remaining=args.continue_remaining)
    except ValueError as error:
        print(json.dumps(dict(status='BLOCKED',reason=str(error))));return 2
    print(json.dumps(dict(status=report['status'],mode=report['mode'],requests=len(report['requests']),
        request_states=[r['status'] for r in report['requests']],report_path=report['report_path']),ensure_ascii=False))
    return 0 if report['status']=='passed_structure' else 1

if __name__=='__main__':raise SystemExit(main())
