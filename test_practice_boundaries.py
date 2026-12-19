"""Controlled responses test plumbing; frozen real receipts remain unchanged."""
import hashlib
import io
import json
import unittest
from pathlib import Path
from unittest.mock import patch

import practice_direct as direct
import settings
import test_practice_workspace as base
from scoring_snapshot import build

FIXTURE=Path(__file__).parent/'tests/fixtures/acceptance03_receipts.json'

def legacy_definition(q,instructions=''):
    d=direct.draft_for_question(q);d['standard_type']='teacher_custom';kind=d['question_type']
    d['policy']['requirements']=instructions
    if kind=='translation':
        d['dimensions']=dict(semantic=300,grammar=100,completeness=0,expression=100)
        labels=dict(semantic='语义完整性与准确性',grammar='语法与语言规范性',completeness='指定词汇运用',expression='表达地道性与适配性')
        src=q['source_text']
        d['policy']['criteria']=[dict(id=k,dimension=k,description=labels[k],max_points_cents=v,allowed_levels=dict(full=v,none=0),source_span=dict(start=0,end=len(src),text=src),equivalent_expressions=[],knowledge_points=[],dedup_notes='同一根因只在一个主维度扣分。') for k,v in d['dimensions'].items() if v]
        d['source_metadata']=dict(source_version=direct.TRANSLATION_VERSION,scope='普通课堂直接AI建议，非官方考试档位；教师点击授权，未逐项人工审核')
    else:
        d['source_metadata']=dict(source_version=direct.ESSAY_VERSION,scope='普通课堂直接AI建议，非官方考试档位；教师点击授权，未逐项人工审核')
        d['policy']['task_prompt']=q.get('context','')
        d['policy']['subcriteria']=direct.content_requirements(q,instructions)
    d['policy']['special_cases']=['意义优先，接受合理改写；同一根因不重复扣分。','内容遗漏只影响内容或语义，不作为独立语言/组织错误。','区分真正错误和可选润色，英美拼写差异不扣分。']
    d['score_bands']={k:[dict(id='classroom_range',min_score_cents=0,max_score_cents=v,description='课堂建议连续分值预算，结合任务完成和实际质量评价，非官方档位。')] for k,v in d['dimensions'].items()}
    return direct.validate_for_publish(d)

