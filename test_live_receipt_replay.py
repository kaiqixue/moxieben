import json,unittest,io
from copy import deepcopy
from pathlib import Path
import essay_trial,translation_grading as tr,writing_grading as wr,practice_prompt
CASES=json.loads((Path(__file__).parent/'tests/fixtures/live_six_receipts.json').read_text(encoding='utf-8'))
def replay_raw(prompt,cases=CASES):
    if '本次细则准备版本：'+practice_prompt.VERSION in prompt:
        return 'rules',dict(criteria=cases[3]['input']['scoring_standard']['policy']['criteria'],summary='保存的自然生成考点离线回放。',conflicts=[])
    if prompt.startswith('按固定课堂档位评价应用文。'):
        d=json.loads(prompt.split('数据：',1)[1]);matches=[c for c in cases[:3] if c['input']['question']['context']==d['question'] and c['input']['student_answer']==d['student_answer']]
        if len(matches)!=1:raise ValueError('Only the frozen synthetic cases are supported')
        return 'writing',matches[0]['raw_response']
    d=json.loads(prompt.split('\n数据：',1)[1]);matches=[c for c in cases[3:] if c['input']['student_answer']==d['student_answer']]
    if len(matches)!=1:raise ValueError('Only the frozen synthetic cases are supported')
    return 'translation',matches[0]['raw_response']
def parse(case):
    i=case['input'];q=dict(i['question'],writing_config=i['writing_config'],scoring_standard=dict(definition=i['scoring_standard']))
    return wr.score_v2_response(case['raw_response'],q,i['student_answer']) if case['native_engine']=='writing' else tr.score_v2_response(case['raw_response'],i['scoring_standard'],i['student_answer'],q['source_text'])
class LiveReceiptTests(unittest.TestCase):
    def test_saved_receipts_are_not_rewritten_and_required_failures_remain_review(self):
        original=deepcopy(CASES)
        for case in CASES[:2]:
            with self.assertRaises(ValueError):parse(case)
        self.assertEqual(CASES,original)
    def test_whitespace_only_full_essay_replays_without_changing_score(self):
        r=parse(CASES[2]);self.assertEqual(r['score'],25);self.assertTrue(r['evidence_normalizations']);self.assertEqual(sum(r['components'].values()),25)
    def test_translation_unique_quotes_replace_offsets_and_same_edit_is_not_double_charged(self):
        for n,expected in [(3,500),(4,375)]:
            r=parse(CASES[n]);self.assertEqual(r['suggested_score_cents'],expected);self.assertEqual(sum(i['awarded_points_cents'] for i in r['criteria_results']),expected)
            text=CASES[n]['input']['student_answer']
            for u in r['semantic_units']:
                e=u['evidence'];self.assertTrue(0<=e['start']<e['end']<=len(text));self.assertEqual(text[e['start']:e['end']],e['quote'])
        self.assertTrue(parse(CASES[4])['program_adjustments'])
    def test_despite_does_not_require_extra_still_in_generated_classroom_rules(self):
        case=CASES[5];r=parse(case);self.assertEqual(r['suggested_score_cents'],500);self.assertTrue(r['program_adjustments'])
        # Feed actual naturally generated criteria through the preparation parser, not a hand-built 2/2/1 rubric.
        raw=dict(criteria=deepcopy(case['input']['scoring_standard']['policy']['criteria']),summary='缓存自然生成细则的离线重放。',conflicts=[])
        d=practice_prompt.generated_definition(raw,case['input']['question'],'')['definition']
        r=tr.score_v2_response(case['raw_response'],d,case['input']['student_answer'],case['input']['question']['source_text']);self.assertEqual(r['suggested_score_cents'],500)
    def test_british_american_variant_is_not_language_error(self):
        c=deepcopy(CASES[2]);raw=c['raw_response'];raw['coverage'][0]['evidence']=c['input']['student_answer']
        raw['components']['language'].update(band_id='strong',deductions=[dict(root_cause_id='variant',kind='wording',requirement_id=None,quote='favourite',error_category='spelling',correction='favorite')])
        with self.assertRaisesRegex(ValueError,'spelling_variant'):parse(c)
    def test_empty_ambiguous_and_sole_out_of_range_omission_are_not_repaired(self):
        c=deepcopy(CASES[3]);c['raw_response']['semantic_units'][0]['evidence']=dict(quote='',start=0,end=0)
        with self.assertRaises(ValueError):parse(c)
        c=deepcopy(CASES[3]);c['input']['student_answer']='he he';c['raw_response']['semantic_units'][0]['evidence']=dict(quote='he',start=None,end=None)
        with self.assertRaises(ValueError):parse(c)
        c=deepcopy(CASES[5]);c['raw_response']['language_errors'][0].update(start=999,end=999)
        with self.assertRaises(ValueError):parse(c)
    def test_only_whitespace_is_normalized_and_teacher_still_rule_is_not_overridden(self):
        from scoring_quotes import resolve_quote
        self.assertEqual(resolve_quote('a b','a\n\nb',whitespace=True),(0,4,'a\n\nb'))
        for quote,text in [('a … b','a x b'),('a b','a b a b'),('   ','   ')]:
            with self.assertRaises(ValueError):resolve_quote(quote,text,whitespace=True)
        c=deepcopy(CASES[5]);c['input']['scoring_standard']['policy']['requirements']='教师要求必须使用 still'
        self.assertEqual(parse(c)['suggested_score_cents'],459)
        c['input']['scoring_standard']['policy']['requirements']='不要求另写 still'
        self.assertEqual(parse(c)['suggested_score_cents'],500)
        c=deepcopy(CASES[5]);c['input']['scoring_standard']['source_metadata']['source_version']='teacher-custom'
        self.assertEqual(parse(c)['suggested_score_cents'],459)

