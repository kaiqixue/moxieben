"""Authorized synthetic live receipts, replayed offline. No provider credentials."""
import hashlib,io,json,sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import settings,practice_prompt,translation_grading
import test_practice_workspace as workspace
from scripts.check_score_master import mock_body

FIXTURE=Path(__file__).parent/'tests/fixtures/practice_live_regressions_20261204.json'
CASES={c['case_id']:c for c in json.loads(FIXTURE.read_text(encoding='utf-8'))['cases']}

class LiveReceiptTests(unittest.TestCase):
    def replay(self,name):
        c=CASES[name]
        self.assertEqual(hashlib.sha256(c['raw_response'].encode()).hexdigest(),c['raw_sha256'])
        return translation_grading.score_v2_response(c['raw_response'],c['standard'],c['student_answer'],c['question']['source_text'])
    def test_real_paraphrase_and_reversal_with_exact_unique_source(self):
        self.assertEqual(self.replay('live_paraphrase')['suggested_score'],5)
        result=self.replay('live_reversal_source_offset')
        self.assertEqual(result['suggested_score'],0)
        self.assertTrue(result['source_anchor_corrections'])
        self.assertEqual(result['errors'][0]['error_type'],'semantic')
    def test_real_omission_is_not_silently_converted_to_a_zero_width_location(self):
        with self.assertRaisesRegex(ValueError,'遗漏必须使用空片段及零宽插入位置'):
            self.replay('live_omission_context_span')
    def test_corrected_mock_omission_and_unknown_keep_distinct_meanings(self):
        c=CASES['live_omission_context_span'];value=json.loads(c['raw_response'])
        insertion=len(c['student_answer'])-1
        value['language_errors'][0].update(student_quote='',start=insertion,end=insertion,source_quote='当即',source_start=None,source_end=None)
        result=translation_grading.score_v2_response(value,c['standard'],c['student_answer'],c['question']['source_text'])
        self.assertEqual(result['suggested_score'],2.5)
        self.assertEqual(result['errors'][0]['start'],result['errors'][0]['end'])
        value['semantic_units'][0].update(verdict='unknown',level='unknown',root_cause_id=None,evidence=None)
        value.update(language_errors=[],uncertainty=['meaning'],needs_teacher_review=True)
        result=translation_grading.score_v2_response(value,c['standard'],c['student_answer'],c['question']['source_text'])
        self.assertIsNone(result['suggested_score'])
        self.assertFalse(result['can_adopt'])
    def test_source_correction_does_not_relax_student_or_ambiguous_quote_checks(self):
        c=CASES['live_reversal_source_offset']
        for kind in ('student_offset','invented_source','source_coordinate_type','ambiguous_source'):
            value=json.loads(c['raw_response']);source=c['question']['source_text'];standard=json.loads(json.dumps(c['standard']))
            if kind=='student_offset':value['semantic_units'][0]['evidence'].update(start=0,end=1)
            if kind=='invented_source':value['language_errors'][0].update(source_quote='不存在的中文',source_start=None,source_end=None)
            if kind=='source_coordinate_type':value['language_errors'][0]['source_start']=True
            if kind=='ambiguous_source':
                source+=value['language_errors'][0]['source_quote'];standard['policy']['source_text']=source
                standard['policy']['criteria'][0]['source_span']=dict(start=0,end=len(source),text=source)
                value['language_errors'][0].update(source_start=None,source_end=None)
            with self.subTest(kind=kind):
                if kind=='student_offset':
                    result=translation_grading.score_v2_response(value,standard,c['student_answer'],source)
                    self.assertTrue(result['student_anchor_corrections'])
                    self.assertEqual(result['suggested_score'],0)
                else:
                    with self.assertRaises(ValueError):translation_grading.score_v2_response(value,standard,c['student_answer'],source)
    def test_prompt_asks_for_insertion_position_instead_of_an_existing_context_range(self):
        c=CASES['live_omission_context_span']
        prompt=translation_grading.prompt_v2(c['question'],c['standard'],c['student_answer'])
        self.assertIn('student_quote=""',prompt)
        self.assertIn('不能把现有短语',prompt)
    def test_essay_preparation_has_an_explicit_output_template_without_cloze_instructions(self):
        c=CASES['live_essay_false_conflict'];prompt=practice_prompt.writing_rules_prompt(c['question'],'')
        self.assertNotIn('概要填空',prompt)
        self.assertNotIn('slot_id',prompt)
        self.assertNotIn('请教师填写',prompt)
        self.assertIn('参考范文可以为空',prompt)
        data=json.loads(prompt.split('题目数据：',1)[1])
        self.assertEqual(data['draft']['question_type'],'essay')
        self.assertEqual(data['draft']['dimensions'],dict(content=1000,language=1000,organization=500))
        self.assertEqual(data['draft']['score_bands'],dict(content=[],language=[],organization=[]))
        self.assertIn('输出模板',prompt)
    def test_actual_false_conflict_receipt_is_preserved_not_blindly_accepted(self):
        c=CASES['live_essay_false_conflict']
        result=practice_prompt.generated_definition(c['raw_response'],c['question'],'')
        self.assertEqual(result['state'],'needs_review')
        self.assertIsNone(result['definition'])

