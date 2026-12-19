import io,json,unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import essay_trial as essay,writing_grading
import test_practice_workspace as base

TASK='Write an email to your friend about a school activity. Explain why you liked it.'
FULL='Dear Sam, I joined our school fair. I liked it because we helped others. Best, Alex'
MISSING='Dear Sam, I joined our school fair. Best, Alex'
BAD='Dear Sam, I joined our school fair. We was happy. Best, Alex'
ANCHOR=json.loads((Path(__file__).parent/'tests/fixtures/practice_question_rubric_anchors.json').read_text(encoding='utf-8'))
ALTHOUGH='Although it was very cold, he decided to walk to school.'
BECAUSE='Because it was very cold, he decided to walk to school.'
DESPITE='Despite the cold weather, he chose to go to school on foot.'

def translation_receipt(text):
    wrong=text==BECAUSE
    units=[dict(unit_id=c['id'],verdict='incorrect' if wrong and c['id']=='concession' else 'correct',level='none' if wrong and c['id']=='concession' else 'full',
        root_cause_id='relation' if wrong and c['id']=='concession' else None,evidence=dict(quote=text,start=None,end=None),explanation='因果关系改变原句让步关系。' if wrong and c['id']=='concession' else '意义保留，独立评价本点。') for c in ANCHOR['standard']['definition']['policy']['criteria']]
    errors=[]
    if wrong:
        c=ANCHOR['standard']['definition']['policy']['criteria'][0]
        errors=[dict(error_id='cause',root_cause_id='relation',error_type='mistranslation',severity='major',student_quote='Because',start=0,end=7,source_quote=c['source_span']['text'],source_start=None,source_end=None,
            explanation='Because表示原因，原句要求让步。',suggestion='使用Although或Despite等让步表达。',related_semantic_unit='concession')]
    return dict(semantic_units=units,language_errors=errors,acceptable_variants=[],overall_feedback='让步关系被改为因果关系。' if wrong else '合理表达，意思完整。',uncertainty=[],needs_teacher_review=False)
def question():
    q=dict(kind='essay',scoring_mode='strict',points=25,context=TASK,writing_config=dict(requirements=TASK,key_points=[dict(requirement_id='p1',text=TASK.split('. ')[0]+'.'),dict(requirement_id='p2',text='Explain why you liked it.')]))
    q['scoring_standard']=dict(definition=essay.definition(q,''));return q
def receipt(text,missing=False,grammar=False,duplicate=False):
    result=dict(components={},coverage=[dict(requirement_id='p1',verdict='met',evidence='I joined our school fair.'),dict(requirement_id='p2',verdict='missing' if missing else 'met',evidence='' if missing else 'I liked it because we helped others.')],feedback='活动可辨，请结合任务补足表达。',priority_action='补充喜欢活动的具体原因。' if missing else '保留明确的原因与活动细节。',comments=[],review_reason='')
    for d in essay.DIMENSIONS:result['components'][d]=dict(band_id='complete',reason='任务完成／语言与文体独立评价。',evidence=[text],deductions=[])
    if missing:result['components']['content'].update(band_id='partial',deductions=[dict(root_cause_id='missing_reason',kind='task_omission',requirement_id='p2',quote='')])
    if grammar:result['components']['language'].update(band_id='strong',deductions=[dict(root_cause_id='agreement',kind='grammar',requirement_id=None,quote='We was happy.',error_category='subject_verb_agreement',correction='We were happy.')])
    if duplicate:result['components']['language'].update(band_id='strong',deductions=[dict(root_cause_id='different_id_same_omission',kind='task_omission',requirement_id='p2',quote='')])
    return result

