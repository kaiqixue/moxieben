import io
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
from unittest.mock import patch

from PIL import Image

import paddle_cloud
import test_paddle_cloud
import test_platform_admin
import usage_quota as quota


class QuotaTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, DAILY_AI_GRADE_LIMIT='1', DAILY_OCR_LIMIT='1'))
        self.conn = self.enterContext(closing(sqlite3.connect(':memory:')))
        quota.migrate(self.conn)

    def test_disabled(self):
        for value in (None, '0', '-1', '1.5', 'bad'):
            for key in ('DAILY_AI_GRADE_LIMIT', 'DAILY_OCR_LIMIT'):
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value
            self.assertEqual(quota.get_limits(), dict(ai_grade=0, ocr=0))
            for kind in quota.get_limits():
                quota.check_and_consume(self.conn, 1, kind, 100)
        self.assertEqual(quota.get_today_usage_by_owner(self.conn), {})

    def test_owner_batch_and_midnight(self):
        quota.migrate(self.conn)
        with patch.object(quota, 'datetime') as clock:
            clock.now.side_effect = lambda tz: instant.astimezone(tz)
            instant = datetime(2026, 12, 25, 15, 59, tzinfo=timezone.utc)
            for owner in (None, 1, 2):
                quota.check_and_consume(self.conn, owner, 'ai_grade')
            with self.assertRaises(quota.QuotaExceededError) as denied:
                quota.check_and_consume(self.conn, 1, 'ocr', 2)
            self.assertEqual((denied.exception.kind, denied.exception.limit, denied.exception.used), ('ocr',1,0))
            self.assertEqual(quota.get_today_usage_by_owner(self.conn), {i: dict(ai_grade=1, ocr=0) for i in (1,2)})
            instant = instant.replace(hour=16, minute=0)
            self.assertEqual(quota.get_today_usage_by_owner(self.conn), {})
            quota.check_and_consume(self.conn, 1, 'ai_grade')
            self.assertEqual(self.conn.execute('SELECT COUNT(*) FROM daily_usage_quota').fetchone()[0], 3)

    def test_concurrent_connections(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory) / 'usage.db'
        with closing(sqlite3.connect(path)) as conn:
            quota.migrate(conn)

        def consume(_):
            with closing(sqlite3.connect(path)) as conn:
                try:
                    quota.check_and_consume(conn, 1, 'ocr')
                    return True
                except quota.QuotaExceededError:
                    return False

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(consume, range(8))), 1)

    def test_paddle_resume_does_not_resubmit(self):
        fixture = test_paddle_cloud.PaddleCloudTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('CREATE TABLE cloud_ocr_jobs(request_key TEXT PRIMARY KEY,job_id TEXT)')
        config = dict(fixture.config, quota_owner=1)
        with patch('paddle_cloud.requests.post', return_value=fixture.response({'data':{'jobId':'j'}})) as post, \
             patch('paddle_cloud._get_with_retry', side_effect=RuntimeError('stop before polling')) as poll:
            for resume in (False, True, False):
                with self.assertRaisesRegex(RuntimeError, 'stop before polling'):
                    paddle_cloud.recognize(fixture.path, dict(config,resume_only=resume), db=lambda:self.conn)
            self.assertEqual(poll.call_count, 3)
            with self.assertRaises(quota.QuotaExceededError):
                paddle_cloud.recognize(fixture.path, dict(config,paddle_layout_detection=False), db=lambda:self.conn)
            post.assert_called_once()

    def test_http_limits_cache_and_admin(self):
        site = test_platform_admin.PlatformAdminTests()
        self.addCleanup(site.doCleanups)
        site.setUp()
        client = site.teacher_a
        pid = site._seed_summary_session(client, 'quota')
        path = f'/api/practice/{pid}/grade'
        with site._mock_ai():
            for key in ('quota-g', 'cached'):
                response = site._post(client, path, dict(request_key=key, standard_mode='direct'))
                self.assertEqual(response.status_code, 202, response.json)
                site.app.extensions['grading_jobs'].drain()
            response = site._post(client, path, dict(request_key='again', mode='regrade_unconfirmed', standard_mode='direct'))
        self.assertEqual(response.status_code, 429, response.json)
        self.assertEqual(response.json['code'], 'daily_quota_exceeded')
        self.assertIn('今日 AI 批改次数已达上限（1 次）', response.json['error'])
        with closing(sqlite3.connect(site.db_path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM scoring_attempts").fetchone()[0], 1)

        with site._mock_ai():
            batch = site._post(client, '/api/practice/sample-sets', dict(
                kind='essay', requirements='Describe an activity.', items=[dict(text='We grew vegetables.')]))
        self.assertEqual(batch.status_code, 429, batch.json)
        self.assertEqual(batch.json['code'], 'daily_quota_exceeded')

        def upload(key):
            stream = io.BytesIO()
            Image.new('RGB', (80,40), 'white').save(stream, 'PNG')
            stream.seek(0)
            return client.post('/api/practice/import-image', data=dict(image=(stream,'q.png'), request_key=key),
                               headers={'X-CSRF-Token':site._csrf(client)})

        with patch('settings.read_settings', return_value=dict(provider='openai_compatible')), \
             patch('settings.recognize_openai', return_value=dict(blocks=[dict(text='test')])) as recognize:
            self.assertEqual(upload('first').status_code, 200)
            self.assertEqual(upload('first').status_code, 200)
            response = upload('second')
            self.assertEqual(response.status_code, 429, response.json)
            self.assertEqual(response.json['code'], 'daily_quota_exceeded')
            self.assertIn('今日图片识别次数已达上限（1 次）', response.json['error'])
            recognize.assert_called_once()
        overview = site.admin.get('/api/admin/overview').json
        self.assertEqual(overview['daily_quota_limits'], dict(ai_grade=1, ocr=1))
        teachers = site.admin.get('/api/admin/teachers').json['teachers']
        self.assertEqual({t['email']:(t['today_ai_grade_calls'], t['today_ocr_calls']) for t in teachers},
                         {'zhang@school.test':(1,1), 'li@school.test':(0,0)})
