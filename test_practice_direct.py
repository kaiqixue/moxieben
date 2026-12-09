import io,json,unittest
from unittest.mock import patch
from copy import deepcopy
import test_practice_workspace as base

FULL='Dear Sam, I joined a school fair. I enjoyed helping others. Best, Alex'
class DirectWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp;post=base.PracticeTests.post
    def test_translation_pending_preserves_other_dimensions_without_repeat(self):
        import settings
        import practice_direct as direct
        original_definition=direct.definition
        def frozen_v4(q,requirements):
            # Explicitly exercise a previously frozen v4 standard, not today's defaults.
            d=original_definition(q,requirements)
            d['source_metadata']['source_version']=direct.TRANSLATION_ERRORS_VERSION
            d['dimensions']=dict(semantic=300,grammar=100,completeness=0,expression=100)
            d['score_bands']={k:[dict(id='legacy_range',min_score_cents=0,max_score_cents=n,description='旧版冻结预算')] for k,n in d['dimensions'].items()}
            for c in d['policy']['criteria']:
                c['max_points_cents']=d['dimensions'][c['dimension']]
                c['allowed_levels']=dict(full=c['max_points_cents'],none=0)
            return d
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        p=self.post('/api/practice',dict(request_key='pending-v4',kind='translation',points=5,source_text='他决定走路去学校。')).json
        root='/api/practice/'+str(p['id'])
        p=self.post(root+'/text',dict(transcript='He decided to works and go to schools.',verified=True,revision=p['revision'])).json
        raw=dict(judgments=dict(semantic='full',grammar='issue',expression='issue'),errors=[
            dict(category='grammar',student_quote='invented',source_quote='',correction='work',severity='minor',explanation='合成无效引文'),
            dict(category='expression',student_quote='to schools',source_quote='',correction='to school',severity='minor',explanation='合成独立表达错误')],feedback='合成反馈',priority_action='查看语法')
        body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode()
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(body)) as model:
            with patch('practice_direct.definition',side_effect=frozen_v4):
                self.assertEqual(self.post(root+'/grade',dict(request_key='pending-grade',standard_mode='direct')).status_code,202)
            self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
            self.assertIsNone(p['projection']['suggested_score_cents']);self.assertIsNone(p['projection']['teacher_final_score_cents'])
            result=p['native']['ai_result'];self.assertEqual((result['semantic_score'],result['grammar_score'],result['expression_score']),(3,None,.75))
            self.assertTrue(result['partial_result']);self.assertIn('grammar',result['pending_dimensions'])
            self.a.get(root);self.assertEqual(model.call_count,1)
    def test_two_native_engines_one_call_no_reference_no_rule_preparation(self):
        import settings
        from test_essay_bands import TEXT,reply
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        for kind,text,question,total in [('essay',TEXT,'Write an email about a school activity and explain why you liked it.',25),('translation','Despite the cold weather, he chose to go to school on foot.','尽管天气很冷，他还是决定步行去学校。',5)]:
            p=self.post('/api/practice',dict(request_key=kind,kind=kind,points=total,requirements=question if kind=='essay' else '',source_text=question if kind=='translation' else '')).json
            self.assertIn('id',p,p);root='/api/practice/'+str(p['id'])
            p=self.post(root+'/text',dict(transcript=text,verified=True,revision=p['revision'])).json
            scores=dict(content=10,language=10,organization=5) if kind=='essay' else dict(semantic=3,completeness=0,grammar=1,expression=1)
            raw=dict(scores=scores,reasons={d:'本维度表现清楚，独立评价。' for d in scores},feedback='任务完成，表达清楚。',priority_action='保留准确表达。',comments=[dict(quote='invented',suggestion='discard')])
            if kind=='essay':
                raw=reply()
            else:raw=dict(score_unit='percent',scores=dict(semantic=100,grammar=100,expression=100),core_reversal=False,unreadable=False,feedback='任务完成，表达清楚。',priority_action='保留准确表达。')
            body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode()
            with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(body)) as model:
                r=self.post(root+'/grade',dict(request_key='grade-'+kind,standard_mode='direct'));self.assertEqual(r.status_code,202,r.json)
                self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json;self.a.get(root)
                self.assertEqual(model.call_count,1);self.assertEqual(p['projection']['suggested_score_cents'],total*100,p.get('validation_failure'));self.assertIsNone(p['projection']['teacher_final_score_cents']);self.assertIsNone(p['standard_request'])
                self.assertEqual(p['native']['ai_result']['errors'],[])
            self.assertEqual(self.post(root+'/grade',dict(request_key='foreign'),self.b).status_code,404)
            if kind=='essay':
                import sqlite3
                from contextlib import closing
                from pathlib import Path
                with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
                    conn.execute('UPDATE reviews SET confirmed=1,score_override=24 WHERE submission_id=?',(p['submission_id'],))
                with patch('settings._open') as model:
                    self.post(root+'/grade',dict(request_key='protect-final',standard_mode='direct'));self.app.extensions['grading_jobs'].drain();model.assert_not_called()
                with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
                    self.assertEqual(conn.execute('SELECT score_override FROM reviews WHERE submission_id=?',(p['submission_id'],)).fetchone()[0],24)

    def test_numeric_contract_optional_details_and_uncertainty(self):
        import practice_direct as direct
        from test_mox_accept_wt import question
        q=question();d=direct.definition(q,'');good=dict(scores=dict(content=8,language=9,organization=4),feedback='建议补足原因。',priority_action='说明喜欢活动的具体原因。')
        # This test deliberately exercises stored v1 numeric responses; new
        # content-basis failures and numeric bounds have their own regression.
        d['source_metadata']['source_version']=direct.VERSION
        for details in ({'comments':None},{'comments':{}},{'coverage':[{'invalid':1}]},{'comments':[dict(quote='bad',explanation='bad',suggestion='bad')]}):
            r=direct.score(dict(good,**details),d,FULL);self.assertEqual(r['score'],21)
        nested=dict(components={k:dict(score=n,reason='本维度说明。') for k,n in good['scores'].items()})
        self.assertEqual(direct.score(nested,d,FULL)['score'],21)
        for scores in (dict(content=-1,language=9,organization=4),dict(content=11,language=9,organization=4),dict(content=True,language=9,organization=4),dict(content=8.001,language=9,organization=4)):
            with self.assertRaises(ValueError):direct.score(dict(good,scores=scores),d,FULL)
        with self.assertRaises(ValueError):direct.score(dict(good,total_score=20),d,FULL)
        with self.assertRaises(ValueError):direct.score(good,d,'')
        self.assertIsNone(direct.score(dict(status='uncertain',reason='答案指向无法确定'),d,FULL)['score'])
        # No invented score when the model only gives prose or old rubric judgments.
        with self.assertRaises(ValueError):direct.score(dict(feedback='需要补充原因'),d,FULL)
        with self.assertRaises(ValueError):direct.score(dict(components={'content':{'band_id':'complete'}}),d,FULL)

    def test_legacy_receipts_are_not_falsely_promoted_to_new_protocol(self):
        import practice_direct as direct
        from test_live_receipt_replay import CASES,parse
        from test_linked_receipts import CASES as newer
        for c,expected in zip([*CASES,*newer],[None,None,2500,500,375,500,None,None,2500,500,400,500]):
            if expected is None:
                with self.assertRaises(ValueError):parse(c)
            else:
                r=parse(c);self.assertEqual(r.get('suggested_score_cents',round(r.get('score',0)*100)),expected)
            i=c['input'];q=dict(i['question'],writing_config=i['writing_config']);d=direct.definition(q,'')
            # Old band/semantic observations are not a new direct-score response.
            # New defaults may reject an old response at different required fields;
            # the invariant is rejection, while parse(c) above checks old-version replay.
            with self.assertRaises(ValueError):direct.score(c['raw_response'],d,i['student_answer'])

    def test_teacher_requirements_and_budgets_enter_prompt_and_empty_inputs_do_not_call(self):
        import practice_direct as direct
        from test_mox_accept_wt import question
        q=question();d=direct.definition(q,'内容12分，语言8分，组织5分；允许合理改写。')
        self.assertEqual(d['dimensions'],dict(content=1200,language=800,organization=500));self.assertIn('允许合理改写',direct.prompt(q,d,FULL))
        with self.assertRaises(ValueError):direct.definition(q,'内容12分')
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('settings._open') as model:
            self.assertEqual(self.post('/api/practice',dict(request_key='empty',kind='essay',points=25)).status_code,400)
            p=self.post('/api/practice',dict(request_key='empty-text',kind='essay',points=25,requirements='Write an email.')).json
            self.assertEqual(self.post('/api/practice/'+str(p['id'])+'/grade',dict(request_key='no-answer')).status_code,409);model.assert_not_called()

if __name__=='__main__':unittest.main()
