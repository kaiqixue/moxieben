"""Print reports use disposable databases and never write on GET."""
import unittest
import test_teacher_workbench as workbench
import test_tenant_isolation as tenants


class GradesPrintTests(unittest.TestCase):
    setUp = workbench.TeacherWorkbenchTests.setUp
    post = workbench.TeacherWorkbenchTests.post
    conn = workbench.TeacherWorkbenchTests.conn
    page = workbench.TeacherWorkbenchTests.page

    def test_states_wrong_numbers_escaping_and_read_only(self):
        sid, pid = self.page(0)
        self.page(1)
        with self.conn() as conn, conn:
            conn.execute("UPDATE pages SET status='done',needs_review=0 WHERE id=?", (pid,))
            conn.execute("UPDATE submissions SET grading_state='final' WHERE id=?", (sid,))
            conn.execute("UPDATE reviews SET transcript='wrong',confirmed=1,score_override=0 WHERE submission_id=?", (sid,))
            conn.execute('UPDATE assignment_students SET exempt=1 WHERE id=?', (self.assignment['students'][3]['id'],))
            conn.execute('UPDATE tasks SET name=?', ('<script>alert("x")</script>',))
            conn.execute('UPDATE assignment_students SET name=?,student_code=? WHERE id=?',
                         ('戴<涵', '<img>', self.assignment['students'][0]['id']))
        with self.conn() as conn:
            before = list(conn.iterdump())
        response = self.client.get(f"/assignments/{self.assignment['id']}/grades-print")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        for state in ('已计分', '待核对', '未交', '免交'):
            self.assertIn(f'data-state="{state}"', html)
        self.assertIn('0 / 2', html)
        self.assertIn('<td class="wrong">1</td>', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn('戴&lt;涵', html)
        self.assertIn('&lt;img&gt;', html)
        self.assertNotIn('<script>alert', html)
        with self.conn() as conn:
            self.assertEqual(list(conn.iterdump()), before)


class GradesPrintIsolationTests(unittest.TestCase):
    setUp = tenants.TenantIsolationTests.setUp
    register = tenants.TenantIsolationTests.register
    token = tenants.TenantIsolationTests.token
    post = tenants.TenantIsolationTests.post

    def test_owner_and_login(self):
        task = self.post(self.a, '/api/tasks', {'name':'成绩单', 'questions':[
            {'number':1,'kind':'word','answer':'cat','points':10}]}).json
        klass = self.post(self.a, '/api/classes', {'name':'一班'}).json
        self.post(self.a, f"/api/classes/{klass['id']}/members", {'student_code':'01','name':'戴星涵'})
        assignment = self.post(self.a, f"/api/tasks/{task['id']}/assignments", {'class_ids':[klass['id']]}).json['assignments'][0]
        url = f"/assignments/{assignment['id']}/grades-print"
        self.assertEqual(self.a.get(url).status_code, 200)
        self.assertIn(self.b.get(url).status_code, (403,404))
        self.assertIn(self.app.test_client().get(url).status_code, (302,303,401,403))


if __name__ == '__main__':
    unittest.main()