class LiveReceiptWorkflowTests(unittest.TestCase):
    post=workspace.PracticeTests.post
    def setUp(self):
        workspace.PracticeTests.setUp(self)
        p=patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='receipt-replay',api_key='mock-only'))
        p.start();self.addCleanup(p.stop)
    def create(self,case):
        q=case['question'];conf=json.loads(q.get('writing_config') or '{}')
        body=dict(request_key=case['case_id'],kind=case['kind'],points=q['points'],
            source_text=q.get('source_text',''),reference=q.get('answer',''),requirements=q.get('translation_requirements') or conf.get('requirements',''),
            source_passage=conf.get('source_passage',''),key_points=[p['text'] for p in conf.get('key_points',[])])
        r=self.post('/api/practice',body);self.assertEqual(r.status_code,201,r.json)
        p=r.json;root='/api/practice/'+str(p['id'])
        p=self.post(root+'/text',dict(transcript=case['student_answer'],verified=True,revision=p['revision'])).json
        return root,p
    def test_cached_translation_receipts_save_score_or_precise_failure_without_retry(self):
        for name,expected,score in [('live_paraphrase','succeeded',500),('live_reversal_source_offset','succeeded',0),('live_omission_context_span','failed',None)]:
            with self.subTest(name=name):
                c=CASES[name];root,p=self.create(c)
                raw=json.dumps(dict(choices=[dict(message=dict(content=c['raw_response']))])).encode()
                with patch('settings._open',side_effect=lambda *a,**kw:io.BytesIO(raw)) as provider:
                    r=self.post(root+'/grade',dict(request_key='grade-'+name))
                    self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain()
                    current=self.a.get(root).json
                    self.assertEqual(current['projection']['execution_state'],expected)
                    self.assertEqual(current['projection']['suggested_score_cents'],score)
                    self.assertIsNone(current['projection']['teacher_final_score_cents'])
                    self.assertEqual(current['history'][0]['receipts'][0]['raw_response'],c['raw_response'])
                    self.a.get(root);self.assertEqual(provider.call_count,1)
                    if expected=='failed':
                        self.assertEqual(current['validation_failure']['code'],'omission_location_invalid')
                        self.assertIn('插入位置',current['validation_failure']['message'])
                        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
                            self.assertEqual(conn.execute("SELECT COUNT(*) FROM review_events WHERE json_extract(snapshot,'$.action')='scoring_validation_failure' AND submission_id=?",(p['submission_id'],)).fetchone()[0],1)
    def test_school_email_flows_from_rule_preparation_to_saved_we_were_feedback(self):
        c=CASES['live_essay_false_conflict'];root,p=self.create(c)
        prompts=[]
        def provider(request,**kw):
            from scripts.practice_server import prompt_mock_open
            text=json.loads(request.data)['messages'][0]['content'][0]['text'];prompts.append(text)
            if text.startswith('为高中英语课堂试批准备评分标准'):
                return prompt_mock_open(request,**kw)
            value=mock_body(text)
            value['components']['language']['score_cents']=900
            value['errors']=[dict(error_id='subject_verb',root_cause_id='we_was',quote='We was',start=None,end=None,type='grammar',explanation='主语We须使用were。',suggestion='We were')]
            value['feedback']='邮件完成活动、原因和邀请；把We was改为We were。'
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value,ensure_ascii=False)))])).encode())
        with patch('settings._open',side_effect=provider) as model:
            self.assertEqual(self.post(root+'/standard-requests',dict(request_key='email-rules',revision=p['revision'])).status_code,202)
            self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
            self.assertEqual(p['standard_request']['state'],'succeeded')
            r=self.post(root+'/accept-standard',dict(request_id=p['standard_request']['id'],revision=p['revision'],acknowledged=True,authorization_mode='automatic_trial'))
            self.assertEqual(r.status_code,200,r.json)
            self.assertEqual(self.post(root+'/grade',dict(request_key='email-grade')).status_code,202)
            self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
            self.assertEqual(p['projection']['execution_state'],'succeeded')
            self.assertEqual(p['projection']['suggested_score_cents'],2400)
            self.assertIn('We were',p['native']['ai_result']['errors'][0]['suggestion'])
            self.assertEqual(p['native']['ai_result']['errors'][0]['quote'],'We was')
            self.assertIsNone(p['projection']['teacher_final_score_cents'])
            self.a.get(root);self.assertEqual(model.call_count,2)
