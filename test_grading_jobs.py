"""Durable jobs use temporary SQLite and fake OCR; no real provider calls."""
import importlib.util
import io
import json
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from app import create_app, now
import test_classes


class GradingJobTests(unittest.TestCase):
    post = test_classes.ClassTests.post
    klass = test_classes.ClassTests.klass
    task = test_classes.ClassTests.task

    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('grading_jobs'), 'Durable grading jobs are missing')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.headers = {'X-CSRF-Token': 'test'}
        self.restart()
        cid = self.klass()
        for code, name in [('001', '张同学'), ('002', '王同学')]:
            self.post(f'/api/classes/{cid}/members', {'student_code': code, 'name': name})
        tid = self.task()
        self.aid = self.post(f'/api/tasks/{tid}/assignments', {'class_ids': [cid]}).json['assignments'][0]['id']

    @contextmanager
    def db(self):
        conn = sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def restart(self):
        from grading_jobs import register
        self.app = create_app({'TESTING': True, 'DATA_DIR': self.tmp.name, 'CSRF_TOKEN': 'test'})
        if 'grading_jobs' not in self.app.extensions:
            def row(conn, table, record_id):
                from flask import abort
                found = conn.execute(f'SELECT * FROM {table} WHERE id=?', (record_id,)).fetchone()
                if found is None:
                    abort(404)
                return dict(found)
            register(self.app, self.db, row, now)
        self.client = self.app.test_client()
        self.runner = self.app.extensions['grading_jobs']

    def photo(self):
        image = io.BytesIO()
        Image.new('RGB', (640, 240), 'white').save(image, 'PNG')
        response = self.client.post(f'/api/assignments/{self.aid}/photos', data={
            'image': (io.BytesIO(image.getvalue()), 'photo.png')}, headers=self.headers)
        response.request.environ['wsgi.input'].close()
        self.assertEqual(response.status_code, 201, response.json)
        return response.json['id']

    def job(self):
        return self.client.get(f'/api/assignments/{self.aid}/grading-jobs').json['job']

    def start(self):
        result = self.post(f'/api/assignments/{self.aid}/grading-jobs', {})
        self.assertEqual(result.status_code, 202, result.json)
        return result.json['job']

    def ocr(self, code='001', name='张同学'):
        return {'blocks': [{'id': 0, 'text': f'学号：{code} 姓名：{name}', 'box': [0, 0, 600, 40]},
                           {'id': 1, 'text': '1. receive', 'box': [0, 50, 600, 90]}]}

    def capture(self, n, *, session='a'*32, token=None, append_to=None):
        image = io.BytesIO()
        Image.new('RGB', (640, 240), (n, 200, 200)).save(image, 'PNG')
        data = {'image': (io.BytesIO(image.getvalue()), 'photo.png'),
                'capture_id': session, 'upload_id': token or f'{n:032x}'}
        if append_to is not None:
            data['append_to_upload_id'] = f'{append_to:032x}'
        response = self.client.post(f'/api/assignments/{self.aid}/photos', data=data, headers=self.headers)
        response.request.environ['wsgi.input'].close()
        return response

    def finish_capture(self, count):
        return self.post(f"/api/assignments/{self.aid}/captures/{'a'*32}/finish", {'photo_count':count})

    def test_capture_second_page_follows_parent_and_never_matches_independently(self):
        cid = self.klass('多页语法测试班')
        for code, name in [('001','张同学'), ('002','王同学'), ('003','李同学')]:
            self.post(f'/api/classes/{cid}/members', {'student_code':code,'name':name})
        tid = self.post('/api/tasks', {'name':'Grammar', 'questions':[
            {'number':1, 'kind':'grammar', 'answer':'receive', 'points':2}]}).json['id']
        self.aid = self.post(f'/api/tasks/{tid}/assignments', {'class_ids':[cid]}).json['assignments'][0]['id']
        path = f'/api/assignments/{self.aid}'
        unsigned = {'blocks':[{'id':1, 'text':'1. receive', 'box':[0, 50, 600, 90]}]}
        other = self.ocr('002', '王同学')
        readings = {1:self.ocr(), 2:other, 3:other, 4:unsigned, 5:other}
        def read(_, filename, *args, **kwargs):
            with Image.open(filename) as image:
                return readings.get(image.convert('RGB').getpixel((0,0))[0], unsigned)

        with patch('settings.recognize_selected', side_effect=read):
            first = self.capture(1)
            self.assertEqual(first.status_code, 201, first.json)
            self.runner.drain()
            self.assertEqual(self.capture(2, append_to=90).status_code, 409)
            second = self.capture(2, append_to=1)
            self.assertEqual(second.status_code, 201, second.json)
            self.assertEqual(self.capture(2, append_to=1).status_code, 200)
            self.assertEqual(self.capture(2).status_code, 409)
            self.assertEqual(self.capture(3, append_to=1).status_code, 409)
            self.runner.drain()
            self.assertEqual(self.capture(3).status_code, 201)
            self.runner.drain()
            self.assertEqual(self.capture(4).status_code, 201)
            pending = self.capture(5, append_to=4)
            self.assertEqual(pending.status_code, 201, pending.json)
            self.assertEqual(self.finish_capture(5).status_code, 202)
            self.runner.drain()
            photos = self.client.get(path+'/photos').json['photos']
            self.assertIsNotNone(photos[0]['submission_id'])
            self.assertEqual(photos[0]['submission_id'], photos[1]['submission_id'])
            self.assertNotEqual(photos[0]['submission_id'], photos[2]['submission_id'])
            self.assertIsNone(photos[3]['submission_id'])
            self.assertIsNone(photos[4]['submission_id'])
            self.assertFalse(photos[1]['identified_text'])
            self.assertEqual(photos[4]['match_details']['capture']['append_to'], photos[3]['id'])
            with self.db() as conn:
                self.assertGreater(conn.execute('SELECT COUNT(*) FROM ocr_runs WHERE page_id=? AND success=1',
                                               (photos[1]['page_id'],)).fetchone()[0], 0)
            roster = {s['student_code']:s['id'] for s in self.client.get(path).json['students']}
            self.assertEqual(self.post(f"/api/batch-photos/{pending.json['id']}/confirm", {
                'confirmed':True, 'append_page':True, 'assignment_student_id':roster['002']}).status_code, 409)
            self.assertEqual(self.post(f"/api/batch-photos/{pending.json['id']}/identify", {}).status_code, 409)
            linked = self.post(f"/api/batch-photos/{photos[3]['id']}/confirm", {
                'confirmed':True, 'auto_grade':True, 'assignment_student_id':roster['003']})
            self.assertEqual(linked.status_code, 200, linked.json)
            self.runner.drain()
            photos = self.client.get(path+'/photos').json['photos']
            self.assertEqual(photos[3]['submission_id'], photos[4]['submission_id'])
            with self.db() as conn:
                latest = conn.execute('SELECT errors FROM grading_jobs WHERE submission_id=? ORDER BY id DESC LIMIT 1',
                                      (photos[3]['submission_id'],)).fetchone()
                self.assertEqual(json.loads(latest['errors']), [])

    def test_continuous_capture_grades_before_last_upload_and_drains_once(self):
        cid = self.klass('连拍测试班')
        names = ['张同学', '王同学', '李同学', '赵同学']
        answers = []
        for n, name in enumerate(names, 1):
            code = f'{n:03d}'
            self.post(f'/api/classes/{cid}/members', {'student_code':code, 'name':name})
            answers.append(self.ocr(code, name))
        tid = self.post('/api/tasks', {'name':'Grammar', 'questions':[
            {'number':1, 'kind':'grammar', 'answer':'receive', 'points':2}]}).json['id']
        self.aid = self.post(f'/api/tasks/{tid}/assignments', {'class_ids':[cid]}).json['assignments'][0]['id']
        path = f'/api/assignments/{self.aid}'
        with patch('settings.recognize_selected', side_effect=answers) as ocr:
            first = self.capture(1)
            self.assertEqual(first.status_code, 201, first.json)
            self.assertIsNotNone(self.job())
            for _ in range(6):
                if self.job()['stage'] == 'grading':
                    break
                self.runner.run_next()
            self.assertEqual(self.job()['stage'], 'grading')
            second = self.capture(2)
            self.assertEqual(second.status_code, 201, second.json)
            self.assertEqual(self.capture(2).json['id'], second.json['id'])
            self.assertEqual(self.capture(3, token=f'{2:032x}').status_code, 409)
            self.assertEqual(self.capture(3, session='b'*32).status_code, 409)
            self.assertEqual(self.capture(3).status_code, 201)
            self.assertEqual(self.client.get(path+'/photos').json['summary']['processing_photos'], 2)
            self.runner.drain()
            self.assertEqual(ocr.call_count, 3)
            self.assertEqual(self.job()['state'], 'done')
            self.assertEqual(self.finish_capture(4).status_code, 409)
            self.assertEqual(self.capture(4).status_code, 201)
            self.assertEqual(self.finish_capture(4).status_code, 202)
            self.assertFalse(self.client.get(path+'/photos').json['photos'][0]['is_final'])
            self.runner.drain()
            self.assertEqual(self.finish_capture(4).status_code, 200)
            self.assertEqual(self.capture(4).status_code, 200)
            self.assertEqual(self.capture(5).status_code, 409)
            self.runner.drain()
            self.assertEqual(ocr.call_count, 4)
        photos = self.client.get(path+'/photos').json['photos']
        self.assertEqual([p['score'] for p in photos], [2]*4)
        self.assertTrue(all(p['is_final'] for p in photos))
        self.assertEqual(len({p['submission_id'] for p in photos}), 4)
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM submissions').fetchone()[0], 4)
            self.assertEqual(conn.execute('SELECT count(*) FROM grading_jobs').fetchone()[0], 3)

    def test_capture_late_duplicate_blocks_final_score_until_teacher_resolves(self):
        path = f'/api/assignments/{self.aid}'
        with patch('settings.recognize_selected', side_effect=[
                self.ocr(), self.ocr(), {'blocks':[]}, self.ocr('002','王同学')]):
            self.capture(1)
            self.runner.drain()
            first = self.client.get(path+'/photos').json['photos'][0]
            self.assertEqual(first['score'], 2)
            self.assertFalse(first['is_final'])
            duplicate = self.capture(2).json['id']
            self.capture(3)
            self.capture(4)
            self.runner.drain()
        self.assertEqual(self.finish_capture(4).status_code, 200)
        photos = self.client.get(path+'/photos').json['photos']
        self.assertEqual(photos[0]['capture_hold'], 'duplicate')
        self.assertIsNone(photos[0]['score'])
        self.assertFalse(photos[0]['is_final'])
        self.assertEqual(photos[1]['match_details']['method'], 'duplicate')
        self.assertIsNone(photos[1]['submission_id'])
        self.assertIsNone(photos[2]['submission_id'])
        self.assertTrue(photos[3]['is_final'])
        self.assertEqual(self.client.get(path).json['counts']['completed'], 1)
        self.assertEqual(self.client.get(path+'/analysis').json['counts']['final'], 1)
        export = self.client.get(f'/assignments/{self.aid}/grades.csv').get_data(as_text=True)
        self.assertEqual(export.count('最终成绩'), 1)
        self.assertEqual(self.post(f'/api/batch-photos/{duplicate}/exclude', {'excluded':True}).status_code, 200)
        self.assertEqual(self.client.get(path).json['counts']['completed'], 2)

    def test_capture_restart_preserves_backlog_and_skips_uncertain_ocr(self):
        self.assertEqual(self.capture(1, session='bad').status_code, 400)
        first = self.capture(1).json['id']
        second = self.capture(2).json['id']
        job = self.job()
        self.assertEqual(self.finish_capture(3).status_code, 409)
        self.assertEqual(self.post(f'/api/batch-photos/{second}/identify', {}).status_code, 409)
        with self.db() as conn:
            conn.execute("UPDATE batch_photos SET status='identifying' WHERE id=?", (first,))
        self.restart()
        self.assertEqual(self.job()['state'], 'interrupted')
        self.assertEqual(self.capture(3).status_code, 409)
        self.assertEqual(self.capture(2).json['id'], second)
        self.assertEqual(self.post(f"/api/grading-jobs/{job['id']}/resume", {}).status_code, 202)
        with patch('settings.recognize_selected', return_value=self.ocr('002','王同学')) as ocr:
            self.runner.drain()
            self.assertEqual(ocr.call_count, 1)
        self.assertEqual(self.finish_capture(2).status_code, 200)
        photos = self.client.get(f'/api/assignments/{self.aid}/photos').json['photos']
        self.assertEqual(photos[0]['status'], 'error')
        self.assertIsNone(photos[0]['submission_id'])
        self.assertTrue(photos[1]['is_final'])

    def test_capture_leaves_older_unassigned_ocr_untouched(self):
        previous = self.photo()
        with patch('settings.recognize_selected', return_value=self.ocr()):
            self.post(f'/api/batch-photos/{previous}/identify', {'defer_link':True})
        before = self.client.get(f'/api/batch-photos/{previous}').json
        self.capture(1)
        with patch('settings.recognize_selected', return_value=self.ocr('002','王同学')) as ocr:
            self.runner.drain()
            self.assertEqual(ocr.call_count, 1)
        self.assertEqual(self.finish_capture(1).status_code, 200)
        self.assertEqual(self.client.get(f'/api/batch-photos/{previous}').json, before)

    def test_capture_late_match_cannot_replace_teacher_confirmed_photo(self):
        path = f'/api/assignments/{self.aid}'
        rid = self.client.get(path).json['students'][0]['id']
        original = self.photo()
        sid = self.post(f'/api/batch-photos/{original}/confirm',
                        {'confirmed': True, 'assignment_student_id': rid}).json['submission_id']
        before = self.client.get(f'/api/submissions/{sid}').json
        self.capture(1)
        with patch('settings.recognize_selected', return_value=self.ocr()):
            self.runner.drain()
        self.assertEqual(self.finish_capture(1).status_code, 200)
        self.assertEqual(self.client.get(f'/api/submissions/{sid}').json, before)
        self.assertIsNone(self.client.get(path+'/photos').json['photos'][1]['submission_id'])

    def test_snapshot_and_active_start_are_idempotent_and_complete_without_browser(self):
        self.assertIsNone(self.job())
        self.photo()
        job = self.start()
        self.assertEqual(job['state'], 'queued')
        self.assertEqual(job['total'], 1)
        self.assertEqual(self.start()['id'], job['id'])
        image = io.BytesIO()
        Image.new('RGB', (640, 240), 'white').save(image, 'PNG')
        for state in ('queued','running','interrupted','failed'):
            with self.db() as conn:
                conn.execute('UPDATE grading_jobs SET state=? WHERE id=?', (state,job['id']))
            response = self.client.post(f'/api/assignments/{self.aid}/photos', data={
                'image': (io.BytesIO(image.getvalue()), 'another-tab.png')}, headers=self.headers)
            response.request.environ['wsgi.input'].close()
            self.assertEqual(response.status_code,409, 'Other tabs must not upload outside the job snapshot')
        with self.db() as conn:
            conn.execute("UPDATE grading_jobs SET state='queued' WHERE id=?", (job['id'],))
        with patch('settings.recognize_selected', return_value=self.ocr()) as cloud:
            self.runner.drain()
            self.assertEqual(cloud.call_count, 1)
        self.assertEqual(self.job()['state'], 'done')
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM batch_photos').fetchone()[0],1)
            sub = conn.execute('SELECT id FROM submissions').fetchone()[0]
        self.assertEqual(self.client.get(f'/api/submissions/{sub}').json['score'], 2)

    def test_window_refills_and_saves_progress_while_first_photo_waits(self):
        ids = [self.photo() for _ in range(4)]
        self.app.config['IDENTIFY_CONCURRENCY'] = 2
        self.start()
        fourth = threading.Event()
        progress = []

        def identify(app, path, payload, **kwargs):
            pid = int(path.split('/')[-2])
            if pid == ids[0]:
                self.assertTrue(fourth.wait(5), '第四张被第一张阻塞')
            elif pid == ids[3]:
                fourth.set()
            if pid != ids[0]:
                with self.db() as conn:
                    progress.append(conn.execute('SELECT completed FROM grading_jobs').fetchone()[0])
            return SimpleNamespace(status_code=200)

        with patch('grading_jobs.internal_post', side_effect=identify) as post:
            self.runner.run_next()
        self.assertEqual(post.call_count, 4)
        self.assertEqual(self.job()['completed'], 4)
        self.assertEqual(self.job()['errors'], [])
        self.assertEqual(progress[:2], [0, 1])

    def test_resume_out_of_order_failure_and_success_before_progress_commit(self):
        first, bad, saved, last = [self.photo() for _ in range(4)]
        self.app.config['IDENTIFY_CONCURRENCY'] = 2
        job = self.start()
        release = threading.Event()
        from grading_jobs import internal_post

        def identify(app, path, payload, **kwargs):
            if path == f'/api/batch-photos/{first}/identify':
                if not release.wait(5):
                    raise AssertionError('未触发中断')
                raise SystemExit
            return internal_post(app, path, payload, **kwargs)

        save = self.runner.save

        def interrupt(job, **changes):
            if changes.get('completed') == 2:
                release.set()
                raise SystemExit
            save(job, **changes)

        with patch('grading_jobs.internal_post', side_effect=identify), patch.object(
                self.runner, 'save', side_effect=interrupt), patch(
                'settings.recognize_selected', side_effect=[RuntimeError(), self.ocr()]) as cloud:
            with self.assertRaises(SystemExit):
                self.runner.run_next()
            self.assertEqual(cloud.call_count, 2)
        self.restart()
        self.assertEqual(self.job()['completed'], 1)
        self.assertEqual(self.job()['errors'][0]['photo_id'], bad)
        self.app.config['IDENTIFY_CONCURRENCY'] = 2
        self.post(f"/api/grading-jobs/{job['id']}/resume", {})
        with patch('grading_jobs.internal_post', wraps=internal_post) as post, patch(
                'settings.recognize_selected', return_value=self.ocr()) as cloud:
            self.runner.run_next()
            self.assertCountEqual([call.args[1] for call in post.call_args_list],
                                  [f'/api/batch-photos/{pid}/identify' for pid in (first, last)])
            self.assertEqual(cloud.call_count, 2)
        self.assertEqual(self.job()['completed'], 4)
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT status FROM batch_photos WHERE id=?', (saved,)).fetchone()[0],
                             'identified')

    def test_restart_requires_resume_and_reuses_completed_identity(self):
        self.photo(); self.photo()
        job = self.start()
        with patch('settings.recognize_selected', return_value=self.ocr()) as cloud:
            self.runner.run_next()
            self.assertEqual(cloud.call_count, 1)
        self.restart()
        self.assertEqual(self.job()['state'], 'interrupted')
        with patch('settings.recognize_selected', return_value=self.ocr('002', '王同学')) as cloud:
            self.runner.drain()
            cloud.assert_not_called()
            result = self.post(f"/api/grading-jobs/{job['id']}/resume", {})
            self.assertEqual(result.status_code, 202, result.json)
            self.assertEqual(self.start()['id'], job['id'])
            self.runner.drain()
            self.assertEqual(cloud.call_count, 1)
        self.assertEqual(self.job()['state'], 'done')
        self.assertEqual(self.job()['errors'], [])

    def test_identity_failure_does_not_abort_other_photos_or_leak_provider_error(self):
        bad = self.photo(); self.photo()
        self.start()
        with patch('settings.recognize_selected', side_effect=[RuntimeError('secret-api-key'), self.ocr()]):
            self.runner.drain()
        job = self.job()
        self.assertEqual(job['state'], 'done')
        self.assertEqual(job['errors'][0]['photo_id'], bad)
        self.assertNotIn('secret-api-key', json.dumps(job))
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM submissions WHERE grading_state='final'").fetchone()[0], 1)

    def test_failed_grade_is_saved_and_next_student_still_finishes(self):
        self.photo(); self.photo()
        self.start()
        with patch('settings.recognize_selected', side_effect=[self.ocr(), self.ocr('002', '王同学')]):
            while self.job()['stage'] != 'grading':
                self.runner.run_next()
        with self.db() as conn:
            first = conn.execute('SELECT id FROM submissions ORDER BY id LIMIT 1').fetchone()[0]
            conn.execute("UPDATE pages SET blocks='[]',status='uploaded' WHERE submission_id=?", (first,))
        with self.assertLogs(self.app.logger, level='WARNING') as logs:
            with patch('settings.recognize_selected', side_effect=RuntimeError('secret-provider-error')):
                self.runner.drain()
        job = self.job()
        self.assertEqual(job['state'], 'done')
        self.assertEqual(job['errors'][0]['submission_id'], first)
        self.assertNotIn('secret-provider-error', json.dumps(job))
        self.assertNotIn('secret-provider-error', '\n'.join(logs.output))
        with self.db() as conn:
            states = [s[0] for s in conn.execute('SELECT grading_state FROM submissions ORDER BY id')]
        self.assertEqual(states, ['failed', 'final'])

    def test_restart_after_grade_commit_reuses_final_result_even_if_cursor_was_not_saved(self):
        self.photo()
        job = self.start()
        with patch('settings.recognize_selected', return_value=self.ocr()) as cloud:
            while self.job()['stage'] != 'grading':
                self.runner.run_next()
            self.runner.run_next()
            self.assertEqual(cloud.call_count, 1)
        with self.db() as conn:
            conn.execute('UPDATE grading_jobs SET grade_cursor=0,completed=0 WHERE id=?', (job['id'],))
            events = conn.execute('SELECT COUNT(*) FROM review_events').fetchone()[0]
        self.restart()
        self.post(f"/api/grading-jobs/{job['id']}/resume", {})
        with patch('settings.recognize_selected') as cloud:
            self.runner.drain()
            cloud.assert_not_called()
        self.assertEqual(self.job()['state'], 'done')
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM review_events').fetchone()[0], events)

    def test_missing_empty_and_invalid_requests_do_not_create_jobs(self):
        self.assertEqual(self.post('/api/assignments/9999/grading-jobs', {}).status_code, 404)
        self.assertEqual(self.post(f'/api/assignments/{self.aid}/grading-jobs', {}).status_code, 400)
        self.photo()
        self.assertEqual(self.post(f'/api/assignments/{self.aid}/grading-jobs', []).status_code, 400)
        self.assertEqual(self.post('/api/grading-jobs/9999/resume', {}).status_code, 404)
        self.assertIsNone(self.job())

    def cached_photo_and_single_job(self):
        cached=self.photo();selected=self.photo()
        with patch('settings.recognize_selected',return_value=self.ocr()):
            result=self.post(f'/api/batch-photos/{cached}/identify',{'defer_link':True})
            self.assertEqual(result.status_code,200,result.json)
        job=self.post(f'/api/batch-photos/{selected}/process',{}).json['job']
        return cached,selected,job

    def test_single_photo_job_grades_all_newly_matched_cached_photos_without_reidentifying(self):
        cached,selected,job=self.cached_photo_and_single_job()
        with patch('settings.recognize_selected',return_value=self.ocr('002','王同学')) as cloud:
            self.runner.drain()
            self.assertEqual(cloud.call_count,1,'Only the selected, previously unrecognized photo uses OCR')
        with self.db() as conn:
            photos=conn.execute('SELECT id,submission_id FROM batch_photos ORDER BY id').fetchall()
            grades=conn.execute('SELECT id,grading_state FROM submissions ORDER BY id').fetchall()
            snapshot=json.loads(conn.execute('SELECT photo_ids FROM grading_jobs WHERE id=?',(job['id'],)).fetchone()[0])
        self.assertEqual([s['grading_state'] for s in grades],['final','final'])
        self.assertEqual(set(snapshot),{cached,selected})
        self.assertEqual(len({p['submission_id'] for p in photos}),2)
        self.assertEqual(self.job()['total'],2)

    def test_restart_after_matching_commit_still_grades_extra_cached_photos(self):
        cached,selected,job=self.cached_photo_and_single_job()
        with patch('settings.recognize_selected',return_value=self.ocr('002','王同学')):
            while self.job()['stage']!='matching':self.runner.run_next()
        save=self.runner.save
        def crash_after_match(current,**changes):
            if changes.get('stage')=='grading':raise SystemExit('synthetic process termination')
            return save(current,**changes)
        with patch.object(self.runner,'save',side_effect=crash_after_match):
            with self.assertRaises(SystemExit):self.runner.run_next()
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM batch_photos WHERE submission_id IS NOT NULL').fetchone()[0],2)
        self.restart()
        self.assertEqual(self.job()['state'],'interrupted')
        self.assertEqual(self.post(f"/api/grading-jobs/{job['id']}/resume",{}).status_code,202)
        with patch('settings.recognize_selected') as cloud:
            self.runner.drain();cloud.assert_not_called()
        with self.db() as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM submissions WHERE grading_state='final'").fetchone()[0],2)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM pages').fetchone()[0],2)

    def test_missing_batch_uses_cached_pages_once_and_preserves_confirmed_grades(self):
        path = f'/api/assignments/{self.aid}'
        for code, name in [('001', '张同学'), ('002', '王同学')]:
            pid = self.photo()
            with patch('settings.recognize_selected', return_value=self.ocr(code, name)):
                self.assertEqual(self.post(f'/api/batch-photos/{pid}/identify', {}).status_code, 200)
        with self.db() as conn:
            first, second = [r[0] for r in conn.execute('SELECT id FROM submissions ORDER BY id')]
        self.assertEqual(self.post(f'/api/submissions/{first}/auto-grade', {'reextract': True}).status_code, 200)
        original = self.client.get(f'/api/submissions/{first}').json
        qid = original['reviews'][0]['question_id']
        self.assertEqual(self.post(f'/api/submissions/{first}/reviews/{qid}',
                                   {'transcript': 'teacher correction', 'confirmed': True}).status_code, 200)
        before = self.client.get(f'/api/submissions/{first}').json
        def count():
            return self.client.get(path+'/attention').json['recoverable']
        self.assertEqual(count(), 1)
        url = path+'/grade-missing'
        self.assertEqual(self.post(url, {}).status_code, 202)
        self.assertEqual(count(), 0)
        self.assertEqual(self.post(url, {}).status_code, 409)
        with patch('settings.recognize_selected') as cloud, patch.dict(self.app.extensions,
                  {'read_ai_review': lambda: {'enabled': True}}):
            self.runner.drain()
            cloud.assert_not_called()
        self.assertEqual(self.job()['stage'], 'grading')
        self.assertEqual(self.job()['state'], 'done')
        self.assertEqual(self.client.get(f'/api/submissions/{second}').json['grading_state'], 'final')
        self.assertEqual(self.client.get(f'/api/submissions/{first}').json, before)
        self.assertEqual(count(), 0)
        self.assertEqual(self.post(url, {}).status_code, 409)

    def test_cached_match_keeps_existing_final_grade_and_teacher_history(self):
        original=self.photo();self.start()
        with patch('settings.recognize_selected',return_value=self.ocr()):self.runner.drain()
        with self.db() as conn:
            sid=conn.execute('SELECT submission_id FROM batch_photos WHERE id=?',(original,)).fetchone()[0]
        detail=self.client.get(f'/api/submissions/{sid}').json
        saved=self.post(f"/api/submissions/{sid}/reviews/{detail['reviews'][0]['question_id']}",
                        {'transcript':'teacher correction','confirmed':True})
        self.assertEqual(saved.status_code,200,saved.json)
        with self.db() as conn:
            before={t:[tuple(r) for r in conn.execute(f'SELECT * FROM {t} WHERE '+
                    ('id=?' if t=='submissions' else 'submission_id=?')+' ORDER BY rowid',(sid,))]
                    for t in ('submissions','reviews','review_events')}
        cached=self.photo()
        with patch('settings.recognize_selected',return_value=self.ocr('002','王同学')):
            self.assertEqual(self.post(f'/api/batch-photos/{cached}/identify',{'defer_link':True}).status_code,200)
        self.assertEqual(self.post(f'/api/batch-photos/{original}/process',{}).status_code,202)
        with patch('settings.recognize_selected') as cloud:
            self.runner.drain();cloud.assert_not_called()
        with self.db() as conn:
            for table,rows in before.items():
                self.assertEqual([tuple(r) for r in conn.execute(f'SELECT * FROM {table} WHERE '+
                    ('id=?' if table=='submissions' else 'submission_id=?')+' ORDER BY rowid',(sid,))],rows)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM submissions WHERE grading_state='final'").fetchone()[0],2)


if __name__ == '__main__':
    unittest.main()
