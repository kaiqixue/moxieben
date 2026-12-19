import unittest
import io,json
from unittest.mock import patch
import settings,test_practice_workspace as base
import practice_direct as direct

QUESTION='Write an email to Sam introducing a school activity and explaining why you enjoyed it. Invite Sam to join next time.'
ANSWER='Dear Sam, We was happy at the school fair. I enjoyed it because we helped others. Please join next time. Best, Alex'
class EssayTextTests(unittest.TestCase):
    def setUp(self):
        self.q=dict(kind='essay',scoring_mode='strict',points=25,context=QUESTION,answer='',writing_config={})
        self.d=direct.definition(self.q,'')
        self.d['source_metadata']['source_version']=direct.ESSAY_TEXT_VERSION
    def score(self,items,text=ANSWER):return direct.score(dict(deductions=items,feedback='合成评价',priority_action='先改一处',comments=[]),self.d,text)
    def grammar(self,dimension='language'):
        return dict(dimension=dimension,kind='grammar',percent=10,quote='We was happy',correction='We were happy',reason='主谓一致')
    def omission(self):return dict(dimension='content',kind='task_omission',percent=40,task_quote='explaining why you enjoyed it',reason='没有说明喜欢原因')
    def test_baseline_missing_grammar_both(self):
        for items,expected in [([],25),([self.omission()],21),([self.grammar()],24),([self.omission(),self.grammar()],20)]:
            with self.subTest(items=items):self.assertEqual(self.score(items)['score'],expected)
    def test_same_grammar_under_two_dimensions_only_charged_once(self):
        r=self.score([self.grammar(),self.grammar('organization')])
        self.assertEqual(r['score'],24);self.assertEqual(r['components'],dict(content=10,language=9,organization=5))
    def test_same_omission_under_language_only_charges_content(self):
        item=self.omission();wrong=dict(item,dimension='language')
        r=self.score([item,wrong]);self.assertEqual(r['components'],dict(content=6,language=10,organization=5))
    def test_optional_omission_is_feedback_only(self):
        self.q['context']='Write an email about a school activity. You may also explain why you enjoyed it.'
        d=direct.definition(self.q,'')
        d['source_metadata']['source_version']=direct.ESSAY_TEXT_VERSION
        item=dict(self.omission(),task_quote='You may also explain why you enjoyed it.',required=False)
        self.assertEqual(direct.score(dict(deductions=[item]),d,ANSWER)['score'],25)
    def test_bad_optional_annotation_does_not_hide_scores(self):
        r=direct.score(dict(deductions=[],comments=[dict(quote='invented',explanation='bad',suggestion='bad')]),self.d,ANSWER)
        self.assertEqual(r['score'],25);self.assertEqual(r['discarded_annotations'],1)
    def test_display_uses_one_annotation_for_same_edit_with_different_quote_sizes(self):
        comment=dict(quote='We was happy at the school fair.',explanation='主谓一致',suggestion='We were happy at the school fair.')
        r=direct.score(dict(deductions=[self.grammar()],comments=[comment]),self.d,ANSWER)
        self.assertEqual(r['score'],24);self.assertEqual(len(r['errors']),1)
    def test_illegal_deduction_rejected_and_reference_not_a_requirement(self):
        for bad in (-1,101,True):
            with self.subTest(bad=bad),self.assertRaises(ValueError):self.score([dict(self.grammar(),percent=bad)])
        self.q['answer']='A completely different sample activity.'
        d=direct.definition(self.q,'');d['source_metadata']['source_version']=direct.ESSAY_TEXT_VERSION
        self.assertEqual(direct.score(dict(deductions=[]),d,ANSWER)['score'],25)
class EssayWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post
    def test_four_variants_same_question_one_request_each_and_history_preserved(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        original=direct.definition
        def legacy_definition(*a,**kw):
            d=original(*a,**kw);d['source_metadata']['source_version']=direct.ESSAY_TEXT_VERSION;return d
        patched=patch('practice_direct.definition',side_effect=legacy_definition);patched.start();self.addCleanup(patched.stop)
        p=self.post('/api/practice',dict(request_key='essay-full',kind='essay',points=25,requirements=QUESTION)).json
        cases=EssayTextTests();cases.setUp();items=[[],[cases.omission()],[cases.grammar()],[cases.omission(),cases.grammar()]]
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')):
            for i,(deductions,expected) in enumerate(zip(items,[2500,2100,2400,2000])):
                if i:p=self.post('/api/practice/'+str(p['id'])+'/reuse',dict(request_key='variant-'+str(i),revision=p['revision'])).json
                root='/api/practice/'+str(p['id']);p=self.post(root+'/text',dict(transcript=ANSWER,verified=True,revision=p['revision'])).json
                body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(dict(deductions=deductions,feedback='合成评价',priority_action='核对原文'))))])).encode()
                with patch('settings._open',return_value=io.BytesIO(body)) as model:
                    self.assertEqual(self.post(root+'/grade',dict(request_key='grade-'+str(i))).status_code,202)
                    self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
                    self.assertEqual(p['projection']['suggested_score_cents'],expected,p.get('validation_failure'))
                    self.assertEqual(p['projection']['scoring_dimensions'],dict(content=1000,language=1000,organization=500))
                    self.assertIsNone(p['projection']['teacher_final_score_cents']);self.a.get(root);self.assertEqual(model.call_count,1)
if __name__=='__main__':unittest.main()
