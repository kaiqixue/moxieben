import copy,io,json,unittest
from pathlib import Path
import practice_direct as direct
from test_essay_bands import question,reply,TEXT
from unittest.mock import patch
import settings,test_practice_workspace as base

CASES=json.loads(Path(__file__).with_name('tests').joinpath('fixtures/essay_unified_receipts.json').read_text(encoding='utf8'))

class UnifiedEssayTests(unittest.TestCase):
    def test_saved_optional_radar_tail_retains_verified_scores(self):
        for case in CASES:
            with self.subTest(case=case['case_id']):
                r=direct.score(case['raw_response'],case['definition'],case['student_answer'])
                if case['case_id']=='S07':
                    self.assertIsNone(r['score']);self.assertEqual(r['components']['content'],4)
                    self.assertIsNone(r['components']['language'])
                else:
                    self.assertEqual(r['score'],{'LC01':21,'S05':23,'S06':22.5}[case['case_id']])
                    if case['case_id']!='LC01':self.assertTrue(r['discarded_optional_json_tail'])

    def test_optional_tail_cannot_repair_or_override_core(self):
        d=direct.definition(question(),'');v=reply();v.pop('radar')
        raw=json.dumps(v)
        for tail in [',"components": {}}',',"radar":{},"status":"normal"}',',"radar":{} garbage}',',"radar":{},"radar":{}}']:
            with self.subTest(tail=tail),self.assertRaises(ValueError):direct.score(raw+tail,d,TEXT)
        duplicate=copy.deepcopy(v);duplicate['radar']={}
        with self.assertRaises(ValueError):direct.score(json.dumps(duplicate)+',"radar":{}}',d,TEXT)
        bad=copy.deepcopy(v);bad['components']['language']['score']=-1
        with self.assertRaises(ValueError):direct.score(json.dumps(bad)+',"radar":{}}',d,TEXT)
        with self.assertRaises(ValueError):direct.score(raw[:-1]+',"radar":{}}}',d,TEXT)

    def test_legacy_does_not_accept_radar_tail_and_invalid_optional_data_is_not_a_score(self):
        d=direct.definition(question(),'');v=reply();v.pop('radar')
        r=direct.score(json.dumps(v)+',"radar":"unavailable"}',d,TEXT)
        self.assertEqual(r['score'],25);self.assertEqual(r['radar_indicators'],{})
        d['source_metadata']['source_version']=direct.NATURAL_SCORE_VERSION
        with self.assertRaises(ValueError):direct.score(json.dumps(v)+',"radar":{}}',d,TEXT)

class UnifiedWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post

    def test_optional_tail_saves_once_and_refresh_preserves_score_and_final(self):
        self.app.config.update(PRACTICE_DIRECT_ENABLED=True,PRACTICE_RELEASE='synthetic-check',PRACTICE_MODE_LABEL='离线回放')
        case=next(c for c in CASES if c['case_id']=='S05')
        p=self.post('/api/practice',dict(request_key='tail',kind='essay',points=25,requirements=case['question'])).json
        root='/api/practice/'+str(p['id'])
        self.post(root+'/text',dict(transcript=case['student_answer'],verified=True,revision=p['revision']))
        response=json.dumps(dict(choices=[dict(message=dict(content=case['raw_response']))])).encode()
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(response)) as provider:
            self.assertEqual(self.post(root+'/grade',dict(request_key='grade')).status_code,202)
            self.app.extensions['grading_jobs'].drain()
            p=self.a.get(root).json
            self.assertEqual(p['projection']['suggested_score_cents'],2300,p.get('validation_failure'))
            self.assertIsNone(p['projection']['teacher_final_score_cents'])
            self.assertTrue(p['native']['ai_result']['discarded_optional_json_tail'])
            self.assertEqual(self.a.get(root).json['history'],p['history'])
            self.assertEqual(provider.call_count,1)
            self.assertIn('synthetic-check',self.a.get('/practice').text)

if __name__=='__main__':unittest.main()
