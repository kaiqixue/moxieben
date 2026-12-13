"""Isolated attention/preview checks: python -m unittest -v test_teacher_workbench."""
import hashlib
import importlib.util
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from app import create_app


class TeacherWorkbenchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.app = create_app({'TESTING': True, 'DATA_DIR': self.tmp.name, 'CSRF_TOKEN': 'test'})
        self.client = self.app.test_client()
        self.headers = {'X-CSRF-Token': 'test'}
        self.task = self.post('/api/tasks', {'name': 'Attention', 'questions': [
            {'number': 1, 'kind': 'word', 'answer': 'receive', 'points': 2}]}).json
        cid = self.post('/api/classes', {'name': '一班'}).json['id']
        for code in ('01', '02', '03', '04'):
            self.post(f'/api/classes/{cid}/members', {'student_code': code, 'name': f'学生{code}'})
        self.assignment = self.post(f"/api/tasks/{self.task['id']}/assignments", {'class_ids': [cid]}).json['assignments'][0]

    def post(self, path, payload):
        return self.client.post(path, json=payload, headers=self.headers)

    def conn(self):
        conn = sqlite3.connect(self.root / 'dictation.sqlite3')
        conn.row_factory = sqlite3.Row
        return closing(conn)

    def test_variant_scope_and_actual_scores(self):
        tid, qid = self.task['id'], self.task['questions'][0]['id']
        cid = self.post('/api/classes', {'name': '二班'}).json['id']
        self.post(f'/api/classes/{cid}/members', {'student_code': '05', 'name': '学生5'})
        other = self.post(f'/api/tasks/{tid}/assignments', {'class_ids': [cid]}).json['assignments'][-1]
        ids = [self.post(f"/api/assignment-students/{s['id']}/submission", {}).json['id']
               for s in self.assignment['students'] + other['students']]
        with self.conn() as db, db:
            db.execute("UPDATE questions SET kind='grammar' WHERE id=?", (qid,))
            for sid, value, confirmed, override in zip(ids, ['Colour', 'color', 'color', 'ColoR', 'colour'],
                                                        [1, 0, 1, 1, 1], [None, None, 0, None, None]):
                db.execute('UPDATE reviews SET transcript=?,confirmed=?,score_override=? WHERE submission_id=?',
                           (value, confirmed, override, sid))
        url = f'/api/questions/{qid}/variants'
        def add(value):
            return self.post(url, dict(variant=value, assignment_id=self.assignment['id'])).json
        def scores():
            return [self.client.get(f'/api/submissions/{sid}').json['score'] for sid in ids]
        self.assertEqual(scores(), [0, None, 0, 0, 0])
        self.assertEqual(self.post(url, dict(variant='color', assignment_id=9999)).status_code, 400)
        result = add('color')
        self.assertTrue(result['shared_across_classes'])
        self.assertEqual([a['affected_count'] for a in result['affected_assignments']], [1, 1])
        self.assertFalse(result['already_exists'])
        self.assertEqual([result[k] for k in ('affected_count', 'current_assignment_count', 'other_assignments_count')], [2, 1, 1])
        self.assertEqual(scores(), [2, None, 0, 0, 2])
        self.assertTrue(add('Colour')['already_exists'])
        with self.conn() as db, db:
            db.execute('UPDATE reviews SET transcript=?,auto_result=? WHERE submission_id=?',
                       ('unused', json.dumps({'uncertain': True}), ids[1]))
        zero = add('unused')
        self.assertEqual((zero['already_exists'], zero['affected_count']), (False, 0))
        self.assertEqual(scores(), [2, None, 0, 0, 2])

    def page(self, index=0, size=(6, 4)):
        sid = self.post(f"/api/assignment-students/{self.assignment['students'][index]['id']}/submission", {}).json['id']
        image = Image.new('RGB', size, 'white')
        image.putpixel((0, 0), (255, 0, 0))
        buf = io.BytesIO()
        image.save(buf, 'PNG')
        response = self.client.post(f'/api/submissions/{sid}/pages', data={'image': (io.BytesIO(buf.getvalue()), 'sheet.png')}, headers=self.headers)
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return sid, response.json['id']

    def run_record(self, pid, angle=None, source='automatic_primary', success=1):
        result = {'source': source, 'blocks': []}
        if angle is not None:
            result['raw'] = {'pruned_result': {'doc_preprocessor_res': {'angle': angle}}}
        with self.conn() as conn, conn:
            conn.execute('INSERT INTO ocr_runs(page_id,created_at,success,result) VALUES(?,?,?,?)', (pid, '2026-10-25', success, json.dumps(result)))

    def test_question_crop_uses_rotated_regions_and_falls_back_to_first_page(self):
        sid, pid = self.page(size=(1600, 1200))
        _, other = self.page(1)
        qid = self.task['questions'][0]['id']
        url = f'/api/submissions/{sid}/questions/{qid}/crop'
        self.run_record(pid, 90)
        region = dict(page_id=pid, box=[720, 240, 780, 480])
        foreign = dict(page_id=other, box=[0, 0, 4, 3])
        for auto, manual, fallback in [([region], [foreign], False), ([], [region], False),
                                       ([], [], True), ([foreign], [], True)]:
            with self.subTest(auto=auto, manual=manual):
                with self.conn() as conn, conn:
                    conn.execute('UPDATE reviews SET auto_result=?,regions=? WHERE submission_id=?',
                                 (json.dumps(dict(regions=auto)), json.dumps(manual), sid))
                    before = list(conn.iterdump())
                response = self.client.get(url)
                self.assertEqual((response.status_code, response.mimetype), (200, 'image/png'))
                self.assertEqual(response.headers['X-Crop-Kind'], 'page' if fallback else 'local')
                with Image.open(io.BytesIO(response.data)) as crop:
                    if fallback:
                        self.assertLess(crop.height, 1600)
                        self.assertGreater(crop.width, 100)
                        self.assertAlmostEqual(crop.width / crop.height, .75, places=2)
                    else:
                        self.assertEqual(crop.size, (282, 102))
                        self.assertGreater(crop.getpixel((20, 50))[2], crop.getpixel((20, 50))[0])
                        self.assertEqual(crop.getpixel((21, 50)), (255, 255, 255))
                with self.conn() as conn:
                    self.assertEqual(list(conn.iterdump()), before)
        self.assertEqual(self.client.get(f'/api/submissions/{sid}/questions/9999/crop').status_code, 404)

    def test_crop_rotation_and_full_resolution(self):
        sid, pid = self.page(size=(1600, 1200))
        url = f"/api/submissions/{sid}/questions/{self.task['questions'][0]['id']}/crop"
        for angle, box, marker in [(0,[200,100,440,160],(210,110)), (90,[1440,200,1500,440],(1489,210)),
                                   (180,[1160,1040,1400,1100],(1389,1089)), (270,[100,760,160,1000],(110,989))]:
            with self.subTest(angle=angle), self.conn() as conn:
                self.run_record(pid, angle)
                image = Image.new('RGB', (1600,1200), 'white')
                image.putpixel(marker, (255,0,0))
                image.save(self.root / 'uploads' / conn.execute('SELECT image FROM pages').fetchone()[0])
                conn.execute('UPDATE reviews SET regions=?', (json.dumps([dict(page_id=pid,box=box)]),))
                conn.commit()
                with Image.open(io.BytesIO(self.client.get(url).data)) as crop:
                    self.assertEqual(crop.size, (282,102))
                    self.assertEqual(crop.getpixel((31,31)), (255,0,0))
                with Image.open(io.BytesIO(self.client.get(url+'?full=1').data)) as full:
                    self.assertEqual(full.size, (1200,1600) if angle in (90,270) else (1600,1200))
                    self.assertEqual(full.getpixel((210,110)), (255,0,0))

    def test_quick_region_samples_and_tighter_suggestion(self):
        from teacher_workbench import quick_rotation, question_region
        blocks = [dict(box=[94,y,891,y+145]) for y in (226,376,546)]
        self.assertEqual(quick_rotation(270, blocks), 0)
        self.assertEqual(quick_rotation(270, [dict(box=[x,1087,x+344,2871]) for x in (683,992,1346)]), 270)
        def region(size, box, suggestion=None):
            return question_region({1:dict(id=1,width=size,height=size)},
                dict(automatic=None,regions=json.dumps([dict(page_id=1,box=box)])), suggestion or {})
        self.assertEqual(region(1276,[94,226,891,371])[2], (62,194,923,403))
        self.assertEqual(region(3024,[683,1087,1027,2871])[2], (607,1011,1103,2947))
        big = [355,425,989,1207]
        suggestion = dict(status='readable',crop=dict(page_id=1,box=[400,500,500,530]))
        self.assertEqual(region(1276,big,suggestion)[3], 'local')
        self.assertEqual(region(1276,big,dict(suggestion,scope='page'))[3], 'large')
        self.assertEqual(region(1276,big,dict(suggestion,error_code='provider'))[3], 'large')

    def test_attention_shows_only_current_readable_suggestion_and_public_fields(self):
        sid, pid = self.page(size=(640, 240))
        qid = self.task['questions'][0]['id']
        with self.conn() as conn, conn:
            conn.execute("UPDATE submissions SET grading_state='final'")
            conn.execute("UPDATE pages SET status='done',needs_review=0,blocks=?", (
                json.dumps([dict(id=0, text='1. recieve', box=[0, 20, 300, 60])]),))
            conn.execute("UPDATE reviews SET transcript='recieve',auto_result=?", (json.dumps(dict(
                uncertain=False, source='existing_ocr', private='private-evidence')),))
        config = dict(enabled=True, model='private-model', api_key='private-key', base_url='https://mock.invalid')
        with patch.dict(self.app.extensions, {'read_ai_review': lambda: config}), \
                patch('settings.reread_page', return_value=[dict(number=1, status='readable', transcript='receive')]):
            result = self.post(f'/api/submissions/{sid}/visual-reread-page', dict(page_id=pid))
            self.assertEqual(result.status_code, 200, result.json)
        url = f"/api/assignments/{self.assignment['id']}/attention"
        response = self.client.get(url)
        self.assertEqual(len(response.json['items']), 1)
        item = response.json['items'][0]
        self.assertEqual(item['crop_kind'], 'page')
        expected = dict(kind='question', number=1, question_number=1, points=2, answer='receive',
                        transcript='recieve', ai_transcript='receive', ai_suggested_score=2,
                        crop_url=f'/api/submissions/{sid}/questions/{qid}/crop')
        self.assertEqual({k: item[k] for k in expected}, expected)
        for key in ('private-', 'auto_result', 'regions', 'revision', 'machine_text', 'score_cents', str(self.root)):
            self.assertNotIn(key, response.get_data(as_text=True))
        self.run_record(pid, 0)
        stale = self.client.get(url).json['items'][0]
        self.assertIsNone(stale['ai_transcript'])
        self.assertIsNone(stale['ai_suggested_score'])

    def test_uncertainty_stays_pending_and_wrong_answers_are_not_attention(self):
        sid, pid = self.page()
        sid2, pid2 = self.page(1)
        qid = self.task['questions'][0]['id']
        with self.conn() as conn, conn:
            conn.execute("UPDATE pages SET status='done',needs_review=0")
            conn.execute("UPDATE submissions SET grading_state='final'")
            conn.execute('UPDATE reviews SET transcript=?,auto_result=? WHERE submission_id=?', ('recieve', json.dumps({'uncertain': True, 'reason': '两次识别冲突'}), sid))
            conn.execute('UPDATE reviews SET transcript=?,auto_result=? WHERE submission_id=?', ('recieve', json.dumps({'uncertain': False}), sid2))
        result = self.client.get(f"/api/assignments/{self.assignment['id']}/attention")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json['summary']['uncertain_questions'], 1)
        # Papers with uncertain questions are already graded and tracked under uncertain, not double-counted as ungraded.
        self.assertEqual(result.json['summary']['ungraded_submissions'], 0)
        self.assertEqual(result.json['summary']['attention_count'], 1)
        self.assertEqual([(i['kind'], i['submission_id'], i['question_id']) for i in result.json['items']], [('question', sid, qid)])
        summary = self.client.get(f"/api/assignments/{self.assignment['id']}").json
        self.assertEqual(summary['counts']['completed'], 1)
        self.assertEqual(summary['counts']['attention_submissions'], 1)
        self.assertEqual(summary['counts']['uncertain_questions'], 1)
        self.assertEqual(summary['students'][0]['state'], 'review_pending')
        self.assertIsNone(summary['students'][0]['score'])
        self.post(f'/api/submissions/{sid}/reviews/{qid}', {'transcript': 'recieve', 'confirmed': True})
        self.assertEqual(self.client.get(f"/api/assignments/{self.assignment['id']}/attention").json['summary']['attention_count'], 0)
        self.assertEqual(self.client.get(f"/api/assignments/{self.assignment['id']}").json['counts']['teacher_reviewed_questions'], 1)

    def test_identity_failed_ungraded_exempt_and_stable_ids(self):
        sid, pid = self.page()
        exempt_sid, exempt_pid = self.page(1)
        pending_sid, _ = self.page(2)
        with self.conn() as conn, conn:
            conn.execute("UPDATE submissions SET grading_state='failed',grading_error='批改失败' WHERE id=?", (sid,))
            conn.execute("UPDATE pages SET status='error' WHERE id=?", (pid,))
            conn.execute('UPDATE assignment_students SET exempt=1 WHERE id=?', (self.assignment['students'][1]['id'],))
            for status, suggested, linked in [('identified', None, None), ('error', self.assignment['students'][0]['id'], None), ('confirmed', None, sid)]:
                conn.execute('''INSERT INTO batch_photos(assignment_id,original,image,width,height,status,suggested_student_id,submission_id,created_at,updated_at,match_details)
                    VALUES(?, 'x', 'x', 6,4,?,?,?,?,?,?)''', (self.assignment['id'], status, suggested, linked, 'now', 'now', json.dumps({'method': 'duplicate', 'reason': '疑似重复'})))
        url = f"/api/assignments/{self.assignment['id']}/attention"
        first = self.client.get(url)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json['summary'], {'identity_photos': 2, 'processing_photos': 0, 'failed_submissions': 1, 'ungraded_submissions': 1, 'uncertain_questions': 0, 'uncertain_submissions': 0, 'attention_count': 4})
        self.assertNotIn(exempt_sid, [i['submission_id'] for i in first.json['items']])
        self.assertIn(pending_sid, [i['submission_id'] for i in first.json['items']])
        self.assertEqual(first.json, self.client.get(url).json)
        self.assertEqual(self.client.get('/api/assignments/99999/attention').status_code, 404)

    def test_supplement_error_is_question_attention_not_submission_failure(self):
        sid, pid = self.page()
        qid = self.task['questions'][0]['id']
        error = '局部补识别失败，原图与整页识别结果已保留，可再次点击重试。'
        with self.conn() as conn, conn:
            conn.execute("UPDATE pages SET status='done',needs_review=0,error=? WHERE id=?", (error, pid))
            conn.execute("UPDATE submissions SET grading_state='final' WHERE id=?", (sid,))
            conn.execute('UPDATE reviews SET transcript=?,auto_result=? WHERE submission_id=?',
                         ('recieve', json.dumps({'uncertain': True, 'reason': '补识别失败'}), sid))
        url = f"/api/assignments/{self.assignment['id']}/attention"
        self.assertEqual(self.client.get(url).json['summary']['failed_submissions'], 0)
        self.assertEqual(self.client.get(url).json['summary']['uncertain_questions'], 1)
        with patch('settings.recognize_selected') as cloud:
            confirmed = self.post(f'/api/submissions/{sid}/reviews/{qid}', {'transcript': 'recieve', 'confirmed': True})
            self.assertEqual(confirmed.status_code, 200)
            self.assertEqual(self.client.get(url).json['summary']['failed_submissions'], 0)
            reviewed = self.post(f'/api/pages/{pid}/reviewed', {'confirmed': True})
            self.assertEqual(reviewed.status_code, 200)
            self.assertEqual(self.client.get(url).json['summary']['attention_count'], 0)
            cloud.assert_not_called()
        detail = reviewed.json
        self.assertEqual(detail['score'], 0)
        self.assertEqual(detail['grading_state'], 'final')
        self.assertEqual(detail['pages'][0]['error'], error)
        self.assertEqual(detail['pages'][0]['status'], 'done')
        self.assertTrue(detail['reviews'][0]['confirmed'])
        summary = self.client.get(f"/api/assignments/{self.assignment['id']}").json
        self.assertEqual(summary['counts']['attention_submissions'], 0)
        self.assertEqual(summary['counts']['completed'], 1)
        # A later machine decision invalidates the old manual acknowledgement even in the same second.
        with self.conn() as conn, conn:
            reviewed_at = conn.execute('SELECT MAX(created_at) FROM review_events WHERE submission_id=?', (sid,)).fetchone()[0]
            conn.execute('INSERT INTO review_events(submission_id,question_id,created_at,snapshot) VALUES(?,?,?,?)',
                         (sid, qid, reviewed_at, json.dumps({'action': 'automatic_decision'})))
        self.assertEqual(self.client.get(url).json['summary']['failed_submissions'], 0)
        self.post(f'/api/pages/{pid}/reviewed', {'confirmed': True})
        self.assertEqual(self.client.get(url).json['summary']['attention_count'], 0)
        # New OCR evidence also invalidates an acknowledgement when no decision was saved.
        from datetime import datetime, timedelta
        with self.conn() as conn:
            reviewed_at = conn.execute('SELECT MAX(created_at) FROM review_events WHERE submission_id=?', (sid,)).fetchone()[0]
        newer = (datetime.fromisoformat(reviewed_at) + timedelta(seconds=1)).isoformat(timespec='seconds')
        with self.conn() as conn, conn:
            conn.execute('INSERT INTO ocr_runs(page_id,created_at,success,result) VALUES(?,?,0,?)',
                         (pid, newer, json.dumps({'source': 'automatic_region_supplement', 'error': error})))
        self.assertEqual(self.client.get(url).json['summary']['failed_submissions'], 0)

    def test_manual_acknowledgement_does_not_hide_primary_or_submission_failure(self):
        sid, pid = self.page()
        qid = self.task['questions'][0]['id']
        with self.conn() as conn, conn:
            conn.execute("UPDATE pages SET status='error',needs_review=0,error='整页识别失败' WHERE id=?", (pid,))
            conn.execute("UPDATE submissions SET grading_state='final' WHERE id=?", (sid,))
            conn.execute('UPDATE reviews SET transcript=?,auto_result=? WHERE submission_id=?',
                         ('receive', json.dumps({'uncertain': False}), sid))
        self.post(f'/api/submissions/{sid}/reviews/{qid}', {'transcript': 'receive', 'confirmed': True})
        self.post(f'/api/pages/{pid}/reviewed', {'confirmed': True})
        url = f"/api/assignments/{self.assignment['id']}/attention"
        self.assertEqual(self.client.get(url).json['summary']['failed_submissions'], 1)
        with self.conn() as conn, conn:
            conn.execute("UPDATE pages SET status='done' WHERE id=?", (pid,))
            conn.execute("UPDATE submissions SET grading_state='failed' WHERE id=?", (sid,))
        self.assertEqual(self.client.get(url).json['summary']['failed_submissions'], 1)

    def test_task_status_counts_and_anonymous_attention_update_after_correction(self):
        sid,pid=self.page()
        anonymous=self.post(f"/api/tasks/{self.task['id']}/submissions",{'student_code':'temporary'}).json['id']
        image=io.BytesIO();Image.new('RGB',(60,40),'white').save(image,'PNG')
        response=self.client.post(f'/api/submissions/{anonymous}/pages',data={'image':(io.BytesIO(image.getvalue()),'sheet.png')},headers=self.headers)
        self.assertEqual(response.status_code,201)
        qid=self.task['questions'][0]['id']
        with self.conn() as c,c:
            c.execute("UPDATE pages SET status='done',needs_review=0")
            c.execute("UPDATE submissions SET grading_state='final'")
            c.execute('UPDATE reviews SET transcript=?,auto_result=?',('recieve',json.dumps({'uncertain':True,'reason':'识别冲突'})))
        before=self.client.get(f"/api/tasks/{self.task['id']}/attention")
        self.assertEqual(before.status_code,200)
        self.assertEqual(before.json['summary']['uncertain_questions'],2)
        self.assertEqual({i['submission_id'] for i in before.json['items']},{sid,anonymous})
        summary=next(t for t in self.client.get('/api/tasks').json['tasks'] if t['id']==self.task['id'])
        self.assertEqual(summary['completed_count'],0)
        self.assertEqual(summary['attention_count'],2)
        self.assertEqual(summary['uncertain_questions'],2)
        details=self.client.get(f"/api/tasks/{self.task['id']}").json
        self.assertTrue(all(s['recognition']['state']=='uncertain' for s in details['submissions']))
        self.assertTrue(all(s['recognition']['first_question_id']==qid for s in details['submissions']))
        self.post(f'/api/submissions/{anonymous}/reviews/{qid}',{'transcript':'receive','confirmed':True})
        after=self.client.get(f"/api/tasks/{self.task['id']}/attention").json
        self.assertEqual(after['summary']['uncertain_questions'],1)
        self.assertEqual(self.client.get('/api/tasks/99999/attention').status_code,404)

    def test_parallel_review_confirms_only_the_selected_verdict(self):
        qid = self.task['questions'][0]['id']
        for index, decision in enumerate(('correct', 'incorrect', 'blank')):
            sid, pid = self.page(index)
            regions = [dict(page_id=pid, box=[0, 0, 4, 2])]
            with self.conn() as conn, conn:
                conn.execute('UPDATE reviews SET auto_result=?,regions=? WHERE submission_id=?',
                             (json.dumps(dict(uncertain=True)), json.dumps(regions), sid))
            path = f'/api/submissions/{sid}/reviews/{qid}'
            payload = dict(quick_decision=decision, confirmed=True, confirmed_blank=decision == 'blank',
                           score_override=2 if decision == 'correct' else 0)
            self.assertEqual(self.client.post(path, json=payload).status_code, 403)
            self.assertEqual(self.post(path, dict(payload, score_override=1)).status_code, 400)
            saved = self.post(path, payload)
            self.assertEqual(saved.status_code, 200, saved.json)
            review = saved.json['reviews'][0]
            self.assertTrue(review['confirmed'])
            self.assertEqual(review['confirmed_blank'], decision == 'blank')
            self.assertEqual(review['score'], payload['score_override'])
            self.assertEqual(review['regions'], regions)
            self.assertEqual(self.post(path, payload).status_code, 409)
        queue = self.client.get(f"/api/assignments/{self.assignment['id']}/attention").json
        self.assertEqual(queue['summary']['uncertain_questions'], 0)

    def test_quick_verdict_updates_queue_class_and_exports(self):
        from openpyxl import load_workbook
        sid,pid=self.page();qid=self.task['questions'][0]['id']
        with self.conn() as c,c:
            c.execute("UPDATE pages SET status='done',needs_review=0")
            c.execute("UPDATE submissions SET grading_state='final'")
            c.execute('UPDATE reviews SET auto_result=?',(json.dumps({'uncertain':True}),))
        response=self.post(f'/api/submissions/{sid}/reviews/{qid}',{'quick_decision':'correct'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get(f"/api/tasks/{self.task['id']}/attention").json['items'],[])
        assignment=self.client.get(f"/api/assignments/{self.assignment['id']}").json
        self.assertEqual(assignment['final_average'],2)
        self.assertEqual(assignment['counts']['uncertain_questions'],0)
        self.assertEqual(assignment['counts']['teacher_reviewed_questions'],1)
        csv=self.client.get(f"/assignments/{self.assignment['id']}/grades.csv").get_data(as_text=True)
        self.assertIn('机器批改／教师改判',csv)
        with self.client.get(f"/assignments/{self.assignment['id']}/grades.xlsx") as exported:
            book=load_workbook(io.BytesIO(exported.data))
            values=list(book.active.values)
            self.assertEqual(values[1][7],2)
            book.close()

    def test_processing_and_empty_are_not_reported_as_recognition_failures(self):
        sid,pid=self.page()
        with self.conn() as c,c:
            c.execute("UPDATE submissions SET grading_state='running',grading_error='previous failure' WHERE id=?",(sid,))
            c.execute("UPDATE pages SET status='running',error='previous failure' WHERE id=?",(pid,))
            c.execute('UPDATE reviews SET auto_result=? WHERE submission_id=?',(json.dumps({'uncertain':True}),sid))
        sub=self.client.get(f'/api/submissions/{sid}').json
        self.assertEqual(sub['recognition']['state'],'processing')
        self.assertFalse(sub['recognition']['needs_attention'])
        self.assertEqual(self.client.get(f"/api/tasks/{self.task['id']}/attention").json['items'],[])
        empty=self.post(f"/api/tasks/{self.task['id']}/submissions",{'student_code':'empty'}).json['id']
        with self.conn() as c,c:c.execute('UPDATE reviews SET auto_result=? WHERE submission_id=?',(json.dumps({'uncertain':True}),empty))
        sub=self.client.get(f'/api/submissions/{empty}').json
        self.assertEqual(sub['recognition']['state'],'not_uploaded')
        self.assertEqual(sub['recognition']['uncertain_count'],0)

    def test_task_attention_counts_failed_and_uncertain_once_and_excludes_exempt(self):
        sid,pid=self.page();exempt_sid,_=self.page(1)
        with self.conn() as c,c:
            c.execute("UPDATE pages SET status='done',needs_review=0")
            c.execute("UPDATE submissions SET grading_state='failed'")
            c.execute('UPDATE reviews SET auto_result=?',(json.dumps({'uncertain':True}),))
            c.execute('UPDATE assignment_students SET exempt=1 WHERE id=?',(self.assignment['students'][1]['id'],))
        task=self.client.get(f"/api/tasks/{self.task['id']}").json
        self.assertEqual(task['attention_count'],1)
        self.assertEqual(task['failed_count'],1)
        self.assertEqual(task['uncertain_questions'],1)
        queue=self.client.get(f"/api/tasks/{self.task['id']}/attention").json
        self.assertEqual({i['submission_id'] for i in queue['items']},{sid})
        self.assertEqual(len(queue['items']),2)
        counts=self.client.get(f"/api/assignments/{self.assignment['id']}").json['counts']
        self.assertEqual(counts['failed_submissions'],1)
        self.assertEqual(counts['uncertain_submissions'],1)

    def test_preview_rotation_uses_raw_and_preserves_original(self):
        self.assertIsNotNone(importlib.util.find_spec('teacher_workbench'), 'Missing teacher workbench')
        from teacher_workbench import preview_info
        _, pid = self.page()
        with self.conn() as conn:
            record = conn.execute('SELECT * FROM pages WHERE id=?', (pid,)).fetchone()
            original = self.root / 'uploads' / record['original']
            image_path = self.root / 'uploads' / record['image']
            before = [hashlib.sha256(p.read_bytes()).hexdigest() for p in (original, image_path)]
        for angle in (90, 270):
            self.run_record(pid, angle)
            with self.conn() as conn:
                self.assertEqual(preview_info(conn, pid)['display_rotation'], angle)
            with patch('settings.recognize_selected') as cloud:
                response = self.client.get(f'/api/pages/{pid}/preview')
                cloud.assert_not_called()
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, 'image/png')
            with Image.open(io.BytesIO(response.data)) as rotated:
                self.assertEqual(rotated.size, (4, 6))
                self.assertEqual(rotated.getpixel((0, 5) if angle == 90 else (3, 0)), (255, 0, 0))
        response = self.client.get(f'/api/pages/{pid}/preview?rotation=0')
        with Image.open(io.BytesIO(response.data)) as unchanged:
            self.assertEqual(unchanged.size, (6, 4))
        self.assertEqual(before, [hashlib.sha256(p.read_bytes()).hexdigest() for p in (original, image_path)])
        for invalid in ('45', '-90', '90.0', 'x', ''):
            self.assertEqual(self.client.get(f'/api/pages/{pid}/preview?rotation={invalid}').status_code, 400)
        self.assertEqual(self.client.get('/api/pages/99999/preview').status_code, 404)

    def test_stale_region_angles_do_not_override_new_full_run(self):
        self.assertIsNotNone(importlib.util.find_spec('teacher_workbench'), 'Missing teacher workbench')
        from teacher_workbench import preview_info
        _, pid = self.page()
        self.run_record(pid, 0)
        self.run_record(pid, 270, 'automatic_region_supplement')
        with self.conn() as conn, conn:
            conn.execute('UPDATE pages SET region_supplement_attempted=1 WHERE id=?', (pid,))
            self.assertEqual(preview_info(conn, pid)['display_rotation'], 270)
        self.run_record(pid, 90)
        with self.conn() as conn:
            self.assertEqual(preview_info(conn, pid)['display_rotation'], 90)
        self.run_record(pid, 180, 'automatic_region_supplement')
        with self.conn() as conn, conn:
            conn.execute('UPDATE pages SET region_supplement_attempted=0 WHERE id=?', (pid,))
            self.assertEqual(preview_info(conn, pid)['display_rotation'], 90)
        self.run_record(pid, None)
        with self.conn() as conn:
            self.assertEqual(preview_info(conn, pid)['display_rotation'], 0)


if __name__ == '__main__':
    unittest.main()