from unittest.mock import patch
import test_practice_workspace as base
class ReplayWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp;post=base.PracticeTests.post
    cases=CASES;expected=(None,None,2500,500,375,500)
    failures=('student_quote_mismatch','missing_deduction_evidence_content')
    def test_cache_replay_uses_real_routes_natural_rule_preparation_and_zero_retry(self):
        import settings,sqlite3
        from contextlib import closing
        calls=[];translation=None
        def provider(request,**kwargs):
            prompt=json.loads(request.data)['messages'][0]['content'][0]['text']
            kind,raw=replay_raw(prompt,self.cases);calls.append(kind)
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw,ensure_ascii=False)),finish_reason='stop')])).encode())
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,base_url='https://mock.invalid',model='saved-receipt-replay',api_key='mock-only')),patch('settings._open',side_effect=provider):
            for case,expected in zip(self.cases,self.expected):
                i=case['input'];q=i['question'];n=case['case_number']
                if n>4:p=self.post('/api/practice/'+str(translation['id'])+'/reuse',dict(request_key='reuse-'+str(n),revision=translation['revision'])).json
                # Replay the frozen historical IDs, not newly extracted question points.
                else:p=self.post('/api/practice',dict(request_key='case-'+str(n),kind='translation' if n==4 else 'essay',points=q['points'],source_text=q['source_text'],reference=q['answer'],requirements=q['context'],key_points=[p['text'] for p in i['writing_config'].get('key_points',[])])).json
                root='/api/practice/'+str(p['id']);p=self.post(root+'/text',dict(transcript=i['student_answer'],verified=True,revision=p['revision'])).json
                if n==4:
                    self.assertEqual(self.post(root+'/standard-requests',dict(request_key='natural-rules',revision=p['revision'])).status_code,202);self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
                    p=self.post(root+'/accept-standard',dict(request_id=p['standard_request']['id'],revision=p['revision'],acknowledged=True,authorization_mode='automatic_trial')).json;translation=p
                started=self.post(root+'/grade',dict(request_key='grade-'+str(n),standard_mode='generated'));self.assertEqual(started.status_code,202,started.json);self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
                self.assertEqual(p['projection']['suggested_score_cents'],expected,(n,p.get('validation_failure')));self.assertIsNone(p['projection']['teacher_final_score_cents'])
                if n<=2:
                    self.assertNotIn('legacy_components_missing',p['projection']['reason_codes']);self.assertEqual(p['validation_failure']['code'],self.failures[n-1])
                before=len(calls);self.a.get(root);self.a.get(root);self.assertEqual(len(calls),before)
                with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
                    raw=conn.execute('SELECT raw_response FROM scoring_receipts WHERE attempt_id=?',(p['history'][0]['id'],)).fetchone()[0];self.assertEqual(json.loads(raw),case['raw_response'])
        self.assertEqual(len(calls),7);self.assertEqual(calls.count('rules'),1)
if __name__=='__main__':unittest.main()
