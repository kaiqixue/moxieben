"""End-to-end classroom assignment tests: one-click classroom standards, batch Shanghai summary grading, and admin feedback inbox."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from werkzeug.security import generate_password_hash

import app as app_module
import settings
import summary_bands
from scripts.practice_server import prompt_mock_open

PASSAGE = (
    'Most people look forward to holidays, but when the holiday ends, many experience post-holiday blues '
    'due to stressful vacations or routine shifts. Healthy habits, exercise, and lighter tasks help, '
    'while sadness lasting over two weeks needs medical help.'
)


class ClassroomUnifiedGradingTests(unittest.TestCase):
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
        self.teacher = self._register_teacher('陈老师', 'chen@school.test', 'TeacherPass123')
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute(
                "INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,'platform_admin')",
                ('平台管理员', 'admin@school.test', generate_password_hash('AdminSecret1234')),
            )
        self.admin = self._login('admin@school.test', 'AdminSecret1234')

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

    def _login(self, email, password):
        client = self.app.test_client()
        client.get('/teacher/login')
        with client.session_transaction() as sess:
            tok = sess['csrf_token']
        res = client.post('/teacher/login', data=dict(csrf_token=tok, email=email, password=password))
        self.assertEqual(res.status_code, 303)
        return client

    def _csrf(self, client):
        with client.session_transaction() as sess:
            tok = sess.get('csrf_token')
        if not tok:
            client.get('/admin' if client is self.admin else '/')
            with client.session_transaction() as sess:
                tok = sess['csrf_token']
        return tok

    def _post(self, client, path, payload):
        return client.post(path, json=payload, headers={'X-CSRF-Token': self._csrf(client)})

    def _patch(self, client, path, payload):
        return client.patch(path, json=payload, headers={'X-CSRF-Token': self._csrf(client)})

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

    def test_assignment_one_click_shanghai_summary_batch_grading_and_classroom_feedback_to_admin(self):
        # 1. Create class & 2 students
        klass_res = self._post(self.teacher, '/api/classes', dict(name='高三(1)班', term='2026秋'))
        self.assertEqual(klass_res.status_code, 201, klass_res.json)
        cid = klass_res.json['id']
        self._post(self.teacher, f'/api/classes/{cid}/members', dict(student_code='01', name='陈明'))
        self._post(self.teacher, f'/api/classes/{cid}/members', dict(student_code='02', name='林雪'))

        # 2. Create homework task with Shanghai Summary (0 manual key_points!) + Essay + Translation
        task_res = self._post(self.teacher, '/api/tasks', dict(
            name='高三一模读写作业',
            questions=[
                dict(
                    number=1,
                    kind='summary',
                    points=10,
                    answer='',
                    writing_config=dict(
                        profile='shanghai-summary',
                        source_passage=PASSAGE,
                        requirements='Summarize the passage in no more than 60 words.',
                        word_max=60,
                        key_points=[],
                    ),
                ),
                dict(
                    number=2,
                    kind='essay',
                    points=25,
                    answer='',
                    writing_config=dict(
                        profile='shanghai-essay',
                        requirements='Write an email to Sam about a school activity.',
                        word_min=120,
                        word_max=150,
                        key_points=[],
                    ),
                ),
                dict(
                    number=3,
                    kind='sentence',
                    scoring_mode='translation',
                    points=5,
                    source_text='尽管天气很冷，他还是决定步行去学校。（despite）',
                    answer='Despite the cold weather, he decided to walk to school.',
                    translation_requirements='',
                ),
            ],
        ))
        self.assertEqual(task_res.status_code, 201, task_res.json)
        task = task_res.json
        tid = task['id']
        q_sum, q_essay, q_trans = task['questions']

        # 3. One-click bind latest classroom standards for all 3 question types!
        b_sum = self._post(self.teacher, f"/api/questions/{q_sum['id']}/scoring-standard/classroom", dict(word_policy='standard'))
        self.assertEqual(b_sum.status_code, 200, b_sum.json)
        self.assertEqual(b_sum.json['standard']['definition']['source_metadata']['source_version'], summary_bands.VERSION)

        b_essay = self._post(self.teacher, f"/api/questions/{q_essay['id']}/scoring-standard/classroom", {})
        self.assertEqual(b_essay.status_code, 200, b_essay.json)
        self.assertEqual(b_essay.json['standard']['definition']['source_metadata']['source_version'], 'practice-essay-bands-v2')

        self.assertTrue(b_essay.json['standard']['definition']['policy']['shanghai_essay_caps'])
        b_trans = self._post(self.teacher, f"/api/questions/{q_trans['id']}/scoring-standard/classroom", {})
        self.assertEqual(b_trans.status_code,409)
        self.assertIsNone(self.teacher.get(f"/api/questions/{q_trans['id']}/scoring-standard").json['standard'])

        # 4. Assign task to class & create submissions for both students
        assign_res = self._post(self.teacher, f'/api/tasks/{tid}/assignments', dict(class_ids=[cid]))
        self.assertEqual(assign_res.status_code, 201, assign_res.json)
        aid = assign_res.json['assignments'][0]['id']
        ov0 = self.teacher.get(f'/api/assignments/{aid}/scoring').json
        self.assertEqual(len(ov0['students']), 2)
        self.assertEqual(ov0['questions'][0]['scoring_standard_id'], b_sum.json['standard']['scoring_standard_id'])

        sids = []
        answers = [
            'Many people experience post-holiday blues because vacations can be stressful or routine shifts feel hard. Healthy habits, exercise, and lighter tasks help, while sadness lasting over two weeks needs medical care.',
            ' '.join(['Many', 'people', 'experience', 'post-holiday', 'blues', 'after', 'holidays'] * 10) + '.',  # 70 words -> -1.0 pt penalty
        ]
        for stu, ans in zip(ov0['students'], answers):
            sub = self._post(self.teacher, f"/api/assignment-students/{stu['id']}/submission", {}).json
            sid = sub['id']
            sids.append(sid)
            w0 = self.teacher.get(f'/api/submissions/{sid}/writing').json['questions'][0]
            saved = self._post(self.teacher, f"/api/submissions/{sid}/reviews/{q_sum['id']}/writing-confirm", dict(
                action='transcript',
                expected_revision=w0['revision'],
                transcript=ans,
                confirmed_blank=False,
            ))
            self.assertEqual(saved.status_code, 200, saved.json)

        # 5. Batch grade the entire assignment's summary question in one job!
        with self._mock_ai(), patch('settings._open', side_effect=prompt_mock_open):
            job = self._post(self.teacher, f'/api/assignments/{aid}/scoring-jobs', dict(
                request_key='batch-sum-01', mode='missing', question_ids=[q_sum['id']],
            ))
            self.assertEqual(job.status_code, 202, job.json)
            self.app.extensions['grading_jobs'].drain()
            ov1 = self.teacher.get(f'/api/assignments/{aid}/scoring').json

        scores_by_sid = {s['submission_id']: s['questions'][0]['score_v2'] for s in ov1['students']}
        self.assertEqual(scores_by_sid[sids[0]]['suggested_score_cents'], 800)  # 31 words -> 8.0/10
        self.assertIsNone(scores_by_sid[sids[0]]['teacher_final_score_cents'])
        self.assertEqual(scores_by_sid[sids[1]]['suggested_score_cents'], 700)  # 70 words -> 8.0 - 1.0 = 7.0/10
        self.assertEqual(scores_by_sid[sids[1]]['total_adjustment_cents'], -100)

        with self._mock_ai():
            path=f"/api/submissions/{sids[0]}/reviews/{q_sum['id']}"
            original=self.teacher.get(f'/api/submissions/{sids[0]}/writing').json['questions'][0]
            for flag in ('detail','deferred'):
                self.assertEqual(self._post(self.teacher,path+'/scoring-disposition',dict(disposition=flag,reason='复核')).status_code,200)
                stale=self._post(self.teacher,path+'/writing-confirm',dict(action='adopt',
                    expected_revision=original['revision'],event_id=original['ai_result']['event_id']))
                self.assertEqual(stale.status_code,409)
            self.assertEqual(self._post(self.teacher,path+'/scoring-disposition',dict(disposition='ready',reason='恢复')).status_code,200)
            self.assertIsNone(self.teacher.get(f'/api/assignments/{aid}/scoring').json['students'][0]['questions'][0]['disposition'])

        # 5b. Verify workbench assignment metadata, pure-AI flag, and writing class analysis!
        wb = self.teacher.get('/api/workbench/assignments').json['assignments'][0]
        self.assertEqual(wb['pending_ai_confirmations'], 2)
        self.assertEqual(wb['task_kinds'], ['summary', 'essay', 'translation'])
        asg_detail = self.teacher.get(f'/api/assignments/{aid}').json
        self.assertTrue(asg_detail['is_pure_ai_scoring'])
        analysis = self.teacher.get(f'/api/assignments/{aid}/analysis').json
        wa = analysis['writing_analysis']
        self.assertIsNotNone(wa)
        self.assertEqual(wa['total_scored_units'], 2)
        self.assertEqual(wa['total_confirmed_units'], 0)
        q1_wa = wa['questions'][0]
        self.assertEqual(q1_wa['avg_ai_score'], 7.5)
        self.assertEqual(q1_wa['over_word_limit_count'], 1)
        self.assertGreaterEqual(len(q1_wa['coverage_summary']), 2)
        self.assertIn('content', q1_wa['band_distribution'])

        # 6. Teacher submits classroom feedback on Student 2 -> appears in /admin inbox & exports cleanly!
        fb_res = self._post(self.teacher, f"/api/submissions/{sids[1]}/reviews/{q_sum['id']}/feedback", dict(
            category='score_bias',
            teacher_score=7.5,
            message='高三一模作业抽查：林雪这篇超词扣 0.5 即可，AI 扣 1 分略严。',
        ))
        self.assertEqual(fb_res.status_code, 201, fb_res.json)
        fid = fb_res.json['feedback']['id']

        admin_fb = self.admin.get('/api/admin/feedback').json['items']
        self.assertEqual(len(admin_fb), 1)
        self.assertEqual(admin_fb[0]['source'], 'classroom')
        self.assertEqual(admin_fb[0]['submission_id'], sids[1])
        self.assertEqual(admin_fb[0]['context']['student_name'], '林雪')
        self.assertEqual(admin_fb[0]['context']['ai_score_cents'], 700)
        self.assertEqual(admin_fb[0]['teacher_score_cents'], 750)

        # Resolve classroom feedback from /admin
        resolved = self._patch(self.admin, f'/api/admin/feedback/{fid}', dict(
            source='classroom', status='resolved', admin_note='已记录作业反馈，后续可调为宽松模式',
        ))
        self.assertEqual(resolved.status_code, 200, resolved.json)
        self.assertEqual(resolved.json['feedback']['status'], 'resolved')
        ov_admin = self.admin.get('/api/admin/overview').json
        self.assertEqual(ov_admin['feedback_total'], 1)
        self.assertEqual(ov_admin['feedback_resolved'], 1)
        self.assertEqual(ov_admin['feedback_open'], 0)


if __name__ == '__main__':
    unittest.main()
