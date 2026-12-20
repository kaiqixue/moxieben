"""Tests for classroom bulk text import and batch handwritten photo OCR -> AI grading."""
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import app as app_module
import settings
from scripts.practice_server import prompt_mock_open

PASSAGE = (
    'Most people look forward to holidays, but when the holiday ends, many experience post-holiday blues '
    'due to stressful vacations or routine shifts. Healthy habits, exercise, and lighter tasks help, '
    'while sadness lasting over two weeks needs medical help.'
)


def make_png_bytes():
    buf = io.BytesIO()
    Image.new('RGB', (160, 120), color=(250, 249, 247)).save(buf, format='PNG')
    return buf.getvalue()


class ClassroomBatchImportAndOcrTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = app_module.create_app(dict(
            TESTING=True,
            DATA_DIR=self.tmp.name,
            TEACHER_TENANT_MODE=True,
            SCORE_V2_ENABLED=True,
            PRACTICE_ENABLED=True,
            PRACTICE_DIRECT_ENABLED=True,
            GRADING_JOBS_AUTOSTART=False,
        ))
        self.db_path = Path(self.tmp.name) / 'dictation.sqlite3'
        self.teacher = self._register_teacher('林老师', 'lin@school.test', 'TeacherPass123')

    def _mock_ai(self):
        return patch(
            'settings.read_ai_review',
            return_value=dict(
                settings.AI_DEFAULTS,
                enabled=True,
                base_url='https://mock.invalid/v1',
                model='deepseek-flash',
                api_key='mock-key',
            ),
        )

    def _register_teacher(self, name, email, password):
        client = self.app.test_client()
        client.get('/teacher/register')
        with client.session_transaction() as sess:
            tok = sess['csrf_token']
        res = client.post('/teacher/register', data=dict(
            csrf_token=tok, name=name, email=email, password=password, confirm_password=password,
        ))
        self.assertEqual(res.status_code, 303)
        return client

    def _csrf(self, client):
        with client.session_transaction() as sess:
            tok = sess.get('csrf_token')
        if not tok:
            client.get('/')
            with client.session_transaction() as sess:
                tok = sess['csrf_token']
        return tok

    def _post(self, path, payload):
        return self.teacher.post(path, json=payload, headers={'X-CSRF-Token': self._csrf(self.teacher)})

    def _enable_ai(self):
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute(
                "INSERT OR REPLACE INTO settings(key,value) VALUES('ai_review', ?)",
                (json.dumps({
                    'enabled': True,
                    'base_url': 'https://mock.local/v1',
                    'model': 'deepseek-flash',
                    'api_key': 'sk-test-key',
                }),),
            )

    def _create_class_and_summary_assignment(self):
        klass = self._post('/api/classes', {'name': '高三(2)班', 'term': '2026秋'}).json
        cid = klass['id']
        for code, name in [('01', '张明'), ('02', '李华'), ('03', '王芳')]:
            r = self._post(f'/api/classes/{cid}/members', {'student_code': code, 'name': name})
            self.assertEqual(r.status_code, 201)
        task = self._post('/api/tasks', {
            'name': '高三概要写作批量测试',
            'task_type': 'summary',
            'questions': [{
                'number': 1,
                'kind': 'summary',
                'scoring_mode': 'strict',
                'points': 10,
                'answer': 'Post-holiday blues occur after vacations and can be eased by healthy routines.',
                'writing_config': {
                    'profile': 'shanghai-summary',
                    'source_passage': PASSAGE,
                    'requirements': 'Summarize the passage in no more than 60 words.',
                    'word_min': 30,
                    'word_max': 60,
                    'key_points': ['节后综合征的表现与原因', '健康作息和运动等缓解方式', '持续超两周需就医'],
                },
            }],
        }).json
        qid = task['questions'][0]['id']
        bind = self._post(f'/api/questions/{qid}/scoring-standard/classroom', {'word_policy': 'standard'})
        self.assertEqual(bind.status_code, 200)
        asg = self._post(f'/api/tasks/{task["id"]}/assignments', {'class_ids': [cid]}).json
        aid = asg['assignments'][0]['id']
        return aid, qid

    def test_bulk_text_import_and_batch_ai_grading(self):
        aid, qid = self._create_class_and_summary_assignment()
        res = self._post(f'/api/assignments/{aid}/bulk-text-import', {
            'question_id': qid,
            'items': [
                {'identifier': '01 张明', 'text': 'Many people experience post-holiday blues after breaks due to stress and routine changes. Healthy habits and lighter tasks help, while persistent sadness requires medical care.'},
                {'identifier': '李华', 'text': 'After holidays, people may feel sad and unmotivated. Returning to regular sleep, exercise, and gradual work helps ease the mood.'},
                {'identifier': '99 不存在', 'text': 'Some unmatched text'},
            ],
        })
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        body = res.json
        self.assertEqual(body['imported_count'], 2)
        self.assertEqual(body['unmatched_count'], 1)
        self.assertEqual(body['skipped_count'], 0)

        # Re-importing without overwrite skips existing
        res2 = self._post(f'/api/assignments/{aid}/bulk-text-import', {
            'question_id': qid,
            'overwrite_existing': False,
            'items': [{'identifier': '01', 'text': 'Updated text'}],
        })
        self.assertEqual(res2.json['imported_count'], 0)
        self.assertEqual(res2.json['skipped_count'], 1)

        # Trigger batch AI scoring across all imported students
        with self._mock_ai(), patch('settings._open', side_effect=prompt_mock_open):
            job_res = self._post(f'/api/assignments/{aid}/scoring-jobs', {
                'request_key': 'bulk-import-score-1',
                'mode': 'missing',
            })
            self.assertEqual(job_res.status_code, 202, job_res.get_data(as_text=True))
            self.app.extensions['grading_jobs'].drain()
            ov = self.teacher.get(f'/api/assignments/{aid}/scoring').json
        scored = [
            s for s in ov['students']
            if s['questions'] and s['questions'][0]['score_v2'] and s['questions'][0]['score_v2']['suggested_score_cents'] is not None
        ]
        self.assertEqual(len(scored), 2)
        # Formal teacher grades remain unconfirmed until explicit adoption
        for s in scored:
            self.assertEqual(s['questions'][0]['state'], 'succeeded')
            self.assertIsNone(s['questions'][0]['score_v2']['teacher_final_score_cents'])

    def test_capture_dispatches_only_the_new_writing_submissions(self):
        from unittest.mock import Mock
        aid, _ = self._create_class_and_summary_assignment()
        path = f'/api/assignments/{aid}/photos'
        for n in (1, 2):
            response = self.teacher.post(path, data={'image':(io.BytesIO(make_png_bytes()),'picture.png'),
                'upload_id':f'{n:032x}', 'capture_id':'a'*32}, headers={'X-CSRF-Token': self._csrf(self.teacher)})
            self.assertEqual(response.status_code, 201, response.json)
        results = [{'blocks':[{'id':0,'text':label,'box':[0,0,160,40]}]}
                   for label in ('学号：01 姓名：张明','学号：02 姓名：李华')]
        score = Mock()
        with patch('settings.recognize_selected', side_effect=results), patch.dict(self.app.extensions,
                classroom_photo_transcribe=Mock(return_value={'transcribed':1}), scoring_enqueue=score):
            self.app.extensions['grading_jobs'].drain()
        ids = [p['submission_id'] for p in self.teacher.get(path).json['photos']]
        self.assertNotIn(None, ids)
        self.assertEqual([call.kwargs['sid'] for call in score.call_args_list], ids)

    def test_photo_ocr_transcription_unlocks_batch_ai_grading(self):
        aid, qid = self._create_class_and_summary_assignment()
        ov0 = self.teacher.get(f'/api/assignments/{aid}/scoring').json
        s1, s2 = ov0['students'][0], ov0['students'][1]

        # Create submissions for student 1 (with photo) and student 2 (unverified empty/no photo OCR)
        sid1 = self._post(f"/api/assignment-students/{s1['id']}/submission", {}).json['id']
        sid2 = self._post(f"/api/assignment-students/{s2['id']}/submission", {}).json['id']

        # Attach a real uploaded PNG page to sid1
        uploads = Path(self.tmp.name) / 'uploads'
        uploads.mkdir(parents=True, exist_ok=True)
        img_name = 'test-handwriting-01.png'
        (uploads / img_name).write_bytes(make_png_bytes())
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute(
                "INSERT INTO pages(submission_id,original,image,width,height,status,error,blocks,created_at,needs_review,answer_layout) "
                "VALUES(?,?,?,?,?,'done','','[]','2026-12-11T00:00:00+00:00',0,'auto')",
                (sid1, img_name, img_name, 160, 120),
            )
            # Give sid2 raw unverified text without teacher_edited or classroom_photo_transcription
            conn.execute(
                'UPDATE reviews SET transcript=?, teacher_edited=0 WHERE submission_id=? AND question_id=?',
                ('Raw unverified dictation text', sid2, qid),
            )

        # Before photo OCR, overview shows 1 photo pending OCR
        ov_before = self.teacher.get(f'/api/assignments/{aid}/scoring').json
        self.assertEqual(ov_before['photo_ocr_pending_count'], 1)

        # Run batch photo OCR transcription with mocked multimodal chat
        fake_ocr_json = json.dumps({
            'items': [{
                'number': 1,
                'status': 'readable',
                'student_answer': (
                    'Post-holiday blues happen after vacations because of stress and routine shifts. '
                    'Healthy sleep, exercise, and lighter work ease it, while lasting sadness needs medical advice.'
                ),
                'note': '',
            }]
        })

        def fake_chat(config, images, prompt, max_tokens, timeout=90, response_metadata=None, scoring=False):
            if response_metadata is not None:
                response_metadata.update(model='deepseek-flash', usage={'prompt_tokens': 120, 'completion_tokens': 40})
            return fake_ocr_json

        with self._mock_ai(), patch.object(settings, '_chat', side_effect=fake_chat):
            tr = self._post(f'/api/assignments/{aid}/transcribe-photos', {})
        self.assertEqual(tr.status_code, 200, tr.get_data(as_text=True))
        self.assertEqual(tr.json['transcribed'], 1, tr.json)

        ov_after_ocr = self.teacher.get(f'/api/assignments/{aid}/scoring').json
        self.assertEqual(ov_after_ocr['photo_ocr_pending_count'], 0)
        q1_info = ov_after_ocr['students'][0]['questions'][0]
        q2_info = ov_after_ocr['students'][1]['questions'][0]
        self.assertEqual(q1_info['transcript_source'], 'photo_ocr')
        self.assertEqual(q1_info['state'], 'pending')
        # Student 2 without teacher_edited or photo_ocr remains blocked as needs_review
        self.assertEqual(q2_info['state'], 'needs_review')

        # Now batch AI scoring grades student 1 cleanly while keeping student 2 blocked
        with self._mock_ai(), patch('settings._open', side_effect=prompt_mock_open):
            job_res = self._post(f'/api/assignments/{aid}/scoring-jobs', {
                'request_key': 'photo-ocr-score-1',
                'mode': 'missing',
            })
            self.assertEqual(job_res.status_code, 202)
            self.app.extensions['grading_jobs'].drain()
            ov_final = self.teacher.get(f'/api/assignments/{aid}/scoring').json
        q1_final = ov_final['students'][0]['questions'][0]
        q2_final = ov_final['students'][1]['questions'][0]
        self.assertEqual(q1_final['state'], 'succeeded')
        self.assertIsNotNone(q1_final['score_v2']['suggested_score_cents'])
        self.assertIsNone(q1_final['score_v2']['teacher_final_score_cents'])
        self.assertEqual(q2_final['state'], 'needs_review')


if __name__ == '__main__':
    unittest.main()