class EssayContractTests(unittest.TestCase):
    def test_optional_comment_container_is_non_scoring(self):
        for value in ({},None,'absent'):
            raw=receipt(FULL)
            if value=='absent':raw.pop('comments')
            else:raw['comments']=value
            with self.subTest(value=value):
                got=essay.score(raw,question(),FULL)
                self.assertEqual(got['score'],25);self.assertEqual(got['errors'],[]);self.assertTrue(got['annotation_warnings'])
                self.assertEqual(raw.get('comments'),None if value=='absent' else value)
        for required in ('components','coverage','feedback','priority_action','review_reason'):
            raw=receipt(FULL);raw.pop(required)
            with self.assertRaises(ValueError):essay.score(raw,question(),FULL)
    def test_omission_disguised_as_grammar_requires_real_local_correction(self):
        raw=receipt(MISSING,missing=True)
        lang=raw['components']['language'];lang.update(band_id='strong',reason='没写喜欢活动的原因，不应扣语法分。',deductions=[dict(root_cause_id='different_missing_reason',kind='grammar',requirement_id=None,quote='I joined our school fair.')])
        with self.assertRaisesRegex(ValueError,'语言扣分'):essay.score(raw,question(),MISSING)
        # New-shape controls cannot pass merely by adding the new fields.
        claim=lang['deductions'][0];claim.update(error_category='subject_verb_agreement',correction='I joined our school fair.')
        with self.assertRaisesRegex(ValueError,'局部更正'):essay.score(raw,question(),MISSING)
        claim['correction']='I joined our school fair because I liked helping others.'
        with self.assertRaisesRegex(ValueError,'局部更正'):essay.score(raw,question(),MISSING)
        valid=essay.score(receipt(BAD,missing=True,grammar=True),question(),BAD)
        self.assertEqual(valid['score'],19)
        edit=valid['component_reviews']['language']['local_corrections'][0]
        self.assertEqual(BAD[edit['start']:edit['end']],'was');self.assertEqual(edit['replacement'],'were')
        raw=receipt(FULL);raw['components']['content']['evidence']=['invented']
        with self.assertRaises(ValueError):essay.score(raw,question(),FULL)
    def test_teacher_budget_and_conflict_and_translation_controls(self):
        q=question();self.assertEqual(essay.definition(q,'内容12分，语言8分，组织5分')['dimensions'],dict(content=1200,language=800,organization=500))
        with self.assertRaises(ValueError):essay.definition(q,'内容12分')
        with self.assertRaisesRegex(ValueError,'冲突'):essay.definition(q,'内容10分，语言10分，组织5分；内容12分，语言8分，组织5分')
        import translation_grading as tr
        for text,total in ((ALTHOUGH,500),(BECAUSE,300),(DESPITE,500)):
            got=tr.score_v2_response(translation_receipt(text),ANCHOR['standard']['definition'],text,ANCHOR['standard']['question']['source_text'])
            self.assertEqual(got['suggested_score_cents'],total);self.assertEqual(sum(c['awarded_points_cents'] for c in got['criteria_results']),total)
    def test_five_controlled_receipts(self):
        controls=[('complete',FULL,False,False,False,25),('missing_only',MISSING,True,False,False,21),('grammar_only',FULL.replace('Best,','We was happy. Best,'),False,True,False,23),('both',BAD,True,True,False,19)]
        for name,text,missing,grammar,duplicate,total in controls:
            with self.subTest(name=name):self.assertEqual(essay.score(receipt(text,missing,grammar,duplicate),question(),text)['score'],total)
        with self.assertRaisesRegex(ValueError,'任务遗漏不得'):essay.score(receipt(MISSING,True,False,True),question(),MISSING)
    def test_optional_comment_does_not_block_but_required_claims_do(self):
        raw=receipt(FULL);raw['comments']=[dict(quote='invented',explanation='bad',suggestion='bad')]
        got=essay.score(raw,question(),FULL);self.assertEqual(got['score'],25);self.assertEqual(got['errors'],[]);self.assertEqual(got['discarded_annotations'],[0])
        raw['components']['language']['band_id']=19
        with self.assertRaises(ValueError):essay.score(raw,question(),FULL)
        raw=receipt(FULL);raw.update(components=None,review_reason='材料无法判断')
        self.assertIsNone(essay.score(raw,question(),FULL)['score'])

class EssayWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp;post=base.PracticeTests.post
    def test_conflicting_teacher_budget_stops_before_provider(self):
        p=self.post('/api/practice',dict(request_key='conflict',kind='essay',points=25,requirements=TASK)).json;root='/api/practice/'+str(p['id'])
        p=self.post(root+'/text',dict(transcript=FULL,verified=True,revision=p['revision'])).json
        p=self.post(root+'/prompt',dict(teacher_prompt='内容12分',revision=p['revision'])).json
        with patch('settings._open') as model:
            self.assertEqual(self.post(root+'/grade',dict(request_key='deny-conflict')).status_code,409);model.assert_not_called()
    def test_title_score_answer_one_call_no_reference_or_standard_and_refresh(self):
        p=self.post('/api/practice',dict(request_key='plain',kind='essay',points=25,requirements=TASK)).json
        self.assertIn('id',p,p);root='/api/practice/'+str(p['id'])
        p=self.post(root+'/text',dict(transcript=FULL,verified=True,revision=p['revision'])).json
        raw=json.dumps(receipt(FULL));response=json.dumps(dict(choices=[dict(message=dict(content=raw))])).encode()
        import settings
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(response)) as model:
            r=self.post(root+'/grade',dict(request_key='score'));self.assertEqual(r.status_code,202,r.json);self.app.extensions['grading_jobs'].drain();self.assertEqual(model.call_count,1)
            p=self.a.get(root).json;self.a.get(root);self.assertEqual(model.call_count,1)
        self.assertEqual(p['projection']['suggested_score_cents'],2500,p);self.assertIsNone(p['projection']['teacher_final_score_cents']);self.assertIsNone(p['standard_request'])
        self.assertEqual(self.post(root+'/grade',dict(request_key='foreign'),self.b).status_code,404)
        # A persisted teacher final is protected even if a caller bypasses the UI.
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn,conn:
            conn.execute('UPDATE reviews SET confirmed=1,score_override=24 WHERE submission_id=?',(p['submission_id'],))
        with patch('settings._open',side_effect=AssertionError('Confirmed score must not call model')):
            self.post(root+'/grade',dict(request_key='confirmed'));self.app.extensions['grading_jobs'].drain()
        with closing(sqlite3.connect(Path(self.tmp.name)/'dictation.sqlite3')) as conn:
            self.assertEqual(conn.execute('SELECT score_override FROM reviews WHERE submission_id=?',(p['submission_id'],)).fetchone()[0],24)

if __name__=='__main__':unittest.main()
