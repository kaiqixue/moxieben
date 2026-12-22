"""Real receipt regression and evidence contract. No provider calls or live databases."""
from copy import deepcopy
from contextlib import closing
import json
from pathlib import Path
import unittest
import practice_direct as direct
from scoring_snapshot import build

CASE=json.loads((Path(__file__).parent/'tests/fixtures/translation_deduction_real_receipt.json').read_text(encoding='utf8'))

class TranslationDeductionEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.definition=deepcopy(CASE['definition'])
        self.answer=CASE['student_answer']
        self.raw=direct._direct_json(CASE['raw_response'])[0]

    def strict(self):
        definition=deepcopy(self.definition)
        definition['source_metadata']['deduction_evidence_version']='translation-deduction-evidence-v1'
        return definition

    def valid(self):
        raw=deepcopy(self.raw)
        raw['scores'].update(grammar=100,expression=100)
        raw['deduction_evidence']=[dict(root_cause_id='comparison',dimension='semantic',
            basis_kind='objective_error',student_quote='their price is lower compared to their competitors',
            source_quote='他们的价格比竞争者要低廉',explanation='比较对象不一致，应将价格与价格相比。',
            correction='their prices are lower compared with those of their competitors')]
        return raw

    def test_real_receipt_keeps_history_but_new_validation_blocks_unsupported_score(self):
        self.assertEqual(direct.score(self.raw,self.definition,self.answer)['suggested_score_cents'],428)
        result=direct.score(self.raw,self.strict(),self.answer)
        self.assertIsNone(result['suggested_score_cents'])
        self.assertFalse(result['can_adopt'])
        self.assertTrue(result['needs_teacher_review'])
        self.assertEqual(result['confidence_level'],'low')
        self.assertEqual(self.definition,CASE['definition'])

    def test_independent_evidence_is_accepted_without_reallocating_deductions(self):
        result=direct.score(self.valid(),self.strict(),self.answer)
        self.assertTrue(result['can_adopt'])
        self.assertEqual(result['suggested_score_cents'],465)
        self.assertTrue(result['evidence_validation_version'])

    def test_duplicate_root_or_same_edit_with_another_root_requires_review(self):
        for root in ('comparison','disguised-root'):
            with self.subTest(root=root):
                raw=self.valid();raw['scores']['grammar']=85
                raw['deduction_evidence'].append(dict(raw['deduction_evidence'][0],root_cause_id=root,dimension='grammar'))
                result=direct.score(raw,self.strict(),self.answer)
                self.assertFalse(result['can_adopt'])
                self.assertIsNone(result['suggested_score'])

    def test_same_correction_in_different_quote_windows_blocks_both_dimensions(self):
        raw=self.valid()
        raw['scores'].update(semantic=100,grammar=80,expression=90)
        evidence=raw['deduction_evidence'][0]
        evidence.update(dimension='grammar',student_quote='go',correction='goes',
                        explanation='主谓一致',source_quote='')
        raw['deduction_evidence'].append(dict(evidence,root_cause_id='another',dimension='expression',
            student_quote='She go home',correction='She goes home'))
        d=self.strict()
        d['source_metadata']['notes']='无指定词'
        result=direct.score(raw,d,'She go home.')
        self.assertIsNone(result['suggested_score'])
        self.assertEqual(set(result['pending_dimensions']),{'grammar','expression'})
        self.assertFalse(result['can_adopt'])

    def test_new_standard_has_one_evidence_first_schema_without_changing_old_prompts(self):
        q=dict(kind='sentence',scoring_mode='translation',points=5,source_text=CASE['source'],answer='')
        d=direct.with_deduction_evidence(direct.definition(q))
        prompt=direct.prompt(q,d,self.answer)
        self.assertIn('改完后整句相同',prompt)
        self.assertLess(prompt.index('"deduction_evidence"'),prompt.index('"scores"'))
        self.assertEqual(prompt.count('只返回JSON'),1)
        self.assertNotIn('改完后整句相同',direct.prompt(q,self.strict(),self.answer))

    def test_missing_misaligned_or_style_evidence_cannot_support_a_deduction(self):
        for change in (dict(root_cause_id=''),dict(student_quote='not in student answer'),
                       dict(source_quote='not in source'),dict(explanation=''),dict(correction=''),
                       dict(basis_kind='style_preference'),dict(basis_kind='equivalent'),dict(basis_kind='uncertain')):
            with self.subTest(change=change):
                raw=self.valid();raw['deduction_evidence'][0].update(change)
                self.assertFalse(direct.score(raw,self.strict(),self.answer)['can_adopt'])

    def test_full_marks_and_style_advice_do_not_require_deduction_evidence(self):
        raw=deepcopy(self.raw);raw['scores']={k:100 for k in raw['scores']}
        raw['deduction_evidence']=[]
        result=direct.score(raw,self.strict(),self.answer)
        self.assertEqual(result['suggested_score'],5)
        self.assertTrue(result['can_adopt'])

    def test_omission_needs_source_and_explicit_insertion_position(self):
        raw=self.valid();e=raw['deduction_evidence'][0]
        e.update(student_quote='',start=0,end=0,correction='According to inside information, ',source_quote='根据内部消息')
        self.assertTrue(direct.score(raw,self.strict(),self.answer)['can_adopt'])
        e.pop('start')
        self.assertFalse(direct.score(raw,self.strict(),self.answer)['can_adopt'])

    def test_overlapping_quotes_with_distinct_edits_are_not_automatically_merged(self):
        text='She go home and she walk home.'
        raw=self.valid();raw['scores'].update(semantic=100,grammar=85)
        raw['deduction_evidence']=[dict(root_cause_id=str(i),dimension='grammar',basis_kind='objective_error',
            student_quote=text,source_quote='',explanation='主谓一致',correction=correction)
            for i,correction in enumerate(('She goes home and she walk home.','She go home and she walks home.'))]
        definition=self.strict();definition['source_metadata']['notes']='无指定词'
        self.assertTrue(direct.score(raw,definition,text)['can_adopt'])

    def test_new_snapshots_freeze_policy_and_rendered_prompt_without_mutating_standard(self):
        import translation_grading
        q=dict(id=1,task_id=1,number=1,kind='sentence',scoring_mode='translation',points=5,
               source_text=CASE['source'],answer='',variants=[])
        snapshot=build(q,dict(transcript=self.answer),dict(definition=self.definition,scoring_standard_id='test',version=1),
                       dict(model='test'),prompt_version=translation_grading.V2_PROMPT_VERSION)
        self.assertIn('deduction_evidence',snapshot['rendered_prompt'])
        self.assertIn('basis_kind',snapshot['rendered_prompt'])
        self.assertIn('必须给100',snapshot['rendered_prompt'])
        self.assertIn('逐字截取',snapshot['rendered_prompt'])
        self.assertNotEqual(snapshot['scoring_standard'],self.definition)
        self.assertEqual(self.definition,CASE['definition'])


