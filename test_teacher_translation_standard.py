import unittest
import io,json
from unittest.mock import patch
import practice_direct as direct
import settings
import test_practice_workspace as workspace

class TeacherTranslationStandardTests(unittest.TestCase):
    def question(self,source='尽管很冷，他步行去了学校。（despite）'):
        return dict(kind='sentence',scoring_mode='translation',points=5,source_text=source,answer='',translation_requirements='',variants='[]')
    def test_four_weights_and_no_keyword_variant(self):
        with_word=direct.definition(self.question(),'');without=direct.definition(self.question('尽管很冷，他步行去了学校。'),'')
        self.assertEqual(with_word['dimensions'],dict(semantic=175,grammar=150,completeness=100,expression=75))
        self.assertEqual(without['dimensions'],dict(semantic=235,grammar=190,completeness=0,expression=75))
        self.assertIn('despite',direct.prompt(self.question(),with_word,'Despite the cold, he walked to school.'))
    def test_arbitrary_total_and_rounding(self):
        q=self.question();q['points']=10
        self.assertEqual(direct.definition(q,'')['dimensions'],dict(semantic=350,grammar=300,completeness=200,expression=150))
        q['points']=7
        dims=direct.definition(q,'')['dimensions']
        self.assertEqual(dims,dict(semantic=245,grammar=210,completeness=140,expression=105))
        q['points']=3.33
        self.assertEqual(sum(direct.definition(q,'')['dimensions'].values()),333)
    def test_percentage_protocol_uses_fixed_unit_for_any_total(self):
        for total,expected in [(5,474),(10,946),(7,662)]:
            q=self.question();q['points']=total;d=direct.definition(q,'')
            raw=dict(score_unit='percent',scores=dict(semantic=94,grammar=95,completeness=100,expression=88),core_reversal=False,unreadable=False)
            with self.subTest(total=total):self.assertEqual(direct.score(raw,d,'Despite the cold, he walked to school.')['suggested_score_cents'],expected)
    def test_percentage_protocol_rejects_missing_or_invalid_unit(self):
        d=direct.definition(self.question(),'')
        raw=dict(scores=dict(semantic=94,grammar=95,completeness=100,expression=88),core_reversal=False,unreadable=False)
        with self.assertRaises(ValueError):direct.score(raw,d,'Despite the cold, he walked to school.')
        for invalid in (-1,101,True):
            with self.subTest(value=invalid),self.assertRaises(ValueError):direct.score(dict(raw,score_unit='percent',scores=dict(raw['scores'],grammar=invalid)),d,'Despite the cold, he walked to school.')
    def test_valid_components_and_optional_bad_annotation(self):
        d=direct.definition(self.question(),'');raw=dict(score_unit='percent',scores=dict(semantic=80,grammar=100,completeness=100,expression=100),core_reversal=False,unreadable=False,feedback='基本准确',comments=[dict(quote='fake',explanation='bad',suggestion='bad')])
        out=direct.score(raw,d,'Despite the cold, he walked to school.')
        self.assertEqual(out['suggested_score'],4.65);self.assertEqual(out['discarded_annotations'],1)
    def test_core_reversal_cap_and_component_sum(self):
        d=direct.definition(self.question(),'');raw=dict(score_unit='percent',scores=dict(semantic=20,grammar=100,completeness=100,expression=100),core_reversal=True,unreadable=False,feedback='反译',comments=[])
        out=direct.score(raw,d,'Despite the cold, he did not walk to school.')
        self.assertEqual(out['suggested_score'],2);self.assertEqual(sum(round(out[k+'_score']*100) for k in ('semantic','grammar','completeness','expression')),200)
        self.assertTrue(out['score_cap_applied'])
    def test_legacy_frozen_standard_remains_legacy(self):
        d=direct.definition(self.question(),'');d['source_metadata']['source_version']=direct.NATURAL_SCORE_VERSION
        raw=dict(scores=dict(semantic=1,grammar=1,completeness=1,expression=.5),feedback='旧记录')
        self.assertEqual(direct.score(raw,d,'He went to school.')['suggested_score'],3.5)
    def test_unreadable_and_exact_source_copy_caps(self):
        q=self.question();d=direct.definition(q,'')
        raw=dict(score_unit='percent',scores=dict(semantic=100,grammar=100,completeness=100,expression=100),core_reversal=False,unreadable=True)
        self.assertEqual(direct.score(raw,d,'???')['suggested_score'],.5)
        raw['unreadable']=False
        self.assertEqual(direct.score(raw,d,q['source_text'])['suggested_score'],0)

class TeacherTranslationWorkflowTests(unittest.TestCase):
    setUp=workspace.PracticeTests.setUp
    post=workspace.PracticeTests.post
    def test_single_real_dto_preserves_model_score_and_teacher_final(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        p=self.post('/api/practice',dict(request_key='teacher-rubric',kind='translation',points=5,source_text='尽管天气冷，他步行去了学校。（despite）')).json
        root='/api/practice/'+str(p['id']);p=self.post(root+'/text',dict(transcript='Despite the cold, he walked to school.',verified=True,revision=p['revision'])).json
        value=dict(score_unit='percent',scores=dict(semantic=80,grammar=100,completeness=100,expression=100),reasons=dict(semantic='轻微差异',grammar='正确',completeness='正确',expression='自然'),core_reversal=False,unreadable=False,feedback='合成建议',comments=[],deduction_evidence=[dict(root_cause_id='r1',dimension='semantic',basis_kind='objective_error',student_quote='the cold',source_quote='天气冷',explanation='轻微差异测试依据',correction='cold weather')])
        body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value)))])).encode()
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(body)) as model:
            self.assertEqual(self.post(root+'/grade',dict(request_key='teacher-grade',standard_mode='direct')).status_code,202)
            self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
            self.assertEqual(p['projection']['suggested_score_cents'],465,p.get('validation_failure'))
            self.assertEqual(p['projection']['scoring_dimensions'],dict(semantic=175,grammar=150,completeness=100,expression=75))
            self.assertIsNone(p['projection']['teacher_final_score_cents'])
            self.a.get(root);self.assertEqual(model.call_count,1)

if __name__=='__main__':unittest.main()
