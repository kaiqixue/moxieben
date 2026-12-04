"""Question-bound translation standards through the existing queue; Mock only."""
import json,unittest
import sqlite3
from contextlib import closing
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch
import practice_prompt
import translation_grading as tr
import test_practice_batch as batch
from scripts.practice_server import prompt_mock_open

class QuestionRubricWorkflowTests(unittest.TestCase):
    setUp=batch.BatchWorkflowTests.setUp
    post=batch.BatchWorkflowTests.post
    put=batch.BatchWorkflowTests.put
    draft=batch.BatchWorkflowTests.draft
    def run_batch(self):
        url,d=self.draft();body=dict(revision=d['revision'],request_key='question-five',row_ids=[r['row_id'] for r in d['rows']])
        with patch('settings._open',side_effect=prompt_mock_open) as model:
            r=self.post(url+'/grade',body);self.assertEqual(r.status_code,202,r.json)
            self.app.extensions['grading_jobs'].drain()
        return url,self.a.get(url).json,body,model.call_count
    def test_default_five_units_prepare_question_standards_then_score_once_each(self):
        url,d,body,count=self.run_batch();self.assertEqual(count,10)
        self.assertEqual((d['job']['completed'],d['job']['total']),(5,5))
        for r in d['results']:
            p=self.a.get('/api/practice/'+str(r['practice_id'])).json
            self.assertEqual(p['projection']['suggested_score_cents'],500)
            definition=p['binding']['standard']['definition']
            self.assertNotEqual(definition['source_metadata']['source_version'],practice_prompt.QUICK_VERSION)
            self.assertGreaterEqual(len([c for c in definition['policy']['criteria'] if c['max_points_cents']]),2)
            self.assertTrue(p['standard_request']);self.assertIsNone(p['projection']['teacher_final_score_cents'])
        with patch('settings._open',side_effect=AssertionError('Refresh/repeated request must not call provider')):
            self.a.get(url);self.post(url+'/grade',body);self.app.extensions['grading_jobs'].drain()
    def test_same_question_next_answer_reuses_standard_without_regeneration(self):
        url,d,_,_=self.run_batch();p=self.a.get('/api/practice/'+str(d['results'][0]['practice_id'])).json;root='/api/practice/'+str(p['id'])
        other=self.post(root+'/reuse',dict(request_key='same-question-new-answer',revision=p['revision'])).json;target='/api/practice/'+str(other['id'])
        other=self.post(target+'/text',dict(transcript='He enjoys reading book 1.',verified=True,revision=other['revision'])).json
        self.assertEqual(other['binding']['standard'],p['binding']['standard']);self.assertEqual(other['history'],[])
        with patch('settings._open',side_effect=prompt_mock_open) as model:
            r=self.post(target+'/grade',dict(request_key='new-answer-score',standard_mode='generated'));self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,1)
        self.assertIsNone(self.a.get(target).json['projection']['teacher_final_score_cents'])
    def test_new_preparation_rejects_whole_sentence_full_half_zero_fallback(self):
        q=dict(scoring_mode='translation',kind='sentence',points=5,source_text='他喜欢阅读。',answer='He enjoys reading.',translation_requirements='')
        one=deepcopy(practice_prompt.quick_definition(q,'')['policy']['criteria'])
        with self.assertRaisesRegex(ValueError,'独立考点'):
            practice_prompt.generated_definition(json.dumps(dict(criteria=one,summary='整句粗评',conflicts=[])),q,'')
    def test_old_quick_binding_upgrades_without_reusing_its_old_score(self):
        url,d=self.draft();rid=d['rows'][0]['row_id']
        detail=self.post(url+'/rows/'+rid+'/detail',dict(revision=d['revision'])).json;root='/api/practice/'+str(detail['practice_id'])
        with patch('settings._open',side_effect=prompt_mock_open) as model:
            self.post(root+'/grade',dict(request_key='explicit-legacy',standard_mode='quick'));self.app.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,1)
        old=self.a.get(root).json
        with patch('settings._open',side_effect=prompt_mock_open) as model:
            self.post(url+'/grade',dict(request_key='upgrade-default',revision=d['revision'],row_ids=[rid]));self.app.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,2)
        new=self.a.get(root).json;self.assertEqual(len(new['history']),2)
        self.assertNotEqual(old['projection']['input_hash'],new['projection']['input_hash'])
        self.assertNotEqual(old['binding']['standard']['scoring_standard_id'],new['binding']['standard']['scoring_standard_id'])
        self.assertEqual(new['projection']['suggested_score_cents'],500);self.assertIsNone(new['projection']['teacher_final_score_cents'])
    def test_confirmed_teacher_score_never_generates_rules_or_calls_provider(self):
        url,d=self.draft();rid=d['rows'][0]['row_id'];detail=self.post(url+'/rows/'+rid+'/detail',dict(revision=d['revision'])).json
        root='/api/practice/'+str(detail['practice_id']);p=self.a.get(root).json
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:conn.execute('UPDATE reviews SET confirmed=1,score_override=3.75 WHERE submission_id=?',(p['submission_id'],))
        with patch('settings._open',side_effect=AssertionError('No provider')):
            self.assertEqual(self.post(root+'/standard-requests',dict(request_key='deny-confirmed',revision=p['revision'])).status_code,409)
            self.post(url+'/grade',dict(request_key='confirmed-batch',revision=d['revision'],row_ids=[rid]));self.app.extensions['grading_jobs'].drain()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            self.assertEqual(conn.execute('SELECT score_override FROM reviews WHERE submission_id=?',(p['submission_id'],)).fetchone()[0],3.75)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM grading_jobs WHERE stage='practice_standard'").fetchone()[0],0)

