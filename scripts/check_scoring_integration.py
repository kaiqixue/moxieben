"""Synthetic scoring probe. Real API calls require --live; at most three, no retries.

Configure only the isolated teacher through the existing AI settings page:
python -m flask --app scripts.check_scoring_integration:create_isolated_app run --host 127.0.0.1 --port 5002
The factory disables automatic queue execution; the CLI processes its two single-unit jobs.
"""
import argparse
from contextlib import ExitStack, closing
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch
from uuid import uuid4
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

import scoring_contract
import settings
import translation_grading
import writing_grading

ISOLATED_ROOT=ROOT/'outputs/v2-score-p1-01-isolated'
# Fictitious local-only account, never used for production or real student data.
DEMO_EMAIL='score-v2-demo@example.invalid'
DEMO_PASSWORD='SyntheticScoreV2-Only-2026'
SOURCE='尽管天气很冷，他还是决定步行去学校。'
REFERENCE='Although it was very cold, he decided to walk to school.'
TRANSLATION='Despite the cold weather, he chose to go to school on foot.'
WRITING_PROMPT='Write an email to your friend about a school activity you enjoyed and explain why.'
WRITING_ANSWER=('Dear Alex,\nLast Friday, our class joined a school gardening activity. '
    'We was excited to plant flowers near the library. I worked with two classmates, '
    'and we helped each other carry water. I enjoyed the activity because it made our '
    'school greener and taught me how teamwork can solve problems. '
    'Would you like to join us next time?\nBest,\nSam')
KEY_POINTS=[dict(requirement_id='activity',text='Describe a school activity you enjoyed.'),
            dict(requirement_id='reason',text='Explain why you enjoyed the activity.')]
VERSIONS=dict(translation_rubric=translation_grading.RUBRIC_PROMPT_VERSION,
              translation_grade=translation_grading.PROMPT_VERSION,
              writing_grade=writing_grading.PROMPT_VERSION)
MOCK_RUBRIC=dict(criteria=[
    dict(id='concession',dimension='semantic',description='保留天气冷与仍去学校的让步关系',
         max_points_cents=200,allowed_levels=dict(full=200,partial=100,none=0),
         equivalent_expressions=['Although it was cold','Despite the cold weather']),
    dict(id='decision',dimension='semantic',description='决定步行去学校的完整含义',
         max_points_cents=200,allowed_levels=dict(full=200,partial=100,none=0),
         equivalent_expressions=['decided to walk to school','chose to go to school on foot']),
    dict(id='sentence',dimension='grammar',description='句法与时态',
         max_points_cents=100,allowed_levels=dict(full=100,partial=50,none=0))])
for criterion, phrase in zip(MOCK_RUBRIC['criteria'], ('尽管天气很冷','他还是决定步行去学校','决定')):
    start = SOURCE.index(phrase)
    criterion['source_span'] = dict(start=start, end=start+len(phrase), text=phrase)

MOCK_TRANSLATION=dict(criteria_results=[
    dict(criterion_id='concession',level='full'),dict(criterion_id='decision',level='full'),
    dict(criterion_id='sentence',level='full')],errors=[],
    feedback='两种表达都准确传达让步关系和步行去学校的决定。',confidence_level='high')
MOCK_WRITING=dict(components=dict(content=9,language=8,organization=4),
    errors=[dict(quote='We was',type='grammar',explanation='主语 we 应与 were 搭配。',suggestion='We were')],
    coverage=[dict(requirement_id='activity',verdict='met',evidence='our class joined a school gardening activity.'),
              dict(requirement_id='reason',verdict='met',evidence='it made our school greener and taught me how teamwork can solve problems.')],
    feedback='活动和原因清楚，邮件结构完整；请修正主谓一致并补充活动细节。',
    strengths=['活动与感受有明确联系。'],next_steps=['将 We was 改为 We were。','补充一次合作解决问题的具体过程。'])


class ProbeError(ValueError):
    pass


