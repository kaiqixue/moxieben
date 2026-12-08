import copy,io,json,unittest
from unittest.mock import patch
import practice_direct as direct
import essay_bands as bands
from test_essay_bands import question,reply,TEXT
from scoring_snapshot import build
import settings,test_practice_workspace as base

class StageOneTests(unittest.TestCase):
    def test_word_boundaries_and_exemption_do_not_raise_weak_content(self):
        d=direct.definition(question(),'')
        for count,penalty in ((79,2),(80,2),(99,2),(100,1),(119,1),(120,0),(150,0),(151,1),(180,1),(181,2)):
            with self.subTest(count=count):self.assertEqual(direct.score(reply(),d,'word '*count)['score'],25-penalty)
        v=reply();v['components']['content'].update(score=6,band_id='b3',issues=[dict(kind='development',explanation='受控对照：实质发展不足，与词数独立')])
        self.assertEqual(direct.score(v,direct.definition(question(),'不按字数扣分'),'word '*40)['score'],21)
        with self.assertRaises(ValueError):direct.definition(dict(question(),points=12),'')
    def test_necessary_bad_quote_retains_other_dimensions_and_template_integrity(self):
        v=reply();v['components']['language'].update(score=8,band_id='b2',issues=[dict(kind='grammar',quote='invented',correction='changed',explanation='bad required quote')])
        r=direct.score(v,direct.definition(question(),''),TEXT)
        self.assertIsNone(r['score']);self.assertEqual(r['components'],dict(content=10,language=None,organization=5))
        import scoring_standards
        d=direct.definition(question(),'');d['policy']['essay_prompt_template']['text']+='tampered'
        with self.assertRaises(ValueError):scoring_standards.validate(d)
    def test_word_limits_and_waiver_execute(self):
        for task,text,expected in [
            ('Write an article of at least 180 words.','word '*190,25),
            ('Write an article in no more than 100 words.','word '*90,25),
            ('写一篇短文，至少180词。','word '*190,25),
            ('写一篇短文，不超过100词。','word '*90,25)]:
            with self.subTest(task=task):
                q=question();q['context']=task;d=direct.definition(q,'')
                self.assertEqual(direct.score(reply(),d,text)['score'],expected)
        d=direct.definition(question(),'本次练习不按字数扣分。')
        for n in (40,190):
            r=direct.score(reply(),d,'word '*n)
            self.assertEqual(r['score'],25);self.assertEqual(r['total_adjustments'],[])
    def test_conflicts_and_unknown_numeric_word_rules_do_not_fall_back(self):
        for task in ('Write 120–150 words and at least 180 words.',
                     'Write about 200 words.', '写一篇短文，字数控制在约200词。'):
            q=question();q['context']=task
            with self.subTest(task=task),self.assertRaises(ValueError):direct.definition(q,'')
        q=question();q['context']='Write 120–150 words.'
        d=direct.definition(q,'本次要求不超过100词。')
        self.assertIsNone(d['policy']['word_min']);self.assertEqual(d['policy']['word_max'],100)
    def test_frozen_template_and_snapshot_do_not_read_latest_file(self):
        q=question();d=direct.definition(q,'');before=direct.prompt(q,d,TEXT)
        with patch.object(bands.Path,'read_text',side_effect=AssertionError('latest template must not be read')):
            self.assertEqual(direct.prompt(q,d,TEXT),before)
            snap=build(q,dict(transcript=TEXT,teacher_edited=True),dict(definition=d,scoring_standard_id='synthetic',version=1),dict(model='mock'),prompt_version=__import__('writing_grading').V2_PROMPT_VERSION)
        self.assertEqual(snap['rendered_prompt'],before)
        self.assertEqual(snap['prompt_revision'],d['policy']['essay_prompt_template']['revision'])
    def test_cross_label_same_edit_is_not_two_reliable_penalties(self):
        v=reply();issue=dict(kind='grammar',quote='We was happy',correction='We were happy',explanation='Subject verb agreement')
        v['components']['language'].update(score=8,band_id='b2',issues=[issue])
        v['components']['organization'].update(score=3,band_id='b2',issues=[dict(issue,kind='cohesion')])
        r=direct.score(v,direct.definition(question(),''),TEXT)
        self.assertIsNone(r['score']);self.assertEqual(r['components']['language'],8);self.assertIsNone(r['components']['organization'])
        v['components']['organization']['issues']=[dict(kind='structure',quote='Best, Alex',explanation='Controlled independent structure issue')]
        r=direct.score(v,direct.definition(question(),''),TEXT)
        self.assertEqual(r['score'],21)
    def test_verified_issue_becomes_feedback_and_bad_optional_quote_only_hides_itself(self):
        v=reply();v['components']['language'].update(score=8,band_id='b2',issues=[dict(kind='grammar',quote='We was happy',correction='We were happy',explanation='Subject verb agreement')])
        v['comments']=[dict(quote='invented optional quote',explanation='bad',suggestion='hidden')]
        r=direct.score(v,direct.definition(question(),''),TEXT)
        self.assertEqual(r['score'],23);self.assertEqual(r['errors'][0]['suggestion'],'We were happy')
        self.assertEqual(r['discarded_annotations'],1)
        v['comments']=[dict(quote='We was happy at the book fair.',explanation='same edit',suggestion='We were happy at the book fair.')]
        self.assertEqual(len(direct.score(v,direct.definition(question(),''),TEXT)['errors']),1)
    def test_two_independent_edits_in_one_sentence_are_not_merged(self):
        text=TEXT.replace('We was happy at the book fair.','We was happy, and he enjoy the book fair.')
        v=reply();v['components']['language'].update(score=8,band_id='b2',issues=[
            dict(kind='grammar',quote='We was happy',correction='We were happy',explanation='受控独立主谓一致一'),
            dict(kind='grammar',quote='he enjoy the book fair',correction='he enjoys the book fair',explanation='受控独立主谓一致二')])
        r=direct.score(v,direct.definition(question(),''),text)
        self.assertEqual(r['score'],23);self.assertEqual(len(r['errors']),2)
        self.assertEqual(r['duplicate_annotations'],0)

class StageOneWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post
    def test_teacher_rules_frozen_request_feedback_refresh_and_upgrade(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        q='Write an article of at least 180 words about a school activity.'
        p=self.post('/api/practice',dict(request_key='s1',kind='essay',points=25,requirements=q)).json;root='/api/practice/'+str(p['id'])
        p=self.post(root+'/text',dict(transcript='We was happy. '+'word '*190,verified=True,revision=p['revision'])).json
        v=reply();v['components']['language'].update(score=8,band_id='b2',issues=[dict(kind='grammar',quote='We was happy.',correction='We were happy.',explanation='Subject verb agreement')])
        response=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(v)))])).encode()
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(response)) as provider:
            self.assertEqual(self.post(root+'/grade',dict(request_key='grade')).status_code,202)
            with patch.object(bands.Path,'read_text',side_effect=AssertionError('queued prompt must remain frozen')):
                self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
            self.assertEqual(p['projection']['suggested_score_cents'],2300,p.get('validation_failure'))
            self.assertEqual(len(p['native']['ai_result']['errors']),1)
            sent=json.loads(provider.call_args.args[0].data)['messages'][0]['content'][0]['text']
            self.assertEqual(p['history'][0]['input_snapshot']['rendered_prompt'],sent)
            self.assertIsNone(p['projection']['teacher_final_score_cents']);self.a.get(root);self.assertEqual(provider.call_count,1)
            old=copy.deepcopy(p)
            new=self.post(root+'/upgrade',dict(request_key='upgrade',revision=p['revision']));self.assertEqual(new.status_code,201,new.json)
            self.assertEqual(new.json['transcript'],p['transcript']);self.assertIsNone(new.json['projection']['suggested_score_cents'])
            self.assertFalse(new.json['binding']['standard']);self.assertEqual(self.a.get(root).json['history'],old['history'])
            self.assertEqual(self.post(root+'/upgrade',dict(request_key='upgrade',revision=p['revision'])).json['id'],new.json['id'])
            self.assertEqual(self.post(root+'/upgrade',dict(request_key='foreign',revision=p['revision']),client=self.b).status_code,404)
            self.assertEqual(self.post(root+'/upgrade',dict(request_key='stale',revision=-1)).status_code,409)
            self.assertEqual(provider.call_count,1)
    def test_conflicting_rules_fail_before_provider_and_keep_answer(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        with patch('settings._open') as provider:
            for i,task in enumerate(('Write 120–150 words and at least 180 words.','Write about 200 words.')):
                p=self.post('/api/practice',dict(request_key='bad-'+str(i),kind='essay',points=25,requirements=task)).json;root='/api/practice/'+str(p['id'])
                self.post(root+'/text',dict(transcript=TEXT,verified=True,revision=p['revision']))
                r=self.post(root+'/grade',dict(request_key='grade-bad-'+str(i)))
                self.assertGreaterEqual(r.status_code,400);self.assertEqual(self.a.get(root).json['transcript'],TEXT)
            provider.assert_not_called()

if __name__=='__main__':unittest.main()
