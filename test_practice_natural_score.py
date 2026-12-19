import unittest
import io,json
from unittest.mock import patch
import practice_direct as direct
import test_practice_workspace as base
import settings


class NaturalScoreTests(unittest.TestCase):
    def setUp(self):
        q=dict(kind='sentence',scoring_mode='translation',points=5,source_text='他去了学校。',answer='',translation_requirements='',variants='[]')
        self.standard=direct.definition(q,'')
        self.standard['source_metadata']['source_version']=direct.NATURAL_SCORE_VERSION
        self.standard['dimensions']=dict(semantic=300,grammar=100,completeness=0,expression=100)
        self.raw=dict(scores=dict(semantic=2,grammar=.75,expression=1),reasons=dict(semantic='遗漏行为',grammar='语法有误',expression='表达通顺'),feedback='基本达意',priority_action='补充动作',comments=[dict(quote='虚构的引文',explanation='示例',suggestion='改')])

    def test_valid_score_with_bad_optional_comment_still_returns_score(self):
        result=direct.score(self.raw,self.standard,'He go school.')
        self.assertEqual(result['suggested_score'],3.75)
        self.assertEqual(result['discarded_annotations'],1)

    def test_reject_illegal_or_missing_scores(self):
        for bad in (-1,4,True):
            raw=dict(self.raw,scores=dict(semantic=bad,grammar=.75,expression=1))
            with self.subTest(bad=bad),self.assertRaises(ValueError):direct.score(raw,self.standard,'He go school.')
        with self.assertRaises(ValueError):direct.score(dict(self.raw,scores={'grammar':1}),self.standard,'He go school.')

    def test_essay_reference_optional(self):
        q=dict(kind='essay',scoring_mode='strict',points=25,context='Write an email about your school.',answer='',writing_config={})
        d=direct.definition(q,'');d['source_metadata']['source_version']=direct.NATURAL_SCORE_VERSION
        raw=dict(scores=dict(content=8,language=9,organization=4),feedback='符合要求',priority_action='补充细节')
        self.assertEqual(direct.score(raw,d,'Dear Sam, welcome to my school.')['score'],21)

class NaturalWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post
    def test_translation_and_essay_once_persist_without_formal_score(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        cases=[('translation','他去了学校。','He went to school.',5,dict(semantic=85.1,grammar=92.1,expression=100),450),('essay','Write an email about your school.','Dear Sam, welcome to my school.',25,dict(content=8,language=9,organization=4),2100)]
        for kind,question,answer,total,scores,expected in cases:
            with self.subTest(kind=kind):
                p=self.post('/api/practice',dict(request_key=kind,kind=kind,points=total,source_text=question if kind=='translation' else '',requirements=question if kind=='essay' else '')).json
                root='/api/practice/'+str(p['id']);p=self.post(root+'/text',dict(transcript=answer,verified=True,revision=p['revision'])).json
                value=dict(scores=scores,feedback='合成建议',priority_action='检查',comments=[])
                if kind=='translation':
                    value.update(score_unit='percent',core_reversal=False,unreadable=False,deduction_evidence=[
                        dict(root_cause_id='r1',dimension='semantic',basis_kind='objective_error',student_quote='went',source_quote='去了',explanation='构造语义扣分测试依据',correction='goes'),
                        dict(root_cause_id='r2',dimension='grammar',basis_kind='objective_error',student_quote='to school',source_quote='',explanation='构造语法扣分测试依据',correction='to the school')])
                else:
                    from test_essay_bands import reply
                    value=reply();expected=1500 # Under 50% of required length: content capped at 2, plus total -2.
                body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value)))] )).encode()
                with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(body)) as provider:
                    self.assertEqual(self.post(root+'/grade',dict(request_key='grade-'+kind,standard_mode='direct')).status_code,202)
                    self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json;again=self.a.get(root).json
                    self.assertEqual(p['projection']['suggested_score_cents'],expected,p.get('validation_failure'))
                    self.assertEqual(again['projection']['suggested_score_cents'],expected)
                    self.assertIsNone(p['projection']['teacher_final_score_cents']);self.assertEqual(provider.call_count,1)

if __name__=='__main__':unittest.main()
