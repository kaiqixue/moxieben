import json,unittest
import io
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import practice_direct as direct
import settings
import test_practice_workspace as base

CASES=json.loads((Path(__file__).parent/'tests/fixtures/essay_four_optional.json').read_text(encoding='utf-8'))

def essay_basis_definition(q,instructions=''):
    d=direct.draft_for_question(q);d['standard_type']='teacher_custom'
    d['source_metadata']=dict(source_version=direct.ESSAY_VERSION,scope='普通课堂直接AI建议，非官方考试档位；教师点击授权，未逐项人工审核')
    d['policy'].update(requirements=instructions,task_prompt=q.get('context',''),subcriteria=direct.content_requirements(q,instructions),special_cases=['意义优先，接受合理改写；同一根因不重复扣分。','内容遗漏只影响内容或语义，不作为独立语言/组织错误。','区分真正错误和可选润色，英美拼写差异不扣分。'])
    d['score_bands']={k:[dict(id='classroom_range',min_score_cents=0,max_score_cents=v,description='课堂建议连续分值预算，结合任务完成和实际质量评价，非官方档位。')] for k,v in d['dimensions'].items()}
    return direct.validate_for_publish(d)

def draft(optional=True):
    q=deepcopy(CASES[3 if optional else 1]['question'])
    return q,essay_basis_definition(q,'')

def response(optional=True):
    q,d=draft(optional)
    requirements=d['policy']['subcriteria']
    return dict(scores=dict(language=10,organization=5),reasons=dict(language='无语言错误。',organization='邮件结构清楚。'),feedback='邮件介绍活动清楚。',priority_action='可补充原因。',
        content_assessment=[dict(requirement_id=r['requirement_id'],verdict='met' if i==0 else 'missing',kind='none' if i==0 else 'omission',deduction=0 if i==0 or optional else 4,evidence='',reason='任务已完成。' if i==0 else '没有说明原因。') for i,r in enumerate(requirements)],
        comments=[dict(kind='content',requirement_id=requirements[-1]['requirement_id'],quote='I enjoy it.',explanation='可补充原因。',suggestion='I enjoy it because I can share ideas.')])

class EssayContentBasisTests(unittest.TestCase):
    def test_frozen_roles_and_prompt_do_not_require_teacher_rubric(self):
        q,d=draft()
        self.assertEqual([r['role'] for r in d['policy']['subcriteria']],['required','optional'])
        p=direct.prompt(q,d,CASES[3]['student_answer'])
        self.assertIn('content_assessment',p)
        self.assertIn('language',p)
        self.assertNotIn('coverage须逐项',p)
        self.assertEqual(d['dimensions'],dict(content=1000,language=1000,organization=500))

    def test_optional_omission_never_deducts_or_becomes_error(self):
        q,d=draft();raw=response();before=deepcopy(raw)
        result=direct.score(raw,d,CASES[3]['student_answer'])
        self.assertEqual(result['score'],25)
        self.assertEqual(result['errors'],[])
        self.assertTrue(result['optional_feedback'])
        self.assertEqual(raw,before)
        raw['scores']['content']=8.5
        raw['content_assessment'][-1]['deduction']=1.5
        result=direct.score(raw,d,CASES[3]['student_answer'])
        self.assertEqual(result['score'],25)
        self.assertEqual(result['model_component_scores_cents']['content'],850)
        self.assertTrue(result['content_adjustments'])

    def test_required_omission_and_independent_quality_language_organization_survive(self):
        q,d=draft(False);raw=response(False)
        self.assertEqual(direct.score(raw,d,CASES[1]['student_answer'])['score'],21)
        raw['scores'].update(language=9,organization=4)
        self.assertEqual(direct.score(raw,d,CASES[1]['student_answer'])['score'],19)
        q,d=draft();raw=response();raw['content_assessment'][0].update(verdict='partial',kind='underdeveloped',deduction=1,evidence='My favourite school activity is our reading club.',reason='独立构造：介绍活动的必答部分缺乏发展。')
        self.assertEqual(direct.score(raw,d,CASES[3]['student_answer'])['score'],24)

    def test_invalid_or_unexplained_scores_are_not_filled_in(self):
        q,d=draft()
        for defect in ('missing','duplicate','unknown_id','bad_deduction','no_quality_evidence','illegal_language'):
            raw=response()
            if defect=='missing':raw.pop('content_assessment')
            if defect=='duplicate':raw['content_assessment'].append(deepcopy(raw['content_assessment'][0]))
            if defect=='unknown_id':raw['content_assessment'][0]['requirement_id']='fake'
            if defect=='bad_deduction':raw['content_assessment'][0]['deduction']=11
            if defect=='no_quality_evidence':raw['content_assessment'][0].update(verdict='partial',kind='underdeveloped',deduction=1,evidence='invented')
            if defect=='illegal_language':raw['scores']['language']=11
            with self.subTest(defect=defect):
                if defect=='no_quality_evidence':
                    r=direct.score(raw,d,CASES[3]['student_answer'])
                    self.assertIsNone(r['score']);self.assertFalse(r['can_adopt'])
                else:
                    with self.assertRaises(ValueError):direct.score(raw,d,CASES[3]['student_answer'])

    def test_original_receipts_keep_original_scores(self):
        for c,score in zip(CASES,[25,21,24,23.5]):
            result=direct.score(c['raw_response'],c['standard'],c['student_answer'])
            self.assertEqual(result['score'],score)

    def test_unknown_and_teacher_explicit_role_keep_honest_boundaries(self):
        q,d=draft();raw=response();raw['content_assessment'][0].update(verdict='unknown',kind='none',deduction=0,reason='受控：无法判断是否介绍了实际活动。')
        self.assertIsNone(direct.score(raw,d,CASES[3]['student_answer'])['score'])
        d=essay_basis_definition(q,'[p2]: required')
        self.assertEqual(d['policy']['subcriteria'][1]['role'],'required')

class EssayContentWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post

    def test_one_click_same_question_optional_comments_and_failed_response(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        c=CASES[3]
        with patch('practice_direct.definition',side_effect=essay_basis_definition):
            p=self.post('/api/practice',dict(request_key='optional',kind='essay',points=25,requirements=c['question']['context'])).json
            first_standard=None
            for n,content,expected in [(0,True,2500),(1,True,2500),(2,False,None)]:
                if n:
                    p=self.post('/api/practice/'+str(p['id'])+'/reuse',dict(request_key='reuse-'+str(n),revision=p['revision'])).json
                    self.assertEqual(p['binding']['standard']['scoring_standard_id'],first_standard)
                root='/api/practice/'+str(p['id'])
                p=self.post(root+'/text',dict(transcript=c['student_answer'],verified=True,revision=p['revision'])).json
                raw=response();raw['scores']['content']=8.5;raw['content_assessment'][1]['deduction']=1.5
                if not content:raw.pop('content_assessment')
                body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode()
                config=dict(settings.AI_DEFAULTS,enabled=True,base_url='https://mock.invalid',api_key='mock-only',model='mock')
                with patch('settings.read_ai_review',return_value=config),patch('settings._open',return_value=io.BytesIO(body)) as provider:
                    started=self.post(root+'/grade',dict(request_key='grade-'+str(n),standard_mode='direct'))
                    self.assertEqual(started.status_code,202,started.json)
                    self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
                    self.assertEqual(p['projection']['suggested_score_cents'],expected,p.get('validation_failure'))
                    self.assertEqual(provider.call_count,1)
                    self.assertIsNone(p['standard_request'])
                    self.assertIsNone(p['projection']['teacher_final_score_cents'])
                    self.assertEqual(self.a.get(root).json['projection'],p['projection'])
                    self.assertEqual(provider.call_count,1)
                    if content:self.assertEqual(p['native']['ai_result']['errors'],[])
                    else:self.assertEqual(p['projection']['execution_state'],'failed')
                    self.assertEqual(self.b.get(root).status_code,404)
                if first_standard is None:first_standard=p['binding']['standard']['scoring_standard_id']

if __name__=='__main__':unittest.main()