class EvidenceWorkflowTests(unittest.TestCase):
    def setUp(self):
        from test_practice_workspace import PracticeTests
        PracticeTests.setUp(self)
        self.app.config['PRACTICE_DIRECT_ENABLED']=True

    def test_real_receipt_is_saved_as_needs_review_and_next_attempt_keeps_prior_receipt(self):
        import io,sqlite3
        from unittest.mock import patch
        from test_practice_workspace import PracticeTests
        import settings
        post=lambda path,body:PracticeTests.post(self,path,body)
        p=post('/api/practice',dict(request_key='evidence-regression',kind='translation',points=5,
             source_text=CASE['source'],reference='',requirements='')).json
        root='/api/practice/'+str(p['id'])
        p=post(root+'/text',dict(transcript=CASE['student_answer'],verified=True,revision=p['revision'])).json
        controls=TranslationDeductionEvidenceTests();controls.setUp()
        outputs=[CASE['raw_response'],json.dumps(controls.valid(),ensure_ascii=False)]
        for i,raw in enumerate(outputs):
            response=json.dumps(dict(choices=[dict(finish_reason='stop',message=dict(content=raw))])).encode()
            with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='evidence-test',api_key='synthetic')),patch('settings._open',return_value=io.BytesIO(response)) as model:
                request=post(root+'/grade',dict(request_key='grade-'+str(i),mode='missing' if i==0 else 'regrade_unconfirmed',standard_mode='direct'))
                self.assertEqual(request.status_code,202,request.json)
                self.app.extensions['grading_jobs'].drain()
                result=self.a.get(root).json
                self.assertEqual(model.call_count,1)
                self.assertIsNone(result['projection']['teacher_final_score_cents'])
                if i==0:
                    self.assertIsNone(result['projection']['suggested_score_cents'])
                    self.assertEqual(result['projection']['applicability'],'needs_review')
                else:self.assertEqual(result['projection']['suggested_score_cents'],465)
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as db:
            receipts=db.execute('SELECT raw_response FROM scoring_receipts ORDER BY id').fetchall()
            self.assertEqual([r[0] for r in receipts],outputs)
            self.assertEqual(db.execute('SELECT count(*) FROM scoring_attempts').fetchone()[0],2)


if __name__=='__main__':unittest.main()