class BoundaryTests(unittest.TestCase):
    setUp=base.PracticeTests.setUp
    post=base.PracticeTests.post

    def test_prompt_boundaries_are_explicit_and_snapshot_hash_changes(self):
        for kind in ('translation','essay'):
            q=dict(id=1,kind=kind,scoring_mode='translation' if kind=='translation' else 'writing',
                points=5 if kind=='translation' else 25,source_text='尽管很累，他仍去帮忙。',
                context='Write an email and explain why you liked an activity.',answer='',writing_config={})
            d=legacy_definition(q,'教师要求：内容发展可以简单，原因可理解即可；不要求高级词汇。')
            prompt=direct.prompt(q,d,'Student text')
            self.assertIn(direct.ESSAY_PROMPT_REVISION if kind=='essay' else direct.PROMPT_REVISION,prompt)
            self.assertIn('不增加输出字段',prompt)
            if kind=='translation':
                self.assertIn('词形错误只扣grammar',prompt)
                self.assertIn('expression必须另有独立的用词或习语问题',prompt)
            else:
                self.assertIn('原因简单不等于没有原因',prompt)
                self.assertIn('即使语法有错，仍先理解其中可辨认的原因',prompt)
                self.assertIn('没有独立篇章问题就给organization满分',prompt)
                self.assertIn('明确选答不参与必答覆盖和遗漏扣分',prompt)
                self.assertIn('不要仅看because等关键词',prompt)
            self.assertIn('原因可理解即可',prompt)
            snap=build(q,dict(transcript='Student text'),dict(scoring_standard_id='std',version=1,definition=d),
                dict(model='mock'),prompt_version=__import__('translation_grading' if kind=='translation' else 'writing_grading').V2_PROMPT_VERSION)
            self.assertEqual(snap['prompt_hash'],hashlib.sha256(prompt.encode()).hexdigest())
            self.assertEqual(d['source_metadata']['source_version'],direct.ESSAY_VERSION if kind=='essay' else direct.TRANSLATION_VERSION)

    def test_all_eight_real_receipts_preserve_original_scores_and_errors(self):
        cases=json.loads(FIXTURE.read_text(encoding='utf-8'))
        self.assertEqual(len(cases),8)
        expected=[500,500,450,350,450,2500,2250,1400]
        for c,total in zip(cases,expected):
            with self.subTest(case=c['case_id']):
                before=json.dumps(c,ensure_ascii=False,sort_keys=True)
                result=direct.score(c['raw_response'],c['standard'],c['student_answer'])
                self.assertNotEqual(hashlib.sha256(direct.prompt(c['question'],c['standard'],c['student_answer']).encode()).hexdigest(),c['original_prompt_hash'])
                cents=result.get('suggested_score_cents',round(result.get('score',0)*100))
                self.assertEqual(cents,total)
                self.assertEqual(result['component_reviews'],c['component_reviews'])
                self.assertEqual(json.dumps(c,ensure_ascii=False,sort_keys=True),before)
        # The old provider mistake is preserved, never silently raised to full expression.
        self.assertEqual(direct.score(cases[4]['raw_response'],cases[4]['standard'],cases[4]['student_answer'])['expression_score'],.75)

    def test_eight_original_receipts_persist_as_original_not_corrected_scores(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        cases=json.loads(FIXTURE.read_text(encoding='utf-8'))
        for c in cases:
            with self.subTest(case=c['case_id']):
                q=c['question'];kind='translation' if c['case_id'].startswith('T') else 'essay'
                p=self.post('/api/practice',dict(request_key='replay-'+c['case_id'],kind=kind,points=q['points'],
                    source_text=q['source_text'] or '',requirements=q['context'] or '' if kind=='essay' else '',reference=q['answer'] or '')).json
                root='/api/practice/'+str(p['id'])
                p=self.post(root+'/text',dict(transcript=c['student_answer'],verified=True,revision=p['revision'])).json
                p=self.post(root+'/standard',dict(definition=c['standard'],acknowledged=True,revision=p['revision'],review_note='离线原回执重放，沿用其原v1标准，不升级为新内容依据协议。')).json
                body=json.dumps(dict(choices=[dict(message=dict(content=c['raw_response']))])).encode()
                config=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')
                with patch('settings.read_ai_review',return_value=config),patch('settings._open',return_value=io.BytesIO(body)) as provider:
                    self.assertEqual(self.post(root+'/grade',dict(request_key='replay-grade-'+c['case_id'],standard_mode='direct')).status_code,202)
                    self.app.extensions['grading_jobs'].drain()
                    p=self.a.get(root).json
                    expected=sum(cell['score_cents'] for cell in c['component_reviews'].values())
                    self.assertEqual(p['projection']['suggested_score_cents'],expected,p.get('validation_failure'))
                    self.assertEqual(p['native']['ai_result']['component_reviews'],c['component_reviews'])
                    self.assertIsNone(p['projection']['teacher_final_score_cents'])
                    self.assertEqual(p['history'][0]['receipts'][0]['raw_response'],c['raw_response'])
                    self.assertEqual(self.a.get(root).json['projection'],p['projection'])
                    self.assertEqual(provider.call_count,1)
                    self.assertIsNone(p['standard_request'])

    def test_controlled_translation_and_essay_cases_persist_without_extra_preparation(self):
        self.app.config['PRACTICE_DIRECT_ENABLED']=True
        scenarios=[
            ('translation','grammar-only','He decided to works.',dict(semantic=3,grammar=.75,expression=1)),
            ('translation','independent-wording','He decided to work in a secret marketing agency.',dict(semantic=3,grammar=1,expression=.75)),
            ('translation','both-independent','He decided to works in a secret marketing agency.',dict(semantic=3,grammar=.75,expression=.75)),
            ('essay','required-simple','Dear Sam, I joined a fair. I happy because I helped others. Best, Alex',dict(content=9,language=8,organization=5)),
            ('essay','required-missing','Dear Sam, I joined a fair. I enjoyed it. Best, Alex',dict(content=7.5,language=10,organization=5)),
            ('essay','optional-missing','Dear Sam, I joined a fair. Best, Alex',dict(content=10,language=10,organization=5)),
            ('essay','optional-simple','Dear Sam, I joined a fair. I enjoyed helping others. Best, Alex',dict(content=10,language=10,organization=5)),
            ('essay','teacher-explicit','Dear Sam, I joined a fair. Best, Alex',dict(content=7.5,language=10,organization=5)),
        ]
        p=None;last_kind=None;standard_id=None
        mock_config=dict(settings.AI_DEFAULTS,enabled=True,api_key='mock',base_url='https://mock.invalid',model='mock')
        with patch('practice_direct.definition',side_effect=legacy_definition):
            for n,(kind,label,text,scores) in enumerate(scenarios):
                with self.subTest(label=label):
                    if kind==last_kind and label in ('independent-wording','both-independent','required-missing'):
                        p=self.post('/api/practice/'+str(p['id'])+'/reuse',dict(request_key='reuse-'+label,revision=p['revision'])).json
                        self.assertEqual(p['binding']['standard']['scoring_standard_id'],standard_id)
                    else:
                        requirement='Write an email about an activity and explain why you enjoyed it.'
                        if label.startswith('optional') or label=='teacher-explicit':requirement='Write an email about an activity. You may explain why you enjoyed it.'
                        p=self.post('/api/practice',dict(request_key='create-'+label,kind=kind,points=5 if kind=='translation' else 25,
                            source_text='他决定工作。',requirements=requirement if kind=='essay' else '')).json
                    root='/api/practice/'+str(p['id'])
                    if label=='teacher-explicit':
                        p=self.post(root+'/prompt',dict(teacher_prompt='[p2]: required',revision=p['revision'])).json
                    p=self.post(root+'/text',dict(transcript=text,verified=True,revision=p['revision'])).json
                    raw=dict(scores=scores,reasons={k:'受控样例的独立分项理由' for k in scores},feedback='受控对照，不是新模型效果。',priority_action='核对本题任务要求。',comments=[])
                    if kind=='translation':raw['semantic_points']=[dict(source_quote=p['question']['source_text'],max_score=3,score=scores['semantic'],basis_kind='equivalent' if scores['semantic']==3 else 'meaning_error',reason='受控语义点。')]
                    if kind=='essay':
                        rules=direct.content_requirements(p['question'],p['prompt_settings']['teacher_prompt'])
                        loss=10-scores['content'];required=[r['requirement_id'] for r in rules if r['role']=='required']
                        raw['content_assessment']=[dict(requirement_id=r['requirement_id'],verdict='partial' if loss and r['requirement_id']==required[-1] else 'met',kind='underdeveloped' if loss and r['requirement_id']==required[-1] else 'none',deduction=loss if r['requirement_id']==required[-1] else 0,evidence=text,reason='受控分项依据。') for r in rules]
                    body=json.dumps(dict(choices=[dict(message=dict(content=json.dumps(raw)))])).encode()
                    with patch('settings.read_ai_review',return_value=mock_config),patch('settings._open',return_value=io.BytesIO(body)) as provider:
                        accepted=self.post(root+'/grade',dict(request_key='grade-'+label,standard_mode='direct'))
                        self.assertEqual(accepted.status_code,202,accepted.json)
                        self.app.extensions['grading_jobs'].drain()
                        p=self.a.get(root).json
                        self.assertEqual(p['projection']['suggested_score_cents'],round(sum(scores.values())*100),p.get('validation_failure'))
                        self.assertEqual(provider.call_count,1)
                        self.assertIsNone(p['standard_request'])
                        self.assertIsNone(p['projection']['teacher_final_score_cents'])
                        self.assertEqual(len(p['history']),1)
                        reread=self.a.get(root).json
                        self.assertEqual(reread['projection'],p['projection'])
                        self.assertEqual(provider.call_count,1)
                    if label=='teacher-explicit':
                        self.assertIn('required',p['binding']['standard']['definition']['policy']['requirements'])
                    last_kind=kind;standard_id=p['binding']['standard']['scoring_standard_id']

if __name__=='__main__':unittest.main()
