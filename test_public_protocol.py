import json,unittest
from copy import deepcopy
from pathlib import Path
import practice_direct as direct

CASES=json.loads((Path(__file__).parent/'tests/fixtures/public_v2_failed.json').read_text(encoding='utf-8'))

class PublicProtocolTests(unittest.TestCase):
    def test_integer_normalization_rounds_once_and_never_exceeds_a_point(self):
        c=CASES[1];raw=json.loads(c['raw_response'])
        for p in raw['semantic_points']:p.update(max_score=.02,score=.01,basis_kind='meaning_error',reason='构造：每点一半，仅验证整数分配。')
        r=direct.score(raw,c['standard'],c['student_answer'])
        self.assertEqual(r['semantic_score'],1.5)
        self.assertEqual(sum(p['max_score_cents'] for p in r['semantic_points']),300)
        self.assertTrue(all(0<=p['score_cents']<=p['max_score_cents'] for p in r['semantic_points']))
        self.assertEqual(r,direct.score(raw,c['standard'],c['student_answer']))

    def test_original_overbudget_receipts_keep_judgments_and_numeric_parts(self):
        for c,total in [(CASES[1],5),(CASES[3],4.9)]:
            before=deepcopy(c);r=direct.score(c['raw_response'],c['standard'],c['student_answer'])
            self.assertEqual(r['suggested_score'],total);self.assertEqual(r['semantic_score'],3)
            self.assertEqual(sum(p['max_score_cents'] for p in r['semantic_points']),300)
            self.assertTrue(r['semantic_budget_normalized']);self.assertEqual(c,before)
            raw=json.loads(c['raw_response']);raw['semantic_points'][0].update(score=0,basis_kind='meaning_error',reason='构造：独立反译。')
            partial=direct.score(raw,c['standard'],c['student_answer'])
            self.assertLess(partial['suggested_score'],total);self.assertGreater(partial['semantic_score'],0)

    def test_new_model_reports_judgments_not_budget_arithmetic(self):
        c=CASES[1];d=direct.definition(c['question']);d['source_metadata']['source_version']=direct.TRANSLATION_VERSION;raw=json.loads(c['raw_response'])
        raw['semantic_points']=[dict(source_quote=p['source_quote'],verdict='full',basis_kind='equivalent',reason=p['reason']) for p in raw['semantic_points']]
        self.assertEqual(direct.score(raw,d,c['student_answer'])['suggested_score'],5)
        raw['semantic_points'][0].update(verdict='none',basis_kind='meaning_error')
        self.assertLess(direct.score(raw,d,c['student_answer'])['suggested_score'],5)
        for p in raw['semantic_points']:p.update(verdict='none',basis_kind='meaning_error')
        self.assertEqual(direct.score(raw,d,c['student_answer'])['semantic_score'],0)
        self.assertNotIn('max_score',direct.prompt(c['question'],d,c['student_answer']).split('数据：')[0])

    def test_optional_tail_is_not_promoted_and_core_still_validates(self):
        c=CASES[2];r=direct.score(c['raw_response'],c['standard'],c['student_answer'])
        self.assertIsNone(r['suggested_score']);self.assertEqual(r['grammar_score'],1);self.assertEqual(r['expression_score'],.9)
        self.assertTrue(r['discarded_json_tail']);self.assertTrue(r['partial_result'])
        q=CASES[1];raw=json.loads(q['raw_response']);body=json.dumps(raw)
        self.assertEqual(direct.score(body+',"comments":[{"quote":"bad","explanation":"x","suggestion":"x"}]}',q['standard'],q['student_answer'])['suggested_score'],5)
        for tail in (',"scores":{"grammar":1}}',',"comments":[],"scores":{}}',' trailing prose',',"comments":['):
            with self.subTest(tail=tail),self.assertRaises(ValueError):direct.score(body+tail,q['standard'],q['student_answer'])
        raw['scores']['grammar']=-1
        with self.assertRaises(ValueError):direct.score(json.dumps(raw)+',"comments":[]}',q['standard'],q['student_answer'])

    def test_failed_content_basis_preserves_only_valid_parts_not_false_full_score(self):
        c=CASES[0];r=direct.score(c['raw_response'],c['standard'],c['student_answer'])
        self.assertIsNone(r['score']);self.assertEqual(r['components'],dict(content=None,language=4.5,organization=2.5))
        self.assertEqual(set(r['component_reviews']),{'language','organization'});self.assertFalse(r['can_adopt'])
        self.assertTrue(r['unresolved_content_requirements']);self.assertTrue(r['errors'])
        self.assertTrue(all('...' not in e['quote'] for e in r['errors']))
        raw=json.loads(c['raw_response']);raw['scores']['language']=11
        with self.assertRaises(ValueError):direct.score(raw,c['standard'],c['student_answer'])

    def test_overlap_and_fake_sources_still_fail(self):
        c=CASES[1]
        for defect in ('overlap','fake','negative'):
            raw=json.loads(c['raw_response'])
            if defect=='overlap':raw['semantic_points'][1]['source_quote']=raw['semantic_points'][0]['source_quote']
            if defect=='fake':raw['semantic_points'][1]['source_quote']='invented source'
            if defect=='negative':raw['semantic_points'][1]['score']=-1
            with self.subTest(defect=defect),self.assertRaises(ValueError):direct.score(raw,c['standard'],c['student_answer'])

if __name__=='__main__':unittest.main()
