"""Whole-material parsing and durable batch rehearsal, synthetic/Mock only."""
import io,json,sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import practice_batch as batch
import settings
import test_practice_workspace as workspace
from scripts.practice_server import prompt_mock_open

QUESTIONS='\n'.join(f'{i}. 他喜欢阅读第{i}本书。' for i in range(1,6))
REFERENCES='\n'.join(f'{i}. He enjoys reading book {i}.' for i in range(1,6))
ANSWERS='\n'.join(f'{i}. He likes to read book {i}.' for i in range(1,6))
def materials(**kw):return dict(questions=QUESTIONS,reference=REFERENCES,answers=ANSWERS,combined='',**kw)

class BatchParserTests(unittest.TestCase):
    def test_reference_optional_but_numbered_when_supplied(self):
        parsed=batch.parse_materials(dict(materials(),reference=''),'translation',5,'questions')
        self.assertTrue(all(not r['question']['reference'] for r in parsed['rows']))
        with self.assertRaisesRegex(ValueError,'题号'):
            batch.parse_materials(dict(materials(),reference=REFERENCES.replace('2. ','8. ')),'translation',5,'questions')

    def test_five_questions_and_answers_are_paired_without_reusing_reference_as_student(self):
        d=batch.parse_materials(materials(),'translation',5)
        self.assertEqual(len(d['rows']),5);self.assertTrue(all(r['ready'] for r in d['rows']))
        self.assertIn('enjoys',d['rows'][0]['question']['reference']);self.assertIn('likes',d['rows'][0]['student_answer'])
    def test_combined_and_interleaved_materials_keep_roles_separate(self):
        m=dict(questions='',answers='',reference='',combined='题目\n'+QUESTIONS+'\n参考答案\n'+REFERENCES+'\n学生作答\n'+ANSWERS)
        self.assertEqual(sum(r['ready'] for r in batch.parse_materials(m,'translation',5)['rows']),5)
        m['combined']='1. 他喜欢阅读。\n参考译文：He enjoys reading.\n学生作答：He likes reading.'
        self.assertTrue(batch.parse_materials(m,'translation',5)['rows'][0]['ready'])
    def test_missing_duplicate_and_unnumbered_answers_never_shift_later_answers(self):
        m=materials();m['answers']='1. Answer one.\n3. Answer three.\n3. Duplicate three.\nMary answered without a number.'
        d=batch.parse_materials(m,'translation',5)
        self.assertFalse(d['rows'][1]['ready']);self.assertFalse(d['rows'][2]['ready'])
        self.assertEqual(len(d['answers']),4)
        self.assertEqual(d['rows'][0]['student_answer'],'Answer one.')
    def test_unlabelled_combined_answers_cannot_be_taken_as_teacher_reference(self):
        with self.assertRaises(ValueError):batch.parse_materials(dict(questions='',answers='',reference='',combined='题目\n1. 他来了。\n答案\n1. He came.'),'translation',5)

