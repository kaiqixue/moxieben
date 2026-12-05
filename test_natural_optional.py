import io,json,unittest
from unittest.mock import patch
import practice_direct as direct
import settings
import test_practice_workspace as base

PREFIX='Write an email to your friend Tom naming your favourite school activity and stating when the club meets. '
ANSWER='Dear Tom, My favourite school activity is our reading club. It meets in the library. Best, Alex'

def question(suffix):return dict(kind='essay',points=25,context=PREFIX+suffix,writing_config={})

class NaturalOptionalTests(unittest.TestCase):
    def test_two_clear_forms_have_same_roles_and_same_controlled_score(self):
        for suffix in ('If you like, you can also explain why you enjoy the activity.','You may also mention why you like it.'):
            q=question(suffix);d=direct.definition(q,'')
            self.assertEqual([p['role'] for p in d['policy']['subcriteria']],['required','required','optional'])
            raw=dict(scores=dict(language=10,organization=5),reasons=dict(language='无语言错误。',organization='结构清楚。'),feedback='只缺开会时间。',priority_action='补开会时间。',content_assessment=[dict(requirement_id=r['requirement_id'],verdict='met' if i==0 else 'missing',kind='none' if i==0 else 'omission',deduction=3 if i==1 else 0,evidence='',reason='已介绍俱乐部。' if i==0 else '缺时间。' if i==1 else '选答未写，不扣。') for i,r in enumerate(d['policy']['subcriteria'])])
            self.assertEqual(direct.score(raw,d,ANSWER)['score'],22)

    def test_optional_negation_is_distinct_from_prohibition_and_real_ambiguity(self):
        for suffix in ("You don't have to explain why you like it.",'You do not have to explain why you like it.','You need not explain why you like it.','If you wish, you may explain why you like it.'):
            self.assertEqual(direct.definition(question(suffix),'')['policy']['subcriteria'][-1]['role'],'optional')
        self.assertEqual(direct.definition(question('Do not include personal contact details.'),'')['policy']['subcriteria'][-1]['role'],'required')
        for suffix in ('Perhaps explain why if appropriate.','If you like, you can explain why, but you must include a detailed argument.','You may not mention the reason.'):
            with self.subTest(suffix=suffix),self.assertRaisesRegex(ValueError,'不明确或混合要求'):
                direct.definition(question(suffix),'')

class NaturalOptionalWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post

    def test_clear_optional_reaches_one_call_and_ambiguous_stops_with_actionable_error(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        for suffix,clear in [('If you like, you can also explain why you enjoy the activity.',True),('Perhaps explain why if appropriate.',False)]:
            q=question(suffix)
            p=self.post('/api/practice',dict(request_key='case-'+str(clear),kind='essay',points=25,requirements=q['context'])).json
            root='/api/practice/'+str(p['id']);p=self.post(root+'/text',dict(transcript=ANSWER,verified=True,revision=p['revision'])).json
            config=dict(settings.AI_DEFAULTS,enabled=True,base_url='https://mock.invalid',model='mock',api_key='mock-only')
            with patch('settings.read_ai_review',return_value=config),patch('settings._open') as provider:
                if clear:
                    d=direct.definition(q,'');raw=dict(scores=dict(language=10,organization=5),reasons={},feedback='缺开会时间。',priority_action='补时间。',content_assessment=[dict(requirement_id=r['requirement_id'],verdict='met' if i==0 else 'missing',kind='none' if i==0 else 'omission',deduction=3 if i==1 else 0,evidence='',reason='受控要求判定。') for i,r in enumerate(d['policy']['subcriteria'])])
                    provider.return_value=io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode())
                started=self.post(root+'/grade',dict(request_key='grade',standard_mode='direct'))
                if clear:
                    self.assertEqual(started.status_code,202,started.json);self.app.extensions['grading_jobs'].drain()
                    got=self.a.get(root).json;self.assertEqual(got['projection']['suggested_score_cents'],2200);self.assertIsNone(got['projection']['teacher_final_score_cents']);self.assertEqual(provider.call_count,1)
                else:
                    self.assertEqual(started.status_code,409);self.assertIn('拆成',started.json['error']);self.assertIn('未发送',started.json['error']);provider.assert_not_called()

if __name__=='__main__':unittest.main()
