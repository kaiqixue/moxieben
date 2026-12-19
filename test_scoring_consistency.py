"""Frozen original receipts vs explicitly labelled constructed controls; no provider network."""
import json,unittest
from copy import deepcopy
from pathlib import Path
import practice_direct as direct

CASES=json.loads((Path(__file__).parent/'tests/fixtures/holdout_v2_selected.json').read_text(encoding='utf-8'))

def labelled(case,basis):
    raw=json.loads(case['raw_response'])
    for p in raw['semantic_points']:p['basis_kind']=basis if p['score']<p['max_score'] else 'equivalent'
    return raw

def scoped_standard(case):
    # Replay the version that introduced explicit scope, using the archived budgets.
    d=deepcopy(case['standard'])
    if d['question_type']=='essay':
        d['source_metadata']['source_version']=direct.ESSAY_VERSION
        d['policy']['subcriteria']=direct.content_requirements(case['question'],'')
    else:
        d['source_metadata']['source_version']=direct.TRANSLATION_VERSION
    return d

class ConsistencyTests(unittest.TestCase):
    def test_old_receipts_are_preserved_not_retroactively_repaired(self):
        for c,expected in zip(CASES,[23,25,4.9,4.25]):
            before=deepcopy(c);r=direct.score(c['raw_response'],c['standard'],c['student_answer'])
            self.assertEqual(r.get('score',r.get('suggested_score')),expected);self.assertEqual(c,before)

    def test_frozen_format_scope_prevents_content_double_deduction(self):
        c=CASES[0];d=scoped_standard(c);p=d['policy']['subcriteria'][-1]
        self.assertEqual(p['scoring_dimension'],'organization');self.assertEqual(p['role'],'required')
        raw=json.loads(c['raw_response']);before=deepcopy(raw)
        r=direct.score(raw,d,c['student_answer'])
        self.assertEqual(r['components'],dict(content=10,language=10,organization=4));self.assertEqual(r['score'],24)
        self.assertEqual(r['content_adjustments'][0]['reason_code'],'format_not_content');self.assertEqual(raw,before)
        full=CASES[1];self.assertEqual(direct.score(full['raw_response'],d,full['student_answer'])['score'],25)
        # A distinct required business omission remains deductible, alongside format.
        raw['content_assessment'][1].update(verdict='partial',kind='omission',deduction=2,evidence='There will be 18 students in our group.',reason='构造：业务信息另有缺失。')
        self.assertEqual(direct.score(raw,d,c['student_answer'])['score'],22)

    def test_only_unmixed_format_instructions_are_automatically_scoped(self):
        c=CASES[0]
        for instruction,dimension in [('Include a polite greeting and closing.','organization'),('Use a salutation and a signature.','organization'),('Include the date and place.','content')]:
            q=dict(c['question'],context=instruction,writing_config={})
            self.assertEqual(direct.content_requirements(q,'')[0]['scoring_dimension'],dimension)
        q=dict(c['question'],context='Include a greeting and state the group size.',writing_config={})
        self.assertEqual([p['scoring_dimension'] for p in direct.content_requirements(q,'')],['organization','content'])
        q=dict(c['question'],context='You may include a greeting.',writing_config={})
        self.assertEqual(direct.content_requirements(q,'')[0]['role'],'optional')

    def test_grammar_and_style_do_not_reduce_semantic_credit(self):
        for c,basis,total in [(CASES[2],'style_preference',5),(CASES[3],'grammar_only',4.5)]:
            d=scoped_standard(c);raw=labelled(c,basis);before=deepcopy(raw)
            r=direct.score(raw,d,c['student_answer'])
            self.assertEqual(r['suggested_score'],total);self.assertEqual(r['semantic_score'],3)
            self.assertTrue(r['semantic_adjustments']);self.assertEqual(raw,before)
            # Old unlabelled losses are not guessed from Chinese explanations.
            unresolved=direct.score(c['raw_response'],d,c['student_answer'])
            self.assertIsNone(unresolved['suggested_score']);self.assertFalse(unresolved['can_adopt'])
            self.assertTrue(unresolved['unresolved_semantic_points'])

    def test_independent_meaning_error_and_grammar_both_survive(self):
        c=CASES[3];d=scoped_standard(c);raw=labelled(c,'meaning_error')
        raw['semantic_points'][-1].update(score=.25,reason='构造：否定改成肯定，独立意义反转。')
        text=c['student_answer'].replace('did not postponed','postponed').replace('volunteers arrived','volunteers arrives')
        r=direct.score(raw,d,text);self.assertEqual(r['suggested_score'],3.5);self.assertEqual(r['grammar_score'],.5)
        raw['semantic_points'][-1]['basis_kind']='unknown'
        self.assertIsNone(direct.score(raw,d,text)['suggested_score'])
        for bad in (-1,9,True):
            raw['semantic_points'][-1].update(basis_kind='style_preference',score=bad)
            with self.assertRaises(ValueError):direct.score(raw,d,text)

if __name__=='__main__':unittest.main()
