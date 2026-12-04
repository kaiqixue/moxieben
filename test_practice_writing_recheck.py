import hashlib,io,json,sqlite3,unittest
from copy import deepcopy
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock,patch
import settings,writing_grading as grading
import test_practice_workspace as workspace
import test_practice_live_regressions as first

CASE=json.loads((Path(__file__).parent/'tests/fixtures/practice_writing_live_receipt_20261204.json').read_text(encoding='utf-8'))
def question():return dict(CASE['question'],scoring_standard=dict(definition=CASE['standard']))

class WritingQuoteRecheckTests(unittest.TestCase):
    def test_single_live_acceptance_receipt_with_numeric_and_null_coordinates(self):
        c=json.loads((Path(__file__).parent/'tests/fixtures/practice_writing_live_acceptance_20261204.json').read_text(encoding='utf-8'))
        q=dict(c['question'],scoring_standard=dict(definition=c['standard']))
        got=grading.score_v2_response(c['raw_response'],q,c['student_answer'],reanchor_unique=True)
        self.assertEqual(got['score'],18.6);self.assertTrue(got['can_adopt'])
        self.assertEqual(len(got['evidence_anchor_corrections']),6)
        self.assertEqual(hashlib.sha256(c['raw_response'].encode()).hexdigest(),c['raw_sha256'])
    def test_actual_receipt_stays_strict_by_default_and_rechecks_14_offsets(self):
        with self.assertRaises(ValueError):grading.score_v2_response(CASE['raw_response'],question(),CASE['student_answer'])
        r=grading.score_v2_response(CASE['raw_response'],question(),CASE['student_answer'],reanchor_unique=True)
        self.assertIsNone(r['score']);self.assertEqual(r['components'],dict(content=8.2,language=7.2,organization=4.1))
        self.assertIn('model_uncertain',r['risk_flags'])
        self.assertEqual(len(r['evidence_anchor_corrections']),14)
        self.assertTrue(any('We was' in e['quote'] and 'We were' in e['suggestion'] for e in r['errors']))
        self.assertEqual(hashlib.sha256(CASE['raw_response'].encode()).hexdigest(),CASE['raw_sha256'])
    def test_invented_ambiguous_empty_and_illegal_coordinates_are_not_repaired(self):
        for defect in ('invented','repeated','empty','bool','string','negative','reverse'):
            raw=json.loads(CASE['raw_response']);e=raw['components']['content']['evidence'][0]
            if defect=='invented':e['quote']='Not in this answer'
            if defect=='repeated':e['quote']='the'
            if defect=='empty':e['quote']=''
            if defect=='bool':e['start']=True
            if defect=='string':e['start']='0'
            if defect=='negative':e['start']=-1
            if defect=='reverse':e.update(start=10,end=1)
            with self.subTest(defect=defect),self.assertRaises(ValueError):grading.score_v2_response(raw,question(),CASE['student_answer'],reanchor_unique=True)
    def test_literal_unicode_and_source_observation_are_located_without_fuzzy_match(self):
        changes=[]
        e=grading._evidence_v2(dict(quote='😀 café',start=0,end=6),'A 😀 café B','unicode',corrections=changes)
        self.assertEqual((e['start'],e['end']),(2,8));self.assertEqual(len(changes),1)
        with self.assertRaises(ValueError):grading._evidence_v2(dict(quote='cafe',start=0,end=4),'café','no-fuzzy',corrections=[])
    def test_protocol_null_coordinates_keep_existing_unique_quote_validation(self):
        changes=[]
        got=grading._evidence_v2(dict(quote='We was',start=None,end=None),'A We was B','valid-null',corrections=changes)
        self.assertEqual((got['start'],got['end']),(2,8));self.assertEqual(changes,[])
        for evidence,text in ((dict(quote='the',start=None,end=None),'the and the'),(dict(quote='missing',start=None,end=None),'actual'),(dict(quote='actual',start=None,end=6),'actual')):
            with self.assertRaises(ValueError):grading._evidence_v2(evidence,text,'invalid-null',corrections=[])
    def test_errors_and_both_observation_paths_remain_strict_and_clean_mock_can_score(self):
        raw=json.loads(CASE['raw_response']);raw.update(uncertainty=[],needs_teacher_review=False)
        self.assertEqual(grading.score_v2_response(raw,question(),CASE['student_answer'],reanchor_unique=True)['score'],19.5)
        for path in ('error','observation','source'):
            value=deepcopy(raw);q=question()
            if path=='error':value['errors'][0]['quote']='invented correction location'
            if path=='observation':value['observations'].append(dict(kind='style',student_evidence=dict(quote='the',start=0,end=3),source_evidence=None,explanation='合成重复引文'))
            if path=='source':
                q=deepcopy(q);q['writing_config']['source_passage']='A 😀 café B'
                value['observations'].append(dict(kind='source',student_evidence=None,source_evidence=dict(quote='😀 café',start=0,end=6),explanation='合成来源定位'))
                got=grading.score_v2_response(value,q,CASE['student_answer'],reanchor_unique=True)
                self.assertEqual(got['observations'][-1]['source_evidence']['start'],2)
                value['observations'][-1]['source_evidence']['quote']='cafe'
            with self.subTest(path=path),self.assertRaises(ValueError):grading.score_v2_response(value,q,CASE['student_answer'],reanchor_unique=True)

