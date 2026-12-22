"""Unit & security boundary tests for the Platform Admin Console (/admin)."""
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
from scripts.practice_server import prompt_mock_open

PASSAGE = (
    'Most people look forward to holidays, but when the holiday ends, many experience post-holiday blues. '
    'Restoring healthy routines, exercising, and lighter tasks help, while sadness lasting beyond two weeks needs medical help.'
)


class PlatformAdminTests(unittest.TestCase):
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
        self.teacher_a = self._register_teacher('张老师', 'zhang@school.test', 'TeacherPass123')
        self.teacher_b = self._register_teacher('李老师', 'li@school.test', 'TeacherPass123')
        self.admin_id = self._create_admin('总管理员', 'admin@school.test', 'AdminSecret1234')
        self.admin = self._login('admin@school.test', 'AdminSecret1234')

    def _register_teacher(self, name, email, password):
        client = self.app.test_client()
        client.get('/teacher/register')
        with client.session_transaction() as sess:
            token = sess['csrf_token']
        res = client.post('/teacher/register', data=dict(
            csrf_token=token, name=name, email=email, password=password, confirm_password=password,
        ))
        self.assertEqual(res.status_code, 303, res.get_data(as_text=True))
        return client

    def _create_admin(self, name, email, password):
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            cur = conn.execute(
                "INSERT INTO users(name,email,password_hash,role) VALUES(?,?,?,'platform_admin')",
                (name, email, generate_password_hash(password)),
            )
            return cur.lastrowid

    def _login(self, email, password):
        client = self.app.test_client()
        client.get('/teacher/login')
        with client.session_transaction() as sess:
            token = sess['csrf_token']
        res = client.post('/teacher/login', data=dict(csrf_token=token, email=email, password=password))
        self.assertEqual(res.status_code, 303, res.get_data(as_text=True))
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
                api_key='sk-TOP-SECRET-KEY-999',
            ),
        )

    def _seed_summary_session(self, client, key, *, adjust_score=None, feedback_msg=None):
        created = self._post(client, '/api/practice', dict(
            request_key=key,
            kind='summary',
            points=10,
            source_passage=PASSAGE,
            requirements='Summarize in no more than 60 words.',
            key_points=[],
        )).json
        pid = created['id']
        self._post(client, f'/api/practice/{pid}/text', dict(
            transcript='Many people experience post-holiday blues due to stressful vacations. Healthy habits help while lasting sadness needs medical care.',
            verified=True,
            revision=created['revision'],
        ))
        with self._mock_ai(), patch('settings._open', side_effect=prompt_mock_open):
            self._post(client, f'/api/practice/{pid}/grade', dict(request_key=key + '-g', standard_mode='direct'))
            self.app.extensions['grading_jobs'].drain()
            scored = client.get(f'/api/practice/{pid}').json
            if adjust_score is not None:
                scored = self._post(client, f'/api/practice/{pid}/comparison', dict(
                    score=adjust_score, reason='教师微调 0.5 分', revision=scored['revision'],
                )).json
            if feedback_msg:
                self._post(client, f'/api/practice/{pid}/feedback', dict(
                    category='score_bias', message=feedback_msg,
                ))
        return pid

    def test_strict_role_boundaries_and_login_redirects(self):
        # Anonymous user -> redirect on /admin, 401 on /api/admin/overview
        anon = self.app.test_client()
        r_page = anon.get('/admin')
        self.assertEqual(r_page.status_code, 302)
        self.assertIn('/teacher/login', r_page.headers['Location'])
        self.assertEqual(anon.get('/api/admin/overview').status_code, 401)

        # Teacher -> 403 on /admin and all /api/admin/* endpoints
        self.assertEqual(self.teacher_a.get('/admin').status_code, 403)
        self.assertEqual(self.teacher_a.get('/api/admin/overview').status_code, 403)
        self.assertEqual(self.teacher_a.get('/api/admin/teachers').status_code, 403)
        self.assertEqual(self.teacher_a.get('/api/admin/feedback').status_code, 403)

        # Admin -> auto-redirects to /admin on login and on /, blocked from teacher APIs
        fresh = self.app.test_client()
        fresh.get('/teacher/login')
        with fresh.session_transaction() as sess:
            tok = sess['csrf_token']
        login_res = fresh.post('/teacher/login', data=dict(
            csrf_token=tok, email='admin@school.test', password='AdminSecret1234',
        ))
        self.assertEqual(login_res.status_code, 303)
        self.assertTrue(login_res.headers['Location'].endswith('/admin'))
        self.assertEqual(self.admin.get('/admin').status_code, 200)
        self.assertEqual(self.admin.get('/').status_code, 302)
        self.assertTrue(self.admin.get('/').headers['Location'].endswith('/admin'))
        self.assertEqual(self.admin.get('/api/practice').status_code, 403)
        self.assertEqual(self.admin.get('/api/tasks').status_code, 403)

    def test_site_feedback_owner_and_admin(self):
        url='/api/site-feedback'
        self.assertEqual(self.app.test_client().get(url).status_code,401)
        self.assertEqual(self._post(self.teacher_a,url,dict(page='工作台',message=' ')).status_code,400)
        r=self._post(self.teacher_a,url,dict(page='工作台',message='换个位置'))
        self.assertEqual(r.status_code,201)
        path=url+'/'+str(r.json['id'])
        self.assertFalse(self.teacher_b.get(url).json['items'])
        self.assertEqual(self._patch(self.teacher_b,path,dict(message='改写')).status_code,409)
        self.assertEqual(self._patch(self.teacher_a,path,dict(message='按钮太小')).status_code,200)
        item=self.admin.get('/api/admin/feedback?category=ui_or_feature').json['items'][0]
        self.assertEqual((item['source'],item['message'],item['context']['kind']),('site','按钮太小','工作台'))
        self.assertEqual(self._patch(self.admin,'/api/admin/feedback/'+str(item['id']),dict(source='site',status='resolved',admin_note='内部')).status_code,200)
        self.assertNotIn('admin_note',self.teacher_a.get(url).json['items'][0])
        self.assertEqual(self._patch(self.teacher_a,path,dict(message='再改')).status_code,409)

    def test_overview_teachers_spot_check_feedback_triage_export_and_no_secret_leak(self):
        # Save teacher A AI config with a secret key to verify admin NEVER sees the plaintext key.
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            uid_a = conn.execute("SELECT id FROM users WHERE email='zhang@school.test'").fetchone()[0]
            uid_b = conn.execute("SELECT id FROM users WHERE email='li@school.test'").fetchone()[0]
            conn.execute(
                'INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',
                (
                    f'teacher:{uid_a}:ai_review',
                    json.dumps(dict(base_url='https://api.example.test/v1', model='deepseek-flash', api_key='sk-TOP-SECRET-KEY-999')),
                ),
            )

        pid_a1 = self._seed_summary_session(self.teacher_a, 'adm-a1', adjust_score=8.5, feedback_msg='张老师：第2点转述合理，应加0.5分')
        pid_a2 = self._seed_summary_session(self.teacher_a, 'adm-a2')  # no feedback, for spot-check!
        pid_b1 = self._seed_summary_session(self.teacher_b, 'adm-b1', adjust_score=7.5, feedback_msg='李老师：抄写提示偏严')

        # 1. Overview metrics
        ov = self.admin.get('/api/admin/overview').json
        self.assertEqual(ov['teachers_total'], 2)
        self.assertEqual(ov['teachers_active'], 2)
        self.assertEqual(ov['sessions_total'], 3)
        self.assertEqual(ov['sessions_by_kind']['summary'], 3)
        self.assertEqual(ov['attempts_succeeded'], 3)
        self.assertEqual(ov['feedback_total'], 2)
        self.assertEqual(ov['feedback_open'], 2)
        self.assertEqual(ov['comparisons_total'], 2)
        # Teacher A +50 cents, Teacher B -50 cents -> avg 0 cents
        self.assertEqual(ov['avg_score_delta_cents'], 0)

        # 2. Teacher usage table & secret safety
        teachers_resp = self.admin.get('/api/admin/teachers')
        raw_text = teachers_resp.get_data(as_text=True)
        self.assertNotIn('sk-TOP-SECRET-KEY-999', raw_text)
        teachers = {t['email']: t for t in teachers_resp.json['teachers']}
        self.assertEqual(teachers['zhang@school.test']['sessions_total'], 2)
        self.assertEqual(teachers['zhang@school.test']['avg_delta_cents'], 50)
        self.assertTrue(teachers['zhang@school.test']['ai_configured'])
        self.assertEqual(teachers['zhang@school.test']['ai_model'], 'deepseek-flash')
        self.assertEqual(teachers['li@school.test']['sessions_total'], 1)

        # 3. Cross-teacher feedback inbox + triage + JSON/CSV export
        fb_all = self.admin.get('/api/admin/feedback').json['items']
        self.assertEqual(len(fb_all), 2)
        fid = fb_all[0]['id']
        updated = self._patch(self.admin, f'/api/admin/feedback/{fid}', dict(
            status='resolved', admin_note='已纳入上海概要 V2 校准集',
        ))
        self.assertEqual(updated.status_code, 200, updated.json)
        self.assertEqual(updated.json['feedback']['status'], 'resolved')
        self.assertTrue(updated.json['feedback']['resolved_at'])

        fb_open = self.admin.get('/api/admin/feedback?status=open').json['items']
        self.assertEqual(len(fb_open), 1)
        exp_json = self.admin.get('/api/admin/feedback/export?format=json')
        self.assertEqual(exp_json.status_code, 200)
        self.assertEqual(json.loads(exp_json.get_data(as_text=True))['count'], 2)
        exp_csv = self.admin.get('/api/admin/feedback/export?format=csv')
        self.assertEqual(exp_csv.status_code, 200)
        csv_text = exp_csv.get_data(as_text=True)
        self.assertTrue(csv_text.startswith('\ufeff'))
        self.assertIn('张老师', csv_text)

        # 4. Read-only spot-check of teacher A's sessions (including pid_a2 with 0 feedback!)
        sess_res = self.admin.get(f'/api/admin/teachers/{uid_a}/sessions').json
        self.assertEqual({s['practice_id'] for s in sess_res['sessions']}, {pid_a1, pid_a2})
        detail = self.admin.get(f'/api/admin/sessions/{pid_a2}').json
        self.assertEqual(detail['practice_id'], pid_a2)
        self.assertEqual(detail['teacher']['email'], 'zhang@school.test')
        self.assertIn('post-holiday blues', detail['question']['source_passage'])
        self.assertEqual(detail['ai_score_cents'], 800)
        self.assertEqual(detail['feedback_items'], [])

    def test_teacher_account_create_disable_enable_and_reset_password(self):
        # Create new teacher
        created = self._post(self.admin, '/api/admin/teachers', dict(
            name='王老师', email='wang@school.test', password='InitPassword123',
        ))
        self.assertEqual(created.status_code, 201, created.json)
        uid = created.json['teacher']['id']
        # Duplicate email -> 409
        dup = self._post(self.admin, '/api/admin/teachers', dict(
            name='王老师2', email='wang@school.test', password='InitPassword123',
        ))
        self.assertEqual(dup.status_code, 409)

        # New teacher logs in cleanly
        wang = self._login('wang@school.test', 'InitPassword123')
        self.assertEqual(wang.get('/api/practice').status_code, 200)

        # Admin disables -> session revoked immediately
        dis = self._patch(self.admin, f'/api/admin/teachers/{uid}', dict(disabled=True))
        self.assertEqual(dis.status_code, 200)
        self.assertTrue(dis.json['teacher']['disabled'])
        self.assertEqual(wang.get('/api/practice').status_code, 401)

        # Admin re-enables and resets password -> new password logs in
        self._patch(self.admin, f'/api/admin/teachers/{uid}', dict(disabled=False, password='NewPassword456'))
        wang2 = self._login('wang@school.test', 'NewPassword456')
        self.assertEqual(wang2.get('/api/practice').status_code, 200)

        # Cannot modify platform_admin via /api/admin/teachers/<admin_id>
        self.assertEqual(
            self._patch(self.admin, f'/api/admin/teachers/{self.admin_id}', dict(disabled=True)).status_code,
            404,
        )

    def test_deepseek_rmb_cost_estimation_peak_and_offpeak(self):
        import platform_admin as pa
        # Off-peak (2026-12-10 23:00 CST = 15:00 UTC): hit 0.02, miss 1.00, out 4.00 per 1M
        offpeak = pa._usage_metrics(
            dict(
                model='deepseek-flash',
                usage=dict(prompt_tokens=1_000_000, prompt_cache_hit_tokens=600_000, prompt_cache_miss_tokens=400_000, completion_tokens=100_000, total_tokens=1_100_000),
            ),
            created_at='2026-12-10T15:00:00+00:00',
        )
        self.assertTrue(offpeak['priced'])
        # 0.6*0.02 + 0.4*1.00 + 0.1*4.00 = 0.012 + 0.400 + 0.400 = 0.812
        self.assertAlmostEqual(offpeak['cost_rmb'], 0.812, places=6)

        # Peak (Thursday 2026-12-10 10:30 CST = 02:30 UTC): 2x off-peak = 1.624
        peak = pa._usage_metrics(
            dict(
                model='deepseek-flash',
                usage=dict(prompt_tokens=1_000_000, prompt_cache_hit_tokens=600_000, prompt_cache_miss_tokens=400_000, completion_tokens=100_000, total_tokens=1_100_000),
            ),
            created_at='2026-12-10T02:30:00+00:00',
        )
        self.assertAlmostEqual(peak['cost_rmb'], 1.624, places=6)

        # Weekend 10:30 CST (Saturday 2026-12-12 02:30 UTC) is off-peak = 0.812
        weekend = pa._usage_metrics(
            dict(
                model='deepseek-flash',
                usage=dict(prompt_tokens=1_000_000, prompt_cache_hit_tokens=600_000, prompt_cache_miss_tokens=400_000, completion_tokens=100_000, total_tokens=1_100_000),
            ),
            created_at='2026-12-12T02:30:00+00:00',
        )
        self.assertAlmostEqual(weekend['cost_rmb'], 0.812, places=6)

        # Unknown third-party model stays unpriced (0.0 RMB, tokens still counted)
        other = pa._usage_metrics(
            dict(model='custom-local-llm', usage=dict(prompt_tokens=500, completion_tokens=100, total_tokens=600)),
            created_at='2026-12-10T15:00:00+00:00',
        )
        self.assertFalse(other['priced'])
        self.assertEqual(other['cost_rmb'], 0.0)
        self.assertEqual(other['total'], 600)

    def test_formal_work_ocr_and_activity_without_trial_scoring(self):
        from datetime import datetime, timezone
        task = self._post(self.teacher_a, '/api/tasks', dict(name='语法作业', questions=[
            dict(number=1, kind='grammar', answer='when', variants=[], points=1),
        ])).json
        tid = task['id']
        ids = [self._post(self.teacher_a, f'/api/tasks/{tid}/submissions', dict(student_code=str(i))).json['id']
               for i in range(4)]
        stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            for sid in ids[:3]:
                pid = conn.execute('INSERT INTO pages(submission_id,original,image,width,height,status,needs_review,created_at) '
                                   "VALUES(?,'synthetic.png','synthetic.png',100,100,'done',0,?)", (sid, stamp)).lastrowid
                for success, result in [(1, {'provider':'paddle_cloud'}), (0, {'error':'mock failure'})]:
                    conn.execute('INSERT INTO ocr_runs(page_id,created_at,success,result) VALUES(?,?,?,?)',
                                 (pid, stamp, success, json.dumps(result)))
            conn.execute("UPDATE reviews SET transcript='when',confirmed=1 WHERE submission_id=?", (ids[0],))
            conn.execute("UPDATE submissions SET grading_state='running' WHERE id=?", (ids[2],))
            # A placeholder without pages/text must not count as a received answer sheet.
            conn.execute("UPDATE submissions SET updated_at=? WHERE id=?", (stamp, ids[3]))

        response = self.admin.get('/api/admin/overview')
        self.assertEqual(response.status_code, 200, response.json)
        ov = response.json
        self.assertEqual(ov['sessions_total'], 0)
        self.assertEqual(ov['teachers_active_7d'], 1)
        self.assertEqual(ov['work']['tasks_total'], 1)
        self.assertEqual(ov['work']['submissions_total'], 3)
        self.assertEqual(ov['work']['completed_total'], 1)
        self.assertEqual(ov['work']['attention_submissions'], 1)
        self.assertEqual(ov['work']['processing_total'], 1)
        self.assertEqual(ov['ocr'], dict(records_total=6, succeeded=3, failed=3,
                                         cloud_records=3, local_records=0, unknown_records=3))
        self.assertIsNone(ov['estimated_cost_rmb'])
        teachers = {t['email']: t for t in self.admin.get('/api/admin/teachers').json['teachers']}
        a, b = teachers['zhang@school.test'], teachers['li@school.test']
        self.assertEqual(a['work']['by_kind'], {'grammar':3})
        self.assertEqual(a['work']['submissions_total'], 3)
        self.assertEqual(a['last_active_at'], stamp)
        self.assertEqual(a['ocr'], ov['ocr'])
        self.assertEqual(b['work'], {})
        self.assertEqual(b['ocr'], {})
        self.assertIsNone(b['last_active_at'])
        self.assertIsNone(b['estimated_cost_rmb'])

        # Independent trial text must never increase formal homework counts.
        self._seed_summary_session(self.teacher_b, 'separate-trial')
        ov = self.admin.get('/api/admin/overview').json
        self.assertEqual(ov['work']['tasks_total'], 1)
        self.assertEqual(ov['work']['submissions_total'], 3)
        self.assertEqual(ov['sessions_total'], 1)
        self.assertEqual(ov['teachers_active_7d'], 2)

    def test_usage_missing_unpriced_and_partial_estimate(self):
        import platform_admin
        # No token metadata must remain visible as an unestimated receipt.
        self._seed_summary_session(self.teacher_a, 'missing-usage')
        ov = self.admin.get('/api/admin/overview').json
        self.assertEqual(ov['usage_records'], 1)
        self.assertEqual(ov['missing_usage_records'], 1)
        self.assertEqual(ov['unpriced_calls'], 1)
        self.assertIsNone(ov['estimated_cost_rmb'])
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            aid = conn.execute('SELECT id FROM scoring_attempts').fetchone()[0]
            for model, usage in [('custom-model', dict(total_tokens=150)),
                                 ('deepseek-flash', dict(prompt_tokens=100, completion_tokens=50, total_tokens=150))]:
                conn.execute('INSERT INTO scoring_receipts(attempt_id,usage_json,created_at) VALUES(?,?,?)',
                             (aid, json.dumps(dict(model=model, usage=usage)), '2026-12-19T01:00:00+00:00'))
        ov = self.admin.get('/api/admin/overview').json
        self.assertEqual(ov['usage_records'], 3)
        self.assertEqual(ov['unpriced_calls'], 2)
        self.assertEqual(ov['priced_calls'], 1)
        self.assertEqual(ov['missing_usage_records'], 1)
        self.assertEqual(ov['tokens_total'], 300)
        self.assertGreater(ov['estimated_cost_rmb'], 0)
        teacher = next(t for t in self.admin.get('/api/admin/teachers').json['teachers'] if t['email']=='zhang@school.test')
        for key in ('estimated_cost_rmb', 'usage_records', 'missing_usage_records', 'priced_calls', 'unpriced_calls'):
            self.assertEqual(teacher[key], ov[key])
        with closing(sqlite3.connect(':memory:')) as conn:
            empty, _ = platform_admin._collect_usage_by_owner(conn)
        self.assertIsNone(platform_admin._cost_summary(empty)['estimated_cost_rmb'])

    def test_self_service_password_change_and_favicon(self):
        # Favicon accessible without auth (zero 403 in browser logs)
        anon = self.app.test_client()
        fav = anon.get('/favicon.ico')
        self.assertEqual(fav.status_code, 200)
        self.assertIn('image/svg+xml', fav.mimetype)

        # Teacher second device session before password change
        dev2 = self._login('zhang@school.test', 'TeacherPass123')
        self.assertEqual(dev2.get('/api/practice').status_code, 200)

        # Wrong current password -> 400
        bad = self._post(self.teacher_a, '/api/account/password', dict(
            current_password='WrongPassword', new_password='NewTeacherPass99', confirm_password='NewTeacherPass99',
        ))
        self.assertEqual(bad.status_code, 400)

        # Valid change -> current session stays logged in, dev2 session revoked, new password logs in
        ok = self._post(self.teacher_a, '/api/account/password', dict(
            current_password='TeacherPass123', new_password='NewTeacherPass99', confirm_password='NewTeacherPass99',
        ))
        self.assertEqual(ok.status_code, 200, ok.json)
        self.assertEqual(self.teacher_a.get('/api/practice').status_code, 200)
        self.assertEqual(dev2.get('/api/practice').status_code, 401)
        relogin = self._login('zhang@school.test', 'NewTeacherPass99')
        self.assertEqual(relogin.get('/api/practice').status_code, 200)

        # Admin password policy enforces >=12 chars
        short_adm = self._post(self.admin, '/api/account/password', dict(
            current_password='AdminSecret1234', new_password='Short10chr', confirm_password='Short10chr',
        ))
        self.assertEqual(short_adm.status_code, 400)
        ok_adm = self._post(self.admin, '/api/account/password', dict(
            current_password='AdminSecret1234', new_password='AdminNewStrong2026!', confirm_password='AdminNewStrong2026!',
        ))
        self.assertEqual(ok_adm.status_code, 200, ok_adm.json)
        self.assertEqual(self.admin.get('/api/admin/overview').status_code, 200)

    def test_admin_platform_ai_settings_and_teacher_fallback(self):
        # Teacher cannot access /api/admin/ai-settings
        self.assertEqual(self.teacher_a.get('/api/admin/ai-settings').status_code, 403)
        self.assertEqual(
            self._post(self.teacher_a, '/api/admin/ai-settings', dict(enabled=True)).status_code,
            403,
        )

        # Admin saves shared platform AI config (raw API key is never returned)
        saved = self._post(self.admin, '/api/admin/ai-settings', dict(
            enabled=True,
            base_url='https://api.deepseek.com/v1',
            model='deepseek-flash',
            api_key='sk-shared-platform-secret',
        ))
        self.assertEqual(saved.status_code, 200, saved.json)
        self.assertTrue(saved.json['enabled'])
        self.assertTrue(saved.json['api_key_configured'])
        self.assertNotIn('api_key', saved.json)
        self.assertNotIn('sk-shared-platform-secret', saved.get_data(as_text=True))

        # Teacher without personal AI settings automatically inherits platform config
        teacher_cfg = self.teacher_a.get('/api/settings/ai-review').json
        self.assertTrue(teacher_cfg['enabled'])
        self.assertEqual(teacher_cfg['model'], 'deepseek-flash')
        self.assertTrue(teacher_cfg['api_key_configured'])
        self.assertEqual(teacher_cfg['configuration_source'], 'platform')


if __name__ == '__main__':
    unittest.main()