def create_isolated_app(directory=None):
    from app import create_app
    base=Path(directory or ISOLATED_ROOT).resolve()
    if not base.is_relative_to(ISOLATED_ROOT.resolve()):
        raise ProbeError('outside_isolated_directory')
    tenant=base/'tenant'
    marker=tenant/'synthetic-only.json'
    if tenant.exists() and any(tenant.iterdir()) and not marker.is_file():
        raise ProbeError('unmarked_database_directory')
    tenant.mkdir(parents=True,exist_ok=True)
    if marker.is_file() and json.loads(marker.read_text(encoding='utf-8'))!={'purpose':'P1-01-INTEGRATION-01-synthetic'}:
        raise ProbeError('invalid_isolation_marker')
    marker.write_text(json.dumps(dict(purpose='P1-01-INTEGRATION-01-synthetic')),encoding='utf-8')
    os.environ['MOXIEBEN_TENANT_DIR']=str(tenant)
    # Explicit DATA_DIR bypasses the daily local-data-dir pin without modifying it.
    return create_app(dict(DATA_DIR=str(tenant),TESTING=True,TEACHER_TENANT_MODE=True,
                           GRADING_JOBS_AUTOSTART=False))


def csrf_headers(client):
    with client.session_transaction() as session:
        return {'X-CSRF-Token':session['csrf_token']}


def demo_client(app):
    client=app.test_client()
    client.get('/teacher/login')
    with client.session_transaction() as session:
        token=session['csrf_token']
    response=client.post('/teacher/login',data=dict(email=DEMO_EMAIL,password=DEMO_PASSWORD,csrf_token=token))
    if response.status_code==401:
        response=client.post('/teacher/register',data=dict(name='Synthetic scoring teacher',
            email=DEMO_EMAIL,password=DEMO_PASSWORD,confirm_password=DEMO_PASSWORD,csrf_token=token))
    if response.status_code!=303:
        raise ProbeError('isolated_account_unavailable')
    client.get('/')
    return client


def mock_http_responses():
    """Only mock mode or tests consume these fixed HTTP replies."""
    return [io.BytesIO(json.dumps(dict(model='synthetic-model-revision',
        usage=dict(prompt_tokens=10,completion_tokens=20,total_tokens=30),
        choices=[dict(message=dict(content=json.dumps(body,ensure_ascii=False)),finish_reason='stop')]
    ),ensure_ascii=False).encode()) for body in (MOCK_RUBRIC,MOCK_TRANSLATION,MOCK_WRITING)]