ANCHORS=json.loads((Path(__file__).parent/'tests/fixtures/practice_question_rubric_anchors.json').read_text(encoding='utf-8'))

def anchor_response(case):
    """Explicit protocol controls from the existing candidate expectations, not AI labels."""
    index=int(case['case_id'].rsplit('-',1)[1]);answer=case['student_answer'];units=[];errors=[]
    for criterion in ANCHORS['standard']['definition']['policy']['criteria']:
        uid=criterion['id'];level='full';verdict='correct'
        if (index==3 and uid=='concession') or (index==4 and uid=='decision') or (index==6 and uid=='language_control'):level='partial';verdict='partial'
        if index==5 and uid=='decision':level='none';verdict='reversed'
        if index==9 and uid=='concession':level='none';verdict='omission'
        if index==8 and uid=='decision':level='unknown';verdict='unknown'
        root=None if level in ('full','unknown') else 'root_'+uid
        evidence=None if level=='unknown' else dict(quote='' if verdict=='omission' else answer,start=len(answer) if verdict=='omission' else None,end=len(answer) if verdict=='omission' else None)
        units.append(dict(unit_id=uid,verdict=verdict,level=level,root_cause_id=root,evidence=evidence,explanation=case['expected_judgment']['summary']))
        if root:
            error=dict(error_id='error_'+uid,root_cause_id=root,error_type='grammar' if uid=='language_control' else 'omission' if verdict=='omission' else 'mistranslation',severity='critical' if verdict=='reversed' else 'major' if uid!='language_control' else 'minor',student_quote=evidence['quote'],start=evidence['start'],end=evidence['end'],explanation=case['expected_judgment']['summary'],suggestion='依据本点含义修改；合成协议控制。',related_semantic_unit=uid)
            if uid!='language_control':error.update(source_quote=criterion['source_span']['text'],source_start=None,source_end=None)
            errors.append(error)
    return dict(semantic_units=units,language_errors=errors,acceptable_variants=[],overall_feedback=case['expected_judgment']['summary'],uncertainty=['decision'] if index==8 else [],needs_teacher_review=index==8)

class ResearchAnchorTests(unittest.TestCase):
    def test_ten_unchanged_candidate_anchors_have_distinct_explainable_scores(self):
        self.assertEqual(ANCHORS['status'],'synthetic_unreviewed');scores={}
        for case in ANCHORS['cases']:
            q=ANCHORS['standard']['question'];definition=ANCHORS['standard']['definition']
            got=tr.score_v2_response(anchor_response(case),definition,case['student_answer'],q['source_text'])
            expected=case['expected_score_or_range'];scores[case['case_id']]=got['suggested_score_cents']
            with self.subTest(case=case['case_id']):
                self.assertEqual(got['suggested_score_cents'],expected['proposed'] if expected else None)
                if expected:self.assertEqual(sum(x['awarded_points_cents'] for x in got['criteria_results']),expected['proposed'])
                self.assertLessEqual(sum(e['deduction'] or 0 for e in got['errors']),5)
        self.assertEqual(scores['S0601-TR-02'],500);self.assertEqual(scores['S0601-TR-06'],450)
        self.assertLess(scores['S0601-TR-05'],scores['S0601-TR-03']);self.assertIsNone(scores['S0601-TR-08'])

