import copy,unittest,io,json
from unittest.mock import patch
import practice_direct as direct
import essay_bands as bands
import scoring_contract as contract
import settings,test_practice_workspace as base

QUESTION='Write an email to Sam. Describe a school activity, explain why you enjoyed it, and invite Sam next time.'
TEXT='Dear Sam, We was happy at the book fair. '+('We helped younger readers choose suitable books. '*19)+' Best, Alex'
def question():return dict(kind='essay',scoring_mode='strict',points=25,context=QUESTION,answer='',writing_config={})
def reply():
    return dict(components={k:dict(band_id='b1',score=n,reason='完成任务且质量好',issues=[]) for k,n in [('content',10),('language',10),('organization',5)]},status='normal',feedback='合成评语',priority_action='先检查作答',comments=[],radar={k:90 for k in bands.RADAR})
class EssayBandTests(unittest.TestCase):
    def setUp(self):self.d=direct.definition(question(),'')
    def score(self,v=None,text=TEXT):return direct.score(v or reply(),self.d,text)
    def test_version_freezes_real_bands_and_half_point_precision(self):
        self.assertEqual(self.d['source_metadata']['source_version'],bands.VERSION)
        self.assertEqual(len(self.d['score_bands']['content']),5)
        v=reply();v['components']['language'].update(band_id='b2',score=8.5)
        self.assertEqual(self.score(v)['score'],23.5)
        v['components']['language']['score']=8.25
        with self.assertRaises(ValueError):self.score(v)
        v['components']['language'].update(band_id='b1',score=8.5)
        with self.assertRaises(ValueError):self.score(v)
    def test_program_word_adjustment_is_separate_and_storage_is_exact(self):
        for n,penalty in [(79,2),(99,2),(100,1),(119,1),(120,0),(150,0),(151,1),(180,1),(181,2)]:
            with self.subTest(n=n):
                r=self.score(text=' '.join(['word']*n))
                self.assertEqual(r['word_count'],n);self.assertEqual(r['score'],25-penalty)
                self.assertEqual(r['components'],dict(content=10,language=10,organization=5))
                self.assertEqual(r['total_adjustment_cents'],-penalty*100)
                contract.result_for_storage('essay',r,25)
    def test_shanghai_limits_are_frozen_and_apply_only_below_thresholds(self):
        q=question()
        q['writing_config']=json.dumps(dict(profile='shanghai-essay',word_min=120,word_max=150))
        d=direct.definition(q,'')
        for words,language,organization,total in [(69,8,5,10),(70,8,5,18),(120,7.5,3,17.5),(120,8,5,20)]:
            with self.subTest(words=words,language=language):
                v=reply()
                v['components']['content'].update(band_id='b2',score=7)
                v['components']['language'].update(band_id='b2',score=language)
                r=direct.score(v,d,' '.join(['word']*words))
                self.assertEqual(r['components']['organization'],organization)
                self.assertEqual(r['component_reviews']['organization']['score_cents'],organization*100)
                self.assertEqual(r['score'],total)
                contract.result_for_storage('essay',r,25)
        self.assertEqual(self.score(text='word '*69)['score'],23)
        self.assertEqual(direct.score(reply(),direct.definition(q,'80–100词'),'word '*69)['score'],24)

    def test_explicit_word_range_overrides_default(self):
        q=question();q['context']+=' Write 80–100 words.';d=direct.definition(q,'')
        self.assertEqual(d['policy']['word_min'],80)
        self.assertEqual(direct.score(reply(),d,' '.join(['word']*90))['score'],25)
    def test_grammar_and_omission_stay_in_own_dimensions(self):
        v=reply();v['components']['content'].update(band_id='b3',score=6,issues=[dict(kind='task_omission',task_quote='invite Sam next time',explanation='没有邀请')]);v['components']['language'].update(band_id='b2',score=8,issues=[dict(kind='grammar',quote='We was happy',correction='We were happy',explanation='主谓一致')])
        r=self.score(v);self.assertEqual(r['components'],dict(content=6,language=8,organization=5))
        self.assertEqual(r['score'],19)
        v['components']['organization'].update(band_id='b2',score=3,issues=copy.deepcopy(v['components']['language']['issues']))
        r=self.score(v);self.assertIsNone(r['score']);self.assertEqual(r['components']['content'],6);self.assertEqual(r['components']['language'],8);self.assertIsNone(r['components']['organization'])
    def test_bad_optional_comments_and_radar_do_not_block_scores(self):
        v=reply();v.update(comments=[dict(quote='invented',explanation='bad',suggestion='bad')],radar={'grammar':True})
        r=self.score(v);self.assertEqual(r['score'],25);self.assertEqual(r['discarded_annotations'],1);self.assertEqual(r['radar_indicators'],{})
    def test_vocabulary_quality_note_does_not_require_a_grammar_correction(self):
        v=reply();v['components']['language'].update(score=9.5,issues=[dict(kind='vocabulary',quote='book fair',explanation='实际词汇质量评价，不是语法纠错')])
        self.assertEqual(self.score(v)['score'],24.5)
    def test_holistic_calibration_is_frozen_and_prompt_has_no_per_error_penalty(self):
        self.assertIn('holistic-quality-20261208',self.d['source_metadata']['notes'])
        rules=' '.join(self.d['policy']['special_cases'])
        for phrase in ('要点齐全不等于内容满分','影响理解的程度','有分段不等于组织满分','连接词数量'):
            self.assertIn(phrase,rules)
        p=direct.prompt(question(),self.d,TEXT)
        self.assertIn('与相邻档比较',p)
        self.assertNotIn('"deductions"',p)
        self.assertNotIn('每错',p)
    def test_neutral_prompt_has_no_prefilled_marks_bands_or_radar(self):
        import re
        q=question();q['answer']='A different reference activity, not a required template.'
        d=direct.definition(q,'内容要紧扣题目')
        p=direct.prompt(q,d,TEXT)
        self.assertFalse(re.search(r'"score"\s*:\s*\d',p))
        self.assertFalse(re.search(r'"band_id"\s*:\s*"b[1-5]"',p))
        self.assertFalse(re.search(r'"(?:relevance|development|vocabulary|grammar|variety|coherence|structure)"\s*:\s*90',p))
        data=json.loads(p.split('\n数据：',1)[1])
        self.assertEqual(data['student_answer'],TEXT)
        self.assertEqual(data['reference'],q['answer'])
        self.assertEqual(data['teacher_requirements'],'内容要紧扣题目')
        self.assertEqual(data['prompt_revision'],bands.PROMPT_REVISION)
        self.assertEqual(data['rules'],d['policy']['special_cases'])
        for phrase in ('AI建议评分','不为凑齐评语编造问题','必要的信息关系','score允许为null','尚未配置等级映射'):
            self.assertIn(phrase,p)
    def test_language_bands_distinguish_readability_and_control_without_moving_budgets(self):
        by_id={b['id']:b for b in self.d['score_bands']['language']}
        self.assertIn('基础结构总体稳定',by_id['b2']['description'])
        self.assertIn('基本表意清楚或可辨',by_id['b3']['description'])
        self.assertIn('多处反复出现',by_id['b3']['description'])
        self.assertEqual(self.d['dimensions'],dict(content=1000,language=1000,organization=500))
        self.assertEqual([(b['id'],b['min_score_cents'],b['max_score_cents']) for b in self.d['score_bands']['language']],
                         [('b5',0,299),('b4',300,499),('b3',500,699),('b2',700,899),('b1',900,1000)])
        p=direct.prompt(question(),self.d,TEXT)
        self.assertIn('能读懂不是进入较高档位的充分条件',p)
        self.assertIn('尝试复杂句式不能自动抵消基础错误',p)
    def test_three_language_controls_keep_other_dimensions_and_frozen_definition(self):
        from pathlib import Path
        from writing_grading import word_count
        fixture=json.loads((Path(__file__).parent/'tests/fixtures/essay_language_control.json').read_text(encoding='utf8'))
        q=question();q['context']=fixture['question'];d=direct.definition(q,'');frozen=copy.deepcopy(d)
        # These are controlled protocol replies, not measured model judgments.
        for case,n,band in zip(fixture['cases'],[6.5,8,7.5],['b3','b2','b2']):
            with self.subTest(case_id=case['case_id']):
                text=case['student_answer'];self.assertTrue(120<=word_count(text)<=150)
                v=reply();v['components']['content'].update(score=8,band_id='b2');v['components']['organization'].update(score=3.5,band_id='b2')
                v['components']['language'].update(score=n,band_id=band,reason=case['expected_language_behavior'])
                r=direct.score(v,d,text);self.assertEqual(r['components'],dict(content=8,language=n,organization=3.5))
                self.assertEqual(r['score'],11.5+n);contract.result_for_storage('essay',r,25)
                payload=json.loads(direct.prompt(q,d,text).split('\n数据：',1)[1])
                self.assertEqual(payload['student_answer'],text)
                self.assertNotIn('expected_language_behavior',payload)
        self.assertEqual(d,frozen)
    def test_sentence_annotations_after_ten_are_kept_and_bad_optional_item_does_not_block(self):
        text=' '.join(f'In scene {i}, we was ready.' for i in range(14))
        v=reply();v['comments']=[dict(quote=f'In scene {i}, we was ready.',explanation='合成主谓一致纠错',suggestion=f'In scene {i}, we were ready.',advanced='') for i in range(14)]
        v['comments'].insert(4,dict(quote='invented',explanation='bad',suggestion='hidden'))
        r=self.score(v,text=text)
        self.assertEqual(len(r['errors']),14)
        self.assertTrue(any('scene 13,' in e['quote'] for e in r['errors']))
        self.assertEqual(r['discarded_annotations'],1)
        # Comments never participate in band arithmetic (word adjustment apart).
        clean=copy.deepcopy(v);clean['comments']=[]
        self.assertEqual(r['score'],self.score(clean,text=text)['score'])
        legacy=copy.deepcopy(self.d);legacy['source_metadata']['source_version']=direct.NATURAL_SCORE_VERSION
        old=dict(scores=dict(content=10,language=10,organization=5),comments=[e for e in v['comments'] if e['quote']!='invented'])
        self.assertEqual(len(direct.score(old,legacy,text)['errors']),10)
    def test_duplicate_optional_edits_count_once_without_changing_band_score(self):
        v=reply();v['components']['language'].update(band_id='b2',score=7,reason='多处小错但全文可读，有句式变化')
        v['comments']=[
            dict(quote='We was happy',explanation='主谓一致',suggestion='We were happy'),
            dict(quote='We was happy at the book fair.',explanation='同一处主谓一致，引用范围不同',suggestion='We were happy at the book fair.'),
            dict(quote='book fair',explanation='另一处独立用词建议',suggestion='reading event'),
            dict(quote='invented',explanation='坏可选批注',suggestion='hidden')]
        r=self.score(v)
        self.assertEqual(r['score'],22)
        self.assertEqual(len(r['errors']),2)
        self.assertEqual(r['duplicate_annotations'],1)
        self.assertEqual(r['discarded_annotations'],1)
    def test_approved_half_point_calibration_does_not_become_a_fixed_score(self):
        # Controlled judgments: verify transport/arithmetic, not model quality.
        for content,language,organization in [(7.5,7,3),(9.5,9,4.5),(7.5,5.5,3),(6,9,4)]:
            with self.subTest(scores=(content,language,organization)):
                v=reply()
                for dim,n in [('content',content),('language',language),('organization',organization)]:
                    band=next(b for b in self.d['score_bands'][dim] if b['min_score_cents']<=n*100<=b['max_score_cents'])
                    v['components'][dim].update(score=n,band_id=band['id'])
                r=self.score(v);self.assertEqual(r['score'],content+language+organization)
                contract.result_for_storage('essay',r,25)
    def test_format_and_optional_fragment_never_count_as_organization_or_required(self):
        v=reply();v['components']['content'].update(score=9.5,issues=[dict(kind='format',explanation='缺称呼')])
        self.assertEqual(self.score(v)['components'],dict(content=9.5,language=10,organization=5))
        q=question();q['context']='Write an email about an activity. You may also explain why you liked it.'
        v['components']['content'].update(score=8,band_id='b2',issues=[dict(kind='task_omission',task_quote='explain why you liked it',explanation='未写选答')])
        r=direct.score(v,direct.definition(q,''),TEXT);self.assertIsNone(r['score']);self.assertIn('选答',r['pending_dimensions']['content'])
    def test_severe_status_alone_cannot_override_completed_open_task(self):
        q=question();q['context']='Write 120–150 words arguing for or against a school phone ban. Give two reasons and propose a compromise.'
        text=('I oppose a complete school phone ban. Phones help students contact their families when plans change, '
              'and they also provide useful learning tools. For example, we can check unfamiliar words or photograph '
              'instructions after asking a teacher. These benefits do not mean that we should use phones throughout '
              'every lesson. Notifications can distract students, and recording classmates without permission is unfair. '
              'A sensible compromise would be to keep phones in our bags during teaching, while allowing their use '
              'for approved activities and urgent calls. Teachers could explain the rules clearly and discuss repeated '
              'problems with families. This approach would protect concentration without removing helpful technology. '
              'Students would learn to make responsible choices instead of simply obeying a total ban every school day.')
        from writing_grading import word_count
        self.assertEqual(word_count(text),122)
        d=direct.definition(q,'');v=reply()
        self.assertEqual(direct.score(v,d,text)['score'],25)
        for status in ('off_topic','opposite'):
            v['status']=status;r=direct.score(v,d,text)
            self.assertIsNone(r['score']);self.assertFalse(r['can_adopt'])
            self.assertEqual(r['components'],dict(content=10,language=10,organization=5))
            self.assertEqual(r['total_adjustments'],[])
            self.assertIn('overall',r['pending_dimensions'])
            contract.result_for_storage('essay',r,25)
            v['components']['content']['issues']=[dict(kind='content_error',task_quote=q['context'],quote='I oppose a complete school phone ban.',explanation='合成错误标记，与满档判断矛盾')]
            self.assertIsNone(direct.score(v,d,text)['score'])
            v['components']['content']['issues']=[]
    def test_severe_status_requires_consistent_content_band_and_locatable_basis(self):
        v=reply();v['components']['content'].update(band_id='b5',score=1,reason='合成：全文偏离明确任务',issues=[])
        for status in ('off_topic','opposite'):
            v['status']=status
            self.assertIsNone(self.score(v)['score'])
            v['components']['content']['issues']=[dict(kind='content_error',task_quote='invented task',quote='We was happy',explanation='合成错误依据')]
            self.assertIsNone(self.score(v)['score'])
            v['components']['content']['issues']=[dict(kind='content_error',task_quote=QUESTION,quote='invented student sentence',explanation='合成伪引文')]
            self.assertIsNone(self.score(v)['score'])
            v['components']['content']['issues']=[]
    def test_open_stance_cannot_authorize_severe_cap_from_real_quotes(self):
        q=question();q['context']='Write 120-150 words arguing for or against a school phone ban. Give two reasons and propose a compromise.'
        text=('I oppose a complete phone ban at school. Phones help students contact their families when plans change, '
              'and they also provide learning tools. For example, we can check unfamiliar words or photograph '
              'instructions after asking a teacher. These benefits do not mean that we should use phones throughout '
              'every lesson. Notifications can distract students, and recording classmates without permission is unfair. '
              'A sensible compromise would be to keep phones in our bags during teaching, while allowing their use '
              'for approved activities and urgent calls. Teachers could explain the rules clearly and discuss repeated '
              'problems with families. This approach would protect concentration without removing helpful technology. '
              'Students would learn to make responsible choices instead of simply obeying a total ban each school day.')
        from writing_grading import word_count
        self.assertEqual(word_count(text),122)
        d=direct.definition(q,'');v=reply()
        self.assertEqual(direct.score(v,d,text)['score'],25)
        v['components']['content'].update(band_id='b5',score=1,reason='应支持禁令但作答反对',issues=[dict(kind='content_error',task_quote='arguing for or against a school phone ban',quote='I oppose a complete phone ban at school.',explanation='应支持禁令但作答反对')])
        for status in ('off_topic','opposite'):
            v['status']=status;r=direct.score(v,d,text)
            self.assertIsNone(r['score']);self.assertFalse(r['can_adopt'])
            self.assertEqual(r['components'],dict(content=1,language=10,organization=5))
            self.assertEqual(r['total_adjustments'],[])
            self.assertIn('双向立场',r['pending_dimensions']['overall'])
            contract.result_for_storage('essay',r,25)
        # Even a genuinely unrelated answer to this open task needs confirmation
        # for the exceptional cap; this narrow guard does not infer meaning.
        v['status']='off_topic'
        v['components']['content']['issues'][0].update(quote='This article explains how mountains form.',explanation='合成：文章只描述地质，不涉及手机禁令')
        unrelated='This article explains how mountains form. '+('Pressure moves rocks deep below the surface. '*18)
        r=direct.score(v,d,unrelated)
        self.assertIsNone(r['score']);self.assertIn('双向立场',r['pending_dimensions']['overall'])
    def test_supported_severe_status_and_short_text_keep_existing_rules(self):
        for status,limit in [('off_topic',0),('opposite',5)]:
            q=question();q['context']='Write an email inviting Sam to a reading activity.'
            text='Sam, I refuse to invite you to any reading activity. '+('This letter tells you to stay away. '*18)
            if status=='off_topic':text='This article explains how mountains form. '+('Pressure moves rocks deep below the surface. '*18)
            v=reply();v['status']=status
            v['components']['content'].update(band_id='b5',score=1,reason='合成：全文与明确任务不符',issues=[dict(kind='content_error',task_quote=q['context'],quote=text.split('. ')[0]+'.',explanation='合成：所写内容未完成题面交际任务')])
            r=direct.score(v,direct.definition(q,''),text)
            self.assertEqual(r['score'],limit);contract.result_for_storage('essay',r,25)
            v['comments']=[dict(quote='invented optional comment',explanation='bad',suggestion='bad')]
            self.assertEqual(direct.score(v,direct.definition(q,''),text)['score'],limit)
        r=self.score(text=' '.join(['word']*50));self.assertEqual(r['components']['content'],2);self.assertEqual(r['score'],15)
        self.assertTrue(r['short_text_additional_downgrade_deferred'])
    def test_unverified_copy_and_uncertainty_never_fabricate_zero(self):
        v=reply();v['status']='copied';self.assertIsNone(self.score(v)['score'])
        v['status']='uncertain';self.assertIsNone(self.score(v)['score'])
    def test_total_adjustment_cannot_be_forged_on_old_results(self):
        r=dict(score=24,components=dict(content=10,language=10,organization=5),total_adjustment_cents=-100)
        with self.assertRaises(contract.ContractError):contract.result_for_storage('essay',r,25)
class EssayBandWorkflowTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post
    def test_full_sentence_comments_persist_and_refresh_never_recharges(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        p=self.post('/api/practice',dict(request_key='sentence-comments',kind='essay',points=25,requirements=QUESTION)).json
        root='/api/practice/'+str(p['id'])
        text=' '.join(f'In scene {i}, we was ready.' for i in range(14))
        self.post(root+'/text',dict(transcript=text,verified=True,revision=p['revision']))
        v=reply();v['comments']=[dict(quote=f'In scene {i}, we was ready.',explanation='合成纠错',suggestion=f'In scene {i}, we were ready.',advanced='') for i in range(14)]
        v['comments'].append(dict(quote='invented optional quote',explanation='bad',suggestion='hidden'))
        body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(v)))] )).encode()
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(body)) as provider:
            self.assertEqual(self.post(root+'/grade',dict(request_key='initial')).status_code,202)
            self.app.extensions['grading_jobs'].drain()
            for _ in range(2):
                p=self.a.get(root).json
                self.assertEqual(len(p['native']['ai_result']['errors']),14)
                self.assertIsNotNone(p['projection']['suggested_score_cents'])
                self.assertIsNone(p['projection']['teacher_final_score_cents'])
            self.assertEqual(provider.call_count,1)
    def test_contradictory_severe_flag_persists_without_false_zero_or_recharge(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        p=self.post('/api/practice',dict(request_key='severe-guard',kind='essay',points=25,requirements=QUESTION)).json
        root='/api/practice/'+str(p['id'])
        self.post(root+'/text',dict(transcript=TEXT,verified=True,revision=p['revision']))
        v=reply();v['status']='off_topic'
        body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(v)))] )).encode()
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(body)) as provider:
            self.assertEqual(self.post(root+'/grade',dict(request_key='initial')).status_code,202)
            self.app.extensions['grading_jobs'].drain()
            for _ in range(2):
                p=self.a.get(root).json
                self.assertIsNone(p['projection']['suggested_score_cents'])
                self.assertIsNone(p['projection']['teacher_final_score_cents'])
                self.assertEqual(p['native']['ai_result']['components'],dict(content=10,language=10,organization=5))
                self.assertIn('严重',p['native']['ai_result']['review_reason'])
            self.assertEqual(provider.call_count,1)
    def test_partial_band_receipt_can_be_rechecked_locally_once_without_recharging(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        p=self.post('/api/practice',dict(request_key='local-band',kind='essay',points=25,requirements=QUESTION)).json;root='/api/practice/'+str(p['id'])
        p=self.post(root+'/text',dict(transcript=TEXT,verified=True,revision=p['revision'])).json
        real=bands.score
        def old_partial(*a):
            r=real(*a);r.update(score=None,can_adopt=False,partial_result=True,needs_teacher_review=True,review_reason='旧版本把词汇评价当成语法纠错');r['components']['language']=None;return r
        body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(reply())))] )).encode()
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open',return_value=io.BytesIO(body)) as provider:
            with patch('essay_bands.score',side_effect=old_partial):
                self.assertEqual(self.post(root+'/grade',dict(request_key='initial')).status_code,202);self.app.extensions['grading_jobs'].drain()
            p=self.a.get(root).json;a=p['history'][0];request=dict(attempt_id=a['id'],expected_input_hash=a['input_hash'],revision=p['revision'])
            r=self.post(root+'/recheck-writing-result',request);self.assertEqual(r.status_code,200,r.json)
            self.assertEqual(r.json['projection']['suggested_score_cents'],2500);self.assertIsNone(r.json['projection']['teacher_final_score_cents'])
            self.assertEqual(self.post(root+'/recheck-writing-result',request).status_code,200);self.assertEqual(provider.call_count,1)
    def test_once_persists_adjustment_radar_and_refresh_without_writing_formal_grade(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        p=self.post('/api/practice',dict(request_key='bands',kind='essay',points=25,requirements=QUESTION)).json
        root='/api/practice/'+str(p['id'])
        with patch('settings.read_ai_review',return_value=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')),patch('settings._open') as provider:
            self.assertNotEqual(self.post(root+'/grade',dict(request_key='empty')).status_code,202);self.assertEqual(provider.call_count,0)
            p=self.post(root+'/text',dict(transcript=' '.join(['word']*110),verified=True,revision=p['revision'])).json
            provider.return_value=io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(reply())))] )).encode())
            self.assertEqual(self.post(root+'/grade',dict(request_key='first')).status_code,202)
            self.app.extensions['grading_jobs'].drain();p=self.a.get(root).json
            self.assertEqual(p['projection']['suggested_score_cents'],2400,p.get('validation_failure'))
            self.assertEqual(p['projection']['component_scores_cents'],dict(content=1000,language=1000,organization=500))
            self.assertEqual(p['projection']['total_adjustment_cents'],-100)
            contract.validate_projection(p['projection'])
            self.assertEqual(len(p['native']['ai_result']['radar_indicators']),7)
            self.assertIsNone(p['projection']['teacher_final_score_cents']);self.a.get(root);self.assertEqual(provider.call_count,1)
            new=self.post(root+'/reuse',dict(request_key='next',revision=p['revision'])).json
            self.assertIsNone(new['projection']['suggested_score_cents']);self.assertEqual(new['transcript'],'')
            self.assertEqual(new['binding']['standard'],p['binding']['standard'])
    def test_band_score_ranges_in_prompt_and_specific_mismatch_failure(self):
        from scoring_workflow import validation_failure
        d=direct.definition(question(),'')
        payload=json.loads(direct.prompt(question(),d,TEXT).split('\n数据：',1)[1])
        self.assertIn('9/9.5/10',payload['band_score_ranges']['content']['b1'])
        self.assertIn('7/7.5/8/8.5',payload['band_score_ranges']['content']['b2'])
        self.assertIn('4/4.5/5',payload['band_score_ranges']['organization']['b1'])
        bad=reply();bad['components']['content'].update(band_id='b1',score=8.5)
        with self.assertRaises(ValueError) as ctx:direct.score(bad,d,TEXT)
        vf=validation_failure(ctx.exception)
        self.assertEqual(vf['code'],'essay_band_score_mismatch')
        self.assertIn('档位区间不一致',vf['message'])
    def test_v4_evidence_first_and_explanation_consistency_constraints(self):
        d=direct.definition(question(),'')
        text=direct.prompt(question(),d,TEXT)
        self.assertIn('先析后评',text)
        self.assertIn('issues → reason → band_id → score',text)
        self.assertIn('不能因全文读得懂就给到良好档高分',text)
        self.assertIn('严禁修改词正确但解释结论写反',text)
        self.assertIn('无硬性语法错误同样不是进入优秀档',text)
        self.assertIn('组织不得给到4.5–5分',text)
        self.assertEqual(d['policy']['essay_prompt_template']['revision'],'essay-unified-20261224-v5')
    def test_duplicate_exact_span_merges_and_keeps_advanced(self):
        v=reply()
        v['components']['language'].update(
            band_id='b2',score=7.5,reason='局部用词不当',
            issues=[dict(kind='grammar',quote='We was happy',correction='We were happy / We felt happy',explanation='主谓一致')])
        v['comments']=[
            dict(quote='We was happy',explanation='硬性错误：主谓一致',suggestion='We were happy',advanced='We were delighted'),
            dict(quote='We was happy at the book fair.',explanation='另一范围的不同改法',suggestion='We had a great time at the book fair.',advanced='')]
        r=direct.score(v,direct.definition(question(),''),TEXT)
        self.assertEqual(len(r['errors']),2)
        self.assertEqual(r['duplicate_annotations'],1)
        self.assertEqual(r['errors'][0]['suggestion'],'We were happy / We felt happy')
        self.assertEqual(r['errors'][0]['advanced'],'We were delighted')
if __name__=='__main__':unittest.main()
