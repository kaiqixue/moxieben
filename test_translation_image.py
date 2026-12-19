"""Synthetic single-page direct grading. No actual images or provider calls."""
import io,json,re,unittest
from unittest.mock import patch
from PIL import Image
import test_practice_workspace as base
import settings

def reply():
    return dict(items=[dict(number=i,kind='translation',source_text=f'尽管下雨，他仍然步行去学校。第{i}题。（despite）',reference_answer='Despite the rain, he chose to walk to school.',student_answer='Despite the rain, he walk to school.',status='readable',grading=dict(score_unit='percent',scores=dict(semantic=100,grammar=80,completeness=100,expression=100),reasons=dict(semantic='意义准确',grammar='walk应为walks',completeness='指定词正确',expression='表达自然'),core_reversal=False,unreadable=False,feedback='有一处动词错误',priority_action='将walk改为walks',comments=[])) for i in (1,2,3)])

class TranslationImageTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post
    def upload(self,key='direct-page',client=None,extra=None):
        client=client or self.a
        token=re.search('name="csrf-token" content="([^"]+)"',client.get('/').text)[1]
        b=io.BytesIO();Image.new('RGB',(80,40),'white').save(b,'PNG');b.seek(0)
        data=dict(image=(b,'synthetic.png'),reference_answers='1. Despite the rain, he chose to walk to school.\n2. Despite the rain, he chose to walk to school.\n3. Despite the rain, he chose to walk to school.',request_key=key,kind='translation',points='5',requirements='接受合理改写');data.update(extra or {})
        return client.post('/api/practice/translation-image',data=data,headers={'X-CSRF-Token':token})
    def provider(self,value):
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value)))],usage=dict(total_tokens=30))).encode())
    def test_one_image_one_call_three_scores_saved_and_no_formal_grades(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(reply())) as model,patch('settings.recognize_selected') as ocr:
            r=self.upload();self.assertEqual(r.status_code,202,r.json);iid=r.json['id']
            self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(iid)).json
            self.assertEqual(out['state'],'succeeded',out)
            self.assertEqual([u['suggested_score_cents'] for u in out['items']],[470]*3)
            self.assertEqual(model.call_count,1);ocr.assert_not_called()
            sent=json.loads(model.call_args.args[0].data)['messages'][0]['content'];self.assertEqual(sum(x['type']=='image_url' for x in sent),1)
            self.assertIn('教师参考答案',sent[0]['text'])
            for u in out['items']:
                p=self.a.get('/api/practice/'+str(u['practice_id'])).json
                self.assertEqual(p['projection']['suggested_score_cents'],470,p)
                self.assertIsNone(p['projection']['teacher_final_score_cents'])
                self.assertFalse(p['transcript_verified'],'Machine reading must not claim human verification')
            self.a.get('/api/practice/translation-image/'+str(iid));self.upload();self.app.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,1)
            self.assertEqual(self.b.get('/api/practice/translation-image/'+str(iid)).status_code,404)
    def test_bad_one_item_does_not_hide_other_scores_and_keeps_receipt(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        value=reply();value['items'][1]['grading']['scores']['grammar']=900
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(value)) as model:
            r=self.upload();self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(r.json['id'])).json
            self.assertEqual([u['suggested_score_cents'] for u in out['items']],[470,None,470]);self.assertEqual(model.call_count,1)
            with self.app.extensions['grading_jobs'].db() as db:self.assertIn('900',db.execute('select result from practice_question_imports where id=?',(r.json['id'],)).fetchone()[0])
    def test_uncertain_request_is_never_automatically_resent(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=TimeoutError()) as model:
            r=self.upload();self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain()
            self.assertEqual(self.a.get('/api/practice/translation-image/'+str(r.json['id'])).json['state'],'unknown')
            self.upload();self.app.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,1)
    def test_missing_image_or_points_is_rejected_without_model(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('settings._open') as model:
            self.assertEqual(self.upload(extra=dict(points='0')).status_code,400)
            model.assert_not_called()
    def test_local_budget_block_is_a_clear_failure_not_unknown(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=settings.ModelResponseError('local_call_budget_exhausted')):
            r=self.upload();self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(r.json['id'])).json
            self.assertEqual(out['state'],'failed');self.assertIn('本次未发送',out['error'])
    def test_cap_display_keeps_original_dimensions_with_explanation(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        value=reply();value['items'][0]['grading'].update(core_reversal=True,scores=dict(semantic=0,grammar=100,completeness=100,expression=100))
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(value)):
            r=self.upload();self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(r.json['id'])).json['items'][0]
            self.assertEqual(out['suggested_score_cents'],200);self.assertEqual(out['component_reviews']['grammar']['score_cents'],150);self.assertIn('上限',out['score_cap_reason'])
    def test_duplicate_number_or_unreadable_row_never_fabricates_score(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        value=reply();value['items'][1]['number']=1;value['items'][2]['status']='unreadable'
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(value)) as model:
            r=self.upload();self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(r.json['id'])).json
            self.assertEqual([u['suggested_score_cents'] for u in out['items']],[None]*3)
            self.assertTrue(all(u.get('error') for u in out['items']));self.assertEqual(model.call_count,1)
    def test_saved_reply_replay_has_no_second_call_or_standard_version(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(reply())) as model:
            r=self.upload();iid=r.json['id'];self.app.extensions['grading_jobs'].drain()
            with self.app.extensions['grading_jobs'].db() as db:
                before=db.execute('select count(*) from scoring_attempts').fetchone()[0]
                db.execute("update practice_question_imports set state='requesting' where id=?",(iid,))
                db.execute("update grading_jobs set state='queued' where id=?",(r.json['job_id'],))
            self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(iid)).json
            self.assertEqual([u['suggested_score_cents'] for u in out['items']],[470]*3)
            with self.app.extensions['grading_jobs'].db() as db:self.assertEqual(db.execute('select count(*) from scoring_attempts').fetchone()[0],before)
            self.assertEqual(model.call_count,1)

    def test_translation_without_reference_queues_before_any_model_call(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('settings._open') as model:
            response=self.upload(extra=dict(reference_answers=''))
            self.assertEqual(response.status_code,202,response.get_data(as_text=True))
            model.assert_not_called()

    def test_reference_answer_image_is_sent_with_student_sheet_and_saved(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        key_image=io.BytesIO();Image.new('RGB',(60,30),'white').save(key_image,'PNG');key_image.seek(0)
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(reply())) as model:
            response=self.upload(extra=dict(reference_answers='',reference_image=(key_image,'answer.png')))
            self.assertEqual(response.status_code,202,response.json)
            self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(response.json['id'])).json
            self.assertEqual([u['suggested_score_cents'] for u in out['items']],[470]*3)
            content=json.loads(model.call_args.args[0].data)['messages'][0]['content']
            self.assertEqual(sum(x['type']=='image_url' for x in content),2)
            self.assertTrue(out.get('reference_image_url'))
            with self.a.get(out['reference_image_url']) as image_response:self.assertEqual(image_response.status_code,200)
            self.assertEqual(model.call_count,1)

    def test_one_missing_numbered_teacher_answer_does_not_block_other_questions(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        value=reply()
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(value)) as model:
            response=self.upload(extra=dict(reference_answers='1. Despite the rain, he chose to walk to school.\n3. Despite the rain, he chose to walk to school.'));self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(response.json['id'])).json
            self.assertEqual([u['suggested_score_cents'] for u in out['items']],[470,None,470])
            self.assertIn('题号',out['error'])
            self.assertEqual(out['state'],'failed')
            self.assertIn('第 2 题',out['items'][1]['error'])
            self.assertEqual(model.call_count,1)

    def test_essay_photo_uses_existing_25_point_standard_in_same_page_route(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        value=dict(items=[dict(number=1,kind='essay',source_text='Write an email to Sam about a school activity.',student_answer='Dear Sam, Last Friday, our class held a science fair in the school hall. I joined a team that built a small model of a wind-powered car. At first, the wheels kept slipping, and we disagreed about how to fix them. I suggested changing their angle, while my partner tested different materials. After several attempts, the car finally crossed the table. I enjoyed the activity because everyone shared ideas and learned from the others. It also showed me that cooperation means listening carefully, not simply dividing tasks. The fair made science feel practical and exciting. Would you like to come to our next fair on Thursday? We could explore the new projects together. I am sure you will find something interesting. Let me know if you can join us. Best, Li Hua.',status='readable',grading=dict(status='normal',components=dict(content=dict(band_id='b1',score=10,reason='覆盖任务并提供具体内容。',issues=[]),language=dict(band_id='b1',score=10,reason='表达清楚，语言准确。',issues=[]),organization=dict(band_id='b1',score=5,reason='结构清晰，衔接自然。',issues=[])),feedback='任务完成，表达清楚。',priority_action='可补充活动细节。',comments=[],radar=dict(relevance=90,development=85,vocabulary=80,grammar=90,variety=80,coherence=85,structure=90)))])
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(value)) as model:
            response=self.upload(extra=dict(kind='essay',points='25',reference_answers=''))
            self.assertEqual(response.status_code,202,response.json)
            self.app.extensions['grading_jobs'].drain()
            out=self.a.get('/api/practice/translation-image/'+str(response.json['id'])).json
            self.assertEqual(out['items'][0]['suggested_score_cents'],2500,out)
            self.assertEqual(out['items'][0]['native']['ai_result']['radar_indicators']['relevance'],90)
            practice=self.a.get('/api/practice/'+str(out['items'][0]['practice_id'])).json
            self.assertEqual(practice['projection']['suggested_score_cents'],2500)
            self.assertEqual(practice['source_import_id'],response.json['id'])
            self.assertEqual(practice['image_url'],'/api/practice/import-images/'+str(response.json['id']))
            self.assertIsNone(practice['projection']['teacher_final_score_cents'])
            self.assertEqual(model.call_count,1)

    def test_uploaded_single_question_photo_can_continue_as_page_without_reupload(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        created=self.post('/api/practice',dict(request_key='saved-photo-source',kind='translation',points=5,source_text='他喜欢阅读。',reference='He enjoys reading.')).json
        image=io.BytesIO();Image.new('RGB',(80,40),'white').save(image,'PNG')
        token=re.search('name="csrf-token" content="([^"]+)"',self.a.get('/').text)[1]
        saved=self.a.post('/api/practice/'+str(created['id'])+'/image',data=dict(image=(io.BytesIO(image.getvalue()),'saved.png')),headers={'X-CSRF-Token':token})
        self.assertEqual(saved.status_code,201,saved.json)
        body=dict(source_practice_id=str(created['id']),kind='translation',points='5',requirements='接受合理改写',reference_answers='1. Despite the rain, he chose to walk to school.\n2. Despite the rain, he chose to walk to school.\n3. Despite the rain, he chose to walk to school.',request_key='reuse-saved-photo')
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='synthetic-key',base_url='https://mock.invalid',model='mock-image')),patch('settings._open',side_effect=lambda *a,**k:self.provider(reply())) as model:
            response=self.a.post('/api/practice/translation-image',data=body,headers={'X-CSRF-Token':token})
            self.assertEqual(response.status_code,202,response.get_data(as_text=True))
            self.app.extensions['grading_jobs'].drain()
            result=self.a.get('/api/practice/translation-image/'+str(response.json['id'])).json
            self.assertEqual([item['suggested_score_cents'] for item in result['items']],[470]*3)
            self.assertEqual(model.call_count,1)

if __name__=='__main__':unittest.main()
