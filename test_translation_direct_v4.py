import unittest
import practice_direct as direct


class DirectV4Tests(unittest.TestCase):
    def setUp(self):
        self.q=dict(kind='sentence',scoring_mode='translation',points=5,source_text='他决定走路去学校。',answer='',translation_requirements='',variants='[]')
        self.standard=direct.definition(self.q,'')
        self.standard['source_metadata']['source_version']=direct.TRANSLATION_ERRORS_VERSION
        self.standard['dimensions']=dict(semantic=300,grammar=100,completeness=0,expression=100)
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

    def test_explicit_required_word_missing_never_returns_full_score(self):
        q=dict(self.q,translation_requirements='必须用 despite');d=direct.definition(q,'必须用 despite');d['source_metadata']['source_version']=direct.TRANSLATION_ERRORS_VERSION;d['dimensions']=dict(self.standard['dimensions'])
        result=direct.score(dict(judgments=dict(semantic='full',grammar='full',expression='full'),errors=[],feedback='合成',priority_action=''),d,'Although it rained, he walked to school.')
        self.assertIsNone(result['suggested_score']);self.assertIn('expression',result['pending_dimensions'])
        d=direct.definition(self.q,'');d['source_metadata']['source_version']=direct.TRANSLATION_ERRORS_VERSION;d['dimensions']=dict(self.standard['dimensions'])
        self.assertEqual(direct.score(dict(judgments=dict(semantic='full',grammar='full',expression='full'),errors=[],feedback='合成',priority_action=''),d,'Although it rained, he walked to school.')['suggested_score'],5)

    def test_semantic_omission_and_reversal_use_real_source_and_student_context(self):
        for quote,reason,student in [('走路','遗漏步行方式','He went to school.'),('决定','否定反转','He did not decide to walk to school.')]:
            e=dict(category='semantic',student_quote='He' if reason.startswith('遗漏') else 'did not decide',source_quote=quote,correction='补足正确含义',severity='major',explanation=reason)
            raw=dict(judgments=dict(semantic='issue',grammar='full',expression='full'),errors=[e],feedback='合成',priority_action='核对含义')
            result=direct.score(raw,self.standard,student)
            self.assertEqual(result['semantic_score'],1.5);self.assertEqual(result['suggested_score'],3.5)
            self.assertEqual(result['errors'][0]['original_segment'],quote)

if __name__=='__main__':unittest.main()
