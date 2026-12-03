"""Contract checks use synthetic records and never import the application."""
import copy
import importlib.util
import json
import math
import unittest
from decimal import Decimal

if importlib.util.find_spec('scoring_contract'):
    import scoring_contract as contract
else:
    contract = None


class ScoringContractTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(contract, 'scoring_contract must implement score-v2-1')

    def translation(self):
        question = dict(id=9, task_id=1, points=3, kind='sentence', source_text='她回家。', answer='She goes home.')
        review = dict(submission_id=7, question_id=9, transcript='She go home.', confirmed=0,
                      score_override=None, translation_revision=2, translation_meta='{}')
        result = dict(suggested_score=2.5, semantic_score=2, completeness_score=0,
                      grammar_score=.5, expression_score=0, can_adopt=True,
                      confidence_level='high', errors=[dict(id='e1', error_type='grammar',
                      start=4, end=6, student_segment='go', explanation='Agreement', suggested_correction='goes')])
        run = dict(id=11, submission_id=7, question_id=9, state='succeeded', result_json=result,
                   answer_snapshot='She go home.', input_snapshot=dict(question=question, answer='She go home.'),
                   input_hash='a'*64, provider_metadata=dict(prompt_version='translation-grade-v1',model_name='mock'))
        view = dict(result, stale=False)
        return question, review, run, view

    def writing(self, kind='essay'):
        question = dict(id=9, task_id=1, kind=kind, points=25 if kind=='essay' else 10,
                        context='Explain the event.', writing_config={})
        review = dict(submission_id=7, question_id=9, transcript='I went home.', confirmed=0, score_override=None)
        components = dict(content=9, language=8, organization=4.5) if kind=='essay' else dict(content=4.5, language=4.5)
        result = dict(score=sum(components.values()), components=components, errors=[],
                      coverage=[dict(requirement_id='event', requirement='Event',verdict='met',
                                     evidence='went home',start=2,end=11)])
        request = dict(id=12, snapshot=dict(action='writing_ai_request',request_id='request-1',
                       input_hash='b'*64,input_snapshot=dict(question=question,answer_snapshot='I went home.')))
        event = dict(id=13, submission_id=7, question_id=9, snapshot=dict(action='writing_ai_result',
                     request_id='request-1',input_hash='b'*64,result=result,error=None,
                     model='mock',prompt_version='writing-v2-evidence'))
        return question, review, event, request

    def test_precise_points_and_rejections(self):
        for value, expected in [('2.75',275),('2.750',275),(10.00,1000),(.5,50),(0,0),(None,None)]:
            with self.subTest(value=value):
                self.assertEqual(contract.points_to_cents(value, max_points=10),expected)
                if value is not None:
                    self.assertEqual(contract.points_to_cents(contract.cents_to_points(expected)),expected)
        for value,code in [('2.755','score_precision_exceeded'),('2.750000000000000000000000000001','score_precision_exceeded'),(True,'score_type_invalid'),
                           (False,'score_type_invalid'),(float('nan'),'score_type_invalid'),
                           (float('inf'),'score_type_invalid'),(-1,'score_out_of_range'),(11,'score_out_of_range')]:
            with self.subTest(value=value),self.assertRaises(contract.ContractError) as caught:
                contract.points_to_cents(value,max_points=10)
            self.assertEqual(caught.exception.code,code)
        self.assertIsNone(contract.cents_to_points(None))
        self.assertIsInstance(contract.cents_to_points(275),Decimal)
        for invalid in (True,2.75,'275',-1):
            with self.assertRaises(contract.ContractError):contract.cents_to_points(invalid)

    def test_translation_and_lossless_legacy_round_trip(self):
        q,r,run,view=self.translation()
        projected=contract.project_translation(q,r,run=run,view=view)
        contract.validate_projection(projected)
        self.assertEqual(projected['schema_version'],'score-v2-1')
        self.assertEqual(projected['suggested_score_cents'],250)
        self.assertEqual(projected['component_scores_cents']['grammar'],50)
        self.assertIsNone(projected['teacher_final_score_cents'])
        self.assertIsNone(projected['scoring_standard_id'])
        self.assertIn('legacy_standard_missing',projected['reason_codes'])
        self.assertEqual(contract.projection_to_legacy(projected),view)
        corrupt=copy.deepcopy(projected);corrupt['reason_codes']=[]
        with self.assertRaises(contract.ContractError):contract.projection_to_legacy(corrupt)
        self.assertEqual(projected['legacy']['run'],run)

    def test_three_writing_kinds_and_evidence(self):
        for kind in ('summary_cloze','summary','essay'):
            q,r,event,req=self.writing(kind)
            result=contract.project_writing(q,r,event=event,request_event=req,view=dict(ai_state='completed'))
            self.assertEqual(result['kind'],kind)
            self.assertEqual(result['suggested_score_cents'],2150 if kind=='essay' else 900)
            self.assertEqual(result['evidence'][0]['quote'],'went home')
            self.assertIsNone(result['teacher_component_scores_cents'])
            contract.validate_projection(result)

    def test_missing_state_and_bad_legacy_score_do_not_invent_success(self):
        q,r,run,view=self.translation()
        run.pop('state');run.pop('id');run.pop('input_hash');run['provider_metadata']={}
        p=contract.project_translation(q,r,run=run,view=view)
        self.assertEqual(p['execution_state'],'unknown')
        for key in ('attempt_id','input_hash','model_identifier','prompt_version'):
            self.assertIsNone(p[key])
        self.assertIsNone(p['suggested_score_cents'])
        run['state']='succeeded';run['result_json']['suggested_score']='2.755'
        p=contract.project_translation(q,r,run=run,view=view)
        self.assertIn('score_precision_exceeded',p['reason_codes'])
        self.assertEqual(p['legacy']['run']['result_json']['suggested_score'],'2.755')
        self.assertIsNone(p['suggested_score_cents'])

    def test_components_missing_mismatch_and_anomaly(self):
        q,r,run,view=self.translation()
        run['result_json']['grammar_score']=1
        p=contract.project_translation(q,r,run=run,view=view)
        self.assertIn('component_total_mismatch',p['reason_codes'])
        self.assertIsNone(p['suggested_score_cents'])
        for k in ('semantic_score','completeness_score','grammar_score','expression_score'):
            run['result_json'].pop(k)
        p=contract.project_translation(q,r,run=run,view=view)
        self.assertIsNone(p['component_scores_cents'])
        self.assertEqual(p['suggested_score_cents'],250)
        run['result_json']['can_adopt']=False
        self.assertEqual(contract.project_translation(q,r,run=run,view=view)['applicability'],'needs_review')

    def test_teacher_confirmation_and_undo_are_independent(self):
        q,r,event,req=self.writing()
        r.update(confirmed=1,score_override=0)
        p=contract.project_writing(q,r,event=event,request_event=req,view={})
        self.assertIsNone(p['teacher_final_score_cents'])
        self.assertIn('teacher_confirmation_missing',p['reason_codes'])
        confirmed=dict(id=15,snapshot=dict(action='writing_teacher_manual',review_after=copy.deepcopy(r)))
        p=contract.project_writing(q,r,event=event,request_event=req,view={},confirmation=confirmed)
        self.assertEqual((p['review_status'],p['teacher_final_score_cents']),('confirmed',0))
        self.assertIsNone(p['teacher_component_scores_cents'])
        self.assertIsNone(p['confirmed_evaluation_ref'])
        r.update(confirmed=0,score_override=None)
        p=contract.project_writing(q,r,event=event,request_event=req,view={},confirmation=confirmed)
        self.assertEqual((p['review_status'],p['teacher_final_score_cents']),('pending',None))

    def test_states_stale_unknown_and_running(self):
        q,r,run,view=self.translation()
        run['state']='unknown'
        self.assertEqual(contract.project_translation(q,r,run=run,view=view)['execution_state'],'unknown')
        run['state']='succeeded';view['stale']=True
        p=contract.project_translation(q,r,run=run,view=view)
        self.assertEqual(p['applicability'],'stale')
        self.assertIsNone(p['suggested_score_cents'])
        q,r,event,req=self.writing()
        req['snapshot'].pop('input_snapshot')
        p=contract.project_writing(q,r,event=event,view=dict(ai_state='stale'))
        self.assertIn('evidence_snapshot_missing',p['reason_codes'])
        for active,state in ((True,'requesting'),(False,'unknown')):
            p=contract.project_writing(q,r,event=req,requesting=active)
            self.assertEqual(p['execution_state'],state)
            self.assertIsNone(p['suggested_score_cents'])
        req['snapshot']['scoring_contract']=dict(schema_version=contract.SCHEMA_VERSION,execution_state='requesting')
        self.assertEqual(contract.project_writing(q,r,event=req,requesting=False)['execution_state'],'unknown')

    def test_writing_request_only_active_uses_real_request(self):
        q,r,_,req=self.writing()
        for request_id,attempt in (('request-1','wr:request-1'),(None,'wr-event:12')):
            with self.subTest(request_id=request_id):
                req['snapshot']['request_id']=request_id
                p=contract.project_writing(q,r,event=None,request_event=req,requesting=True)
                self.assertEqual(p['execution_state'],'requesting')
                self.assertEqual(p['attempt_id'],attempt)
                self.assertEqual(p['input_hash'],'b'*64)
                self.assertIsNone(p['suggested_score_cents'])
                self.assertEqual(p['original_record_ref'],dict(engine='writing',record_id=12))

    def test_writing_request_only_inactive_is_unknown(self):
        q,r,_,req=self.writing()
        p=contract.project_writing(q,r,event=None,request_event=req,requesting=False,
                                   current_input_hash='c'*64)
        self.assertEqual(p['execution_state'],'unknown')
        self.assertEqual(p['attempt_id'],'wr:request-1')
        self.assertEqual(p['input_hash'],'b'*64)
        self.assertIn('unknown_outcome',p['reason_codes'])
        self.assertIsNone(p['suggested_score_cents'])

    def test_writing_without_any_event_is_not_requested(self):
        q,r,_,_=self.writing()
        for active in (False,True):
            with self.subTest(requesting=active):
                p=contract.project_writing(q,r,event=None,request_event=None,requesting=active,
                                           current_input_hash='c'*64)
                self.assertEqual(p['execution_state'],'not_requested')
                for field in ('attempt_id','input_hash','suggested_score_cents'):
                    self.assertIsNone(p[field])

    def test_writing_result_uses_request_id_fallback_but_result_hash(self):
        q,r,event,req=self.writing()
        event['snapshot'].pop('request_id')
        event['snapshot']['input_hash']='c'*64
        p=contract.project_writing(q,r,event=event,request_event=req)
        self.assertEqual(p['attempt_id'],'wr:request-1')
        self.assertEqual(p['input_hash'],'c'*64)
        self.assertEqual(p['execution_state'],'succeeded')
        self.assertEqual(p['suggested_score_cents'],2150)
        event['snapshot'].pop('input_hash')
        self.assertIsNone(contract.project_writing(q,r,event=event,request_event=req)['input_hash'])
        req['snapshot'].pop('request_id')
        self.assertEqual(contract.project_writing(q,r,event=event,request_event=req)['attempt_id'],'wr-event:13')

    def test_writing_request_only_roundtrip_preserves_original_arguments(self):
        q,r,_,req=self.writing()
        for encoded in (False,True):
            with self.subTest(json_snapshot=encoded):
                request=copy.deepcopy(req)
                if encoded:request['snapshot']=json.dumps(request['snapshot'])
                original=copy.deepcopy(request)
                view=dict(ai_state='unknown',ai_result=None,legacy_field='preserved')
                p=contract.project_writing(q,r,event=None,request_event=request,view=view)
                self.assertEqual(contract.validate_projection(p),p)
                self.assertIsNone(p['legacy']['event'])
                self.assertEqual(p['legacy']['request_event'],original)
                self.assertEqual(request,original)
                self.assertEqual(contract.projection_to_legacy(p),view)
                self.assertEqual(p['attempt_id'],'wr:request-1')

    def test_registry_shape_and_reason_deletion_cannot_hide_errors(self):
        self.assertEqual(set(contract.REASON_MESSAGES_ZH),contract.REASON_CODES)
        q,r,run,view=self.translation()
        run['result_json']['grammar_score']=1
        p=contract.project_translation(q,r,run=run,view=view)
        p['reason_codes'].remove('component_total_mismatch')
        with self.assertRaises(contract.ContractError):
            contract.validate_projection(p)
        for wrong in ([],[None],['unknown_code'],['result_stale','result_stale']):
            p=contract.project_translation(q,r,run=run,view=view)
            p['reason_codes']=wrong
            with self.assertRaises(contract.ContractError):contract.validate_projection(p)

    def test_malformed_old_nested_shapes_have_diagnostics(self):
        for wrong in (None,[None],'invalid'):
            q,r,event,req=self.writing()
            event['snapshot']['result']['coverage']=wrong
            p=contract.project_writing(q,r,event=event,request_event=req)
            self.assertIn('evidence_span_invalid',p['reason_codes'])
            self.assertIsNone(p['suggested_score_cents'])
        q,r,run,view=self.translation()
        run['input_snapshot']['question']='broken'
        p=contract.project_translation(q,r,run=run,view=view)
        self.assertIn('legacy_record_invalid',p['reason_codes'])

    def test_write_adapter_is_lossless_and_rejects_unrepresentable_scores(self):
        q,r,run,_=self.translation()
        result=run['result_json']
        self.assertEqual(contract.result_for_storage('translation',result,3),result)
        self.assertIsNot(contract.result_for_storage('translation',result,3),result)
        for value in ('2.755',True,float('nan'),float('inf'),-1,4):
            with self.subTest(value=value),self.assertRaises(contract.ContractError):
                contract.result_for_storage('translation',dict(result,suggested_score=value),3)
        p=contract.project_translation(q,r,run=run,view={})
        for evidence in (None,[None],{}):
            p['evidence']=evidence
            with self.assertRaises(contract.ContractError):contract.validate_projection(p)
        item=dict(evidence_id='e',source_type='student_answer',snapshot_ref=[],start=0,end=1,quote='x')
        with self.assertRaises(contract.ContractError):contract.validate_evidence(item,{'s':'x'})
        item['snapshot_ref']='s'
        with self.assertRaises(contract.ContractError):contract.validate_evidence(item,None)
        with self.assertRaises(contract.ContractError):contract.project_translation([],r)

    def test_conflicting_teacher_metadata_and_wrong_snapshot_identity(self):
        q,r,run,view=self.translation()
        r.update(confirmed=1,score_override=2.75,confirmed_blank=0,
                 translation_meta=dict(final_score=2.5,final_components=dict(semantic=2,completeness=0,grammar=.75,expression=0)))
        event=dict(id=21,snapshot=dict(action='translation_manual',after=copy.deepcopy(r)))
        projected=contract.project_translation(q,r,run=run,view=view,confirmation=event)
        self.assertIsNone(projected['teacher_final_score_cents'])
        self.assertIn('teacher_confirmation_conflict',projected['reason_codes'])
        run['input_snapshot']['question']['id']=99
        with self.assertRaises(contract.ContractError):contract.project_translation(q,r,run=run,view=view)

    def test_exact_evidence_unicode_repetition_and_newlines(self):
        for text,start,end,quote in [('abc',0,3,'abc'),('🙂go',1,3,'go'),
                                   ('go go',3,5,'go'),('a\nb',2,3,'b'),('a\r\nb',3,4,'b')]:
            evidence=dict(evidence_id='e1',source_type='student_answer',snapshot_ref='s',
                          start=start,end=end,quote=quote)
            contract.validate_evidence(evidence,{'s':text})
        invalid=[
            ({},'evidence_snapshot_missing'),
            ({'s':'🙂go'},'evidence_quote_mismatch'),
        ]
        e=dict(evidence_id='e',source_type='student_answer',snapshot_ref='s',start=2,end=3,quote='go')
        for snapshots,code in invalid:
            with self.assertRaises(contract.ContractError) as caught:contract.validate_evidence(e,snapshots)
            self.assertEqual(caught.exception.code,code)
        for start,end in [(True,1),(-1,1),(0,4),(2,1),(0,0)]:
            with self.assertRaises(contract.ContractError):
                contract.validate_evidence(dict(e,start=start,end=end,quote=''),{'s':'abc'})

    def test_ambiguous_legacy_quote_and_confirmed_omission(self):
        q,r,event,req=self.writing()
        event['snapshot']['result']['coverage'][0].pop('start')
        event['snapshot']['result']['coverage'][0].pop('end')
        event['snapshot']['result']['coverage'][0]['evidence']='go'
        req['snapshot']['input_snapshot']['answer_snapshot']='go go'
        p=contract.project_writing(q,r,event=event,request_event=req)
        self.assertIn('evidence_ambiguous',p['reason_codes'])
        q,r,run,view=self.translation()
        run['result_json']['errors']=[dict(id='om',error_type='omission',start=12,end=12,student_segment='',
            source_start=0,source_end=1,original_segment='她',explanation='Missing',suggested_correction='She')]
        p=contract.project_translation(q,r,run=run,view=view)
        self.assertEqual(len(p['evidence']),2)
        contract.validate_projection(p)
        run['result_json']['errors'][0]['source_start']=None
        run['result_json']['errors'][0]['source_end']=None
        p=contract.project_translation(q,r,run=run,view=view)
        self.assertIsNone(p['suggested_score_cents'])


if __name__=='__main__':unittest.main()
