import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import essay_bands
import practice_direct
import scoring_snapshot
import settings
import test_practice_workspace as practice
import writing_grading as grading
import test_essay_bands as fixture
import test_writing_security as security
import test_writing_workflow as workflow
from scripts import eval_grading_baseline as evaluation


PAPER = dict(band_id='b2', score=18.5, text='A private sample about a book fair.', reason='有细节，衔接一般')


class Calibration(unittest.TestCase):
    def test_config(self):
        for n in range(1, 4):
            cfg = dict(anchor_papers=[PAPER]*n)
            self.assertEqual(grading.config(cfg, 'essay', 25)['anchor_papers'], cfg['anchor_papers'])
        for papers in ([], [PAPER]*4, {}, [None], *([dict(PAPER, **bad)] for bad in (
                dict(score=26), dict(score=-1), dict(score=True), dict(score=7.25),
                dict(text=' '), dict(text='a'*4001), dict(reason=''), dict(band_id=''),
                dict(owner_id=2), dict(score=float('nan'))))):
            with self.subTest(papers=str(papers)[:80]), self.assertRaises(ValueError):
                grading.config(dict(anchor_papers=papers), 'essay', 25)
        with self.assertRaises(ValueError):
            grading.config(dict(anchor_papers=[PAPER]), 'summary', 25)

    def test_frozen_prompt_and_hash(self):
        q = fixture.question()
        d = practice_direct.definition(q)
        standard = dict(scoring_standard_id='test', version=1, definition=d)
        def snapshot():
            return scoring_snapshot.build(q, dict(transcript=fixture.TEXT), standard, {},
                                          prompt_version=grading.V2_PROMPT_VERSION)
        old = snapshot()
        self.assertNotIn('anchor_papers', old['rendered_prompt'])
        q['writing_config'] = dict(anchor_papers=[dict(PAPER)])
        first = snapshot()
        prompt = essay_bands.prompt(q, d, fixture.TEXT)
        self.assertEqual(first['rendered_prompt'], prompt)
        self.assertIn('不得要求学生模仿', prompt)
        self.assertEqual(json.loads(prompt.rsplit('\n数据：', 1)[1])['anchor_papers'], [PAPER])
        q['writing_config']['anchor_papers'][0]['reason'] = '理由已变'
        second = snapshot()
        self.assertEqual(first['writing_config']['anchor_papers'], [PAPER])
        self.assertEqual(len({scoring_snapshot.fingerprint(x) for x in (old, first, second)}), 3)
        self.assertNotEqual(first['prompt_hash'], second['prompt_hash'])

    def test_image_checks_never_refund_points(self):
        d = practice_direct.definition(fixture.question())
        v = fixture.reply()
        self.assertEqual(essay_bands.score(v,d,fixture.TEXT)['image_check_points'], [])
        v['components']['language'].update(score=8, band_id='b2', issues=[
            dict(kind='grammar', quote='W� was', correction='We were', explanation='主谓一致')])
        text = 'W� was ' + 'word '*50
        result = essay_bands.score(v,d,text)
        self.assertEqual(result['score'], 13)
        self.assertEqual(result['total_adjustment_cents'], -200)
        checks = result['image_check_points']
        self.assertEqual({p['rule'] for p in checks}, {'grammar','word_count','severe_short'})
        self.assertTrue(all(p['quote'] in text and p['reason'] and p['dimension'] for p in checks))
        for status in ('uncertain','unreadable'):
            pending = essay_bands.score(dict(v,status=status),d,text)
            self.assertIsNone(pending['score'])
            self.assertIn(status, [p['rule'] for p in pending['image_check_points']])

    def test_phase4_report(self):
        with tempfile.TemporaryDirectory(dir=evaluation.ROOT) as folder:
            out = Path(folder)
            subprocess.run([sys.executable, evaluation.__file__, '--phase4', '--out', folder], check=True)
            data = json.loads((out/'phase4-candidate.json').read_text(encoding='utf8'))
            html = (out/'phase4-compare/report.html').read_text(encoding='utf8')
            for term in ('synthetic_demo','无标杆卷','有标杆卷','高分平均偏差','原图核对提示数'):
                self.assertIn(term, html)
            for mode in ('without_anchors','with_anchors'):
                stats = data[mode]['metrics']
                self.assertEqual([stats[k+'_count'] for k in ('high','mid','low')], [1,1,1])
                self.assertEqual(stats['repeat_range'], .5)
                self.assertEqual(stats['image_check_points'], 4)
            self.assertAlmostEqual(data['without_anchors']['metrics']['severe_rate'], 1/3)
            self.assertEqual(data['with_anchors']['metrics']['mae'], (1+2+1)/3)


