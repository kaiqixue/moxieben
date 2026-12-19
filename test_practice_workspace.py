"""Synthetic practice sessions must never enter real classroom records."""
import io
import json
import re
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from app import create_app
from scripts.check_score_master import mock_open
import settings

class PracticeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.app=create_app(dict(TESTING=True,DATA_DIR=self.tmp.name,TEACHER_TENANT_MODE=True,
            SCORE_V2_ENABLED=True,PRACTICE_ENABLED=True,GRADING_JOBS_AUTOSTART=False))
        self.a,self.b=self.app.test_client(),self.app.test_client()
        for client,email in ((self.a,'practice-a@example.test'),(self.b,'practice-b@example.test')):
            html=client.get('/teacher/register').text
            token=re.search('name="csrf_token" value="([^"]+)"',html)[1]
            self.assertEqual(client.post('/teacher/register',data=dict(csrf_token=token,name='Synthetic',email=email,password='Synthetic123',confirm_password='Synthetic123')).status_code,303)
    def post(self,path,body,client=None):
        client=client or self.a
        token=re.search('name="csrf-token" content="([^"]+)"',client.get('/').text)[1]
        return client.post(path,json=body,headers={'X-CSRF-Token':token})
    def make(self,kind='essay'):
        return self.post('/api/practice',dict(request_key='create-'+kind,kind=kind,points=25 if kind=='essay' else 5,
            source_text='他喜欢阅读。',reference='He enjoys reading.',requirements='Write about a school activity.',
            source_passage='Students improved the garden together.',key_points=['Describe an activity.'],template='The students {{s1}} together.'))
    def test_optional_translation_reference_in_both_modes(self):
        for direct in [False,True]:
            self.app.config['PRACTICE_DIRECT_ENABLED']=direct
            body=dict(kind='translation',source_text='1. 他来了。\n2. 他走了。',points=5,request_key='optional-ref-'+str(direct))
            self.assertEqual(self.post('/api/practice',dict(body,reference='1. Yes\n3. No')).status_code,400)
            result=self.post('/api/practice',body)
            self.assertIn(result.status_code,(200,201),result.json)
            self.assertFalse(result.json['question']['answer'])

    def test_question_image_import_is_private_validated_and_not_automatically_graded(self):
        def upload(key,client=None,data=None,extra=None):
            client=client or self.a
            token=re.search('name="csrf-token" content="([^"]+)"',client.get('/').text)[1]
            stream=io.BytesIO();Image.new('RGB',(80,40),'white').save(stream,'PNG')
            return client.post('/api/practice/import-image',data=dict(image=(io.BytesIO(data if data is not None else stream.getvalue()),'question.png'),request_key=key,**(extra or {})),headers={'X-CSRF-Token':token})
        with patch('settings.recognize_selected',return_value=dict(blocks=[dict(text='中文原题：他喜欢阅读。',x=0,y=0,width=80,height=40)])) as model:
            result=upload('question-image-1');self.assertEqual(result.status_code,200,result.json)
            self.assertEqual(result.json['state'],'succeeded')
            self.assertIn('他喜欢阅读',result.json['text'])
            self.assertEqual(upload('question-image-1').json['id'],result.json['id'])
            self.assertEqual(model.call_count,1)
        self.assertEqual(self.b.get(result.json['image_url']).status_code,404)
        with self.a.get(result.json['image_url']) as image:self.assertEqual(image.status_code,200)
        self.assertEqual(self.a.get('/api/practice').json['sessions'],[])
        with patch('settings.recognize_selected') as model:
            self.assertEqual(upload('invalid',data=b'not a PNG').status_code,400)
            model.assert_not_called()
        with patch('settings.recognize_selected',side_effect=TimeoutError()):
            unknown=upload('unknown-image').json;self.assertEqual(unknown['state'],'unknown')
        with patch('settings.recognize_selected') as model:
            self.assertEqual(upload('unknown-image').json['state'],'unknown')
            self.assertEqual(upload('another-key').status_code,409)
            model.assert_not_called()
        self.assertEqual(len(self.a.get('/api/practice/import-images').json['imports']),2)
        self.assertEqual(self.b.get('/api/practice/import-images').json['imports'],[])
        with patch('settings.recognize_selected') as model:
            self.assertEqual(self.a.post('/api/practice/import-image').status_code,403)
            model.assert_not_called()
        with patch('settings.recognize_selected',return_value=dict(blocks=[dict(text='Recovered text')])) as model:
            retried=upload('retry-unknown',extra=dict(retry_of=str(unknown['id']),acknowledge_possible_recharge='true'))
            self.assertEqual(retried.status_code,200,retried.json)
            self.assertEqual(retried.json['state'],'succeeded')
            self.assertEqual(model.call_count,1)
        with patch('settings.recognize_selected',side_effect=ValueError('sensitive-provider-detail')):
            failed=upload('failed-import')
            self.assertEqual(failed.json['state'],'failed')
            self.assertNotIn('sensitive-provider-detail',failed.text)

    def test_same_question_new_answer_reuses_standard_without_scores_or_transcript(self):
        p,_=self.prepare('essay');root='/api/practice/'+str(p['id'])
        result=self.post(root+'/reuse',dict(request_key='reuse-1',revision=p['revision']))
        self.assertEqual(result.status_code,201,result.json);new=result.json
        self.assertNotEqual(new['id'],p['id'])
        self.assertNotEqual(new['question_id'],p['question_id'])
        self.assertEqual(new['question']['writing_config'],p['question']['writing_config'])
        self.assertEqual(new['binding']['standard'],p['binding']['standard'])
        self.assertEqual(new['transcript'],'')
        self.assertEqual(new['history'],[])
        self.assertIsNone(new['projection']['suggested_score_cents'])
        self.assertIsNone(new['projection']['teacher_final_score_cents'])
        self.assertEqual(self.post(root+'/reuse',dict(request_key='reuse-1',revision=p['revision'])).json['id'],new['id'])
        self.assertEqual(self.post(root+'/reuse',dict(request_key='bad-revision',revision=-1)).status_code,409)
        self.assertEqual(self.post(root+'/reuse',dict(request_key='forged',revision=p['revision']),self.b).status_code,404)

    def test_reused_standard_scores_in_each_existing_engine(self):
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='reuse-mock',api_key='mock-only')),patch('settings._open',side_effect=mock_open):
            for kind in ('translation','summary','summary_cloze','essay'):
                with self.subTest(kind=kind):
                    original,_=self.prepare(kind)
                    response=self.post('/api/practice/'+str(original['id'])+'/reuse',dict(request_key='clone-'+kind,revision=original['revision']))
                    self.assertEqual(response.status_code,201,response.json);p=response.json;root='/api/practice/'+str(p['id'])
                    self.assertEqual(p['binding']['standard'],original['binding']['standard'])
                    self.assertEqual(p['transcript'],'')
                    saved=self.post(root+'/text',dict(transcript=original['transcript'],verified=True,revision=p['revision'],slot_answers={'s1':'worked'}))
                    self.assertEqual(saved.status_code,200,saved.json)
                    started=self.post(root+'/grade',dict(request_key='reuse-grade-'+kind,mode='missing'))
                    self.assertEqual(started.status_code,202,started.json)
                    self.app.extensions['grading_jobs'].drain()
                    result=self.a.get(root).json
                    self.assertEqual(result['projection']['execution_state'],'succeeded',result['history'])
                    self.assertEqual(len(result['history']),1)
                    self.assertIsNone(result['projection']['teacher_final_score_cents'])
    def test_create_is_private_idempotent_and_excluded_from_tasks(self):
        result=self.make();self.assertEqual(result.status_code,201,result.json)
        p=result.json
        self.assertEqual(self.make().json['id'],p['id'])
        self.assertEqual(self.a.get('/api/tasks').json['tasks'],[])
        self.assertEqual(self.b.get('/api/practice/'+str(p['id'])).status_code,404)
        self.assertEqual(self.b.get('/api/practice').json['sessions'],[])
        self.assertEqual(self.post('/api/tasks/'+str(p['task_id'])+'/assignments',dict(class_ids=[])).status_code,409)
        self.assertEqual(self.a.get('/tasks/'+str(p['task_id'])+'/grades.csv').status_code,409)
    def test_text_requires_confirmation_and_never_calls_ocr(self):
        made=self.make();self.assertEqual(made.status_code,201,made.json)
        root='/api/practice/'+str(made.json['id'])
        self.assertEqual(self.post(root+'/text',dict(transcript='I enjoyed the school fair.',revision=0)).status_code,400)
        with patch('settings.recognize_selected',side_effect=AssertionError('No OCR')):
            result=self.post(root+'/text',dict(transcript='I enjoyed the school fair.',revision=0,verified=True))
        self.assertEqual(result.status_code,200,result.json)
        self.assertIsNone(result.json['projection']['teacher_final_score_cents'])
        self.assertEqual(self.post(root+'/text',dict(transcript='Changed.',revision=0,verified=True)).status_code,409)
        self.assertEqual(self.post('/api/submissions/'+str(made.json['submission_id'])+'/reviews/'+str(made.json['question_id'])+'/writing-confirm',dict(action='manual',score=25)).status_code,409)
    def test_four_types_and_image_preserved_before_explicit_ocr(self):
        for kind in ('translation','summary','summary_cloze','essay'):
            result=self.make(kind);self.assertEqual(result.status_code,201,result.json)
        p=result.json;root='/api/practice/'+str(p['id'])
        stream=io.BytesIO();Image.new('RGB',(80,40),'white').save(stream,'PNG');stream.seek(0)
        token=re.search('name="csrf-token" content="([^"]+)"',self.a.get('/').text)[1]
        with patch('settings.recognize_selected',side_effect=AssertionError('Upload must not OCR')):
            upload=self.a.post(root+'/image',data={'image':(stream,'synthetic.png')},headers={'X-CSRF-Token':token})
        self.assertEqual(upload.status_code,201,upload.json)
        with patch('settings.recognize_selected',side_effect=ValueError('synthetic token must not leak')):
            failed=self.post(root+'/ocr',dict(request_key='ocr-1',image_id=upload.json['image_id']))
        self.assertEqual(failed.status_code,200,failed.json)
        self.assertEqual(failed.json['ocr_state'],'failed')
        self.assertNotIn('token must not leak',failed.text)
        with self.a.get(upload.json['url']) as image:self.assertEqual(image.status_code,200)
        with patch('settings.recognize_selected') as model:
            self.post(root+'/ocr',dict(request_key='ocr-1',image_id=upload.json['image_id']))
        model.assert_not_called()

    def prepare(self,kind):
        p=self.make(kind).json;root='/api/practice/'+str(p['id'])
        definition=p['binding']['draft'];definition['standard_type']='teacher_custom'
        for dimension,bands in definition['score_bands'].items():
            bands[0]['description']='合成演练审核：本题'+dimension+'以证据支持，完整准确给满分，部分满足按程度给分，缺失或错误为零。'
        if kind=='summary_cloze':
            template=p['question']['context'];start=template.index('{{s1}}')
            definition['policy']['slots']=[dict(slot_id='s1',position=0,start=start,end=start+6,expected_answer='worked',acceptable_answers=['cooperated'],total_score_cents=500,content_cents=250,language_cents=250,partial_content_cents=100,partial_language_cents=100)]
        published=self.post(root+'/standard',dict(definition=definition,acknowledged=True,review_note='合成测试审核，不是正式教师评分效度验收。',revision=p['revision']))
        self.assertEqual(published.status_code,200,published.json);p=published.json
        answer='He enjoys reading. 🙂' if kind=='translation' else 'Students worked together to improve the school garden. 🙂'
        saved=self.post(root+'/text',dict(transcript=answer,verified=True,revision=p['revision'],slot_answers={'s1':'worked'}))
        self.assertEqual(saved.status_code,200,saved.json)
        return saved.json,definition

    def test_four_engines_queue_evidence_history_and_no_formal_grades(self):
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='practice-mock',api_key='mock-only')),patch('settings._open',side_effect=mock_open) as provider,patch('settings.recognize_selected',side_effect=AssertionError('Text must not OCR')):
            for kind in ('translation','summary','summary_cloze','essay'):
                with self.subTest(kind=kind):
                    p,_=self.prepare(kind);root='/api/practice/'+str(p['id'])
                    body=dict(request_key='grade-'+kind,mode='missing')
                    started=self.post(root+'/grade',body);self.assertEqual(started.status_code,202,started.json)
                    self.assertEqual(self.post(root+'/grade',body).json['job']['id'],started.json['job']['id'])
                    self.app.extensions['grading_jobs'].drain()
                    p=self.a.get(root).json
                    self.assertEqual(p['projection']['execution_state'],'succeeded',p['history'])
                    self.assertEqual(p['projection']['suggested_score_cents'],2500 if kind=='essay' else 500,p['projection'])
                    self.assertIsNone(p['projection']['teacher_final_score_cents'])
                    self.assertEqual(len(p['history']),1)
                    self.assertTrue(p['history'][0]['receipts'])
                    for evidence in p['projection']['evidence']:
                        self.assertEqual(p['projection']['snapshots'][evidence['snapshot_ref']][evidence['start']:evidence['end']],evidence['quote'])
                    self.assertEqual(self.a.get(root,headers={'Cache-Control':'no-cache'}).json['projection'],p['projection'])
            self.assertEqual(provider.call_count,4)
        self.assertEqual(self.a.get('/api/tasks').json['tasks'],[])

    def test_input_change_keeps_history_and_comparison_separate(self):
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='practice-mock',api_key='mock-only')),patch('settings._open',side_effect=mock_open):
            p,_=self.prepare('essay');root='/api/practice/'+str(p['id'])
            self.assertEqual(self.post(root+'/grade',dict(request_key='first')).status_code,202)
            self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
            comparison=self.post(root+'/comparison',dict(score=20,reason='合成教师对照，内容应进一步展开。',revision=p['revision']))
            self.assertEqual(comparison.status_code,200,comparison.json);p=comparison.json
            self.assertIsNone(p['projection']['teacher_final_score_cents'])
            changed=self.post(root+'/text',dict(transcript='An entirely different answer.',verified=True,revision=p['revision']))
            self.assertEqual(changed.status_code,200,changed.json)
            self.assertEqual(changed.json['projection']['applicability'],'stale')
            self.assertIsNone(changed.json['projection']['suggested_score_cents'])
            self.assertEqual(len(changed.json['history']),1)
            self.assertEqual(changed.json['comparison']['score_cents'],2000)
            self.assertEqual(self.post('/api/submissions/'+str(p['submission_id'])+'/reviews/'+str(p['question_id']),dict(confirmed=True)).status_code,409)

    def test_unknown_model_and_invalid_response_not_reissued_or_scored(self):
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='practice-mock',api_key='mock-only')):
            p,_=self.prepare('essay');root='/api/practice/'+str(p['id'])
            with patch('settings._chat',side_effect=TimeoutError('mock timeout')) as model:
                self.assertEqual(self.post(root+'/grade',dict(request_key='unknown')).status_code,202)
                self.app.extensions['grading_jobs'].drain()
                p=self.a.get(root).json
                self.assertEqual(p['projection']['execution_state'],'unknown',p['history'])
                self.assertIsNone(p['projection']['suggested_score_cents'])
                skipped=self.post(root+'/grade',dict(request_key='unacknowledged-retry'))
                self.assertEqual(skipped.status_code,202,skipped.json)
                self.app.extensions['grading_jobs'].drain()
                self.assertEqual(len(self.a.get(root).json['history']),1)
                self.assertEqual(model.call_count,1)
            with patch('settings._chat',return_value='not JSON') as model:
                p=self.a.get(root).json
                retried=self.post(root+'/grade',dict(request_key='explicit-retry',mode='retry_unknown',retry_of_attempt_id=p['projection']['attempt_id'],expected_input_hash=p['native']['current_input_hash'],acknowledge_possible_recharge=True))
                self.assertEqual(retried.status_code,202,retried.json)
                self.app.extensions['grading_jobs'].drain()
                p=self.a.get(root).json
                self.assertEqual(p['projection']['execution_state'],'failed',p['history'])
                self.assertIsNone(p['projection']['suggested_score_cents'])
                self.assertEqual(len(p['history']),2)
                self.assertEqual(model.call_count,1)

    def test_ocr_unknown_explicit_retry_and_history(self):
        p=self.make().json;root='/api/practice/'+str(p['id']);stream=io.BytesIO();Image.new('RGB',(80,40),'white').save(stream,'PNG');stream.seek(0)
        token=re.search('name="csrf-token" content="([^"]+)"',self.a.get('/').text)[1]
        upload=self.a.post(root+'/image',data={'image':(stream,'synthetic.png')},headers={'X-CSRF-Token':token}).json
        with patch('settings.recognize_selected',side_effect=TimeoutError()) as ocr:
            p=self.post(root+'/ocr',dict(request_key='ocr-timeout',image_id=upload['image_id'])).json
            self.assertEqual(p['ocr_state'],'unknown')
            self.assertEqual(self.post(root+'/ocr',dict(request_key='ocr-new',image_id=upload['image_id'])).status_code,409)
            self.assertEqual(ocr.call_count,1)
        with patch('settings.recognize_selected',return_value=dict(blocks=[dict(text='QUESTION HEADER\nStudents worked together.',x=0,y=0,width=80,height=40)])) as ocr:
            done=self.post(root+'/ocr',dict(request_key='ocr-retry',image_id=upload['image_id'],acknowledge_possible_recharge=True))
            self.assertEqual(done.json['ocr_state'],'succeeded',done.json)
            p=self.a.get(root).json
            self.assertEqual(p['transcript'],'')
            self.assertIn('QUESTION HEADER',p['ocr_result']['text'])
            self.assertEqual(len(p['ocr_history']),2)
            self.assertEqual(ocr.call_count,1)
            replay=self.post(root+'/ocr',dict(request_key='ocr-timeout',image_id=upload['image_id']))
            self.assertEqual(replay.json['ocr_state'],'unknown')
            self.assertEqual(ocr.call_count,1,'Old request IDs replay saved receipts, never call again')
            self.assertEqual(self.post(root+'/ocr',dict(request_key='ocr-retry',image_id=999999)).status_code,409)

    def test_standard_and_request_permissions(self):
        p=self.make().json;root='/api/practice/'+str(p['id']);definition=p['binding']['draft']
        self.assertEqual(self.post(root+'/standard',dict(definition=definition,acknowledged=True,review_note='mock',revision=0)).status_code,400)
        self.assertEqual(self.a.post(root+'/grade',json=dict(request_key='csrf')).status_code,403)
        self.assertEqual(self.post(root+'/text',dict(transcript='x',verified=True,revision=0),self.b).status_code,404)
        self.assertEqual(self.post('/api/questions/'+str(p['question_id'])+'/scoring-standard',dict(expected_revision=0)).status_code,409)

if __name__=='__main__':unittest.main()
