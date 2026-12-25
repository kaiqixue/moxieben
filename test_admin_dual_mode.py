import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from werkzeug.security import generate_password_hash

from app import create_app
from teacher_auth import internal_post


class AdminDualModeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = dict(DATA_DIR=directory.name, TESTING=True, TEACHER_TENANT_MODE=True,
                           GRADING_JOBS_AUTOSTART=False)
        self.app = create_app(self.config)
        self.db = sqlite3.connect(Path(directory.name) / 'dictation.sqlite3')
        self.addCleanup(self.db.close)
        with self.db:
            self.db.executemany('INSERT INTO users(id,name,email,password_hash,role) VALUES(?,?,?,?,?)', [
                (1, 'Admin', 'admin@example.test', generate_password_hash('ExamplePass123'), 'platform_admin'),
                (2, 'Teacher', 'teacher@example.test', generate_password_hash('ExamplePass123'), 'teacher')])

    def enable(self):
        with self.db:
            self.db.execute('UPDATE users SET can_teach=1 WHERE id=1')

    def login(self, name):
        client = self.app.test_client()
        client.get('/teacher/login')
        with client.session_transaction() as session:
            token = session['csrf_token']
        response = client.post('/teacher/login', data=dict(
            csrf_token=token, email=f'{name}@example.test', password='ExamplePass123'))
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, '/admin' if name == 'admin' else '/')
        client.get(response.location)
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        return client

    def create_work(self, client):
        klass = client.post('/api/classes', json={'name': '甲班'}).json['id']
        task = client.post('/api/tasks', json={'name': '练习', 'questions': [
            {'number': 1, 'kind': 'word', 'answer': 'book', 'points': 1}]}).json['id']
        return klass, task

    def test_default_admin(self):
        admin = self.login('admin')
        home = admin.get('/')
        self.assertEqual((home.status_code, home.location), (302, '/admin'))
        self.assertEqual(admin.get('/api/classes').status_code, 403)
        self.assertNotIn('切换到教师工作台', admin.get('/admin').text)
        self.assertEqual(internal_post(self.app, '/api/classes', {'name': 'Denied'}, owner_id=1).status_code, 403)

    def test_switch_and_revoke(self):
        self.enable()
        admin = self.login('admin')
        for path, link in [('/admin', 'href="/">切换到教师工作台'), ('/', 'href="/admin">管理后台')]:
            page = admin.get(path)
            self.assertEqual(page.status_code, 200)
            self.assertIn(link, page.text)
        with self.db:
            self.db.execute('UPDATE users SET can_teach=0 WHERE id=1')
        self.assertEqual(admin.get('/api/classes').status_code, 403)
        self.assertEqual(admin.get('/admin').status_code, 200)

    def test_background_grading(self):
        self.enable()
        admin = self.login('admin')
        klass, task = self.create_work(admin)
        admin.post(f'/api/classes/{klass}/members', json={'name': '测试学生', 'student_code': '1001'})
        aid = admin.post(f'/api/tasks/{task}/assignments', json={'class_ids': [klass]}).json['assignments'][0]['id']
        image = io.BytesIO()
        Image.new('RGB', (640, 240), 'white').save(image, 'PNG')
        image.seek(0)
        upload = admin.post(f'/api/assignments/{aid}/photos',
                            data={'images': (image, 'test.png'), 'auto_process': 'true'})
        self.assertEqual(upload.status_code, 201)
        job = upload.json['job']['id']
        ocr = {'blocks': [
            {'id': 0, 'text': '学号：1001 姓名：测试学生', 'box': [0, 0, 600, 40]},
            {'id': 1, 'text': '1. book', 'box': [0, 50, 600, 90]}]}
        with patch('settings.recognize_selected', return_value=ocr) as recognize:
            self.app.extensions['grading_jobs'].drain()
        recognize.assert_called_once()
        self.assertEqual(admin.get(f'/api/grading-jobs/{job}').json['job']['state'], 'done')
        self.assertEqual(admin.get(f'/api/assignments/{aid}').json['students'][0]['score'], 1)
        with self.db:
            self.db.execute('UPDATE users SET disabled_at=1 WHERE id=1')
        self.assertEqual(internal_post(self.app, '/api/classes', {'name': 'Denied'}, owner_id=1).status_code, 403)

    def test_isolation_and_teacher_management(self):
        self.enable()
        teacher = self.login('teacher')
        admin = self.login('admin')
        self.assertEqual(teacher.get('/admin').status_code, 403)
        self.assertNotIn('管理后台', teacher.get('/').text)
        for owner, other in [(teacher, admin), (admin, teacher)]:
            klass, task = self.create_work(owner)
            self.assertEqual(other.get(f'/api/classes/{klass}').status_code, 404)
            self.assertEqual(other.patch(f'/api/classes/{klass}', json={'name': 'Denied'}).status_code, 404)
            self.assertEqual(other.get(f'/api/tasks/{task}').status_code, 404)
        teachers = admin.get('/api/admin/teachers').json['teachers']
        self.assertEqual([t['id'] for t in teachers], [2])
        self.assertEqual(admin.patch('/api/admin/teachers/1', json={'disabled': True}).status_code, 404)

    def test_migrate_existing_users_twice(self):
        with self.db:
            self.db.execute('ALTER TABLE users DROP COLUMN can_teach')
        create_app(self.config)
        self.assertEqual(self.db.execute('SELECT can_teach FROM users').fetchall(), [(0,), (0,)])
        self.enable()
        create_app(self.config)
        self.assertEqual(self.db.execute('SELECT can_teach FROM users ORDER BY id').fetchall(), [(1,), (0,)])
