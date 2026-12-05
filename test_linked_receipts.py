import json,unittest
from pathlib import Path
from copy import deepcopy
import essay_trial as essay,translation_grading as tr
from test_live_receipt_replay import parse
from test_mox_accept_wt import question,receipt,FULL,MISSING,BAD

CASES=json.loads((Path(__file__).parent/'tests/fixtures/live_cb71d84_six_receipts.json').read_text(encoding='utf-8'))

class LinkedReceiptTests(unittest.TestCase):
    def test_actual_shared_root_primary_evidence_without_duplicate_error_array(self):
        original=deepcopy(CASES);result=parse(CASES[4])
        self.assertEqual(result['suggested_score_cents'],400)
        rows={r['criterion_id']:r for r in result['criteria_results']}
        self.assertEqual([rows['s'+str(n)]['awarded_points_cents'] for n in range(1,6)],[100,0,200,50,50])
        self.assertTrue(result['program_adjustments']);self.assertTrue(result['derived_unit_errors'])
        self.assertEqual(sum(e['deduction'] for e in result['errors']),1)
        self.assertEqual(original,CASES)
        for n in (3,5):self.assertEqual(parse(CASES[n])['suggested_score_cents'],500)
        c=deepcopy(CASES[4]);c['raw_response']['semantic_units'][-1].update(verdict='correct',level='full',root_cause_id=None)
        self.assertEqual(parse(c)['suggested_score_cents'],400)

    def test_unrelated_or_unverifiable_roots_do_not_gain_marks(self):
        for change in ('root','unknown','ambiguous','teacher','source'):
            c=deepcopy(CASES[4]);raw=c['raw_response'];d=c['input']['scoring_standard']
            if change=='root':raw['semantic_units'][-1]['root_cause_id']='independent'
            if change=='unknown':raw['semantic_units'][1].update(verdict='unknown',level='unknown',evidence=None)
            if change=='ambiguous':c['input']['student_answer']+=' '+c['input']['student_answer']
            if change=='teacher':d['source_metadata']['source_version']='teacher-custom'
            if change=='source':d['policy']['criteria'][1].pop('source_span')
            try:result=parse(c)
            except ValueError:continue
            self.assertIsNone(result['suggested_score_cents'],change)

    def test_compound_task_is_split_only_at_explicit_instruction_boundaries(self):
        text=CASES[0]['input']['question']['context'];parts=essay.task_points(text)
        self.assertEqual(len(parts),2);self.assertEqual(parts[1],'explaining why you like it.')
        self.assertTrue(all(p in text for p in parts))
        self.assertEqual(len(essay.task_points('Write about reading and writing.')),1)
        self.assertEqual(len(essay.task_points('Describe a club and explain why it matters.')),2)
        self.assertEqual(len(essay.task_points('Write an email and you may explain why.')),1)
        self.assertEqual(len(essay.task_points('You may describe a club and explain why you like it.')),1)
        for case in CASES[:3]:
            i=case['input'];q=dict(i['question'],writing_config=i['writing_config'],scoring_standard=dict(definition=i['scoring_standard']))
            # Frozen old compound IDs remain unchanged; only new automatic extraction splits.
            self.assertEqual(essay.requirement_roles(q,i['scoring_standard']).keys(),{p['requirement_id'] for p in i['writing_config']['key_points']})

    def test_specificity_and_valid_pronoun_are_not_proven_grammar_errors(self):
        c=CASES[1];q=dict(c['input']['question'],writing_config=c['input']['writing_config'],scoring_standard=dict(definition=c['input']['scoring_standard']))
        for claim in c['raw_response']['components']['language']['deductions']:
            raw=deepcopy(c['raw_response']);raw['components']['language']['deductions']=[claim]
            with self.subTest(claim=claim['error_category']),self.assertRaisesRegex(ValueError,'language_change_not_proven_error'):
                essay.score(raw,q,c['input']['student_answer'])
        # Genuine independent subject/verb error still works; omissions affect only content.
        self.assertEqual(essay.score(receipt(BAD,True,True),question(),BAD)['score'],19)

    def test_structure_penalty_requires_structure_change_not_more_content(self):
        for correction in (None,'I liked it because it was useful.'):
            raw=receipt(FULL);claim=dict(root_cause_id='weak_reason',kind='structure',requirement_id=None,quote='I liked it because we helped others.')
            if correction is not None:claim['correction']=correction
            raw['components']['organization'].update(band_id='strong',deductions=[claim])
            with self.assertRaisesRegex(ValueError,'organization_change_not_proven'):essay.score(raw,question(),FULL)
        text=FULL.replace('Best, Alex','Alex Best,');raw=receipt(text)
        raw['components']['organization'].update(band_id='strong',deductions=[dict(root_cause_id='closing_order',kind='structure',requirement_id=None,quote='Alex Best,',correction='Best, Alex')])
        self.assertEqual(essay.score(raw,question(),text)['score'],24)

    def test_latest_essays_keep_honest_review_and_complete_score(self):
        original=deepcopy(CASES)
        for c in CASES[:2]:
            with self.assertRaises(ValueError):parse(c)
        self.assertEqual(parse(CASES[2])['score'],25);self.assertEqual(original,CASES)

import test_live_receipt_replay as replay_module
class NewReplayWorkflowTests(replay_module.ReplayWorkflowTests):
    cases=CASES;expected=(None,None,2500,500,400,500)
    failures=('language_change_not_proven_error','language_change_not_proven_error')

class CompoundRouteTests(unittest.TestCase):
    from test_practice_workspace import PracticeTests as _base
    setUp=_base.setUp;post=_base.post
    def test_new_default_split_omission_only_content_and_explicit_teacher_points(self):
        import io,settings
        from unittest.mock import patch
        task='Write an email about a school activity and explain why you enjoyed it.'
        for n,text,missing,grammar,total in [(1,FULL,False,False,25),(2,MISSING,True,False,21),(3,BAD,True,True,19)]:
            p=self.post('/api/practice',dict(request_key='compound-'+str(n),kind='essay',points=25,requirements=task)).json
            self.assertEqual([x['requirement_id'] for x in json.loads(p['question']['writing_config'])['key_points']],['p1','p2'])
            root='/api/practice/'+str(p['id']);p=self.post(root+'/text',dict(transcript=text,verified=True,revision=p['revision'])).json
            raw=receipt(text,missing,grammar)
            response=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode()
            with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,base_url='https://mock.invalid',model='mock',api_key='mock-only')),patch('settings._open',return_value=io.BytesIO(response)) as model:
                self.assertEqual(self.post(root+'/grade',dict(request_key='grade-'+str(n))).status_code,202);self.app.extensions['grading_jobs'].drain()
                p=self.a.get(root).json;self.a.get(root)
                self.assertEqual(model.call_count,1);self.assertEqual(p['projection']['suggested_score_cents'],total*100,p.get('validation_failure'));self.assertIsNone(p['projection']['teacher_final_score_cents'])
                self.assertEqual(p['projection']['component_scores_cents']['organization'],500)
        # Explicit teacher point wording is not rewritten by the automatic splitter.
        p=self.post('/api/practice',dict(request_key='teacher-points',kind='essay',points=25,requirements=task,key_points=['[required] '+task])).json
        self.assertEqual(len(json.loads(p['question']['writing_config'])['key_points']),1)

if __name__=='__main__':unittest.main()