class BatchWorkflowTests(unittest.TestCase):
    post=workspace.PracticeTests.post
    def setUp(self):
        workspace.PracticeTests.setUp(self)
        p=patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='batch-mock',api_key='mock-only'))
        p.start();self.addCleanup(p.stop)
    def put(self,url,body):
        with self.a.session_transaction() as s:token=s['csrf_token']
        return self.a.put(url,json=body,headers={'X-CSRF-Token':token})
    def draft(self,kind='translation',m=None):
        r=self.post('/api/practice/batches',dict(request_key='draft-'+kind));self.assertEqual(r.status_code,201,r.json)
        url='/api/practice/batches/'+str(r.json['id'])
        r=self.put(url,dict(revision=r.json['revision'],materials=m or materials(),kind=kind,points=5 if kind=='translation' else 25,parse=True,teacher_prompt='接受合理改写。'))
        self.assertEqual(r.status_code,200,r.json)
        return url,r.json
    def test_five_units_use_existing_queue_and_repeat_start_does_not_rebill(self):
        url,d=self.draft();body=dict(revision=d['revision'],request_key='run-five',row_ids=[r['row_id'] for r in d['rows']])
        with patch('settings._open',side_effect=prompt_mock_open) as model:
            r=self.post(url+'/grade',body);self.assertEqual(r.status_code,202,r.json)
            self.app.extensions['grading_jobs'].drain()
            d=self.a.get(url).json;self.assertEqual(d['job']['completed'],5);self.assertEqual(d['job']['total'],5)
            self.assertEqual(d['job']['state'],'done');self.assertEqual(len(d['results']),5)
            self.assertTrue(all(x['projection']['suggested_score_cents']==500 for x in d['results']))
            self.assertTrue(all(x['projection']['teacher_final_score_cents'] is None for x in d['results']))
            self.assertEqual(model.call_count,10)
            self.assertEqual(self.post(url+'/grade',body).status_code,202)
            self.a.get(url);self.app.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,10)

    def test_five_direct_suggestions_are_saved_with_one_request_each(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        url,d=self.draft();body=dict(revision=d['revision'],request_key='natural-five',row_ids=[r['row_id'] for r in d['rows']])
        raw=dict(score_unit='percent',scores=dict(semantic=85.1,grammar=92.1,expression=100),reasons=dict(semantic='基本准确',grammar='语言正确',expression='表达准确'),core_reversal=False,unreadable=False,feedback='合成建议',priority_action='核对语义',comments=[],deduction_evidence=[
            dict(root_cause_id='r1',dimension='semantic',basis_kind='objective_error',student_quote='He likes',source_quote='他喜欢',explanation='构造语义扣分依据',correction='He enjoys'),
            dict(root_cause_id='r2',dimension='grammar',basis_kind='objective_error',student_quote='to read',source_quote='',explanation='构造语法扣分依据',correction='reading')])
        response=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))] )).encode()
        with patch('settings._open',side_effect=lambda *a,**kw:io.BytesIO(response)) as model:
            self.assertEqual(self.post(url+'/grade',body).status_code,202)
            self.app.extensions['grading_jobs'].drain();result=self.a.get(url).json
            self.assertEqual((result['job']['completed'],result['job']['total']),(5,5))
            self.assertEqual([x['projection']['suggested_score_cents'] for x in result['results']],[450]*5)
            self.assertTrue(all(x['projection']['teacher_final_score_cents'] is None for x in result['results']))
            self.a.get(url);self.assertEqual(model.call_count,5)
            self.assertEqual(self.post(url+'/grade',body).status_code,202)
            self.a.get(url);self.app.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,5)
    def test_pending_mapping_can_be_confirmed_permissions_revisions_and_images_checked(self):
        m=materials();m['answers']='1. One.\n3. Three.\nUnnumbered answer.'
        url,d=self.draft(m=m)
        missing=d['rows'][1];candidate=next(a for a in d['answers'] if a['number'] is None)
        r=self.put(url,dict(revision=d['revision'],row_id=missing['row_id'],answer_id=candidate['answer_id'],confirm=True))
        self.assertEqual(r.status_code,200,r.json);self.assertTrue(r.json['rows'][1]['ready'])
        self.assertEqual(self.put(url,dict(revision=d['revision'],teacher_prompt='changed')).status_code,409)
        self.assertEqual(self.post(url+'/grade',dict(revision=r.json['revision'],request_key='forged',row_ids=[missing['row_id']]),self.b).status_code,404)
        self.assertEqual(self.a.get(url).json['materials'],m)
    def test_writing_standard_then_scoring_continues_in_same_queue(self):
        m=dict(questions='题目要求：Write an email about a school activity.\n内容要点：Describe the activity\n内容要点：Explain why you enjoyed it',answers='Dear Sam, I enjoyed our school fair because we worked together to help others. Best, Alex',reference='',combined='')
        url,d=self.draft('essay',m);self.assertEqual(len(d['rows']),1)
        with patch('settings._open',side_effect=prompt_mock_open) as model:
            r=self.post(url+'/grade',dict(revision=d['revision'],request_key='writing-run',row_ids=[d['rows'][0]['row_id']]))
            self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain()
            d=self.a.get(url).json;self.assertEqual(d['job']['state'],'done')
            self.assertIsNotNone(d['results'][0]['projection']['suggested_score_cents']);self.assertEqual(model.call_count,1)
    def test_failed_and_unknown_units_are_not_resent_on_resume(self):
        url,d=self.draft()
        with patch('settings._open',side_effect=TimeoutError('synthetic')) as model:
            r=self.post(url+'/grade',dict(revision=d['revision'],request_key='timeout-run',row_ids=[d['rows'][0]['row_id']]))
            self.app.extensions['grading_jobs'].drain();p=self.a.get(url).json
            self.assertEqual(p['job']['completed'],1);failed=self.a.get('/api/practice/'+str(p['results'][0]['practice_id'])).json;self.assertEqual(failed['standard_request']['state'],'unknown');self.assertIsNone(failed['projection']['suggested_score_cents'])
            self.post('/api/grading-jobs/'+str(p['job']['id'])+'/resume',{});self.app.extensions['grading_jobs'].drain()
            self.assertEqual(model.call_count,1)
    def test_saved_material_change_invalidates_previous_pairing(self):
        url,d=self.draft();m=materials();m['answers']='1. New answer.'
        r=self.put(url,dict(revision=d['revision'],materials=m))
        self.assertEqual(r.status_code,200);self.assertFalse(any(x['ready'] for x in r.json['rows']))
        self.assertEqual(self.post(url+'/grade',dict(revision=r.json['revision'],request_key='stale',row_ids=[d['rows'][0]['row_id']])).status_code,409)
    def test_restart_waiting_child_is_resumed_without_creating_a_second_attempt(self):
        url,d=self.draft();r=self.post(url+'/grade',dict(revision=d['revision'],request_key='restart',row_ids=[d['rows'][0]['row_id']]))
        runner=self.app.extensions['grading_jobs'];runner.run_next()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            options=json.loads(conn.execute('SELECT options FROM grading_jobs WHERE id=?',(r.json['job']['id'],)).fetchone()[0]);conn.execute("UPDATE grading_jobs SET state='interrupted' WHERE id=?",(options['waiting_job'],))
        self.app.extensions['practice_batch_wake']()
        with patch('settings._open',side_effect=prompt_mock_open) as provider:
            runner.drain();self.assertEqual(provider.call_count,2)
        p=self.a.get(url).json;self.assertEqual(p['job']['completed'],1);self.assertEqual(p['results'][0]['projection']['suggested_score_cents'],500)
    def test_one_unknown_does_not_rebill_or_hide_other_successful_units(self):
        url,d=self.draft();n=0
        def model(request,**kw):
            nonlocal n
            n+=1
            if n==1:raise TimeoutError('synthetic')
            return prompt_mock_open(request,**kw)
        with patch('settings._open',side_effect=model):
            self.post(url+'/grade',dict(revision=d['revision'],request_key='mixed-result',row_ids=[r['row_id'] for r in d['rows']]))
            self.app.extensions['grading_jobs'].drain()
        p=self.a.get(url).json;self.assertEqual(n,9);self.assertEqual(p['job']['completed'],5)
        self.assertEqual(sum(r['projection']['suggested_score_cents'] is not None for r in p['results']),4)
    def test_application_restart_restores_waiting_writing_pipeline_and_detail_reuses_same_unit(self):
        from app import create_app
        m=dict(questions='题目要求：Write an email about an activity.\n内容要点：Describe the activity',answers='Dear Sam, I enjoyed our fair because we helped others. Best, Alex',reference='',combined='')
        url,d=self.draft('essay',m)
        detail=self.post(url+'/rows/'+d['rows'][0]['row_id']+'/detail',dict(revision=d['revision']))
        self.assertEqual(detail.status_code,200,detail.json)
        self.post(url+'/grade',dict(revision=d['revision'],request_key='restart-writing',row_ids=[d['rows'][0]['row_id']]))
        self.app.extensions['grading_jobs'].run_next()
        restored=create_app(dict(TESTING=True,DATA_DIR=self.tmp.name,TEACHER_TENANT_MODE=True,SCORE_V2_ENABLED=True,PRACTICE_ENABLED=True,GRADING_JOBS_AUTOSTART=False))
        with patch('settings._open',side_effect=prompt_mock_open) as model:restored.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,1)
        p=self.a.get(url).json;self.assertEqual(p['results'][0]['practice_id'],detail.json['practice_id']);self.assertEqual(p['job']['state'],'done')
    def test_resuming_waiting_parent_does_not_skip_unfinished_child(self):
        url,d=self.draft();r=self.post(url+'/grade',dict(revision=d['revision'],request_key='early-resume',row_ids=[d['rows'][0]['row_id']]))
        runner=self.app.extensions['grading_jobs'];runner.run_next()
        self.post('/api/grading-jobs/'+str(r.json['job']['id'])+'/resume',{});runner.run_next()
        p=self.a.get(url).json;self.assertEqual(p['job']['completed'],0);self.assertTrue(p['job']['waiting_for_child'])
        with patch('settings._open',side_effect=prompt_mock_open) as model:runner.drain();self.assertEqual(model.call_count,2)
        self.assertEqual(self.a.get(url).json['job']['completed'],1)
    def test_cloze_stable_slot_answers_and_summary_use_existing_engines(self):
        for kind,m in [('summary_cloze',dict(questions='The students {{s1}} together.\n阅读材料：Students worked together.\n参考答案：worked',answers='s1: worked',reference='',combined='')),
            ('summary',dict(questions='写作要求：Summarize the passage.\n原文材料：Students improved the garden together.\n内容要点：改善花园',answers='Students worked together to improve their garden.',reference='',combined=''))]:
            with self.subTest(kind=kind):
                url,d=self.draft(kind,m)
                self.assertTrue(d['rows'][0]['ready'],d['rows'][0]['issues'])
                with patch('settings._open',side_effect=prompt_mock_open):
                    r=self.post(url+'/grade',dict(revision=d['revision'],request_key='run-'+kind,row_ids=[d['rows'][0]['row_id']]))
                    self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain()
                p=self.a.get(url).json;self.assertIsNotNone(p['results'][0]['projection']['suggested_score_cents'],p['units'])
