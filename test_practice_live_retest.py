"""Second live retest regression: deterministic band IDs and conservative quick semantics."""
from copy import deepcopy
import hashlib,json,sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock,patch
import practice_prompt,translation_grading as tr,settings
import test_practice_live_regressions as first_round
import test_practice_workspace as workspace

DATA=json.loads((Path(__file__).parent/'tests/fixtures/practice_live_retest_20261204.json').read_text(encoding='utf-8'))
CASES={c['case_id']:c for c in DATA['cases']}

class RetestReceiptTests(unittest.TestCase):
    def test_duplicate_generated_ids_are_the_only_change_to_real_valid_bands(self):
        c=CASES['live2_essay_duplicate_bands'];raw=json.loads(c['raw_response'])
        result=practice_prompt.generated_definition(c['raw_response'],c['question'],c['teacher_prompt'])
        again=practice_prompt.generated_definition(c['raw_response'],c['question'],c['teacher_prompt'])
        self.assertEqual(result,again)
        self.assertEqual(result['state'],'succeeded')
        self.assertEqual(result['definition']['dimensions'],raw['definition']['dimensions'])
        self.assertEqual(result['definition']['policy'],raw['definition']['policy'])
        self.assertEqual(len(result['band_id_corrections']),15)
        for d,bands in raw['definition']['score_bands'].items():
            got=result['definition']['score_bands'][d]
            self.assertEqual(len({b['id'] for b in got}),len(got))
            self.assertEqual([{k:v for k,v in b.items() if k!='id'} for b in got],[{k:v for k,v in b.items() if k!='id'} for b in bands])
        self.assertEqual(hashlib.sha256(c['raw_response'].encode()).hexdigest(),c['raw_sha256'])
    def test_invalid_ranges_referenced_ids_and_real_conflicts_are_not_repaired(self):
        c=CASES['live2_essay_duplicate_bands']
        for defect in ('gap','overlap','budget','description','reference','shape','real_conflict'):
            raw=json.loads(c['raw_response'])
            if defect=='gap':raw['definition']['score_bands']['content'][1]['min_score_cents']+=1
            if defect=='overlap':raw['definition']['score_bands']['content'][1]['min_score_cents']-=1
            if defect=='budget':raw['definition']['dimensions']['content']+=1
            if defect=='description':raw['definition']['score_bands']['content'][0]['description']=''
            if defect=='reference':raw['definition']['policy']['subcriteria']=[dict(band_id='content_band')]
            if defect=='shape':raw['definition']['score_bands']=[]
            if defect=='real_conflict':raw['conflicts']=['教师要求总分30分，与题目25分冲突。']
            with self.subTest(defect=defect):
                if defect=='real_conflict':
                    self.assertEqual(practice_prompt.generated_definition(json.dumps(raw),c['question'],c['teacher_prompt'])['state'],'needs_review')
                else:
                    with self.assertRaises(ValueError):practice_prompt.generated_definition(json.dumps(raw),c['question'],c['teacher_prompt'])
    def test_new_reversal_partial_is_manual_review_while_valid_omission_is_half(self):
        for key in ('live2_omission','live2_reversal_partial_conflict'):
            c=CASES[key]
            result=tr.score_v2_response(c['raw_response'],c['standard'],c['student_answer'],c['question']['source_text'])
            if key=='live2_omission':self.assertEqual(result['suggested_score'],2.5)
            else:
                self.assertIsNone(result['suggested_score'])
                self.assertFalse(result['can_adopt'])
                self.assertEqual(result['grading_status'],'ai_anomaly')
                self.assertIn('quick_semantic_conflict',result['risk_flags'])
                self.assertTrue(result['review_reason'])
    def test_guard_uses_typed_evidence_not_chinese_feedback_or_advanced_scores(self):
        c=CASES['live2_reversal_partial_conflict'];raw=json.loads(c['raw_response'])
        raw['overall_feedback']='A neutral comment without any reversal keyword.'
        raw['semantic_units'][0]['explanation']='Neutral.'
        raw['language_errors'][0]['explanation']='Neutral.'
        got=tr.score_v2_response(raw,c['standard'],c['student_answer'],c['question']['source_text'])
        self.assertIsNone(got['suggested_score'])
        advanced=deepcopy(c['standard']);advanced['source_metadata']={}
        self.assertEqual(tr.score_v2_response(raw,advanced,c['student_answer'],c['question']['source_text'])['suggested_score'],2.5)
        raw['semantic_units'][0].update(verdict='reversed',level='none')
        self.assertEqual(tr.score_v2_response(raw,c['standard'],c['student_answer'],c['question']['source_text'])['suggested_score'],0)
        raw['language_errors'][0]['student_quote']='Invented evidence'
        with self.assertRaises(ValueError):tr.score_v2_response(raw,c['standard'],c['student_answer'],c['question']['source_text'])

class RetestRecheckWorkflowTests(unittest.TestCase):
    post=workspace.PracticeTests.post
    create=first_round.LiveReceiptWorkflowTests.create
    def setUp(self):
        workspace.PracticeTests.setUp(self)
        p=patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='offline-recheck',api_key='mock-only'))
        p.start();self.addCleanup(p.stop)
    def test_old_essay_receipt_rechecks_without_paid_call_and_preserves_history(self):
        c=CASES['live2_essay_duplicate_bands'];root,p=self.create(c)
        with patch.dict(self.app.extensions,translation_model=lambda _:c['raw_response']):
            self.assertEqual(self.post(root+'/standard-requests',dict(request_key='old-rules',revision=p['revision'])).status_code,202)
            with patch('practice_prompt.generated_definition',side_effect=ValueError('old duplicate-ID validator')):
                self.app.extensions['grading_jobs'].drain()
        p=self.a.get(root).json;request=p['standard_request'];self.assertEqual(request['state'],'failed')
        deny=Mock(side_effect=AssertionError('No live or mock paid call during local recheck'))
        with patch.dict(self.app.extensions,translation_model=deny),patch('settings._chat',deny):
            result=self.post(root+'/recheck-standard',dict(request_id=request['id'],revision=p['revision']))
            self.assertEqual(result.status_code,200,result.json)
            p=result.json;self.assertEqual(p['standard_request']['state'],'succeeded')
            self.assertEqual(p['standard_request']['definition']['policy'],json.loads(c['raw_response'])['definition']['policy'])
            self.assertEqual(self.post(root+'/accept-standard',dict(request_id=request['id'],revision=p['revision'],acknowledged=True,authorization_mode='automatic_trial')).status_code,200)
            deny.assert_not_called()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            snaps=[json.loads(r[0]) for r in conn.execute('SELECT snapshot FROM review_events WHERE submission_id=? ORDER BY id',(p['submission_id'],))]
        self.assertTrue(any(s.get('state')=='failed' for s in snaps))
        self.assertEqual(next(s['raw_response'] for s in snaps if s.get('action')=='practice_standard_receipt'),c['raw_response'])