class PracticeTests(unittest.TestCase):
    setUp = practice.PracticeTests.setUp
    post = practice.PracticeTests.post

    def test_private_saved_attempt(self):
        self.app.config['PRACTICE_DIRECT_ENABLED'] = True
        body = dict(request_key='private',kind='essay',points=25,requirements=fixture.QUESTION,
                    anchor_papers=[PAPER])
        p = self.post('/api/practice',body).json
        root = '/api/practice/'+str(p['id'])
        self.post(root+'/text',dict(transcript='word '*110,verified=True,revision=p['revision']))
        raw = json.dumps(dict(choices=[dict(message=dict(content=json.dumps(fixture.reply())))]))
        model = dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')
        with patch('settings.read_ai_review',return_value=model), patch('settings._open',return_value=io.BytesIO(raw.encode())):
            self.assertEqual(self.post(root+'/grade',dict(request_key='first')).status_code,202)
            self.app.extensions['grading_jobs'].drain()
            saved = self.a.get(root).json
        attempt = saved['history'][0]
        snapshot = attempt['input_snapshot']
        self.assertEqual(attempt['input_hash'],scoring_snapshot.fingerprint(snapshot))
        self.assertIn(PAPER['text'],snapshot['rendered_prompt'])
        self.assertEqual(saved['native']['ai_result']['image_check_points'][0]['rule'],'word_count')
        self.assertEqual(saved['projection']['suggested_score_cents'],2400)
        self.assertEqual(self.b.get(root).status_code,404)


class OwnerTests(unittest.TestCase):
    setUp = security.WritingSecurityTests.setUp
    token = security.WritingSecurityTests.token
    register = security.WritingSecurityTests.register
    post = security.WritingSecurityTests.post

    def test_foreign_read_and_update(self):
        q = dict(fixture.question(), number=1, writing_config=dict(anchor_papers=[PAPER]))
        bad = dict(q, points=10)
        self.assertEqual(self.post(self.a,'/api/tasks',dict(name='bad',questions=[bad])).status_code,400)
        task = self.post(self.a,'/api/tasks',dict(name='private',questions=[q])).json
        sid = self.post(self.a,f"/api/tasks/{task['id']}/submissions",dict(student_code='A')).json['id']
        url = f'/api/submissions/{sid}'
        item = self.a.get(url+'/writing').json['questions'][0]
        self.assertEqual(item['writing_config']['anchor_papers'], [PAPER])
        self.assertEqual(self.b.get(url+'/writing').status_code,404)
        route = url+f"/reviews/{item['question_id']}/writing-anchors"
        body = dict(expected_revision=item['question_revision'], anchor_papers=[])
        self.assertEqual(self.post(self.b,route,body).status_code,404)
        self.assertEqual(self.post(self.a,route,body).status_code,200)
        self.assertEqual(self.post(self.a,route,body).status_code,409)


class FinalTests(unittest.TestCase):
    base = workflow.WritingWorkflowTests
    setUpClass = base.__dict__['setUpClass']
    setUp, post, submission, image = base.setUp, base.post, base.submission, base.image

    def test_stale_suggestion_preserves_confirmed_score(self):
        _,_,route,q = self.base.setup_writing(self)
        with patch('settings.read_ai_review',return_value=dict(base_url='mock',model='mock',api_key='test')), \
                patch('settings._chat',return_value=json.dumps(self.base.result(self))):
            q = self.post(route+'/writing-grade',dict(expected_revision=q['revision'])).json['writing']['questions'][0]
        self.assertEqual(q['ai_state'],'completed')
        saved = self.post(route+'/writing-confirm',dict(expected_revision=q['revision'],action='manual',
                          score=.8,reason='教师已核对')).json
        q = saved['writing']['questions'][0]
        changed = self.post(route+'/writing-anchors',dict(expected_revision=q['question_revision'],
                            anchor_papers=[dict(PAPER,score=.5)])).json
        q = changed['writing']['questions'][0]
        self.assertEqual(q['ai_state'],'stale')
        self.assertTrue(q['confirmed'])
        self.assertEqual(changed['submission']['score'],.8)
        self.assertEqual(self.post(route+'/writing-grade',dict(expected_revision=q['revision'])).status_code,409)
