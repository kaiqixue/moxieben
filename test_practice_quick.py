"""Single-call trial translation with synthetic data and a denied live transport."""
import json,sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import settings
import test_practice_workspace as workspace
from scripts.check_score_master import mock_open

class QuickTests(unittest.TestCase):
    post=workspace.PracticeTests.post
    make=workspace.PracticeTests.make
    def setUp(self):
        workspace.PracticeTests.setUp(self)
        self.config=patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,base_url='https://mock.invalid/v1',model='quick-mock',api_key='mock-only'))
        self.config.start();self.addCleanup(self.config.stop)
    def ready(self):
        p=self.make('translation').json
        root='/api/practice/'+str(p['id'])
        p=self.post(root+'/text',dict(transcript='He enjoys reading.',verified=True,revision=p['revision'])).json
        return root,p
    def test_new_default_has_one_call_no_rule_job_and_real_requirement_in_snapshot(self):
        root,p=self.ready()
        prompt='接受合理改写，特别核对否定及主体。'
        p=self.post(root+'/prompt',dict(teacher_prompt=prompt,revision=p['revision'])).json
        seen=[]
        def provider(request,**kw):
            seen.append(json.loads(request.data)['messages'][0]['content'][0]['text'])
            return mock_open(request,**kw)
        with patch('settings._open',side_effect=provider):
            r=self.post(root+'/grade',dict(request_key='quick-first',mode='missing'))
            self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain()
            self.assertEqual(self.post(root+'/grade',dict(request_key='quick-first',mode='missing')).json['job']['id'],r.json['job']['id'])
        p=self.a.get(root).json
        self.assertEqual(len(seen),1)
        self.assertEqual(p['projection']['execution_state'],'succeeded')
        self.assertIsNone(p['standard_request'])
        self.assertEqual(p['binding']['standard']['definition']['source_metadata']['source_version'],'practice-translation-quick-v1')
        self.assertIn('未人工',p['binding']['standard']['review_note'])
        self.assertIsNone(p['projection']['teacher_final_score_cents'])
        self.assertIn(prompt,json.loads(seen[0].split('数据：',1)[1])['standard']['policy']['requirements'])
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM grading_jobs WHERE stage='practice_standard'").fetchone()[0],0)

    def test_reuse_changes_hash_keeps_history_and_does_not_reuse_score(self):
        root,p=self.ready()
        with patch('settings._open',side_effect=mock_open) as provider:
            self.post(root+'/grade',dict(request_key='first'));self.app.extensions['grading_jobs'].drain()
            p=self.a.get(root).json;old_hash=p['projection']['input_hash'];standard=p['binding']['standard']
            changed=self.post(root+'/text',dict(transcript='He likes books.',verified=True,revision=p['revision'])).json
            self.assertIsNone(changed['projection']['suggested_score_cents'])
            self.post(root+'/grade',dict(request_key='second',mode='regrade_unconfirmed'));self.app.extensions['grading_jobs'].drain()
            changed=self.a.get(root).json
            self.assertEqual(len(changed['history']),2)
            self.assertNotEqual(changed['projection']['input_hash'],old_hash)
            self.assertEqual(changed['binding']['standard'],standard)
            other=self.post(root+'/reuse',dict(request_key='other-answer',revision=changed['revision'])).json
            self.assertEqual(other['history'],[])
            self.assertIsNone(other['projection']['suggested_score_cents'])
            self.assertEqual(other['binding']['standard'],standard)
            self.assertEqual(provider.call_count,2)

    def assert_no_retry(self,failure,expected):
        root,p=self.ready()
        def broken(*a,**kw):
            if failure:raise failure
            import io
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content='{}'))])).encode())
        with patch('settings._open',side_effect=broken) as provider:
            self.post(root+'/grade',dict(request_key='fault-'+expected));self.app.extensions['grading_jobs'].drain()
            p=self.a.get(root).json
            self.assertEqual(p['projection']['execution_state'],expected)
            self.post(root+'/grade',dict(request_key='do-not-repeat-'+expected));self.app.extensions['grading_jobs'].drain()
            self.assertEqual(provider.call_count,1)
            self.assertIsNone(p['projection']['suggested_score_cents'])

    def test_unknown_does_not_automatically_retry(self):self.assert_no_retry(TimeoutError(),'unknown')
    def test_invalid_output_does_not_automatically_retry(self):self.assert_no_retry(None,'failed')

    def test_conflict_custom_budget_and_permission_fail_before_provider(self):
        root,p=self.ready()
        with patch('settings._open',side_effect=AssertionError('No paid request')) as provider:
            self.assertEqual(self.post(root+'/prompt',dict(teacher_prompt='总分99分',revision=p['revision'])).status_code,400)
            p=self.post(root+'/prompt',dict(teacher_prompt='语义4分，语法2分。',revision=p['revision'])).json
            self.assertEqual(self.post(root+'/grade',dict(request_key='bad-budget')).status_code,409)
            p=self.post(root+'/prompt',dict(teacher_prompt='Deduct 1 point for each grammar mistake.',revision=p['revision'])).json
            self.assertEqual(self.post(root+'/grade',dict(request_key='bad-english-budget')).status_code,409)
            self.assertEqual(self.post(root+'/grade',dict(request_key='forged'),self.b).status_code,404)
            provider.assert_not_called()

    def test_confirmed_result_is_never_overwritten_or_standard_published(self):
        root,p=self.ready()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            conn.execute('UPDATE reviews SET confirmed=1,score_override=3.5 WHERE submission_id=?',(p['submission_id'],))
        with patch('settings._open',side_effect=AssertionError('Must not grade confirmed')) as provider:
            r=self.post(root+'/grade',dict(request_key='confirmed'))
            self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain()
            provider.assert_not_called()
        p=self.a.get(root).json
        self.assertIsNone(p['binding']['standard'])
        self.assertEqual(p['history'],[])
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            self.assertEqual(conn.execute('SELECT confirmed,score_override FROM reviews WHERE submission_id=?',(p['submission_id'],)).fetchone(),(1,3.5))
