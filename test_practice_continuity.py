"""Real SQLite/account-setting lifecycle; provider transport alone is stubbed."""
import io,json,sqlite3,threading,unittest,re
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from flask import g
import settings
import test_practice_workspace as base

TEXT='Dear Tom, My favourite school activity is our reading club. I enjoy it. Best, Alex'
TASK='Write an email to your friend Tom introducing your favourite school activity and explaining why you like it.'

class ContinuityTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp;post=base.PracticeTests.post
    def setup_direct(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            self.owner=conn.execute("SELECT id FROM users WHERE email='practice-a@example.test'").fetchone()[0]
            conn.execute('INSERT INTO settings(key,value) VALUES(?,?)',(f'teacher:{self.owner}:ai_review',json.dumps(dict(settings.AI_DEFAULTS,enabled=True,api_key='mock-only',base_url='https://mock.invalid',model='stub-transport'))))
        p=self.post('/api/practice',dict(request_key='first',kind='essay',points=25,requirements=TASK)).json
        root='/api/practice/'+str(p['id']);p=self.post(root+'/text',dict(transcript=TEXT,verified=True,revision=p['revision'])).json
        with patch('settings._open',return_value=self.response()):
            self.assertEqual(self.post(root+'/grade',dict(request_key='first-score',standard_mode='direct')).status_code,202)
            self.app.extensions['grading_jobs'].drain()
        return self.a.get(root).json

    @staticmethod
    def response():
        raw=dict(scores=dict(content=6,language=10,organization=5),reasons=dict(content='未解释喜欢原因。',language='无具体语言错误。',organization='邮件清楚。'),feedback='补足原因。',priority_action='补一句具体原因。')
        raw['content_assessment']=[dict(requirement_id='p1',verdict='met',kind='none',deduction=0,evidence='',reason='已介绍活动。'),dict(requirement_id='p2',verdict='missing',kind='omission',deduction=4,evidence='',reason='未解释原因。')]
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode())

    def test_current_hash_reuses_transaction_connection_for_real_account_settings(self):
        p=self.setup_direct();runner=self.app.extensions['grading_jobs'];original=settings.read_ai_review
        with self.app.app_context():
            g.teacher_id=self.owner
            with runner.db() as conn:
                conn.execute('BEGIN');q=dict(conn.execute('SELECT * FROM questions WHERE id=?',(p['question_id'],)).fetchone());review=dict(conn.execute('SELECT * FROM reviews WHERE submission_id=?',(p['submission_id'],)).fetchone())
                def read(factory):
                    with factory() as selected:self.assertIs(selected,conn,'Nested AI setting connection while snapshot transaction is active')
                    return original(factory)
                with patch('settings.read_ai_review',side_effect=read):
                    self.assertEqual(self.app.extensions['scoring_current_hash'](conn,q,review),p['history'][0]['input_hash'])

    def test_real_config_read_and_reserved_writer_finish_without_nested_read_deadlock(self):
        p=self.setup_direct();runner=self.app.extensions['grading_jobs'];original=settings.read_ai_review
        selected=threading.Event();committing=threading.Event();finished=threading.Event();failures=[]
        def reader():
            try:
                with self.app.app_context():
                    g.teacher_id=self.owner
                    with runner.db() as conn:
                        conn.execute('BEGIN');q=dict(conn.execute('SELECT * FROM questions WHERE id=?',(p['question_id'],)).fetchone());review=dict(conn.execute('SELECT * FROM reviews WHERE submission_id=?',(p['submission_id'],)).fetchone())
                        def read(factory):
                            selected.set();self.assertTrue(committing.wait(3))
                            with factory() as c:self.assertIs(c,conn,'Must use current reader even while writer is committing')
                            return original(factory)
                        with patch('settings.read_ai_review',side_effect=read):self.app.extensions['scoring_current_hash'](conn,q,review)
            except BaseException as e:failures.append(e)
        def writer():
            try:
                self.assertTrue(selected.wait(3))
                with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3',timeout=2)) as conn:
                    conn.execute('BEGIN IMMEDIATE');conn.execute('UPDATE reviews SET reason=reason WHERE submission_id=?',(p['submission_id'],))
                    conn.set_trace_callback(lambda sql:committing.set() if sql=='COMMIT' else None);conn.commit()
                finished.set()
            except BaseException as e:failures.append(e);committing.set()
        r=threading.Thread(target=reader);w=threading.Thread(target=writer);r.start();w.start();r.join(5);w.join(5)
        self.assertFalse(r.is_alive() or w.is_alive());self.assertEqual(failures,[]);self.assertTrue(finished.is_set())

    def test_prompt_requires_independent_language_and_structure_reasons_without_new_fields(self):
        import practice_direct
        from test_mox_accept_wt import question
        case=json.loads((Path(__file__).parent/'tests/fixtures/live_a9d1b2d_essay.json').read_text(encoding='utf-8'))
        q=question();d=dict(case['scoring_standard'])
        prompt=practice_direct.prompt(q,d,TEXT)
        self.assertIn('语言预算满分',prompt);self.assertIn('段落短',prompt);self.assertIn('具体错误原句',prompt)
        raw=case['raw_response'];self.assertEqual(raw['scores'],dict(content=6,language=8,organization=4))
        # Preserve original numeric receipt; no default/full-score auto rewrite.
        self.assertEqual(practice_direct.score(raw,case['scoring_standard'],case['student_answer'])['score'],18)

    def test_worker_stays_alive_when_even_failure_persistence_raises(self):
        runner=self.app.extensions['grading_jobs'];self.app.config['GRADING_JOBS_AUTOSTART']=True
        started=threading.Event();drained=threading.Event();calls=[]
        def drain():
            calls.append(1)
            if len(calls)==1:
                started.set();raise sqlite3.OperationalError('synthetic storage unavailable')
            drained.set()
        with patch.object(runner,'drain',side_effect=drain),patch.object(self.app.logger,'error') as log:
            runner.kick();self.assertTrue(started.wait(3))
            # The initial wake was consumed. Explicit new work, not a paid retry.
            runner.kick();self.assertTrue(drained.wait(3));self.assertTrue(runner.thread.is_alive())
            self.assertEqual(len(calls),2);self.assertEqual(log.call_count,1)

if __name__=='__main__':unittest.main()
