"""Automatic grading acceptance tests; isolated SQLite and mocked OCR only."""
import csv
import io
import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook
import test_app
import test_batch


class AutoGradeTests(unittest.TestCase):
    setUpClass = test_app.WebsiteTests.__dict__['setUpClass']
    setUp = test_app.WebsiteTests.setUp
    post = test_app.WebsiteTests.post
    create_task = test_app.WebsiteTests.create_task
    submission = test_app.WebsiteTests.submission
    image = test_app.WebsiteTests.image

    def blocks(self, *texts):
        return [{'id':i,'text':t,'box':[0,i*45,600,i*45+40],'confidence':None}
                for i,t in enumerate(texts)]

    def test_ungraded_reviews_have_no_machine_decision(self):
        task=self.create_task();sid=self.submission(task)
        result=self.client.get(f'/api/submissions/{sid}').json
        self.assertFalse(result['is_final'])
        self.assertIsNone(result['reviews'][0]['auto_result'])
        self.assertFalse(result['reviews'][0]['graded'])

    def test_cloud_selection_refreshes_local_cache_but_preserves_teacher(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        self.seed(sid,page['id'],self.blocks('1. recieve','2. I went home.'))
        before=self.grade(sid)
        q=before['reviews'][1]
        self.post(f"/api/submissions/{sid}/reviews/{q['question_id']}",{'transcript':'Teacher decision','confirmed':True})
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            conn.execute('INSERT INTO ocr_runs(page_id,created_at,success,result) VALUES(?,?,1,?)',
                (page['id'],'now',json.dumps({'model':'PP-OCRv5_server_det + en_PP-OCRv5_mobile_rec','blocks':self.blocks('1. recieve','2. I went home.')})))
        changed=self.client.patch('/api/settings',json={'provider':'paddle_cloud','paddle_token':'private-test-token'},headers=self.headers)
        self.assertEqual(changed.status_code,200)
        recognized={'provider':'paddle_cloud','model':'PaddleOCR-VL-1.6','blocks':self.blocks('1. receive','2. I went home.')}
        with patch('settings.recognize_selected',return_value=recognized) as cloud:
            result=self.grade(sid)
            self.assertEqual(cloud.call_count,1)
            self.assertEqual(result['reviews'][0]['transcript'],'receive')
            self.assertEqual(result['reviews'][1]['transcript'],'Teacher decision')
            self.assertTrue(result['reviews'][1]['confirmed'])
            self.assertEqual(self.grade(sid)['history_count'],result['history_count'])
            self.assertEqual(cloud.call_count,1,'Current cloud results must be reused without another paid call')

    def grade(self, sid):
        response = self.post(f'/api/submissions/{sid}/auto-grade', {})
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.json

    def seed(self, sid, pid, blocks, status='uploaded'):
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn, conn:
            conn.execute('UPDATE pages SET blocks=?,status=? WHERE id=?', (json.dumps(blocks),status,pid))

    def test_real_inline_fixture_final_four_without_teacher_or_repeat_calls(self):
        path = Path(__file__).parent/'tests/fixtures/grammar_inline_ocr.json'
        if not path.is_file():
            self.skipTest('真实 OCR 样本仅保存在本机')
        fixture = json.loads(path.read_text('utf-8'))
        answers = ['when','with','is favored','why','have adopted','to demand','making','until','incorporated','What']
        task = self.post('/api/tasks', {'name':'自动语法', 'questions':[
            dict(q,answer=a,points=1) for q,a in zip(fixture['questions'],answers)]}).json
        sid = self.submission(task)
        from PIL import Image
        buf=io.BytesIO(); Image.new('RGB',(1100,1500),'white').save(buf,'PNG')
        page=self.image(sid,content=buf.getvalue()).json
        self.seed(sid,page['id'],fixture['blocks'])
        with patch('settings.recognize_selected') as cloud:
            result=self.grade(sid)
            self.assertEqual(result['score'],4)
            self.assertTrue(result['is_final'])
            self.assertEqual(result['teacher_reviewed_count'],0)
            self.assertEqual(result['machine_graded_count'],10)
            self.assertFalse(any(q['confirmed'] for q in result['reviews']))
            self.assertEqual(result['reviews'][8]['transcript'],'uncorporated')
            self.assertEqual(result['reviews'][9]['transcript'],'what')
            self.assertEqual(self.grade(sid)['score'],4)
            cloud.assert_not_called()
        restarted=self.factory({'TESTING':True,'DATA_DIR':self.tmp.name,'CSRF_TOKEN':'test-token'}).test_client()
        self.assertTrue(restarted.get(f'/api/submissions/{sid}').json['is_final'])
        self.assertIn('机器自动批改',self.client.get(f'/submissions/{sid}/report').get_data(as_text=True))
        rows=list(csv.reader(io.StringIO(self.client.get(f"/tasks/{task['id']}/grades.csv").get_data(as_text=True).lstrip('\ufeff'))))
        self.assertIn('最终成绩',rows[1]); self.assertIn('机器自动批改',rows[1])

    def test_supplement_conflict_missing_and_teacher_override_survive_new_page(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        first=self.blocks('1. recieve')
        second=self.blocks('1. receive','2. I went home.')
        self.seed(sid,page['id'],first)
        with patch('settings.recognize_selected',return_value={'blocks':second}) as cloud:
            result=self.grade(sid); self.assertEqual(cloud.call_count,1)
        self.assertIsNone(result['score']);self.assertEqual(result['uncertain_count'],1)
        self.assertEqual(result['reviews'][0]['machine_text'],'recieve')
        self.assertEqual(result['reviews'][0]['transcript'],'receive')
        q=result['reviews'][0]
        edited=self.post(f"/api/submissions/{sid}/reviews/{q['question_id']}",{
            'transcript':'recieve','confirmed':False,'regions':q['regions'], 'score_override':1,'reason':'教师给部分分'}).json
        self.assertTrue(edited['is_final']);self.assertEqual(edited['score'],4)
        self.assertTrue(edited['reviews'][0]['confirmed'])
        page2=self.image(sid).json
        self.assertFalse(self.client.get(f'/api/submissions/{sid}').json['is_final'])
        self.seed(sid,page2['id'],self.blocks('无关文字'))
        with patch('settings.recognize_selected',return_value={'blocks':second}):
            after=self.grade(sid)
        self.assertEqual(after['reviews'][0]['transcript'],'recieve')
        self.assertEqual(after['reviews'][0]['score'],1)
        self.assertGreater(after['history_count'],result['history_count'])

    def test_success_with_no_answers_stays_pending_and_no_fake_blank(self):
        task=self.create_task();sid=self.submission(task);self.image(sid)
        with patch('settings.recognize_selected',return_value={'blocks':[]}) as cloud:
            result=self.grade(sid);self.assertEqual(cloud.call_count,2)
            self.grade(sid);self.assertEqual(cloud.call_count,2)
        self.assertFalse(result['is_final']);self.assertIsNone(result['score'])
        self.assertEqual(result['uncertain_count'],2)
        self.assertFalse(any(q['confirmed_blank'] for q in result['reviews']))

    def test_supplement_failure_and_regrading_leave_done_page_without_errors(self):
        sid=self.submission(self.create_task())
        page=self.image(sid).json
        self.seed(sid,page['id'],self.blocks('1. receive'),'done')
        with patch('settings.recognize_selected',side_effect=TimeoutError()), self.assertLogs(self.app.logger,level='WARNING'):
            result=self.grade(sid)
        self.assertEqual(result['grading_state'],'final')
        self.assertEqual(result['uncertain_count'],1)
        self.assertEqual(result['pages'][0]['error'],'')
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            conn.execute("UPDATE pages SET error='旧补识别失败' WHERE id=?",(page['id'],))
        result=self.post(f'/api/submissions/{sid}/auto-grade',{'reextract':True}).json
        self.assertEqual(result['pages'][0]['error'],'')
        self.assertFalse(result['recognition']['failed'])

    def test_service_failure_retry_retains_image_history_and_hides_secret(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        with patch('settings.recognize_selected',side_effect=RuntimeError('secret-token-do-not-log')):
            with self.assertLogs(self.app.logger,level='WARNING') as captured:
                response=self.post(f'/api/submissions/{sid}/auto-grade',{})
        self.assertEqual(response.status_code,503)
        self.assertNotIn('secret-token',response.get_data(as_text=True)+' '.join(captured.output))
        detail=self.client.get(f'/api/submissions/{sid}').json
        self.assertFalse(detail['is_final']);self.assertEqual(detail['grading_state'],'failed')
        with self.client.get(page['url']) as original:
            self.assertEqual(original.status_code,200)
        with patch('settings.recognize_selected',return_value={'blocks':self.blocks('1. receive','2. I went home.')}):
            self.assertEqual(self.grade(sid)['score'],5)

    def test_duplicate_running_and_restart_are_retryable(self):
        task=self.create_task();sid=self.submission(task);self.image(sid)
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            conn.execute("UPDATE submissions SET grading_state='running' WHERE id=?",(sid,))
        with patch('settings.recognize_selected') as cloud:
            self.assertEqual(self.post(f'/api/submissions/{sid}/auto-grade',{}).status_code,409)
            cloud.assert_not_called()
        restarted=self.factory({'TESTING':True,'DATA_DIR':self.tmp.name,'CSRF_TOKEN':'test-token'}).test_client()
        self.assertEqual(restarted.get(f'/api/submissions/{sid}').json['grading_state'],'failed')

    def test_unreadable_candidate_is_not_a_confident_wrong_answer(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        self.seed(sid,page['id'],self.blocks('1. [无法辨认]','2. I went home.'))
        with patch('settings.recognize_selected',return_value={'blocks':self.blocks('1. [无法辨认]','2. I went home.')}) as cloud:
            result=self.grade(sid)
            self.assertEqual(cloud.call_count,1)
        self.assertFalse(result['is_final']);self.assertTrue(result['reviews'][0]['uncertain'])
        self.assertEqual(result['reviews'][0]['auto_result']['source'],'no_valid_answer')
        self.assertIsNone(result['score'])
        self.assertEqual(result['known_score'],3)

    def test_missing_second_pass_clears_stale_regions_keeps_first_literal_reading(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        self.seed(sid,page['id'],self.blocks('1. recieve'))
        with patch('settings.recognize_selected',return_value={'blocks':self.blocks('没有可关联题号')}):
            result=self.grade(sid)
        q=result['reviews'][0]
        self.assertEqual(q['transcript'],'recieve');self.assertEqual(q['regions'],[])
        self.assertTrue(q['uncertain']);self.assertIn('保留',q['auto_result']['reason'])

    def test_partial_failure_retry_reuses_successful_page_and_preserves_human_draft(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json;self.image(sid)
        qid=task['questions'][0]['id']
        self.post(f'/api/submissions/{sid}/reviews/{qid}',{'transcript':'teacher draft','confirmed':False})
        with patch('settings.recognize_selected',side_effect=[{'blocks':self.blocks('1. receive')},RuntimeError('timeout')]):
            with self.assertLogs(self.app.logger,level='WARNING'):
                self.assertEqual(self.post(f'/api/submissions/{sid}/auto-grade',{}).status_code,503)
        with patch('settings.recognize_selected',return_value={'blocks':self.blocks('2. I went home.')}) as cloud:
            result=self.grade(sid);self.assertEqual(cloud.call_count,1)
        self.assertTrue(result['is_final']);self.assertEqual(result['reviews'][0]['transcript'],'teacher draft')
        self.assertEqual(result['score'],3);self.assertEqual(result['teacher_reviewed_count'],0)

    def test_explicit_rerun_preserves_teacher_and_rejects_unconfirmed_empty_edit(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        self.seed(sid,page['id'],self.blocks('1. receive','2. I went home.'))
        result=self.grade(sid);q=result['reviews'][0]
        self.assertEqual(self.post(f"/api/submissions/{sid}/reviews/{q['question_id']}",{'transcript':''}).status_code,400)
        self.post(f"/api/submissions/{sid}/reviews/{q['question_id']}",{'transcript':'teacher edit','confirmed':False,'regions':q['regions']})
        with patch('settings.recognize_selected',return_value={'blocks':self.blocks('1. receive','2. I went home.')}):
            rerun=self.post(f'/api/submissions/{sid}/auto-grade',{'rerun':True}).json
        self.assertTrue(rerun['is_final']);self.assertEqual(rerun['score'],3)
        self.assertEqual(rerun['reviews'][0]['transcript'],'teacher edit')
        self.assertTrue(rerun['reviews'][0]['confirmed'])
        self.post(f"/api/submissions/{sid}/reviews/{q['question_id']}",{'transcript':'teacher edit','regions':rerun['reviews'][0]['regions']})
        with patch('app.recognize',return_value={'blocks':self.blocks('1. receive','2. I went home.')}):
            refreshed=self.post(f"/api/pages/{page['id']}/ocr",{}).json
        self.assertTrue(refreshed['reviews'][0]['confirmed'])

    def test_supplement_targets_page_with_visible_unresolved_number(self):
        task=self.create_task();sid=self.submission(task);page1=self.image(sid).json;page2=self.image(sid).json
        self.seed(sid,page1['id'],self.blocks('1. recieve'))
        self.seed(sid,page2['id'],self.blocks('2. [无法辨认]'))
        with patch('settings.recognize_selected',return_value={'blocks':self.blocks('2. I went home.')}) as cloud:
            result=self.grade(sid)
        self.assertEqual(cloud.call_count,1)
        self.assertEqual(result['score'],3)

    def test_rerun_empty_cannot_reuse_old_final_answers_as_current(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        self.seed(sid,page['id'],self.blocks('1. receive','2. I went home.'))
        self.assertEqual(self.grade(sid)['score'],5)
        with patch('settings.recognize_selected',return_value={'blocks':[]}):
            result=self.post(f'/api/submissions/{sid}/auto-grade',{'rerun':True}).json
        self.assertFalse(result['is_final']);self.assertIsNone(result['score'])
        self.assertEqual(result['uncertain_count'],2)
        self.assertEqual(result['reviews'][0]['transcript'],'')

    def test_answer_sheet_placeholder_needs_supplement(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        blocks=self.blocks('1. ______','2. I went home.')
        self.seed(sid,page['id'],blocks)
        with patch('settings.recognize_selected',return_value={'blocks':blocks}) as cloud:
            result=self.grade(sid)
        self.assertEqual(cloud.call_count,1);self.assertTrue(result['reviews'][0]['uncertain'])

    def test_direct_ocr_clears_machine_regions_not_teacher_confirmation(self):
        task=self.create_task();sid=self.submission(task);page=self.image(sid).json
        blocks=self.blocks('1. receive','2. I went home.')
        self.seed(sid,page['id'],blocks)
        q=self.grade(sid)['reviews'][0]
        self.post(f"/api/submissions/{sid}/reviews/{q['question_id']}",{'transcript':'teacher edit','regions':q['regions']})
        with patch('app.recognize',return_value={'blocks':blocks}):
            result=self.post(f"/api/pages/{page['id']}/ocr",{}).json
        self.assertTrue(result['reviews'][0]['confirmed'])
        self.assertEqual(result['reviews'][0]['regions'],[])

    def test_trailing_punct_and_one_click_variant_rescore_and_near_miss_vlm_flag(self):
        task=self.post('/api/tasks',{'name':'Grammar Test','questions':[
            {'number':1,'kind':'grammar','answer':'have adopted','points':1},
            {'number':2,'kind':'grammar','answer':'until','points':1},
            {'number':3,'kind':'grammar','answer':'incorporated','points':1},
        ]}).json
        sid=self.submission(task);page=self.image(sid).json
        blocks=self.blocks('1. have adopted.','2. till','3. uncorporated')
        self.seed(sid,page['id'],blocks)
        graded=self.grade(sid)
        # Q1: trailing period stripped for grammar -> full score 1!
        self.assertEqual(graded['reviews'][0]['score'],1)
        # Q2: acceptable variant 'till' initially 0 -> add variant rescales automatically!
        self.assertEqual(graded['reviews'][1]['score'],0)
        q2_id=graded['reviews'][1]['question_id']
        added=self.post(f'/api/questions/{q2_id}/variants',{'variant':'till'})
        self.assertEqual(added.status_code,200,added.json)
        self.assertEqual(added.json['affected_count'],1)
        after_variant=self.client.get(f'/api/submissions/{sid}').json
        self.assertEqual(after_variant['reviews'][1]['score'],1)
        # Q3: suspected OCR near-miss (uncorporated vs incorporated) gets picked up by visual-reread-page!
        fake_cfg={'enabled':True,'base_url':'https://fake.invalid','model':'fake','api_key':'fake','limit':20}
        with patch.dict(self.app.extensions,{'read_ai_review':lambda:fake_cfg}), \
             patch('settings.reread_page',return_value=[{'number':3,'status':'readable','transcript':'incorporated'}]):
            reread=self.post(f'/api/submissions/{sid}/visual-reread-page',{'page_id':page['id']})
        self.assertEqual(reread.status_code,200,reread.json)
        self.assertEqual(reread.json['considered'],1)
        self.assertEqual(reread.json['resolved'],1)
        after_vlm=self.client.get(f'/api/submissions/{sid}').json
        self.assertFalse(after_vlm['reviews'][2]['uncertain'])
        self.assertEqual(after_vlm['reviews'][2]['transcript'],'incorporated')
        self.assertEqual(after_vlm['reviews'][2]['score'],1)

    def test_spelling_disagreement_stays_pending_even_when_reusing_ai(self):
        pairs = [('incoporated', 'incorporated'), ('unti', 'until'), ('untill', 'until'),
                 ('recieve', 'receive'), ('receeve', 'receive'), ('teh', 'the')]
        task = self.post('/api/tasks', dict(name='拼写', questions=[
            dict(number=n, kind='grammar' if n <= 3 else 'word', answer=answer, points=1)
            for n, (_, answer) in enumerate(pairs, 1)])).json
        sid = self.submission(task)
        pid = self.image(sid).json['id']
        self.seed(sid, pid, [dict(id=n, text=f'{n}. {text}', box=[0,n*30,600,n*30+25], confidence=.95)
                             for n, (text, _) in enumerate(pairs, 1)])
        self.grade(sid)
        items = [dict(number=n, status='readable', transcript=answer)
                 for n, (_, answer) in enumerate(pairs, 1)]
        config = dict(enabled=True, model='mock', api_key='synthetic', base_url='https://mock.invalid', limit=20)
        with patch.dict(self.app.extensions, {'read_ai_review': lambda: config}), \
                patch('settings.reread_page', return_value=items) as model:
            result = self.post(f'/api/submissions/{sid}/visual-reread-page', dict(page_id=pid))
            self.assertEqual(result.status_code, 200, result.json)
            self.assertEqual((result.json['resolved'], result.json['pending']), (0, len(pairs)))
            runner = self.app.extensions['grading_jobs']
            job = runner.enqueue(submission_id=sid)
            runner.drain()
            model.assert_called_once()
            completed = self.client.get(f"/api/grading-jobs/{job['id']}").json['job']
            self.assertEqual(completed['state'], 'done')
            self.assertIn(f'复用已有建议 {len(pairs)} 题', completed['message'])
        detail = self.client.get(f'/api/submissions/{sid}').json
        for q, (text, answer) in zip(detail['reviews'], pairs):
            with self.subTest(text=text):
                self.assertTrue(q['uncertain'])
                self.assertIsNone(q['score'])
                self.assertFalse(q['confirmed'])
                self.assertEqual(q['transcript'], text)
                self.assertIn('拼写', q['auto_result']['reason'])
                self.assertEqual(detail['visual_suggestions'][str(q['question_id'])]['transcript'], answer)

    def test_preexisting_ocr_uncertainty_can_still_resolve(self):
        task = self.post('/api/tasks', dict(name='字迹难辨', questions=[
            dict(number=1, kind='word', answer='receive', points=1)])).json
        sid = self.submission(task)
        pid = self.image(sid).json['id']
        self.seed(sid, pid, self.blocks('1. recieve'), 'done')
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn, conn:
            conn.execute("UPDATE submissions SET grading_state='final' WHERE id=?", (sid,))
            conn.execute("UPDATE reviews SET transcript='recieve',auto_result=? WHERE submission_id=?",
                         (json.dumps(dict(uncertain=True, reason='字迹难辨')), sid))
        with patch.dict(self.app.extensions, {'read_ai_review': lambda: dict(enabled=True, model='mock')}), \
                patch('settings.reread_page', return_value=[dict(number=1,status='readable',transcript='receive')]):
            result = self.post(f'/api/submissions/{sid}/visual-reread-page', dict(page_id=pid))
        self.assertEqual(result.json['resolved'], 1)
        q = self.client.get(f'/api/submissions/{sid}').json['reviews'][0]
        self.assertEqual((q['uncertain'], q['score'], q['confirmed']), (False, 1, False))

    def test_both_reject_auto_resolves_clear_wrong_but_keeps_one_char_borderline_uncertain(self):
        task=self.post('/api/tasks',{'name':'Both Reject Test','questions':[
            {'number':1,'kind':'grammar','answer':'incorporated','points':1,'context':'The artists would over time become (1) ______ into Chinese culture.'},
            {'number':2,'kind':'grammar','answer':'is favored','points':1,'context':'The group (2) ______ over the individual as a result.'},
        ]}).json
        sid=self.submission(task);page=self.image(sid).json
        blocks=self.blocks(
            'The artists would over time become (1) more in\ufffd\u03a6erate into Chinese culture.',
            'The group (2) (fav\ufffdred) over the individual as a result.',
        )
        self.seed(sid,page['id'],blocks)
        graded=self.grade(sid)
        self.assertTrue(graded['reviews'][0]['uncertain'])
        self.assertTrue(graded['reviews'][1]['uncertain'])
        fake_cfg={'enabled':True,'base_url':'https://fake.invalid','model':'fake','api_key':'fake','limit':20}
        vlm_items=[
            {'number':1,'status':'readable','transcript':'to incorporate'},  # clearly wrong (dist>=2) -> auto-resolve 0
            {'number':2,'status':'readable','transcript':'is favered'},      # 1-char borderline -> keep uncertain!
        ]
        with patch.dict(self.app.extensions,{'read_ai_review':lambda:fake_cfg}), \
             patch('settings.reread_page',return_value=vlm_items):
            res=self.post(f'/api/submissions/{sid}/visual-reread-page',{'page_id':page['id']})
        self.assertEqual(res.status_code,200,res.json)
        self.assertEqual(res.json['resolved'],1)
        after=self.client.get(f'/api/submissions/{sid}').json
        self.assertFalse(after['reviews'][0]['uncertain'])
        self.assertEqual(after['reviews'][0]['transcript'],'to incorporate')
        self.assertEqual(after['reviews'][0]['score'],0)
        self.assertTrue(after['reviews'][1]['uncertain'])

    def test_local_crop_guard_after_timeout_and_repeated_anomaly(self):
        task=self.post('/api/tasks',dict(name='Crop',questions=[
            dict(number=1,kind='grammar',answer='have adopted',points=1,hint='adopt')])).json
        sid=self.submission(task)
        page=self.image(sid).json
        self.seed(sid,page['id'],self.blocks('1. maxed opted'))
        question=self.grade(sid)['reviews'][0]
        route=f"/api/submissions/{sid}/reviews/{question['question_id']}/visual-reread"
        crop=dict(page_id=page['id'],box=[0,0,620,60])
        with patch('settings.visual_review_config',return_value=dict(model='mock')):
            with patch('settings.reread_handwriting',side_effect=TimeoutError()):
                self.assertEqual(self.post(route,crop).status_code,502)
            q=self.client.get(f'/api/submissions/{sid}').json['reviews'][0]
            self.assertIn('失败',q['auto_result']['reason'])
            with patch('settings.reread_handwriting',return_value=dict(status='readable',transcript='maxed opted')):
                self.assertFalse(self.post(route,crop).json['can_adopt'])
            self.assertTrue(self.client.get(f'/api/submissions/{sid}').json['reviews'][0]['uncertain'])
            with patch('settings.reread_handwriting',return_value=dict(status='readable',transcript='have adopted')):
                response=self.post(route,crop)
                self.assertTrue(response.json.get('applied'),response.json)
            self.assertEqual(self.client.get(f'/api/submissions/{sid}').json['score'],1)

    def test_ood_persisted_before_reread_then_only_safe_readings_resolve(self):
        initial=['maxed opted','ad adop']*5
        task=self.post('/api/tasks',dict(name='OCR guard',questions=[
            dict(number=n,kind='grammar',answer='have adopted',points=1,hint='adopt')
            for n in range(1,len(initial)+1)])).json
        sid=self.submission(task)
        page=self.image(sid).json
        self.seed(sid,page['id'],self.blocks(*(f'{i}. {t}' for i,t in enumerate(initial,1))))
        with patch('settings.reread_page') as model:
            graded=self.grade(sid)
            model.assert_not_called()
        self.assertEqual(graded['uncertain_count'],len(initial))
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            decisions=[json.loads(r[0]) for r in conn.execute('SELECT auto_result FROM reviews WHERE submission_id=?',(sid,))]
        self.assertEqual(len(decisions),len(initial))
        for decision in decisions:
            self.assertTrue(decision['uncertain'])
            self.assertIn('OCR',decision['reason'])
            self.assertTrue(decision['ocr_anomaly_reasons'])
        cfg=dict(enabled=True,model='mock',api_key='synthetic',base_url='https://mock.invalid')
        path=f'/api/submissions/{sid}/visual-reread-page'
        with patch.dict(self.app.extensions,{'read_ai_review':lambda:cfg}):
            with patch('settings.reread_page',side_effect=TimeoutError()):
                failed=self.post(path,dict(page_id=page['id']))
            self.assertEqual(failed.status_code,502)
            self.assertTrue(failed.json['error_code'])
            self.assertEqual(failed.json['pending'],len(initial))
            for r in self.client.get(f'/api/submissions/{sid}').json['reviews']:
                self.assertTrue(r['uncertain'])
                self.assertIn('失败',r['auto_result']['reason'])
            replies=[('ambiguous',''),('unreadable',''),('readable','maxed opted'),('readable','ad adop'),
                     ('readable','adopted'),('readable','have adopted'),('readable','haveadopted'),
                     ('readable','have adopteD'),('readable','have adopte')]
            items=[dict(number=i,status=status,transcript=t) for i,(status,t) in enumerate(replies,1)]
            with patch('settings.reread_page',return_value=items):
                res=self.post(path,dict(page_id=page['id']))
        self.assertEqual(res.json['resolved'],2,res.json)
        self.assertEqual(res.json['pending'],8)
        after=self.client.get(f'/api/submissions/{sid}').json
        self.assertEqual([r['score'] for r in after['reviews']],[None]*4+[0,1]+[None]*4)
        self.assertEqual(after['reviews'][4]['transcript'],'adopted')
        self.assertIn('未返回',after['reviews'][-1]['auto_result']['reason'])
        for r in after['reviews'][4:6]:
            self.assertFalse(r['uncertain'])
            self.assertNotIn('ocr_anomaly_reasons',r['auto_result'])
            self.assertTrue(r['auto_result']['ai_review']['original']['ocr_anomaly_reasons'])

    def test_grammar_ood_anomaly_catches_implausible_ocr_reads_and_ignores_normal_wrong_answers(self):
        task=self.post('/api/tasks',{'name':'Grammar OOD','questions':[
            {'number':1,'kind':'grammar','answer':'until','points':1,'hint':''},
            {'number':2,'kind':'grammar','answer':'until','points':1,'hint':''},
            {'number':3,'kind':'grammar','answer':'have adopted','points':1,'hint':'adopt'},
            {'number':4,'kind':'grammar','answer':'have adopted','points':1,'hint':'adopt'},
        ]}).json
        sid=self.submission(task);page=self.image(sid).json
        # Q1: 'lunch' (OOD non-function word on hintless blank -> caught!)
        # Q2: 'before' (normal wrong function word -> NOT sent to VLM!)
        # Q3: 'maxed opted' (missing 'adopt' stem on prompted blank -> caught!)
        # Q4: 'adopted' (normal wrong tense containing 'adopt' stem -> NOT sent to VLM!)
        blocks=self.blocks('1. lunch','2. before','3. maxed opted','4. adopted')
        self.seed(sid,page['id'],blocks)
        self.grade(sid)
        fake_cfg={'enabled':True,'base_url':'https://fake.invalid','model':'fake','api_key':'fake','limit':20}
        vlm_items=[
            {'number':1,'status':'readable','transcript':'until'},
            {'number':3,'status':'readable','transcript':'have adopted'},
        ]
        with patch.dict(self.app.extensions,{'read_ai_review':lambda:fake_cfg}), \
             patch('settings.reread_page',return_value=vlm_items) as reread_mock:
            res=self.post(f'/api/submissions/{sid}/visual-reread-page',{'page_id':page['id']})
        self.assertEqual(res.status_code,200,res.json)
        self.assertEqual(reread_mock.call_args.args[2],[1,3])
        self.assertEqual(res.json['resolved'],2)
        after=self.client.get(f'/api/submissions/{sid}').json
        self.assertEqual([r['score'] for r in after['reviews']],[1,0,1,0])

    def test_ood_vlm_ambiguous_or_still_ood_flags_uncertain_instead_of_silent_zero(self):
        task=self.post('/api/tasks',{'name':'Grammar OOD Uncertain Fallback','questions':[
            {'number':1,'kind':'grammar','answer':'is favored','points':1,'hint':'favor'},
            {'number':2,'kind':'grammar','answer':'until','points':1,'hint':''},
            {'number':3,'kind':'grammar','answer':'until','points':1,'hint':''},
        ]}).json
        sid=self.submission(task);page=self.image(sid).json
        # Q1: 'favored is a kind of code' (OOD) -> VLM returns 'ambiguous' -> must become uncertain!
        # Q2: 'lunch' (OOD) -> VLM returns 'learn' (still OOD on hintless blank) -> must become uncertain!
        # Q3: 'before' (normal wrong) -> NOT sent to VLM, stays 0 pts & certain.
        blocks=self.blocks('1. favored is a kind of code','2. lunch','3. before')
        self.seed(sid,page['id'],blocks)
        graded=self.grade(sid)
        self.assertTrue(graded['reviews'][0]['uncertain'])
        self.assertTrue(graded['reviews'][1]['uncertain'])
        fake_cfg={'enabled':True,'base_url':'https://fake.invalid','model':'fake','api_key':'fake','limit':20}
        vlm_items=[
            {'number':1,'status':'ambiguous','transcript':''},
            {'number':2,'status':'readable','transcript':'learn'},
        ]
        with patch.dict(self.app.extensions,{'read_ai_review':lambda:fake_cfg}), \
             patch('settings.reread_page',return_value=vlm_items) as reread_mock:
            res=self.post(f'/api/submissions/{sid}/visual-reread-page',{'page_id':page['id']})
        self.assertEqual(res.status_code,200,res.json)
        self.assertEqual(reread_mock.call_args.args[2],[1,2])
        self.assertEqual(res.json['resolved'],0)
        self.assertEqual(res.json['pending'],2)
        after=self.client.get(f'/api/submissions/{sid}').json
        self.assertTrue(after['reviews'][0]['uncertain'])
        self.assertIsNone(after['reviews'][0]['score'])
        self.assertIn('涂改或字迹难辨',after['reviews'][0]['auto_result']['reason'])
        self.assertTrue(after['reviews'][1]['uncertain'])
        self.assertIsNone(after['reviews'][1]['score'])
        self.assertIn('learn',after['reviews'][1]['auto_result']['reason'])
        self.assertFalse(after['reviews'][2]['uncertain'])
        self.assertEqual(after['reviews'][2]['score'],0)
        self.assertFalse(after['is_final'])

    def test_uk_us_spelling_equivalence_in_grammar_only(self):
        from grading import compare
        self.assertTrue(compare('is favoured', 'is favored', [], kind='grammar')['matched'])
        self.assertTrue(compare('Colour', 'Color', [], kind='grammar')['matched'])
        self.assertTrue(compare('realised', 'realized', [], kind='grammar')['matched'])
        self.assertTrue(compare('travelled', 'traveled', [], kind='grammar')['matched'])
        # Dictation (word) remains strict
        self.assertFalse(compare('favoured', 'favored', [], kind='word')['matched'])
        # Mid-sentence lowercase grammar answers tolerate leading uppercase; sentence-initial uppercase and mid-word caps stay strict
        self.assertTrue(compare('When', 'when', [], kind='grammar')['matched'])
        self.assertTrue(compare('Why', 'why', [], kind='grammar')['matched'])
        self.assertTrue(compare('Is favoured', 'is favored', [], kind='grammar')['matched'])
        self.assertFalse(compare('have adopteD', 'have adopted', [], kind='grammar')['matched'])
        self.assertFalse(compare('what', 'What', [], kind='grammar')['matched'])
        self.assertFalse(compare('When', 'when', [], kind='word')['matched'])

    def test_ood_clean_wrong_replaces_garbled_ocr_and_borderline_vlm_flags_uncertain(self):
        task=self.post('/api/tasks',{'name':'Clean Wrong + Borderline','questions':[
            {'number':1,'kind':'grammar','answer':'is favored','points':1,'hint':'favor'},
            {'number':2,'kind':'grammar','answer':'why','points':1,'hint':''},
            {'number':3,'kind':'grammar','answer':'until','points':1,'hint':''},
            {'number':4,'kind':'grammar','answer':'have adopted','points':1,'hint':'adopt'},
        ]}).json
        sid=self.submission(task);page=self.image(sid).json
        # Q1: OCR='towards' (OOD) -> VLM='favors' (clean wrong, has stem, dist>=2) -> auto-replace transcript to 'favors', 0 pts!
        # Q2: OCR='Nice' (OOD) -> VLM='like' (clean wrong function word, dist>=2) -> auto-replace transcript to 'like', 0 pts!
        # Q3: OCR='anti' (OOD) -> VLM='unti' (1-edit borderline from 'until') -> flag uncertain=True!
        # Q4: OCR='maxed opted' (OOD) -> VLM='havedopted' (space-collapsed 1-edit from 'have adopted') -> flag uncertain=True!
        blocks=self.blocks('1. towards','2. Nice','3. anti','4. maxed opted')
        self.seed(sid,page['id'],blocks)
        self.grade(sid)
        fake_cfg={'enabled':True,'base_url':'https://fake.invalid','model':'fake','api_key':'fake','limit':20}
        vlm_items=[
            {'number':1,'status':'readable','transcript':'favors'},
            {'number':2,'status':'readable','transcript':'like'},
            {'number':3,'status':'readable','transcript':'unti'},
            {'number':4,'status':'readable','transcript':'havedopted'},
        ]
        with patch.dict(self.app.extensions,{'read_ai_review':lambda:fake_cfg}), \
             patch('settings.reread_page',return_value=vlm_items):
            res=self.post(f'/api/submissions/{sid}/visual-reread-page',{'page_id':page['id']})
        self.assertEqual(res.status_code,200,res.json)
        self.assertEqual(res.json['resolved'],2)
        self.assertEqual(res.json['pending'],2)
        after=self.client.get(f'/api/submissions/{sid}').json
        # Q1 & Q2: garbled OCR replaced by clean real wrong answer, 0 pts, not uncertain
        self.assertEqual(after['reviews'][0]['transcript'],'favors')
        self.assertEqual(after['reviews'][0]['score'],0)
        self.assertFalse(after['reviews'][0]['uncertain'])
        self.assertEqual(after['reviews'][1]['transcript'],'like')
        self.assertEqual(after['reviews'][1]['score'],0)
        self.assertFalse(after['reviews'][1]['uncertain'])
        # Q3 & Q4: 1-edit borderline VLM reads flagged uncertain for teacher review
        self.assertTrue(after['reviews'][2]['uncertain'])
        self.assertIn('仅差 1 字或空格',after['reviews'][2]['auto_result']['reason'])
        self.assertTrue(after['reviews'][3]['uncertain'])
        self.assertIn('仅差 1 字或空格',after['reviews'][3]['auto_result']['reason'])


class AutoIdentityTests(unittest.TestCase):
    setUp = test_batch.BatchTests.setUp
    post = test_batch.BatchTests.post
    patch = test_batch.BatchTests.patch
    klass = test_batch.BatchTests.klass
    task = test_batch.BatchTests.task
    setup_assignment = test_batch.BatchTests.setup_assignment
    upload_batch = test_batch.BatchTests.upload_batch

    def test_unique_links_automatically_and_exports_same_final_score(self):
        aid,students=self.setup_assignment();photo=self.upload_batch(aid)
        blocks=[{'id':0,'text':'学号：001 姓名：张同学','box':[0,0,400,40]},
                {'id':1,'text':'1. receive','box':[0,60,400,100]}]
        with patch('batch_photos.recognize',return_value={'blocks':blocks}):
            identified=self.post(f"/api/batch-photos/{photo['id']}/identify",{}).json
        self.assertEqual(identified['status'],'confirmed')
        self.assertEqual(identified['identity_source'],'machine')
        sid=identified['submission_id']
        with patch('settings.recognize_selected') as cloud:
            graded=self.post(f'/api/submissions/{sid}/auto-grade',{}).json
            cloud.assert_not_called()
        self.assertTrue(graded['is_final'])
        assignment=self.client.get(f'/api/assignments/{aid}').json
        self.assertEqual(assignment['final_average'],2)
        self.assertEqual(assignment['counts']['completed'],1)
        rows=list(load_workbook(io.BytesIO(self.client.get(f'/assignments/{aid}/grades.xlsx').data)).active.values)
        self.assertEqual(rows[1][7],2);self.assertIn('机器自动批改',rows[1])
        payload={'assignment_student_id':students[0]['id'],'confirmed':True}
        self.assertEqual(self.post(f"/api/batch-photos/{photo['id']}/confirm",payload).json['page_id'],identified['page_id'])

    def test_conflict_and_ambiguous_stay_unassigned(self):
        aid,students=self.setup_assignment()
        for value in ['姓名：李同学','学号：001 姓名：李同学','无身份']:
            photo=self.upload_batch(aid)
            with patch('batch_photos.recognize',return_value={'blocks':[{'id':0,'text':value,'box':[0,0,400,40]}]}):
                result=self.post(f"/api/batch-photos/{photo['id']}/identify",{}).json
            self.assertIsNone(result['submission_id'])


if __name__ == '__main__':
    unittest.main()
