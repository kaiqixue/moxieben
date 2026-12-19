"""Synthetic translation evidence/recheck regression; no paid transport."""
import io,json,sqlite3,unittest
from copy import deepcopy
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock,patch
import practice_prompt,translation_grading as tr
import test_practice_quick as prior

def sample():
    source='他走回家，然后离开。';answer='He walked home and left.'
    q=dict(scoring_mode='translation',kind='sentence',points=5,source_text=source,answer=answer,translation_requirements='')
    d=practice_prompt.quick_definition(q,'')
    raw=dict(semantic_units=[dict(unit_id='meaning',verdict='partial',level='partial',root_cause_id='r1',evidence=dict(quote=answer,start=1,end=2),explanation='合成局部表达问题')],
        language_errors=[dict(error_id='e1',root_cause_id='r1',error_type='expression',severity='minor',student_quote='walked',start=1,end=2,explanation='合成展示用词批注',suggestion='核对表达',related_semantic_unit='meaning')],
        acceptable_variants=[],overall_feedback='合成结果；非教师标定。',uncertainty=[],needs_teacher_review=False)
    return q,d,answer,raw

class TranslationAnchorTests(unittest.TestCase):
    def test_unique_literal_offsets_are_fixed_without_touching_raw(self):
        q,d,a,raw=sample();old=deepcopy(raw)
        r=tr.score_v2_response(raw,d,a,q['source_text'])
        self.assertEqual(r['suggested_score'],2.5);self.assertEqual(raw,old)
        self.assertEqual(r['errors'][0]['student_segment'],'walked');self.assertEqual(r['errors'][0]['start'],3)
        self.assertEqual(len(r['student_anchor_corrections']),2)
    def test_missing_ambiguous_illegal_required_evidence_is_not_repaired(self):
        for defect in ('missing','ambiguous','negative','bool','half_null'):
            q,d,a,raw=sample();e=raw['semantic_units'][0]['evidence']
            if defect=='missing':e['quote']='invented'
            if defect=='ambiguous':e.update(quote='e',start=None,end=None)
            if defect=='negative':e['start']=-1
            if defect=='bool':e['start']=True
            if defect=='half_null':e['start']=None
            with self.subTest(defect=defect),self.assertRaises(ValueError):tr.score_v2_response(raw,d,a,q['source_text'])
    def test_only_redundant_minor_omission_with_valid_same_root_can_be_hidden(self):
        q,d,a,raw=sample()
        bad=dict(error_id='e2',root_cause_id='r1',error_type='omission',severity='minor',student_quote='',start=99,end=99,explanation='额外合成遗漏观察',suggestion='补充',related_semantic_unit='meaning',source_quote='然后',source_start=None,source_end=None)
        raw['language_errors'].append(bad)
        r=tr.score_v2_response(raw,d,a,q['source_text']);self.assertEqual(r['suggested_score'],2.5)
        self.assertEqual(len(r['errors']),1);self.assertEqual(len(r['discarded_annotations']),1)
        for defect in ('only_evidence','different_root','major','missing_source','duplicate_id'):
            value=deepcopy(raw)
            if defect=='only_evidence':value['language_errors']=value['language_errors'][1:]
            if defect=='different_root':value['language_errors'][1]['root_cause_id']='other'
            if defect=='major':value['language_errors'][1]['severity']='major'
            if defect=='missing_source':value['language_errors'][1]['source_quote']='invented'
            if defect=='duplicate_id':value['language_errors'][1]['error_id']='e1'
            with self.subTest(defect=defect),self.assertRaises(ValueError):tr.score_v2_response(value,d,a,q['source_text'])
    def test_core_conflict_and_uncertainty_still_do_not_force_score(self):
        q,d,a,raw=sample();raw['language_errors'][0].update(error_type='mistranslation',severity='major',source_quote='走回家',source_start=None,source_end=None)
        self.assertIsNone(tr.score_v2_response(raw,d,a,q['source_text'])['suggested_score'])
        raw['language_errors'][0]['error_type']='expression';raw.update(uncertainty=['meaning'],needs_teacher_review=True)
        self.assertIsNone(tr.score_v2_response(raw,d,a,q['source_text'])['suggested_score'])

class TranslationRecheckWorkflowTests(unittest.TestCase):
    post=prior.QuickTests.post;make=prior.QuickTests.make;setUp=prior.QuickTests.setUp;ready=prior.QuickTests.ready
    def stored(self):
        root,p=self.ready();seen=[]
        def old_response(request,**kw):
            prompt=json.loads(request.data)['messages'][0]['content'][0]['text'];x=json.loads(prompt.split('\n数据：',1)[1]);a=x['student_answer']
            _,_,_,raw=sample();raw['semantic_units'][0]['evidence'].update(quote=a);raw['language_errors'][0]['student_quote']=a
            body=json.dumps(raw);seen.append(body)
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=body))])).encode())
        with patch('settings._open',side_effect=old_response),patch('translation_grading.score_v2_response',side_effect=ValueError('historical strict coordinates')):
            self.post(root+'/grade',dict(request_key='historical'));self.app.extensions['grading_jobs'].drain()
        p=self.a.get(root).json
        return root,p,dict(attempt_id=p['history'][0]['id'],expected_input_hash=p['history'][0]['input_hash'],revision=p['revision'])
    def test_recheck_is_local_idempotent_preserves_receipt_attempt_and_final(self):
        root,p,body=self.stored()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as c:
            old=c.execute('SELECT * FROM scoring_attempts').fetchall();receipts=c.execute('SELECT * FROM scoring_receipts').fetchall()
        deny=Mock(side_effect=AssertionError('No provider'))
        with patch('settings._open',deny),patch('settings._chat',deny):
            r=self.post(root+'/recheck-translation-result',body);self.assertEqual(r.status_code,200,r.json)
            self.assertEqual(r.json['projection']['suggested_score_cents'],250)
            self.assertIsNone(r.json['projection']['teacher_final_score_cents'])
            self.assertEqual(self.post(root+'/recheck-translation-result',body).status_code,200);self.a.get(root);deny.assert_not_called()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as c:
            self.assertEqual(c.execute('SELECT * FROM scoring_attempts').fetchall(),old);self.assertEqual(c.execute('SELECT * FROM scoring_receipts').fetchall(),receipts)
            self.assertEqual(c.execute('SELECT COUNT(*) FROM translation_ai_runs').fetchone()[0],2)
    def test_owner_hash_input_and_teacher_score_protection(self):
        root,p,body=self.stored()
        self.assertEqual(self.post(root+'/recheck-translation-result',body,self.b).status_code,404)
        self.assertEqual(self.post(root+'/recheck-translation-result',dict(body,expected_input_hash='wrong')).status_code,409)
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as c,c:c.execute('UPDATE reviews SET confirmed=1,score_override=0.75 WHERE submission_id=?',(p['submission_id'],))
        self.assertEqual(self.post(root+'/recheck-translation-result',body).status_code,409)
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as c,c:
            self.assertEqual(c.execute('SELECT score_override FROM reviews WHERE submission_id=?',(p['submission_id'],)).fetchone()[0],0.75)
            c.execute("UPDATE reviews SET confirmed=0,transcript=transcript||' Changed.' WHERE submission_id=?",(p['submission_id'],))
        self.assertEqual(self.post(root+'/recheck-translation-result',body).status_code,409)

if __name__=='__main__':unittest.main()