class WritingLocalRecheckWorkflowTests(unittest.TestCase):
    post=workspace.PracticeTests.post
    create=first.LiveReceiptWorkflowTests.create
    def setUp(self):
        workspace.PracticeTests.setUp(self)
        p=patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='writing-recheck',api_key='mock-only'))
        p.start();self.addCleanup(p.stop)
    def failed(self,raw=None):
        c=dict(CASE,case_id='writing-cache',kind='essay',question=dict(CASE['question'],writing_config=json.dumps(CASE['question']['writing_config'])))
        root,p=self.create(c)
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            conn.execute('UPDATE questions SET writing_config=? WHERE id=?',(json.dumps(CASE['question']['writing_config']),p['question_id']))
        p=self.post(root+'/standard',dict(definition=CASE['standard'],revision=p['revision'],acknowledged=True,review_note='合成缓存复查测试标准')).json
        response=json.dumps(dict(choices=[dict(message=dict(content=raw or CASE['raw_response']))])).encode()
        with patch('settings._open',return_value=io.BytesIO(response)):
            self.assertEqual(self.post(root+'/grade',dict(request_key='original-failed')).status_code,202)
            self.app.extensions['grading_jobs'].drain()
        p=self.a.get(root).json;self.assertEqual(p['projection']['execution_state'],'failed')
        return root,p,dict(attempt_id=p['history'][0]['id'],expected_input_hash=p['history'][0]['input_hash'],revision=p['revision'])
    def test_local_recheck_is_idempotent_and_preserves_attempt_receipt_and_teacher_grade(self):
        root,p,body=self.failed()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            old=conn.execute('SELECT * FROM scoring_attempts').fetchall();receipts=conn.execute('SELECT * FROM scoring_receipts').fetchall()
        deny=Mock(side_effect=AssertionError('No provider request'))
        with patch('settings._open',deny),patch('settings._chat',deny):
            r=self.post(root+'/recheck-writing-result',body);self.assertEqual(r.status_code,200,r.json)
            p=r.json;self.assertIsNone(p['projection']['suggested_score_cents'])
            self.assertEqual(p['native']['ai_result']['components'],dict(content=8.2,language=7.2,organization=4.1))
            self.assertIsNone(p['projection']['teacher_final_score_cents']);self.assertTrue(p['native']['ai_result']['receipt_recheck'])
            self.assertEqual(self.post(root+'/recheck-writing-result',body).status_code,200)
            self.assertTrue(self.a.get(root).json['native']['ai_result']['receipt_recheck']);deny.assert_not_called()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            self.assertEqual(conn.execute('SELECT * FROM scoring_attempts').fetchall(),old)
            self.assertEqual(conn.execute('SELECT * FROM scoring_receipts').fetchall(),receipts)
            self.assertEqual(conn.execute("SELECT count(*) FROM review_events WHERE json_extract(snapshot,'$.receipt_recheck') IS NOT NULL").fetchone()[0],1)
    def test_tenant_hash_changed_input_and_confirmed_score_are_protected(self):
        root,p,body=self.failed()
        with patch('settings._open',side_effect=AssertionError('No provider')):
            self.assertEqual(self.post(root+'/recheck-writing-result',body,self.b).status_code,404)
            self.assertEqual(self.post(root+'/recheck-writing-result',dict(body,expected_input_hash='wrong')).status_code,409)
            with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
                conn.execute('UPDATE reviews SET confirmed=1,score_override=17 WHERE submission_id=?',(p['submission_id'],))
            self.assertEqual(self.post(root+'/recheck-writing-result',body).status_code,409)
            with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
                self.assertEqual(conn.execute('SELECT score_override FROM reviews WHERE submission_id=?',(p['submission_id'],)).fetchone()[0],17)
                conn.execute("UPDATE reviews SET confirmed=0,transcript=transcript||' Changed.' WHERE submission_id=?",(p['submission_id'],))
            self.assertEqual(self.post(root+'/recheck-writing-result',body).status_code,409)
    def test_clean_mock_recheck_produces_suggested_total_without_new_request(self):
        value=json.loads(CASE['raw_response']);value.update(uncertainty=[],needs_teacher_review=False)
        root,p,body=self.failed(json.dumps(value,ensure_ascii=False))
        with patch('settings._open',side_effect=AssertionError('No provider')):
            r=self.post(root+'/recheck-writing-result',body)
            self.assertEqual(r.status_code,200,r.json)
            self.assertEqual(r.json['projection']['suggested_score_cents'],1950)
            self.assertIsNone(r.json['projection']['teacher_final_score_cents'])
