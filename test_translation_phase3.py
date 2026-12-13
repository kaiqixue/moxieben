"""Offline checks with synthetic answers and isolated teacher sessions."""
import json
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy

import practice_direct as direct
import scoring_snapshot
import scoring_standards as standards
import test_translation_security as security
import translation_grading as grading
from scripts.eval_grading_baseline import phase3_replay

Q = dict(kind='sentence', scoring_mode='translation', source_text='她昨天回家了。',
         answer='She went home yesterday.', points=5, variants=[])
ANSWER = 'Yesterday she returned home.'


class Phase3Tests(unittest.TestCase):
    def setUp(self):
        self.direct = direct.definition(Q)
        self.standard = dict(self.direct, source_metadata={})

    def test_shared_sentence_and_overlapping_points(self):
        self.assertEqual(standards.audit_translation_rubric(self.direct), dict(errors=[], warnings=[]))
        items = self.standard['policy']['criteria']
        main = items[0]
        total = main['max_points_cents']
        main.update(max_points_cents=100, allowed_levels=dict(full=100, none=0),
                    source_span=dict(start=0, end=5, text='她昨天回家'))
        items.append(dict(main, id='second', max_points_cents=total-100,
                          allowed_levels=dict(full=total-100, none=0),
                          source_span=dict(start=1, end=5, text='昨天回家')))
        audit = standards.audit_translation_rubric(self.standard)
        self.assertFalse(audit['errors'])
        self.assertIn('second', audit['warnings'][0])
        standards.validate_for_publish(self.standard)

    def test_publication_blocks_invalid_inputs(self):
        for change in [dict(source_span=None), dict(source_span=dict(start=0,end=99,text=Q['source_text'])),
                       dict(source_span=dict(start=0,end=1,text='他')), dict(description='待补充'),
                       dict(description='  '), dict(max_points_cents=1),
                       dict(allowed_levels=dict(full=235,partial=235,none=0))]:
            d = deepcopy(self.standard)
            d['policy']['criteria'][0].update(change)
            with self.subTest(change=change):
                self.assertTrue(standards.audit_translation_rubric(d)['errors'])
                with self.assertRaises(ValueError):
                    standards.validate_for_publish(d)
        self.standard['policy']['criteria'][0].pop('source_span')
        standards.validate(self.standard)  # Historical read path.

    def test_both_prompts_and_snapshots(self):
        for d in (self.standard, self.direct):
            def snapshot(refs):
                return scoring_snapshot.build(dict(Q,variants=json.dumps(refs)),dict(transcript=ANSWER),
                    dict(definition=d, scoring_standard_id='local', version=1), {},
                    prompt_version=grading.V2_PROMPT_VERSION)
            old, new = snapshot([]), snapshot(['She came home yesterday.'])
            self.assertNotEqual(scoring_snapshot.fingerprint(old), scoring_snapshot.fingerprint(new))
            self.assertNotEqual(old['prompt_hash'], new['prompt_hash'])
            q = new['question']
            prompt = grading.prompt_v2(q,d,ANSWER)
            if d is self.direct:
                self.assertEqual(prompt, direct.prompt(q,d,ANSWER))
            for token in ['主被动','同义词','语序','非谓语','equivalent','style_preference','同一根因']:
                self.assertIn(token,prompt)
            self.assertEqual(json.loads(prompt.rsplit('数据：',1)[1])['acceptable_references'],q['variants'])

    def test_direct_conflicting_reasons(self):
        raw = dict(scores=dict(semantic=100, grammar=100, expression=100), score_unit='percent',
                   reasons=dict(semantic='equivalent'),core_reversal=False,unreadable=False)
        self.assertEqual(direct.score(raw,self.direct,ANSWER)['suggested_score'],5)
        raw['scores']['semantic']=80
        for basis in ('style_preference','equivalent','grammar_only'):
            raw['reasons']['semantic']=basis
            with self.assertRaises(ValueError):
                grading.score_v2_response(raw,self.direct,ANSWER,Q['source_text'])
        raw['reasons']=dict(semantic='[root=a] 时间漏译',grammar='[root=a] 时间漏译')
        raw['scores']['grammar']=60
        with self.assertRaisesRegex(ValueError,'duplicate_deduction_root'):
            direct.score(raw,self.direct,ANSWER)
        raw['reasons']['grammar']='[root=b] 独立语法错误'
        self.assertTrue(direct.score(raw,self.direct,'She go home.')['can_adopt'])

    def test_v2_equivalence_and_duplicate_root(self):
        rows = [dict(unit_id=c['id'],verdict='correct',level='full',root_cause_id=None,
                     evidence=dict(quote=ANSWER,start=0,end=len(ANSWER)),explanation='equivalent')
                for c in self.standard['policy']['criteria']]
        raw = dict(semantic_units=rows,language_errors=[],acceptable_variants=[],
                   overall_feedback='合理改写',uncertainty=[],needs_teacher_review=False)
        def score():
            return grading.score_v2_response(raw,self.standard,ANSWER,Q['source_text'])
        self.assertEqual(score()['suggested_score'],5)
        rows[0].update(verdict='incorrect',level='none',root_cause_id='same')
        for basis in ('style_preference','equivalent'):
            rows[0]['explanation']=basis
            with self.assertRaisesRegex(ValueError,'等价表达'):
                score()
        rows[0]['explanation']='错译'
        rows[1].update(verdict='incorrect',level='none',root_cause_id='same',explanation='同一问题')
        raw['language_errors']=[dict(error_id='e',root_cause_id='same',error_type='mistranslation',
            severity='major',student_quote=ANSWER,start=0,end=len(ANSWER),source_quote='昨天',
            source_start=1,source_end=3,explanation='错译',suggestion='',related_semantic_unit=rows[0]['unit_id'])]
        result=score()
        self.assertIn('duplicate_deduction_root',result['risk_flags'])
        self.assertIsNone(result['suggested_score'])
        rows[1].update(verdict='correct',level='full',root_cause_id=None)
        self.assertTrue(score()['can_adopt'])
        raw['language_errors'][0]['error_type']='grammar'
        with self.assertRaisesRegex(ValueError,'独立语法'):
            score()
        rows[0].update(verdict='correct',level='full',root_cause_id=None)
        grammar=next(r for r in rows if r['unit_id']=='grammar')
        grammar.update(verdict='incorrect',level='none',root_cause_id='same',explanation='独立语法')
        raw['language_errors'][0].update(related_semantic_unit='grammar',error_type='mistranslation')
        with self.assertRaisesRegex(ValueError,'漏译或错译'):
            score()

    def test_offline_replay(self):
        group=phase3_replay()['synthetic_demo / translation / text']
        self.assertEqual(group['metrics']['auto_count'],4)
        self.assertEqual(set(group['receipts']),set(group['cases']))
        self.assertIn('自动 5.0',group['cases']['t3'])


