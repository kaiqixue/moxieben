import unittest
import practice_direct as direct


class DirectV4Tests(unittest.TestCase):
    def setUp(self):
        self.q=dict(kind='sentence',scoring_mode='translation',points=5,source_text='他决定走路去学校。',answer='',translation_requirements='',variants='[]')
        self.standard=direct.definition(self.q,'')
        self.answer='He decided to works and go to schools.'

    def error(self, category, quote, correction):
        return dict(category=category,student_quote=quote,source_quote='',correction=correction,severity='minor',explanation='合成错误')

    def result(self, errors):
        judgments={k:('issue' if any(e['category']==k for e in errors) else 'full') for k in ('semantic','grammar','expression')}
        return direct.score(dict(judgments=judgments,errors=errors,feedback='合成反馈',priority_action='修改错误'),self.standard,self.answer)

    def test_same_error_across_dimensions_is_charged_once(self):
        result=self.result([self.error('grammar','to works','to work'),self.error('expression','to works','to work')])
        self.assertEqual(result['suggested_score'],4.75)
        self.assertEqual((result['grammar_score'],result['expression_score']),(.75,1))

    def test_independent_errors_both_count(self):
        result=self.result([self.error('grammar','to works','to work'),self.error('expression','to schools','to school')])
        self.assertEqual(result['suggested_score'],4.5)
        self.assertEqual((result['grammar_score'],result['expression_score']),(.75,.75))

    def test_ambiguous_or_missing_evidence_never_produces_total(self):
        for errors in ([self.error('grammar','invented','to work')],
                       [self.error('grammar','to works','to work'),self.error('expression','works','work')]):
            with self.subTest(errors=errors):
                result=self.result(errors)
                self.assertIsNone(result['suggested_score'])
                self.assertFalse(result['can_adopt'])

    def test_unchanged_correction_requires_review(self):
        result=self.result([self.error('grammar','to works','to works')])
        self.assertIsNone(result['suggested_score'])
        self.assertIsNone(result['grammar_score'])

    def test_bad_grammar_evidence_preserves_independent_dimensions(self):
        result=self.result([self.error('grammar','invented','to work'),self.error('expression','to schools','to school')])
        self.assertIsNone(result['suggested_score'])
        self.assertIsNone(result['grammar_score'])
        self.assertEqual((result['semantic_score'],result['expression_score']),(3,.75))
        self.assertIn('grammar',result['pending_dimensions'])

if __name__=='__main__':unittest.main()
