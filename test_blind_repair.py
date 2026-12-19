"""Released blind receipts stay immutable; constructed responses are not live quality evidence."""
import json,unittest
from copy import deepcopy
from pathlib import Path
import practice_direct as direct

CASES=json.loads((Path(__file__).parent/'tests/fixtures/blind_v1_selected.json').read_text(encoding='utf-8'))

def legacy_definition(case):
    d=deepcopy(case['standard'])
    if d['question_type']=='essay':
        d['source_metadata']['source_version']=direct.ESSAY_VERSION
        d['policy']['subcriteria']=direct.content_requirements(case['question'],'')
    else:
        d['source_metadata']['source_version']=direct.TRANSLATION_VERSION
    return d

def translation_response(earned=(.5,.5,0,0),grammar=1):
    # Fixed illustrative allocations, not a universal/official deduction schedule.
    quotes=['即使','公交车晚点','没有取消','和导师的会面']
    maxima=[.5,.5,1,1]
    return dict(scores=dict(grammar=grammar,expression=1),reasons=dict(grammar='独立语法依据。',expression='无独立用词错误。'),
        semantic_points=[dict(source_quote=q,max_score=m,score=n,basis_kind='equivalent' if n==m else 'meaning_error',reason='构造对照：此独立信息的译出程度。') for q,m,n in zip(quotes,maxima,earned)],
        feedback='构造的逐点计分。',priority_action='只修正错误信息。')

class BlindRepairTests(unittest.TestCase):
    def test_released_partial_omission_and_bad_secondary_feedback_keep_valid_score(self):
        c=CASES[0];raw=json.loads(c['raw_response']);before=deepcopy(raw)
        r=direct.score(raw,c['standard'],c['student_answer'])
        self.assertEqual(r['score'],22.5)
        self.assertEqual(r['components'],dict(content=7.5,language=10,organization=5))
        self.assertIn('地点',r['next_steps'][0]);self.assertEqual(raw,before)
        # Feedback with an unexpected type cannot suppress a valid core score.
        for bad in (None,{},[],123):
            self.assertEqual(direct.score(dict(raw,feedback=bad),c['standard'],c['student_answer'])['score'],22.5)
        self.assertFalse(r['errors']) # Array under feedback is not silently promoted to factual annotation.

    def test_partial_omission_still_requires_real_basis_and_valid_numbers(self):
        c=CASES[0]
        for change in (dict(evidence='invented'),dict(deduction=-1),dict(deduction=11),dict(verdict='met'),dict(deduction=True)):
            raw=json.loads(c['raw_response']);raw['content_assessment'][1].update(change)
            with self.subTest(change=change):
                if 'evidence' in change:
                    result=direct.score(raw,c['standard'],c['student_answer'])
                    self.assertIsNone(result['score']);self.assertFalse(result['can_adopt'])
                else:
                    with self.assertRaises(ValueError):direct.score(raw,c['standard'],c['student_answer'])

    def test_old_uncertainty_is_not_rewritten_and_format_is_prompted_separately(self):
        c=CASES[1];r=direct.score(c['raw_response'],c['standard'],c['student_answer'])
        self.assertIsNone(r['score']);self.assertIn('收信人',r['review_reason'])
        d=legacy_definition(c);p=direct.prompt(c['question'],d,c['student_answer'])
        self.assertIn('缺称呼不等于收信对象不明',p)
        self.assertIn('示例地点',p)
        raw=dict(scores=dict(language=10,organization=4),reasons=dict(language='语言正确。',organization='明确要求称呼但未写，只扣格式。'),
            content_assessment=[dict(requirement_id=r['requirement_id'],verdict='met',kind='none',deduction=0,evidence='',reason='实质内容已完成；格式另评。') for r in d['policy']['subcriteria']])
        self.assertEqual(direct.score(raw,d,c['student_answer'])['score'],24)

    def test_translation_independent_points_credit_and_legacy_preservation(self):
        c=CASES[2];old=direct.score(c['raw_response'],c['standard'],c['student_answer'])
        self.assertEqual(old['suggested_score'],2)
        d=legacy_definition(c);self.assertEqual(d['source_metadata']['source_version'],direct.TRANSLATION_VERSION)
        # Correct/paraphrase; single reversal; all meanings reversed; independent grammar; both.
        for awards,grammar,total in [((.5,.5,1,1),1,5),((.5,.5,0,1),1,4),((0,0,0,0),1,2),((.5,.5,1,1),.8,4.8),((.5,.5,0,1),.8,3.8)]:
            raw=translation_response(awards,grammar);r=direct.score(raw,d,c['student_answer'])
            self.assertEqual(r['suggested_score'],total)
            self.assertEqual(sum(p['score_cents'] for p in r['semantic_points']),r['semantic_score']*100)
        # No imagined improvement is applied to old raw receipts under a new contract.
        with self.assertRaises(ValueError):direct.score(c['raw_response'],d,c['student_answer'])

    def test_translation_budget_source_and_total_are_strict(self):
        c=CASES[2];d=legacy_definition(c)
        for change in ('negative','over_budget','duplicate','invented','mismatched_total'):
            raw=translation_response()
            if change=='negative':raw['semantic_points'][0]['score']=-1
            if change=='over_budget':raw['semantic_points'][0]['max_score']=10
            if change=='duplicate':raw['semantic_points'][1]['source_quote']=raw['semantic_points'][0]['source_quote']
            if change=='invented':raw['semantic_points'][0]['source_quote']='新编中文'
            if change=='mismatched_total':raw['scores']['semantic']=3
            with self.subTest(change=change),self.assertRaises(ValueError):direct.score(raw,d,c['student_answer'])

if __name__=='__main__':unittest.main()