class ReferenceTests(unittest.TestCase):
    fixture=security.TranslationSecurityTests
    setUp=fixture.setUp
    register=fixture.register
    token=fixture.token
    post=fixture.post
    resources=fixture.resources

    def test_owner_only_stale_regrade_and_final(self):
        qid,sid=self.own['qid'],self.own['sid']
        path=f'/api/questions/{qid}/translation-references'
        sub=f'/api/submissions/{sid}'
        confirm=f'{sub}/reviews/{qid}/translation-confirm'
        def current():
            return self.a.get(sub+'/translation').json['questions'][0]
        def run(key):
            self.assertEqual(self.post(self.a,sub+'/translation-jobs',dict(request_key=key)).status_code,202)
            self.runner.drain()
        ref=dict(reference='She returns home.')
        self.assertEqual(self.post(self.b,path,ref).status_code,404)
        self.assertEqual(self.post(self.a,path,dict(reference=' ')).status_code,400)
        self.assertEqual(current()['acceptable_references'],[])
        for _ in range(2):
            self.assertEqual(self.post(self.a,path,ref).json['acceptable_references'],[ref['reference']])
        self.assertTrue(current()['ai_result']['stale'])
        self.assertFalse(current()['ai_result']['can_adopt'])
        adopt=dict(action='adopt',ai_run_id=self.own['run_id'],expected_revision=self.own['revision'],request_key='old')
        self.assertEqual(self.post(self.a,confirm,adopt).status_code,409)
        run('new')
        self.assertIn(ref['reference'],self.model.call_args.args[0])
        fresh=current()['ai_result']
        self.assertFalse(fresh['stale'])
        self.assertNotEqual(fresh['id'],self.own['run_id'])
        other=self.b.get("/api/submissions/"+str(self.foreign['sid'])+"/translation").json['questions'][0]
        self.assertEqual(other['acceptable_references'],[])
        self.assertFalse(other['ai_result']['stale'])
        adopt.update(ai_run_id=fresh['id'],request_key='accept')
        self.assertEqual(self.post(self.a,confirm,adopt).status_code,200)
        self.assertEqual(current()['acceptable_references'],[ref['reference']])
        self.assertEqual(self.post(self.a,path,dict(reference='She comes home.')).status_code,200)
        run('after')
        self.assertEqual(self.model.call_count,1)
        self.assertEqual(current()['final_score'],2.5)

    def test_total_only_is_not_a_reference(self):
        sid,qid=self.own['sid'],self.own['qid']
        with closing(sqlite3.connect(self.path)) as conn,conn:
            conn.execute('UPDATE reviews SET confirmed=1,score_override=3 WHERE submission_id=? AND question_id=?',(sid,qid))
        sub=f'/api/submissions/{sid}'
        self.assertEqual(self.post(self.a,sub+'/translation-jobs',dict(request_key='again',scope='regrade_unconfirmed')).status_code,202)
        self.runner.drain()
        dto=self.a.get(sub+'/translation').json['questions'][0]
        self.assertEqual(dto['final_score'],3)
        self.assertEqual(dto['acceptable_references'],[])
        self.model.assert_not_called()
