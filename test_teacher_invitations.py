"""Invitation-only enrollment, authorization and single-use transactions."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import re,sqlite3,tempfile,time,unittest
from werkzeug.security import generate_password_hash
from app import create_app

class TeacherInvitationTests(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory();self.addCleanup(directory.cleanup)
        self.database=Path(directory.name)/'dictation.sqlite3'
        self.app=create_app(dict(TESTING=True,DATA_DIR=directory.name,TEACHER_TENANT_MODE=True,
            TEACHER_INVITATION_REQUIRED=True,TEACHER_REGISTRATION_OPEN=True,GRADING_JOBS_AUTOSTART=False))
        with closing(sqlite3.connect(self.database)) as c,c:
            c.execute("INSERT INTO users(name,email,password_hash,role) VALUES (?,?,?,'platform_admin')",('Synthetic admin','admin@example.test',generate_password_hash('SyntheticAdmin123!')))
        self.admin=self.app.test_client();self.login(self.admin,'admin@example.test','SyntheticAdmin123!')

    def csrf(self,client,path):
        page=client.get(path).text
        return re.search(r'name="csrf(?:_|-)token" (?:content|value)="([^"]+)"',page)[1]
    def login(self,client,email,password):
        return client.post('/teacher/login',data=dict(csrf_token=self.csrf(client,'/teacher/login'),email=email,password=password))
    def issue(self):
        response=self.admin.post('/api/admin/invitations',json={},headers={'X-CSRF-Token':self.csrf(self.admin,'/admin')})
        self.assertEqual(response.status_code,201,response.json)
        return response.json['invitation']
    def signup(self,code,email='new@example.test',client=None,password='SyntheticTeacher123!'):
        client=client or self.app.test_client()
        return client.post('/teacher/register',data=dict(csrf_token=self.csrf(client,'/teacher/register'),name='Synthetic teacher',email=email,
            password=password,confirm_password=password,invitation_code=code,role='platform_admin'))

    def test_only_valid_single_use_invitation_can_register_and_login(self):
        self.assertEqual(self.signup('').status_code,403)
        self.assertEqual(self.signup('not-a-code').status_code,403)
        invitation=self.issue();code=invitation['code']
        self.assertLessEqual(invitation['expires_at']-int(time.time()),7*86400)
        client=self.app.test_client();self.assertEqual(self.signup(code,client=client).status_code,303)
        self.assertEqual(client.get('/').status_code,200)
        self.assertEqual(self.signup(code,'second@example.test').status_code,403)
        with closing(sqlite3.connect(self.database)) as c:
            self.assertEqual(c.execute('SELECT role FROM users WHERE email=?',('new@example.test',)).fetchone()[0],'teacher')
            stored=c.execute('SELECT code_hash,used_by FROM teacher_invitations WHERE id=?',(invitation['id'],)).fetchone()
            self.assertNotEqual(stored[0],code);self.assertIsNotNone(stored[1])
        listing=self.admin.get('/api/admin/invitations')
        self.assertNotIn(code,listing.text);self.assertNotIn('code_hash',listing.text)
        self.assertEqual(listing.json['invitations'][0]['status'],'used')

    def test_duplicate_email_or_invalid_password_does_not_consume_invitation(self):
        invitation=self.issue();code=invitation['code']
        self.assertEqual(self.signup(code,password='short').status_code,400)
        self.assertEqual(self.signup(code,email='admin@example.test').status_code,409)
        self.assertEqual(self.signup(code).status_code,303)

    def test_expired_and_revoked_codes_cannot_register(self):
        expired=self.issue()
        with closing(sqlite3.connect(self.database)) as c,c:
            c.execute('UPDATE teacher_invitations SET expires_at=? WHERE id=?',(int(time.time())-1,expired['id']))
        self.assertEqual(self.signup(expired['code']).status_code,403)
        revoked=self.issue()
        response=self.admin.post('/api/admin/invitations/'+str(revoked['id'])+'/revoke',json={},headers={'X-CSRF-Token':self.csrf(self.admin,'/admin')})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.signup(revoked['code']).status_code,403)

    def test_admin_permissions_csrf_and_no_role_injection(self):
        anonymous=self.app.test_client()
        self.assertEqual(anonymous.get('/api/admin/invitations').status_code,401)
        self.assertEqual(self.admin.post('/api/admin/invitations',json={}).status_code,403)
        self.assertEqual(self.admin.post('/api/admin/invitations',json={'role':'platform_admin'},headers={'X-CSRF-Token':self.csrf(self.admin,'/admin')}).status_code,400)
        code=self.issue()['code'];teacher=self.app.test_client();self.assertEqual(self.signup(code,client=teacher).status_code,303)
        self.assertEqual(teacher.get('/api/admin/invitations').status_code,403)
        self.assertEqual(teacher.post('/api/admin/invitations',json={},headers={'X-CSRF-Token':self.csrf(teacher,'/')}).status_code,403)

    def test_concurrent_redemption_creates_exactly_one_teacher(self):
        code=self.issue()['code']
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(lambda n:self.signup(code,email=f'parallel{n}@example.test').status_code,[1,2]))
        self.assertEqual(sorted(responses),[303,403])
        with closing(sqlite3.connect(self.database)) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM users WHERE role='teacher'").fetchone()[0],1)

    def test_production_enforces_invites_even_without_local_flag(self):
        self.app.config.update(PRODUCTION_MODE=True,TEACHER_INVITATION_REQUIRED=False,PUBLIC_ORIGIN='http://localhost')
        self.assertIn('name="invitation_code"',self.app.test_client().get('/teacher/register').text)
        # The local transport here supplies the exact configured Origin.
        client=self.app.test_client();csrf=self.csrf(client,'/teacher/register')
        result=client.post('/teacher/register',headers={'Origin':'http://localhost'},data=dict(csrf_token=csrf,name='X',email='x@example.test',password='Synthetic123!',confirm_password='Synthetic123!'))
        self.assertEqual(result.status_code,403)

    def test_closed_registration_does_not_consume_valid_invitation(self):
        code=self.issue()['code']
        self.app.config['TEACHER_REGISTRATION_OPEN']=False
        client=self.app.test_client()
        self.assertEqual(client.get('/teacher/register').status_code,403)
        self.app.config['TEACHER_REGISTRATION_OPEN']=True
        self.assertEqual(self.signup(code).status_code,303)

if __name__=='__main__':unittest.main()