class RequestProbe:
    """Observe the existing client, persisting each attempt before a possible paid call."""
    def __init__(self,report,path,original):
        self.report,self.path,self.original=report,Path(path),original
        self.stage=None
        self.secrets=set()

    def public(self):
        def redact(value):
            if isinstance(value,str):
                for secret in self.secrets:
                    value=value.replace(secret,'[REDACTED]')
                return value
            if isinstance(value,dict):
                return {redact(key):redact(item) for key,item in value.items()}
            if isinstance(value,list):
                return [redact(item) for item in value]
            return value
        return redact(self.report)

    def save(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temporary=self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(self.public(),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        temporary.replace(self.path)

    def __call__(self,config,raw,prompt,*args,**kwargs):
        if len(self.report['requests'])>=3:
            raise ProbeError('request_limit')
        if self.stage not in VERSIONS:
            raise ProbeError('unexpected_request_stage')
        if config.get('api_key'):
            self.secrets.add(config['api_key'])
        receipt=dict(stage=self.stage,model=config.get('model'),prompt_version=VERSIONS[self.stage],
                     status='requesting',usage='unavailable',started_at=datetime.now(timezone.utc).isoformat())
        self.report['requests'].append(receipt)
        self.save()
        metadata=kwargs.pop('response_metadata',{})
        try:
            result=self.original(config,raw,prompt,*args,**kwargs,response_metadata=metadata)
        except Exception as error:
            known=isinstance(error,settings.ModelResponseError)
            receipt.update(status='failed' if known else 'unknown',
                           error_code='provider_response_invalid' if known else 'provider_unconfirmed')
            if isinstance(metadata.get('usage'),dict):
                receipt['usage']=metadata['usage']
            self.save()
            if known:raise
            raise ProbeError('provider_unconfirmed') from None
        receipt.update(status='returned',raw_response=result,
                       reported_model=metadata.get('model'),
                       usage=metadata.get('usage') if isinstance(metadata.get('usage'),dict) else 'unavailable')
        self.save()
        return result


def run_demo(*,live=False,directory=None):
    base=Path(directory or ISOLATED_ROOT).resolve()
    if not base.is_relative_to(ISOLATED_ROOT.resolve()):
        raise ProbeError('outside_isolated_directory')
    path=base/'runs'/f'{uuid4().hex}.json'
    report=dict(mode='live' if live else 'mock',status='starting',request_limit=3,
                requests=[],results={},report_path=str(path))
    probe=RequestProbe(report,path,settings._chat)
    try:
        app=create_isolated_app(base if live else base/uuid4().hex)
        client=demo_client(app)
        database=Path(app.config['DATA_DIR'])/'dictation.sqlite3'
        public=client.get('/api/settings/ai-review').get_json()
        if live and not (public.get('base_url') and public.get('model') and public.get('api_key_configured')):
            report.update(status='not_run_unconfigured',reason_code='isolated_ai_configuration_missing',
                          next_step='Configure the isolated teacher at /api/settings/ai-review, then explicitly run --live.')
            probe.save()
            return probe.public()
        with closing(sqlite3.connect(database)) as conn:
            if conn.execute("SELECT 1 FROM grading_jobs WHERE state IN ('queued','running','interrupted')").fetchone():
                raise ProbeError('isolated_queue_not_idle')

        def post(url,body,status=200):
            response=client.post(url,json=body,headers=csrf_headers(client))
            if response.status_code!=status:
                report['business_failure']=dict(route=url,status=response.status_code,
                    error=(response.get_json(silent=True) or {}).get('error','request_rejected'))
                raise ProbeError('business_route_rejected')
            return response.get_json()

        def single_job(jid):
            # Two fixed steps: the sole frozen unit, then completion. No batch drain or retry loop.
            runner=app.extensions['grading_jobs']
            runner.run_next()
            first=client.get(f'/api/grading-jobs/{jid}').get_json()['job']
            if first['errors'] or first['state']=='failed' or first['completed']!=1:
                raise ProbeError('scoring_job_failed')
            runner.run_next()
            job=client.get(f'/api/grading-jobs/{jid}').get_json()['job']
            if job['state']!='done' or job['errors'] or job['total']!=1:
                raise ProbeError('scoring_job_incomplete')
            return job

        with ExitStack() as stack:
            if not live:
                stack.enter_context(patch('settings.read_ai_review',return_value=dict(
                    base_url='https://mock.invalid/v1',model='synthetic-model',api_key='mock-only')))
                stack.enter_context(patch('settings._open',side_effect=mock_http_responses()))
            stack.enter_context(patch('settings._chat',probe))
            probe.stage='translation_rubric'
            task=post('/api/tasks',dict(name='SYNTHETIC translation integration',questions=[
                dict(number=1,kind='sentence',scoring_mode='translation',
                     source_text=SOURCE,answer=REFERENCE,points=5)]),201)
            tid,qid=task['id'],task['questions'][0]['id']
            with closing(sqlite3.connect(database)) as conn:
                jid=conn.execute('SELECT id FROM grading_jobs WHERE task_id=? ORDER BY id DESC',(tid,)).fetchone()[0]
            single_job(jid)
            rubric=client.get(f'/api/questions/{qid}/translation-rubric').get_json()['rubric']
            if not rubric:
                raise ProbeError('rubric_missing')
            sid=post(f'/api/tasks/{tid}/submissions',dict(student_code='SYNTHETIC-T'),201)['id']
            # The existing single-submission queue requires a page even for checked typed text.
            # This generated placeholder is never OCR'd or sent to the model.
            image=io.BytesIO()
            Image.new('RGB',(64,64),'white').save(image,'PNG')
            uploaded=client.post(f'/api/submissions/{sid}/pages',
                data={'image':(io.BytesIO(image.getvalue()),'synthetic-placeholder.png')},
                headers=csrf_headers(client))
            uploaded.request.environ['wsgi.input'].close()
            if uploaded.status_code!=201:
                raise ProbeError('synthetic_page_rejected')
            q=client.get(f'/api/submissions/{sid}/translation').get_json()['questions'][0]
            post(f'/api/submissions/{sid}/reviews/{qid}/translation-confirm',
                 dict(action='transcript',transcript=TRANSLATION,expected_revision=q['revision'],request_key=uuid4().hex))
            probe.stage='translation_grade'
            jid=post(f'/api/submissions/{sid}/translation-jobs',dict(request_key=uuid4().hex),202)['job']['id']
            single_job(jid)
            translated=client.get(f'/api/submissions/{sid}/translation').get_json()['questions'][0]
            report['results']['translation']=translated
            projection=translated['score_v2']
            scoring_contract.validate_projection(projection)
            if projection['execution_state']!='succeeded' or projection['suggested_score_cents'] is None:
                raise ProbeError('translation_projection_not_valid')
            report['paraphrase']=dict(accepted_without_deduction=(
                translated['ai_result']['suggested_score_cents']==500 and not translated['ai_result']['errors']),
                note='Live evaluation has no fixed expected score; inspect errors and original evidence.')
            report['frozen_rubric']=rubric

            probe.stage='writing_grade'
            task=post('/api/tasks',dict(name='SYNTHETIC writing integration',questions=[
                dict(number=1,kind='essay',answer='',points=25,context=WRITING_PROMPT,
                     writing_config=dict(profile='custom',key_points=KEY_POINTS,
                                         requirements='使用邮件格式，介绍活动并解释喜欢的原因。'))]),201)
            qid=task['questions'][0]['id']
            sid=post(f"/api/tasks/{task['id']}/submissions",dict(student_code='SYNTHETIC-W'),201)['id']
            route=f'/api/submissions/{sid}/reviews/{qid}'
            q=client.get(f'/api/submissions/{sid}/writing').get_json()['questions'][0]
            post(route+'/writing-confirm',dict(action='transcript',expected_revision=q['revision'],transcript=WRITING_ANSWER))
            q=client.get(f'/api/submissions/{sid}/writing').get_json()['questions'][0]
            result=post(route+'/writing-grade',dict(expected_revision=q['revision']))
            writing=result['writing']['questions'][0]
            report['results']['writing']=writing
            projection=writing['score_v2']
            scoring_contract.validate_projection(projection)
            if projection['execution_state']!='succeeded' or projection['suggested_score_cents'] is None:
                raise ProbeError('writing_projection_not_valid')
            if not writing['ai_result']['errors']:
                report['annotation_check']='No annotation returned; teacher should inspect the deliberately included We was.'
            for current in (translated,writing):
                if current['score_v2']['teacher_final_score_cents'] is not None:
                    raise ProbeError('unexpected_teacher_confirmation')
            report['status']='passed_structure' if live else 'passed_mock'
    except ProbeError as error:
        report.update(status='failed',reason_code=str(error))
    except Exception:
        report.update(status='failed',reason_code='isolated_probe_error')
    probe.save()
    return probe.public()


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true',help='Use only the isolated teacher configuration, at most three requests.')
    args=parser.parse_args(argv)
    report=run_demo(live=args.live)
    print(json.dumps(dict(status=report['status'],requests=len(report.get('requests',[])),
                          report_path=report.get('report_path')),ensure_ascii=False))
    return 0 if report['status'] in ('passed_mock','passed_structure') else 2 if report['status']=='not_run_unconfigured' else 1


if __name__=='__main__':
    raise SystemExit(main())
