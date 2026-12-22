import json
import unittest
from unittest.mock import patch
import translation_points as points
import translation_grading as tr


def rules():
    return dict(mode='practice',step=50,penalty=50,reserve=100,reverse=200,isolated=100,
        keyword='enjoy',instructions='',points=[
            dict(description='他喜欢读书',quote='他喜欢阅读',keyword=False,amount=300,partial=150),
            dict(description='正确使用 enjoy',quote='喜欢',keyword=True,amount=100,partial=50)])


def reply():
    return dict(units=[
        dict(id='meaning0',level='full',quote='He enjoy read books',reason='含义完整',fix='',root=''),
        dict(id='keyword',level='partial',quote='enjoy read',root='r1',reason='动词搭配错误',fix='enjoy reading')],
        language=[dict(type='grammar',severity='major',quote='enjoy read',root='r1',reason='动词搭配错误',fix='enjoy reading')],
        polish=['可选表达'],feedback='请核对搭配',overall='normal',quote='',reason='',uncertainty=[])


class PointTests(unittest.TestCase):
    def setUp(self):
        self.q=dict(scoring_mode='translation',source_text='他喜欢阅读。',points=5,answer='He enjoys reading.')
        self.d=points.definition(self.q,rules())

    def run_score(self,v):
        return tr.score_v2_response(v,self.d,'He enjoy read books',self.q['source_text'])

    def test_rules(self):
        for change in (dict(step=100),dict(reserve=150),dict(reverse=201),dict(keyword='use')):
            with self.assertRaises(ValueError):points.definition(self.q,dict(rules(),**change))
        self.assertEqual(points.definition(self.q,dict(rules(),mode='exam'))['dimensions']['grammar'],100)

    def test_fusion_rechecks_keyword_and_keeps_old_prompts(self):
        v=reply()
        v['units'][1].update(level='full',quote='books',root='',fix='')
        v['language']=[]
        self.assertFalse(self.run_score(v)['can_adopt'])
        v['units'][1]['quote']='enjoy'
        self.assertEqual(self.run_score(v)['suggested_score'],5)
        for version in (points.LEGACY,points.V2):
            prior=points.definition(self.q,rules(),version=version)
            self.assertNotEqual(tr.prompt_v2(self.q,self.d,'answer'),tr.prompt_v2(self.q,prior,'answer'))
            v['units'][1]['quote']='books'
            self.assertTrue(tr.score_v2_response(v,prior,'He enjoy read books',self.q['source_text'])['can_adopt'])

    def test_fusion_compares_whole_edits_with_distinct_ids(self):
        self.d=points.definition(self.q,rules(),version=points.V3)
        v=reply()
        v['language'][0].update(quote='read',fix='reading',root='l1')
        self.assertEqual(self.run_score(v)['suggested_score'],4.5)
        v['language'][0].update(quote='He enjoy',fix='He enjoys')
        self.assertFalse(self.run_score(v)['can_adopt'])
        v['units'][0].update(quote='read',fix='reading',root='meaning0',level='partial')
        self.assertIsNone(self.run_score(v)['suggested_score'])

    def test_dedup_and_limits(self):
        v=reply()
        self.assertEqual(self.run_score(v)['suggested_score'],4.5)
        for n,quote in enumerate(('He','books','read')):
            v['language'].append(dict(v['language'][0],quote=quote,root='different'+str(n)))
        self.assertEqual(self.run_score(v)['suggested_score'],3.5)
        v['language'][1]['severity']='minor'
        v['language'].pop()
        self.assertEqual(self.run_score(v)['suggested_score'],4)
        v['units'][0].update(level='unknown',quote='')
        r=self.run_score(v)
        self.assertIsNone(r['suggested_score'])
        self.assertEqual(r['criteria_results'][0]['awarded_points_cents'],50)

    def test_caps(self):
        for tag,cap in [('reverse',200),('isolated',100),('unrelated',0),('copy',0)]:
            r=self.run_score(dict(reply(),overall=tag,quote='He',reason='严重错误测试'))
            self.assertFalse(r['can_adopt'])
            self.assertEqual(r['capped_suggestion_cents'],cap)
        with self.assertRaises(ValueError):self.run_score(dict(reply(),overall='reverse',quote='invented',reason='错误'))

    def test_teacher_only(self):
        from test_practice_workspace import PracticeTests
        import settings
        PracticeTests.setUp(self)
        post=lambda path,body,client=None:PracticeTests.post(self,path,body,client)
        ids=[post('/api/tasks',dict(name='评分测试',questions=[dict(self.q,number=1,kind='sentence')]),client).json['questions'][0]['id'] for client in (self.a,self.b)]
        path='/api/questions/'+str(ids[0])+'/'
        lib='personal-translations?keyword=enjoy'
        self.assertEqual(len(post(path+'personal-translations',dict(keyword='enjoy',answer='He enjoys reading.',basis='动名词')).json['items']),1)
        self.assertEqual(self.b.get('/api/questions/'+str(ids[1])+'/'+lib).json['items'],[])
        self.assertEqual(self.a.get(path+'personal-translations?keyword=read').json['items'],[])
        rev=self.a.get(path+'scoring-standard').json['binding_revision']
        with patch('settings.read_ai_review',return_value=dict(base_url='https://mock.invalid',api_key='offline',model='fake')),patch('settings._chat',return_value=json.dumps(dict(points=rules()['points']))) as chat:
            for _ in range(2):
                r=post(path+'points-draft',dict(expected_revision=rev,rules={k:v for k,v in rules().items() if k!='points'},confirm_send=True))
                self.assertEqual(r.status_code,200,r.json)
            self.assertEqual(chat.call_count,1)
        data=dict(points_rules=rules(),expected_revision=rev,fusion=True)
        r=post(path+'scoring-standard/classroom',data)
        self.assertEqual(r.status_code,200,r.json)
        self.assertEqual(post(path+'scoring-standard/classroom',data).status_code,409)
        self.assertEqual(self.a.get(path+'scoring-standard').json['standard']['definition'],self.d)

    def test_practice_preview_never_grants_adoption(self):
        self.d=points.definition(self.q,rules(),version=points.V3)
        v=reply()
        v['units'][1]['root']=''
        r=self.run_score(v)
        self.assertEqual(r['practice_preview_cents'],450)
        self.assertFalse(r['can_adopt'])
        self.assertIsNone(r['suggested_score_cents'])
        v['language'].append(dict(v['language'][0],root='l2',quote='He',fix='They'))
        self.assertEqual(self.run_score(v)['practice_preview_cents'],400)
        self.d=points.definition(self.q,dict(rules(),mode='exam'),version=points.V3)
        self.assertNotIn('practice_preview_cents',self.run_score(v))
        self.d=points.definition(self.q,rules(),version=points.V3)
        v['language']=[]
        self.assertEqual(self.run_score(v)['suggested_score_cents'],450)
        self.assertEqual(v['units'][1]['root'],'')
        v['units'][0]['level']='unknown'
        self.assertNotIn('practice_preview_cents',self.run_score(v))

    def test_call_budget_and_unknown(self):
        import os,sqlite3,scoring_standards as standards
        from unittest.mock import Mock
        from contextlib import closing
        with closing(sqlite3.connect(':memory:')) as db, patch.dict(os.environ,TRANSLATION_ACCEPTANCE_TASK='7'):
            db.execute('CREATE TABLE questions(id INTEGER)')
            db.execute('CREATE TABLE reviews(id INTEGER)')
            standards.migrate(db)
            for kind,limit in [('rubric',3),('photo',23),('score',72)]:
                for i in range(limit):
                    standards.reserve_call(db,lambda:'now',(7,kind,str(i)),'sig')
                with self.assertRaises(ValueError):standards.reserve_call(db,lambda:'now',(7,kind,'extra'),'sig')
            self.assertEqual(db.execute('SELECT count(*) FROM classroom_calls').fetchone()[0],98)
            db.commit()
            send=Mock(side_effect=TimeoutError())
            for _ in range(2):
                with self.assertRaises(ValueError):
                    standards.classroom_call(lambda:db,lambda:'now',8,'photo','1','sig',send)
            self.assertEqual(send.call_count,1)

    def test_preview_keeps_receipt_and_rejects_english_anchor(self):
        options=rules()
        raw=dict(points=options.pop('points'))
        raw['points'][0].update(amount=400,partial=75)
        original=json.dumps(raw)
        preview=points.draft_preview(raw,self.q,options)
        self.assertEqual(json.dumps(raw),original)
        self.assertTrue(preview['changes'])
        points.definition(self.q,dict(options,points=preview['points']))
        exam=points.draft_preview(raw,self.q,dict(options,mode='exam'))
        self.assertEqual(exam['points'],raw['points'])
        raw['points'][0]['quote']='He enjoys reading'
        preview=points.draft_preview(raw,self.q,options)
        self.assertEqual(preview['points'][0]['quote'],'')
        with self.assertRaises(ValueError):points.definition(self.q,dict(options,points=preview['points']))

    def test_invalid_judgment_isolated_without_guessing_or_billing(self):
        for case in ('duplicate','partial','note'):
            v=reply()
            if case=='duplicate':v['units'][1]['id']='meaning0'
            if case=='partial':v['units'][0]['level']='unsupported'
            if case=='note':v['uncertainty']=[dict(quote='He',reason='指代待确认')]
            r=self.run_score(v)
            self.assertFalse(r['can_adopt'])
            self.assertIsNone(r['suggested_score'])
            self.assertTrue(r['review_reason'])
            if case=='partial':self.assertEqual(r['criteria_results'][0]['awarded_points_cents'],50)

    def test_no_full_credit_from_root_collision(self):
        self.d=points.definition(self.q,rules(),version=points.V3)
        v=reply()
        v['units'][0].update(level='none',root='r1',reason='核心信息未翻译')
        result=self.run_score(v)
        self.assertFalse(result['can_adopt'])
        self.assertIsNone(result['criteria_results'][1]['awarded_points_cents'])
        self.assertIsNone(result['suggested_score'])
        v=reply()
        v['units'][1]['root']=''
        self.assertIsNone(self.run_score(v)['suggested_score'])
        self.assertEqual(self.run_score('```json\n'+json.dumps(reply())+'\n```')['suggested_score'],4.5)

    def test_local_edit_ids_and_dedup(self):
        v=reply()
        for item in v['units']+v['language']:
            del item['root']
        v['language'][0].update(quote='read',fix='reading')
        r=self.run_score(v)
        self.assertEqual(r['suggested_score'],4.5)
        self.assertEqual(len(r['errors']),1)
        self.assertNotIn('root',v['units'][1])
        v['language'].append(dict(v['language'][0],quote='He enjoy',fix='He enjoys',root=''))
        r=self.run_score(v)
        self.assertEqual(r['suggested_score'],4)
        self.assertEqual([e['student_segment'] for e in r['errors']],['read','enjoy'])
        self.assertEqual(len({e['root_cause_id'] for e in r['errors']}),2)
        v['language'][0]['fix']='to read'
        conflict=self.run_score(v)
        self.assertFalse(conflict['can_adopt'])
        self.assertIn('「read」',conflict['review_reason'])
        v['units'][0].update(level='partial',quote='read',fix='reading')
        self.assertFalse(self.run_score(v)['can_adopt'])

    def test_split_independent_edits_preserves_the_full_correction(self):
        answer="at New Year's Day"
        a,b,fix=points._remaining_edit(answer,0,len(answer),"on Lunar New Year's Day",
                                       (3,len(answer),"Lunar New Year's Day"))
        self.assertEqual((answer[a:b],fix),('at','on'))
        self.assertEqual(answer[:a]+fix+answer[b:3]+"Lunar New Year's Day","on Lunar New Year's Day")
        self.assertIsNone(points._remaining_edit(answer,0,len(answer),"on another day",
                                                (3,len(answer),"Lunar New Year's Day")))
        v=reply()
        v['language'][0].update(quote='He enjoy read',fix='He enjoys reading',root='l1')
        self.assertEqual(self.run_score(v)['suggested_score'],4)
        v['language'][0]['fix']='He enjoys to read'
        self.assertIsNone(self.run_score(v)['suggested_score'])

    def test_distinct_time_and_action_require_two_real_locations(self):
        q=dict(self.q,source_text='他在农历新年当天当即签约。（spot）',answer='He signed on the spot on Lunar New Year.')
        spec=dict(rules(),keyword='spot',points=[
            dict(description='事件发生在农历新年当天',quote='农历新年当天',amount=50,partial=0,keyword=False),
            dict(description='签约',quote='签约',amount=200,partial=100,keyword=False),
            dict(description='当即',quote='当即',amount=50,partial=0,keyword=False),
            dict(description='正确使用 spot 表达当场',quote='spot',amount=100,partial=50,keyword=True)])
        v=dict(reply(),language=[],units=[
            dict(id='meaning0',level='partial',quote='on Lunar New Year',fix="on Lunar New Year's Day",reason='时间有争议'),
            dict(id='meaning1',level='partial',quote='spotted it',fix='signed it',reason='动作不对'),
            dict(id='meaning2',level='full',quote='at once',fix='',reason='时间明确'),
            dict(id='keyword',level='none',quote='spotted',fix='on the spot',reason='误作发现')])
        def run(mode='practice',version=points.VERSION):
            d=points.definition(q,dict(spec,mode=mode),version=version)
            answer='He spotted it at once '+v['units'][0]['quote']
            return tr.score_v2_response(v,d,answer,q['source_text'])
        self.assertFalse(run('exam')['can_adopt'])
        self.assertFalse(run(version=points.V4)['can_adopt'])
        r=run()
        self.assertEqual(r['suggested_score'],3)
        self.assertEqual([e['student_segment'] for e in r['errors']],['at once','spotted'])
        self.assertEqual(v['units'][-1]['quote'],'spotted')
        v['units'][0]['quote']="on New Year's Day"
        self.assertEqual(run()['suggested_score'],2.5)
        v['units'][0]['quote']='during Lunar New Year'
        self.assertFalse(run()['can_adopt'])
        v['units'][0]['level']='full'
        v['units'][2].update(level='none',quote='spotted',fix='on the spot')
        self.assertFalse(run()['can_adopt'])

    def test_historical_ambiguous_award_not_adoptable(self):
        r=self.run_score(reply())
        points.flag_conflicts(r)
        self.assertTrue(r['can_adopt'])
        r['unit_judgments'][0].update(level='partial',root='r1')
        points.flag_conflicts(r)
        self.assertFalse(r['can_adopt'])
        self.assertIsNone(r['suggested_score'])

    def test_legacy_language_notes_need_evidence_before_adoption(self):
        r=self.run_score(reply())
        self.assertTrue(r.pop('language_judgments'))
        self.assertTrue(points.flag_conflicts(r))
        self.assertFalse(r['can_adopt'])
        self.assertIsNone(r['suggested_score_cents'])

    def test_transcription_keeps_only_unambiguous_translation(self):
        from scoring_workflow import _parse_transcribe_reply
        questions=[dict(id=n,number=n,scoring_mode='translation') for n in range(1,4)]
        item=dict(number=1,student_answer='He enjoy read books',status='readable',note='')
        for extra in (dict(note='插入位置不清'),dict(student_answer='[UNCLEAR]'),dict(status='unclear'),dict(status=None)):
            items=[item,dict(item,number=2,**extra),dict(item,number=3),dict(item,number=3)]
            self.assertEqual(_parse_transcribe_reply(json.dumps(dict(items=items)),questions),{1:item['student_answer']})
