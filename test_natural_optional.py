import io,json,unittest
from unittest.mock import patch
import practice_direct as direct
import settings
import test_practice_workspace as base

PREFIX='Write an email to your friend Tom naming your favourite school activity and stating when the club meets. '
ANSWER='Dear Tom, My favourite school activity is our reading club. It meets in the library. Best, Alex'

def essay_basis_definition(q,instructions=''):
    d=direct.draft_for_question(q);d['standard_type']='teacher_custom'
    d['source_metadata']=dict(source_version=direct.ESSAY_VERSION,scope='普通课堂直接AI建议，非官方考试档位；教师点击授权，未逐项人工审核')
    d['policy'].update(requirements=instructions,task_prompt=q.get('context',''),subcriteria=direct.content_requirements(q,instructions),special_cases=['意义优先，接受合理改写；同一根因不重复扣分。','内容遗漏只影响内容或语义，不作为独立语言/组织错误。','区分真正错误和可选润色，英美拼写差异不扣分。'])
    d['score_bands']={k:[dict(id='classroom_range',min_score_cents=0,max_score_cents=v,description='课堂建议连续分值预算，结合任务完成和实际质量评价，非官方档位。')] for k,v in d['dimensions'].items()}
    return direct.validate_for_publish(d)

def question(suffix):return dict(kind='essay',points=25,context=PREFIX+suffix,writing_config={})

class NaturalOptionalTests(unittest.TestCase):
    def test_two_clear_forms_have_same_roles_and_same_controlled_score(self):
        for suffix in ('If you like, you can also explain why you enjoy the activity.','You may also mention why you like it.'):
            q=question(suffix);d=essay_basis_definition(q,'')
            self.assertEqual([p['role'] for p in d['policy']['subcriteria']],['required','required','optional'])
            raw=dict(scores=dict(language=10,organization=5),reasons=dict(language='无语言错误。',organization='结构清楚。'),feedback='只缺开会时间。',priority_action='补开会时间。',content_assessment=[dict(requirement_id=r['requirement_id'],verdict='met' if i==0 else 'missing',kind='none' if i==0 else 'omission',deduction=3 if i==1 else 0,evidence='',reason='已介绍俱乐部。' if i==0 else '缺时间。' if i==1 else '选答未写，不扣。') for i,r in enumerate(d['policy']['subcriteria'])])
            self.assertEqual(direct.score(raw,d,ANSWER)['score'],22)

    def test_optional_negation_is_distinct_from_prohibition_and_real_ambiguity(self):
        for suffix in ("You don't have to explain why you like it.",'You do not have to explain why you like it.','You need not explain why you like it.','If you wish, you may explain why you like it.'):
            self.assertEqual(essay_basis_definition(question(suffix),'')['policy']['subcriteria'][-1]['role'],'optional')
        self.assertEqual(essay_basis_definition(question('Do not include personal contact details.'),'')['policy']['subcriteria'][-1]['role'],'required')
        for suffix in ('Perhaps explain why if appropriate.','If you like, you can explain why, but you must include a detailed argument.','You may not mention the reason.'):
            with self.subTest(suffix=suffix),self.assertRaisesRegex(ValueError,'不明确或混合要求'):
                essay_basis_definition(question(suffix),'')

class NaturalOptionalWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post

    def test_clear_optional_reaches_one_call_and_ambiguous_stops_with_actionable_error(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('practice_direct.definition',side_effect=essay_basis_definition):
            for suffix,clear in [('If you like, you can also explain why you enjoy the activity.',True),('Perhaps explain why if appropriate.',False)]:
                q=question(suffix)
                p=self.post('/api/practice',dict(request_key='case-'+str(clear),kind='essay',points=25,requirements=q['context'])).json
                root='/api/practice/'+str(p['id']);p=self.post(root+'/text',dict(transcript=ANSWER,verified=True,revision=p['revision'])).json
                config=dict(settings.AI_DEFAULTS,enabled=True,base_url='https://mock.invalid',model='mock',api_key='mock-only')
                with patch('settings.read_ai_review',return_value=config),patch('settings._open') as provider:
                    if clear:
                        d=essay_basis_definition(q,'');raw=dict(scores=dict(language=10,organization=5),reasons={},feedback='缺开会时间。',priority_action='补时间。',content_assessment=[dict(requirement_id=r['requirement_id'],verdict='met' if i==0 else 'missing',kind='none' if i==0 else 'omission',deduction=3 if i==1 else 0,evidence='',reason='受控要求判定。') for i,r in enumerate(d['policy']['subcriteria'])])
                        provider.return_value=io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode())
                    started=self.post(root+'/grade',dict(request_key='grade',standard_mode='direct'))
                    if clear:
                        self.assertEqual(started.status_code,202,started.json);self.app.extensions['grading_jobs'].drain()
                        got=self.a.get(root).json;self.assertEqual(got['projection']['suggested_score_cents'],2200);self.assertIsNone(got['projection']['teacher_final_score_cents']);self.assertEqual(provider.call_count,1)
                    else:
                        self.assertEqual(started.status_code,409);self.assertIn('拆成',started.json['error']);self.assertIn('未发送',started.json['error']);provider.assert_not_called()

if __name__=='__main__':unittest.main()
