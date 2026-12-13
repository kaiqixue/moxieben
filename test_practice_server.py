"""Local account reuse without reading classroom data or calling providers."""
import json
from contextlib import closing
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from werkzeug.security import generate_password_hash
from scripts import practice_server


class PracticeServerTests(unittest.TestCase):
    def test_existing_account_settings_isolation_restart_and_login_target(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'daily' / 'dictation.sqlite3'
            source.parent.mkdir()
            target = root / 'trial'
            password = 'Synthetic-original-123'
            with closing(sqlite3.connect(source)) as conn, conn:
                conn.executescript('CREATE TABLE users(id INTEGER PRIMARY KEY,name,email,password_hash,role,disabled_at); CREATE TABLE settings(key PRIMARY KEY,value);')
                conn.execute('INSERT INTO users VALUES(3,?,?,?,?,NULL)', ('Original test', 'test@example.test', generate_password_hash(password), 'teacher'))
                config = dict(enabled=True, base_url='https://synthetic.invalid/v1', model='synthetic-model', api_key='synthetic-secret')
                conn.executemany('INSERT INTO settings VALUES(?,?)', [('teacher:3:ai_review', json.dumps(config)), ('teacher:3:provider', 'paddle_cloud'), ('teacher:3:paddle_token', 'synthetic-ocr'), ('teacher:2:api_key', 'other-account-secret')])
            before = source.read_bytes()
            with patch('settings._open', side_effect=AssertionError('No provider calls')) as provider:
                app = practice_server.prepare_live_app(source, target, testing=True)
                self.assertEqual(app.config['SESSION_COOKIE_NAME'], 'moxieben_practice_live')
                self.assertTrue(app.config.get('PRACTICE_DIRECT_ENABLED'))
                self.assertFalse(app.config.get('PRACTICE_MOCK'))
                client = app.test_client()
                html = client.get('/teacher/login?next=/practice').text
                token = re.search('name="csrf_token" value="([^"]+)"', html)[1]
                self.assertIn('name="next" value="/practice"', html)
                self.assertEqual(client.post('/teacher/login', data=dict(csrf_token=token, email='test@example.test', password='wrong-password', next='/practice')).status_code, 401)
                self.assertEqual(client.get('/api/practice').status_code, 401)
                self.assertEqual(client.get('/teacher/register').status_code, 403)
                response = client.post('/teacher/login', data=dict(csrf_token=token, email='test@example.test', password=password, next='/practice'))
                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.location, '/practice')
                self.assertTrue(client.get('/api/settings/ai-review').json['api_key_configured'])
                self.assertTrue(client.get('/api/settings').json['paddle_token_configured'])
                self.assertNotIn('synthetic-secret', client.get('/api/settings/ai-review').text)
                self.assertNotIn('synthetic-ocr', client.get('/api/settings').text)
                self.assertEqual(client.get('/api/tasks').json['tasks'], [])
                database = target / 'dictation.sqlite3'
                with closing(sqlite3.connect(database)) as conn, conn:
                    self.assertEqual(conn.execute('SELECT count(*) FROM users').fetchone()[0], 1)
                    owner = conn.execute('SELECT id FROM users').fetchone()[0]
                    self.assertFalse(conn.execute('SELECT 1 FROM settings WHERE value=?', ('other-account-secret',)).fetchone())
                    conn.execute('UPDATE settings SET value=? WHERE key=?', ('edited-synthetic-ocr', f'teacher:{owner}:paddle_token'))
                cookie = client.get_cookie('moxieben_practice_live')
                restarted = practice_server.open_existing_live_app(target, testing=True).test_client()
                restarted.set_cookie(cookie.key, cookie.value)
                self.assertEqual(restarted.get('/api/practice').status_code, 200)
                with closing(sqlite3.connect(database)) as conn:
                    self.assertEqual(conn.execute('SELECT value FROM settings WHERE key=?', (f'teacher:{owner}:paddle_token',)).fetchone()[0], 'edited-synthetic-ocr')
                provider.assert_not_called()
            self.assertEqual(source.read_bytes(), before)
            from backup_data import daily_backup, restore, verify
            snapshot = daily_backup(target, root/'daily-copies')
            self.assertEqual(snapshot, daily_backup(target, root/'daily-copies'))
            restored = root/'restored'
            restore(snapshot, restored)
            self.assertEqual((restored/'.session-key').read_bytes(), (target/'.session-key').read_bytes())
            self.assertTrue(practice_server.open_existing_live_app(restored, testing=True))
            (snapshot/'dictation.sqlite3').write_bytes(b'damaged')
            with self.assertRaises(ValueError):
                verify(snapshot)
            with self.assertRaises(ValueError):
                practice_server.prepare_live_app(source, root, testing=True)

    def test_live_restart_uses_only_existing_isolated_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);target=root/'outputs/practice-workspace-20261203/live'
            target.mkdir(parents=True)
            (target/'local-test-account.json').write_text(json.dumps(dict(purpose='practice-local-test-account',email='test@example.test')))
            from unittest.mock import Mock
            app=Mock()
            with patch.object(practice_server,'ROOT',root),patch.object(practice_server,'open_existing_live_app',return_value=app) as existing,patch.object(practice_server,'prepare_live_app',side_effect=AssertionError('Do not read daily data')),patch('sys.argv',['practice_server.py','--live','--port','5045']):
                with self.assertRaises(RuntimeError):
                    practice_server.main()
                existing.assert_not_called()
                pinned = target.parent/'workbench-5045'
                (pinned/'uploads').mkdir(parents=True)
                for name in ('dictation.sqlite3', '.session-key', 'local-test-account.json'):
                    (pinned/name).touch()
                with patch('backup_data.daily_backup',return_value=root/'snapshot'), patch('threading.Thread'):
                    practice_server.main()
                existing.assert_called_once_with(pinned)
                app.run.assert_called_once()
            with self.assertRaises(ValueError):practice_server.open_existing_live_app(root,testing=True)


if __name__ == '__main__':
    unittest.main()