class GeneratedBudgetTests(unittest.TestCase):
    def value(self):
        q=ANCHORS['standard']['question'];criteria=deepcopy(ANCHORS['standard']['definition']['policy']['criteria'])
        criteria[0].update(max_points_cents=250,allowed_levels=dict(full=250,partial=125,none=0))
        return q,dict(criteria=criteria,summary='本题候选细则',conflicts=[])
    def test_generated_weights_are_normalized_to_frozen_total_with_audit(self):
        q,raw=self.value();original=deepcopy(raw)
        a=practice_prompt.generated_definition(raw,q,'');b=practice_prompt.generated_definition(raw,q,'')
        self.assertEqual(raw,original);self.assertEqual(a,b)
        self.assertEqual(sum(c['max_points_cents'] for c in a['definition']['policy']['criteria']),500)
        self.assertTrue(a['generated_budget_adjustments'])
        for c in a['definition']['policy']['criteria']:
            self.assertEqual(c['allowed_levels']['full'],c['max_points_cents']);self.assertEqual(c['allowed_levels']['none'],0)
            self.assertLess(c['allowed_levels']['partial'],c['max_points_cents'])
    def test_explicit_teacher_budget_and_malformed_levels_are_never_rescaled(self):
        q,raw=self.value()
        for text in ('语义4分，语法1分','Grammar: 1 point, meaning: 4 points','One point for grammar, four points for meaning','Language 1 point; semantic 4 points'):
            with self.subTest(text=text),self.assertRaises(ValueError):practice_prompt.generated_definition(raw,q,text)
        raw['criteria'][0]['allowed_levels']['full']=200
        with self.assertRaises(ValueError):practice_prompt.generated_definition(raw,q,'')

class OverlapDedupTests(unittest.TestCase):
    def sample(self):
        q=deepcopy(ANCHORS['standard']['question']);d=deepcopy(ANCHORS['standard']['definition']);d['source_metadata']['source_version']=practice_prompt.VERSION
        c=next(c for c in ANCHORS['cases'] if c['case_id']=='S0601-TR-04');a=c['student_answer'];r=anchor_response(c)
        r['language_errors'][0].update(student_quote='he made a decision',start=None,end=None,suggestion='Use he decided to walk instead.')
        r['semantic_units'][2].update(verdict='partial',level='partial',root_cause_id='grammar_root')
        r['language_errors'].append(dict(error_id='grammar_observation',root_cause_id='grammar_root',error_type='grammar',severity='minor',student_quote='he made a decision',start=None,end=None,explanation='合成跨维度观察',suggestion='Use he decided to walk to school instead.',related_semantic_unit='language_control'))
        return q,d,a,r
    def test_same_nested_span_and_same_english_correction_only_charge_semantics(self):
        q,d,a,r=self.sample();before=deepcopy(r);got=tr.score_v2_response(r,d,a,q['source_text'])
        self.assertEqual(r,before);self.assertEqual(got['suggested_score_cents'],400)
        self.assertTrue(got['program_adjustments']);self.assertEqual(sum(e['deduction'] for e in got['errors']),1)
        self.assertEqual(got['criteria_results'][2]['awarded_points_cents'],100)
    def test_independent_correction_advanced_standard_and_major_grammar_stay_protected(self):
        for defect in ('different_correction','advanced','major','generic_correction','root_mismatch'):
            q,d,a,r=self.sample()
            if defect=='different_correction':r['language_errors'][1]['suggestion']='Use he had made instead.'
            if defect=='advanced':d['source_metadata']['source_version']='teacher-approved-custom'
            if defect=='major':r['language_errors'][1]['severity']='major'
            if defect=='generic_correction':
                for e in r['language_errors']:e['suggestion']='Use the correct form instead.'
            if defect=='root_mismatch':r['language_errors'][1]['root_cause_id']='unrelated_root'
            if defect=='root_mismatch':
                with self.assertRaises(ValueError):tr.score_v2_response(r,d,a,q['source_text'])
                continue
            with self.subTest(defect=defect):self.assertIsNone(tr.score_v2_response(r,d,a,q['source_text'])['suggested_score_cents'])

if __name__=='__main__':unittest.main()
