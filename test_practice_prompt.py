"""Teacher prompt to rubric to the existing translation scorer; synthetic only."""
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import test_practice_workspace as workspace
from scripts.check_score_master import mock_open
import settings


class PromptTests(unittest.TestCase):
    post=workspace.PracticeTests.post
    make=workspace.PracticeTests.make
    def setUp(self):
        workspace.PracticeTests.setUp(self)
        self.config_patch=patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='prompt-mock',api_key='mock-only'))
        self.config_patch.start();self.addCleanup(self.config_patch.stop)
    def translation(self):
        p=self.make('translation').json
        response=self.post('/api/practice/'+str(p['id'])+'/text',dict(transcript='He likes reading.',verified=True,revision=p['revision']))
        self.assertEqual(response.status_code,200,response.json)
        return response.json

    def generate(self,p,request_key='rules-1',**extra):
        response=self.post('/api/practice/'+str(p['id'])+'/standard-requests',dict(request_key=request_key,revision=p['revision'],**extra))
        self.assertEqual(response.status_code,202,response.json)
        return response.json

    @staticmethod
    def rule_response(prompt):
        data=json.loads(prompt.split('题目数据：',1)[1]);source=data['source_text']
        total=int(data['points']*100);semantic=total*4//5
        return json.dumps(dict(criteria=[dict(id=identity,dimension=dimension,description=description,max_points_cents=budget,allowed_levels=dict(full=budget,partial=budget//2,none=0),source_span=dict(start=0,end=len(source),text=source),equivalent_expressions=['enjoys reading','likes reading'] if dimension=='semantic' else [],dedup_notes='同一根因不重复扣分') for identity,dimension,budget,description in [('meaning','semantic',semantic,'完整准确表达喜欢阅读；接受合理同义表达。'),('language_control','grammar',total-semantic,'独立语言形式准确，语义问题不重复扣分。')]],summary='语义准确优先，接受合理改写。',conflicts=[]),ensure_ascii=False)

    def test_prompt_generation_confirmation_grading_and_reuse(self):
        p=self.translation();root='/api/practice/'+str(p['id'])
        custom='允许合理改写；没有明确时间状语，不因现在时扣分。'
        saved=self.post(root+'/prompt',dict(teacher_prompt=custom,revision=p['revision']))
        self.assertEqual(saved.status_code,200,saved.json);p=saved.json
        config=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='prompt-mock',api_key='mock-only')
        with patch('settings.read_ai_review',return_value=config),patch.dict(self.app.extensions,translation_model=self.rule_response):
            task=self.generate(p)
            self.assertEqual(task['job']['total'],1)
            self.assertEqual(self.generate(p)['job']['id'],task['job']['id'])
            self.app.extensions['grading_jobs'].drain()
        p=self.a.get(root).json;prepared=p['standard_request']
        self.assertEqual(prepared['state'],'succeeded',prepared)
        self.assertIn(custom,prepared['input_snapshot']['teacher_prompt'])
        self.assertIsNone(p['binding']['standard'])
        self.assertIsNone(p['projection']['teacher_final_score_cents'])
        self.assertEqual(self.generate(p,'second-tab-key')['job']['id'],task['job']['id'])
        self.assertEqual(self.post(root+'/accept-standard',dict(request_id=prepared['id'],revision=p['revision'],acknowledged=False)).status_code,400)
        accepted=self.post(root+'/accept-standard',dict(request_id=prepared['id'],revision=p['revision'],acknowledged=True))
        self.assertEqual(accepted.status_code,200,accepted.json);p=accepted.json
        self.assertIn(custom,p['binding']['standard']['definition']['policy']['requirements'])
        self.assertIn('系统生成',p['binding']['standard']['review_note'])
        self.assertEqual(self.post(root+'/accept-standard',dict(request_id=prepared['id'],revision=prepared['practice_revision'],acknowledged=True)).status_code,200)
        calls=[]
        def capture(request,**kwargs):
            calls.append(json.loads(request.data)['messages'][0]['content'][0]['text'])
            return mock_open(request,**kwargs)
        with patch('settings.read_ai_review',return_value=config),patch('settings._open',side_effect=capture):
            response=self.post(root+'/grade',dict(request_key='grade-1',mode='missing'))
            self.assertEqual(response.status_code,202,response.json);self.app.extensions['grading_jobs'].drain()
        p=self.a.get(root).json;self.assertEqual(p['projection']['execution_state'],'succeeded')
        self.assertEqual(json.loads(calls[0].split('数据：',1)[1])['standard']['policy']['requirements'],custom)
        prior=p['binding']['standard']
        copied=self.post(root+'/reuse',dict(request_key='reuse-prompt',revision=p['revision'])).json
        self.assertEqual(copied['prompt_settings']['teacher_prompt'],custom)
        self.assertEqual(copied['binding']['standard'],prior)
        changed=self.post(root+'/prompt',dict(teacher_prompt='重点检查语义反转。',revision=p['revision']))
        self.assertEqual(changed.status_code,200,changed.json)
        self.assertIsNone(changed.json['binding']['standard'])
        self.assertEqual(changed.json['projection']['applicability'],'stale')
        self.assertEqual(len(changed.json['history']),1)

    def test_generated_source_quotes_are_located_without_changing_scores_or_raw(self):
        from practice_prompt import generated_definition
        p=self.translation();q=dict(p['question'],source_text='😀她喜欢阅读。她喜欢画画。')
        value=json.loads(self.rule_response('题目数据：'+json.dumps(q)))
        value['criteria'][0]['source_span']=dict(start=99,end=101,text='喜欢阅读')
        raw=json.dumps(value)
        result=generated_definition(raw,q,'');span=result['definition']['policy']['criteria'][0]['source_span']
        self.assertEqual(span,dict(start=2,end=6,text='喜欢阅读'))
        self.assertEqual(result['definition']['total_score_cents'],500)
        self.assertEqual(json.loads(raw)['criteria'][0]['source_span']['start'],99)
        self.assertTrue(result['source_anchor_corrections'])
        for quote in ('不存在','喜欢',''):
            value['criteria'][0]['source_span']=dict(start=None,end=None,text=quote)
            with self.subTest(quote=quote),self.assertRaises(ValueError):generated_definition(json.dumps(value),q,'')

    def test_saved_failed_rules_can_be_rechecked_without_provider_or_history_loss(self):
        from unittest.mock import Mock
        p=self.translation();root='/api/practice/'+str(p['id'])
        raw=json.loads(self.rule_response('题目数据：'+json.dumps(p['question'])))
        raw['criteria'][0]['source_span']['end']=1
        with patch.dict(self.app.extensions,translation_model=lambda _:json.dumps(raw)):
            self.generate(p)
            with patch('practice_prompt.generated_definition',side_effect=ValueError('synthetic old validator')):self.app.extensions['grading_jobs'].drain()
        prior=self.a.get(root).json['standard_request'];self.assertEqual(prior['state'],'failed')
        deny=Mock(side_effect=AssertionError('must not call model'))
        body=dict(request_id=prior['id'],revision=p['revision'])
        with patch.dict(self.app.extensions,translation_model=deny),patch('settings._chat',deny):
            r=self.post(root+'/recheck-standard',body)
            self.assertEqual(r.status_code,200,r.json)
            self.assertEqual(r.json['standard_request']['state'],'succeeded')
            self.assertIsNone(r.json['binding']['standard'])
            self.assertIsNone(r.json['projection']['teacher_final_score_cents'])
            self.assertEqual(self.post(root+'/recheck-standard',body).status_code,200)
            self.assertEqual(self.post(root+'/recheck-standard',body,self.b).status_code,404)
            deny.assert_not_called()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            records=[json.loads(r[0]) for r in conn.execute('SELECT snapshot FROM review_events WHERE submission_id=? AND question_id=? ORDER BY id',(p['submission_id'],p['question_id']))]
        self.assertEqual(sum(r.get('action')=='practice_standard_request' for r in records),1)
        self.assertTrue(any(r.get('state')=='failed' for r in records))
        self.assertTrue(any(r.get('revalidated_from_event_id')==prior['event_id'] for r in records))
        self.assertEqual(next(r['raw_response'] for r in records if r.get('action')=='practice_standard_receipt'),json.dumps(raw))
        changed=self.post(root+'/prompt',dict(teacher_prompt='检查遗漏。',revision=p['revision'])).json
        self.assertEqual(self.post(root+'/recheck-standard',dict(body,revision=changed['revision'])).status_code,409)

    def test_default_invalid_conflict_and_unknown_do_not_auto_publish_or_retry(self):
        p=self.translation();root='/api/practice/'+str(p['id'])
        self.assertTrue(p['prompt_settings']['default_prompt'])
        with patch.dict(self.app.extensions,translation_model=lambda _:(_ for _ in ()).throw(TimeoutError())):
            self.generate(p);self.app.extensions['grading_jobs'].drain()
        unknown=self.a.get(root).json['standard_request'];self.assertEqual(unknown['state'],'unknown')
        self.assertEqual(self.post(root+'/recheck-standard',dict(request_id=unknown['id'],revision=p['revision'])).status_code,409)
        self.assertEqual(self.post(root+'/standard-requests',dict(request_key='again',revision=p['revision'])).status_code,409)
        with patch.dict(self.app.extensions,translation_model=lambda _:'{invalid'):
            self.generate(p,'explicit-retry',retry_of=unknown['id'],acknowledge_possible_recharge=True);self.app.extensions['grading_jobs'].drain()
        failed=self.a.get(root).json['standard_request'];self.assertEqual(failed['state'],'failed')
        self.assertEqual(self.post(root+'/recheck-standard',dict(request_id=failed['id'],revision=p['revision'])).status_code,409)
        self.assertIsNone(self.a.get(root).json['binding']['standard'])
        self.assertEqual(self.post(root+'/prompt',dict(teacher_prompt='本题满分6分',revision=p['revision'])).status_code,400)
        self.assertEqual(self.b.get(root).status_code,404)
        self.assertEqual(self.post(root+'/standard-requests',dict(request_key='forged',revision=p['revision']),self.b).status_code,404)

    def test_invalid_budget_anchor_conflict_and_interrupted_recovery(self):
        p=self.translation();root='/api/practice/'+str(p['id'])
        variants=[dict(summary='预算冲突',conflicts=['内容4分加语法2分超过满分5分'],criteria=[])]
        valid=json.loads(self.rule_response('题目数据：'+json.dumps(p['question'])))
        budget=json.loads(json.dumps(valid));budget['criteria'][0]['max_points_cents']=999
        anchor=json.loads(json.dumps(valid));anchor['criteria'][0]['source_span']['text']='不存在'
        variants.extend([budget,anchor])
        prior=None
        for index,value in enumerate(variants):
            with patch.dict(self.app.extensions,translation_model=lambda _,v=value:json.dumps(v)):
                self.generate(p,'invalid-'+str(index),**(dict(retry_of=prior) if prior else {}));self.app.extensions['grading_jobs'].drain()
            state=self.a.get(root).json['standard_request']
            self.assertEqual(state['state'],'needs_review' if index==0 else 'failed',state)
            self.assertIsNone(self.a.get(root).json['binding']['standard'])
            prior=state['id']
        with patch.dict(self.app.extensions,translation_model=self.rule_response) as extensions:
            self.generate(p,'recoverable',retry_of=prior)
            with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
                pending=json.loads(conn.execute("SELECT snapshot FROM review_events WHERE json_extract(snapshot,'$.action')='practice_standard_request' ORDER BY id DESC LIMIT 1").fetchone()[0])
                for action,data in [('practice_standard_started',{}),('practice_standard_receipt',dict(raw_response=json.dumps(valid),usage={},error_code=''))]:
                    conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',(p['submission_id'],p['question_id'],'synthetic',json.dumps(dict(action=action,request_id=pending['request_id'],**data))))
            with patch.dict(self.app.extensions,translation_model=lambda _:self.fail('Saved receipt must recover without model call')):
                self.app.extensions['grading_jobs'].drain()
        self.assertEqual(self.a.get(root).json['standard_request']['state'],'succeeded')

    def test_interrupted_pending_and_started_jobs_resume_without_duplicate_requests(self):
        p=self.translation();root='/api/practice/'+str(p['id']);job=self.generate(p)['job']
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            conn.execute("UPDATE grading_jobs SET state='interrupted' WHERE id=?",(job['id'],))
        with patch.dict(self.app.extensions,translation_model=self.rule_response) as extensions:
            self.assertEqual(self.post(root+'/standard-requests',dict(request_key='new-duplicate',revision=p['revision'])).status_code,409)
            self.assertEqual(self.post('/api/grading-jobs/'+str(job['id'])+'/resume',{}).status_code,202)
            self.app.extensions['grading_jobs'].drain()
        self.assertEqual(self.a.get(root).json['standard_request']['state'],'succeeded')
        # A recorded send without a receipt must never be sent again by resume.
        p=self.post(root+'/prompt',dict(teacher_prompt='New synthetic instructions',revision=p['revision'])).json
        task=self.generate(p,'started-new')['job']
        request=self.a.get(root).json['standard_request']
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            conn.execute("UPDATE grading_jobs SET state='interrupted' WHERE id=?",(task['id'],))
            conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',(p['submission_id'],p['question_id'],'synthetic',json.dumps(dict(action='practice_standard_started',request_id=request['id']))))
        with patch.dict(self.app.extensions,translation_model=lambda _:self.fail('Interrupted send must not be repeated')):
            self.assertEqual(self.post('/api/grading-jobs/'+str(task['id'])+'/resume',{}).status_code,202)
            self.app.extensions['grading_jobs'].drain()
        self.assertEqual(self.a.get(root).json['standard_request']['state'],'unknown')

    def test_stale_response_is_saved_but_not_accepted(self):
        p=self.translation();root='/api/practice/'+str(p['id'])
        def changed_while_waiting(prompt):
            with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
                conn.execute('UPDATE questions SET translation_requirements=? WHERE id=?',('New synthetic requirement',p['question_id']))
            return self.rule_response(prompt)
        with patch.dict(self.app.extensions,translation_model=changed_while_waiting):
            self.generate(p);self.app.extensions['grading_jobs'].drain()
        prepared=self.a.get(root).json['standard_request'];self.assertTrue(prepared['stale'])
        self.assertEqual(self.post(root+'/accept-standard',dict(request_id=prepared['id'],revision=p['revision'],acknowledged=True)).status_code,409)
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            receipt=json.loads(conn.execute("SELECT snapshot FROM review_events WHERE json_extract(snapshot,'$.action')='practice_standard_receipt'").fetchone()[0])
            self.assertTrue(receipt['raw_response'])

    def test_automatic_trial_binding_never_claims_manual_review(self):
        p=self.translation();root='/api/practice/'+str(p['id'])
        with patch.dict(self.app.extensions,translation_model=self.rule_response):
            self.generate(p);self.app.extensions['grading_jobs'].drain()
        p=self.a.get(root).json
        accepted=self.post(root+'/accept-standard',dict(request_id=p['standard_request']['id'],revision=p['revision'],acknowledged=True,authorization_mode='automatic_trial'))
        self.assertEqual(accepted.status_code,200,accepted.json)
        standard=accepted.json['binding']['standard']
        self.assertIn('未人工',standard['review_note'])
        self.assertNotIn('教师已确认简要依据',standard['review_note'])
        self.assertIsNone(accepted.json['projection']['teacher_final_score_cents'])

    def test_completed_rules_are_not_projected_unknown_during_poll(self):
        p=self.translation();self.generate(p)
        app=self.app
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            conn.row_factory=sqlite3.Row
            record=conn.execute('SELECT * FROM practice_sessions WHERE id=?',(p['id'],)).fetchone()
            class FinishOnJobRead:
                finished=False
                def execute(inner,sql,args=()):
                    if 'SELECT * FROM grading_jobs WHERE id=?' in sql and not inner.finished:
                        inner.finished=True
                        app.extensions['grading_jobs'].drain()
                    return conn.execute(sql,args)
            with patch.dict(app.extensions,translation_model=self.rule_response):
                result=app.extensions['practice_standard_request'](FinishOnJobRead(),record)
            self.assertEqual(result['job']['state'],'done')
            self.assertEqual(result['state'],'succeeded')

    def test_writing_standard_generation_and_automatic_binding(self):
        for kind in ('essay','summary','summary_cloze'):
            with self.subTest(kind=kind):
                p=self.make(kind).json;root='/api/practice/'+str(p['id'])
                value=self.post(root+'/prompt',dict(teacher_prompt='允许合理改写。',revision=p['revision']))
                self.assertEqual(value.status_code,200,value.json);p=value.json
                self.assertEqual(self.post(root+'/text',dict(transcript='Students improved their garden.',verified=True,revision=p['revision'],slot_answers={'s1':'worked'})).status_code,200)
                p=self.a.get(root).json
                def response(prompt):
                    from scripts.practice_server import prompt_mock_open
                    from urllib.request import Request
                    return json.loads(prompt_mock_open(Request('https://mock.invalid',data=json.dumps(dict(messages=[dict(content=[dict(text=prompt)])])).encode())).read())['choices'][0]['message']['content']
                with patch.dict(self.app.extensions,translation_model=response):
                    self.generate(p,'rules-'+kind);self.app.extensions['grading_jobs'].drain()
                p=self.a.get(root).json;self.assertEqual(p['standard_request']['state'],'succeeded',p['standard_request'])
                self.assertIsNone(p['binding']['standard'])
                result=self.post(root+'/accept-standard',dict(request_id=p['standard_request']['id'],revision=p['revision'],acknowledged=True,authorization_mode='automatic_trial'))
                self.assertEqual(result.status_code,200,result.json)
                self.assertEqual(result.json['binding']['standard']['question_type'],kind)
