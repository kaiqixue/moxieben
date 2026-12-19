"""Unit & E2E tests for Shanghai High School Summary Writing (A-F bands, 10 pts)."""
import json
import unittest
from unittest.mock import patch

import practice_direct
import settings
import summary_bands
from scripts.practice_server import prompt_mock_open
import test_practice_workspace as base

PASSAGE = (
    'Most people look forward to holidays, eager for a break and a chance to have fun and reconnect with family. '
    'But when the holiday ends, many people feel sad or disappointed and struggle to find the motivation to return to work or school. '
    'This common experience, called post-holiday blues, can be frustrating. '
    'A variety of factors may account for the low mood: stressful vacations, no upcoming break to anticipate, or difficulty shifting routines. '
    'Restoring healthy habits, exercising, planning enjoyable activities, and starting with lighter tasks can help. '
    'However, lasting sadness beyond two weeks may signal depression and need medical help.'
)


def _words(n):
    base_words = [
        'Many', 'people', 'experience', 'post-holiday', 'blues', 'after', 'vacations',
        'due', 'to', 'stress', 'or', 'routine', 'changes', 'and', 'feel', 'low',
    ]
    return ' '.join(base_words[i % len(base_words)] for i in range(n)) + '.'


def _valid_reply(**overrides):
    data = dict(
        status='normal',
        components=dict(
            content=dict(band_id='B', score=4.0, reason='概括了主旨和大部分要点，仅略缺就医提醒。'),
            language=dict(band_id='B', score=3.5, reason='整体能用自己的语言表述，连贯性较好，有少量措辞小错。'),
        ),
        coverage=[
            dict(requirement_id='kp1', requirement='定义与现象', verdict='met', evidence='Many people experience post-holiday blues', explanation='准确涵盖。'),
            dict(requirement_id='kp2', requirement='原因分析', verdict='met', evidence='due to stress or routine changes', explanation='要点到位。'),
            dict(requirement_id='kp3', requirement='持续超两周需就医', verdict='missing', evidence='', explanation='未提及。'),
        ],
        copying_checks=[
            dict(student_quote='post-holiday blues', source_quote='post-holiday blues', classification='acceptable_term', paraphrase_suggestion='', explanation='主题专有术语，合理保留。'),
            dict(student_quote='routine changes', source_quote='shifting routines', classification='partial_lifting', paraphrase_suggestion='adjusting daily schedules', explanation='可进一步多样化改写。'),
        ],
        faithfulness_issues=[],
        comments=[],
        feedback='整体较好地概括了假期综合征的现象与成因，表达基本流畅，但遗漏了结尾就医提示。',
        priority_action='补充持续两周以上需要寻求医生帮助的转折信息。',
        compression_tip='',
        sample_summary='Many people experience post-holiday blues due to stressful breaks, lack of upcoming trips, or routine shifts. Healthy habits, exercise, fun plans, and lighter tasks help, while sadness lasting over two weeks needs medical care.',
    )
    data.update(overrides)
    return data


def _question(points=10, key_points=None, requirements='Summarize the passage in no more than 60 words.'):
    kps = [dict(requirement_id=f'p{i+1}', text=t) for i, t in enumerate(key_points or [])]
    return dict(
        kind='summary',
        points=points,
        context=requirements,
        answer='',
        writing_config=dict(source_passage=PASSAGE, requirements=requirements, key_points=kps),
    )


class SummaryBandsUnitTests(unittest.TestCase):
    def test_configure_builds_af_six_bands_and_freezes_prompt(self):
        q = _question()
        d = practice_direct.definition(q, '')
        self.assertEqual(d['source_metadata']['source_version'], summary_bands.VERSION)
        self.assertEqual(d['dimensions'], dict(content=500, language=500))
        for dim in ('content', 'language'):
            bands = d['score_bands'][dim]
            self.assertEqual([b['id'] for b in bands], ['F', 'E', 'D', 'C', 'B', 'A'])
            self.assertEqual(bands[0]['min_score_cents'], 0)
            self.assertEqual(bands[0]['max_score_cents'], 0)
            self.assertEqual(bands[-1]['max_score_cents'], 500)
        self.assertEqual(d['policy']['summary_word_policy']['mode'], 'standard')
        self.assertEqual(d['policy']['summary_word_policy']['word_max'], 60)
        self.assertEqual(d['policy']['summary_prompt_template']['revision'], summary_bands.PROMPT_REVISION)

    def test_prompt_includes_band_score_ranges_without_prefilled_scores(self):
        q = _question()
        d = practice_direct.definition(q, '')
        text = summary_bands.prompt(q, d, _words(50))
        self.assertIn('band_score_ranges', text)
        self.assertIn('"A": "4.5–5（允许：4.5/5）"', text)
        self.assertNotIn('"score": 4', text)
        self.assertNotIn('"band_id": "A"', text)

    def test_rejects_band_score_mismatch_and_invalid_step(self):
        q = _question()
        d = practice_direct.definition(q, '')
        bad_band = _valid_reply()
        bad_band['components']['content'] = dict(band_id='A', score=4.0, reason='测试错档')
        with self.assertRaisesRegex(ValueError, '概要分数与所选档位不一致'):
            summary_bands.score(bad_band, d, _words(50), question=q)

        bad_step = _valid_reply()
        bad_step['components']['content'] = dict(band_id='B', score=3.75, reason='非法步长')
        with self.assertRaisesRegex(ValueError, '概要分数必须在预算内且为0.5分单位'):
            summary_bands.score(bad_step, d, _words(50), question=q)

    def test_strict_coverage_when_teacher_supplies_key_points(self):
        q = _question(key_points=['现象', '原因', '就医'])
        d = practice_direct.definition(q, '')
        incomplete = _valid_reply(coverage=[dict(requirement_id='p1', verdict='met', evidence='Many people', explanation='ok')])
        with self.assertRaisesRegex(ValueError, '概要要点覆盖不完整'):
            summary_bands.score(incomplete, d, _words(50), question=q)

    def test_word_policy_presets_and_boundaries(self):
        q = _question()
        # standard: <=60 -> 0; 61..65 -> -0.5; >=66 -> -1.0
        d_std = practice_direct.definition(q, '常规模拟')
        for count, expected_delta in [(58, 0), (60, 0), (61, -50), (65, -50), (66, -100), (72, -100)]:
            res = summary_bands.score(_valid_reply(), d_std, _words(count), question=q)
            self.assertEqual(res['total_adjustment_cents'], expected_delta, f'standard count={count}')
            self.assertEqual(res['score'], (750 + expected_delta) / 100)

        # lenient: over 60 gives notice only, 0 penalty
        d_len = practice_direct.definition(q, '宽松练习（超词仅提醒，不扣分）')
        res_len = summary_bands.score(_valid_reply(), d_len, _words(68), question=q)
        self.assertEqual(res_len['total_adjustment_cents'], 0)
        self.assertEqual(res_len['score'], 7.5)
        self.assertEqual(res_len['total_adjustments'][0]['rule'], 'summary_word_limit_notice')

        # strict: 61..70 -> -1.0; >=71 -> -2.0
        d_str = practice_direct.definition(q, '严苛考场')
        for count, expected_delta in [(60, 0), (61, -100), (70, -100), (71, -200)]:
            res = summary_bands.score(_valid_reply(), d_str, _words(count), question=q)
            self.assertEqual(res['total_adjustment_cents'], expected_delta, f'strict count={count}')

    def test_overlap_clues_and_faithfulness_and_comments(self):
        student = 'Many people struggle to find the motivation to return to work. In my opinion, holidays are great.'
        clues, ratio = summary_bands.find_overlap_clues(PASSAGE, student, min_words=4)
        self.assertTrue(clues)
        self.assertIn('struggle to find the motivation to return to work', clues[0]['student_quote'])
        self.assertGreater(ratio, 0.3)

        q = _question()
        d = practice_direct.definition(q, '')
        reply = _valid_reply(
            faithfulness_issues=[dict(kind='extraneous_info', quote='In my opinion, holidays are great.', explanation='原文未表达此个人观点。')],
            comments=[dict(quote='In my opinion, holidays are great.', explanation='概要不应加入个人评价。', suggestion='Delete this personal comment.')],
            compression_tip='删去个人观点句即可回到60词以内。',
        )
        res = summary_bands.score(reply, d, student, question=q)
        self.assertEqual(len(res['faithfulness_issues']), 1)
        self.assertEqual(res['faithfulness_issues'][0]['kind'], 'extraneous_info')
        self.assertEqual(len(res['errors']), 1)
        self.assertEqual(res['errors'][0]['quote'], 'In my opinion, holidays are great.')
        self.assertIn('删去个人观点句', res['compression_tip'])


class SummaryDirectE2ETests(unittest.TestCase):
    setUp = base.PracticeTests.setUp
    post = base.PracticeTests.post

    def _mock_ai(self):
        return patch(
            'settings.read_ai_review',
            return_value=dict(
                settings.AI_DEFAULTS,
                enabled=True,
                base_url='https://mock.invalid/v1',
                model='synthetic-preview',
                api_key='mock-only',
            ),
        )

    def test_direct_summary_works_without_key_points_in_one_call_and_preserves_null_formal_grade(self):
        self.app.config['PRACTICE_DIRECT_ENABLED'] = True
        created = self.post(
            '/api/practice',
            dict(
                request_key='shanghai-summary-e2e-1',
                kind='summary',
                points=10,
                source_passage=PASSAGE,
                requirements='Summarize the passage in no more than 60 words.',
                key_points=[],
            ),
        )
        self.assertEqual(created.status_code, 201, created.json)
        pid = created.json['id']
        root = f'/api/practice/{pid}'
        saved = self.post(
            root + '/text',
            dict(
                transcript='Many people experience post-holiday blues because vacations can be stressful or routine shifts feel hard. Healthy habits, exercise, and lighter tasks help, while sadness lasting over two weeks needs medical care.',
                verified=True,
                revision=created.json['revision'],
            ),
        )
        self.assertEqual(saved.status_code, 200, saved.json)
        with self._mock_ai(), patch('settings._open', side_effect=prompt_mock_open) as provider:
            graded = self.post(root + '/grade', dict(request_key='shanghai-summary-grade-1', standard_mode='direct'))
            self.assertEqual(graded.status_code, 202, graded.json)
            self.app.extensions['grading_jobs'].drain()
            self.assertEqual(provider.call_count, 1)
            final = self.a.get(root).json
        self.assertEqual(final['projection']['execution_state'], 'succeeded')
        self.assertEqual(final['projection']['suggested_score_cents'], 800)
        self.assertIsNone(final['projection']['teacher_final_score_cents'])
        ai = final['native']['ai_result']
        self.assertEqual(ai['prompt_version'], summary_bands.VERSION)
        self.assertEqual(ai['component_reviews']['content']['band_id'], 'B')
        self.assertEqual(len(ai['coverage']), 3)
        self.assertEqual(len(ai['copying_checks']), 2)
        self.assertTrue(ai['sample_summary'])

    def test_legacy_summary_without_direct_flag_still_requires_key_points(self):
        self.app.config['PRACTICE_DIRECT_ENABLED'] = False
        res = self.post(
            '/api/practice',
            dict(
                request_key='legacy-summary-no-kp',
                kind='summary',
                points=10,
                source_passage=PASSAGE,
                requirements='Summarize.',
                key_points=[],
            ),
        )
        self.assertEqual(res.status_code, 400)

    def test_summary_image_direct_grading_e2e_and_passage_validation(self):
        import io
        from PIL import Image
        self.app.config['PRACTICE_DIRECT_ENABLED'] = True
        buf = io.BytesIO()
        Image.new('RGB', (40, 40), 'white').save(buf, format='PNG')
        png_bytes = buf.getvalue()

        with self.a.session_transaction() as sess:
            csrf = sess.get('csrf_token')
        if not csrf:
            self.a.get('/')
            with self.a.session_transaction() as sess:
                csrf = sess['csrf_token']

        # Missing source_passage -> 400
        bad = self.a.post(
            '/api/practice/translation-image',
            data=dict(
                request_key='sum-img-bad',
                kind='summary',
                points='10',
                source_passage='',
                image=(io.BytesIO(png_bytes), 'sum.png'),
            ),
            headers={'X-CSRF-Token': csrf},
            content_type='multipart/form-data',
        )
        self.assertEqual(bad.status_code, 400)

        # Valid summary image direct grading (zero manual key_points!)
        with self._mock_ai(), patch('settings._open', side_effect=prompt_mock_open) as provider:
            sub = self.a.post(
                '/api/practice/translation-image',
                data=dict(
                    request_key='sum-img-ok-1',
                    kind='summary',
                    points='10',
                    source_passage=PASSAGE,
                    word_policy='standard',
                    image=(io.BytesIO(png_bytes), 'sum.png'),
                ),
                headers={'X-CSRF-Token': csrf},
                content_type='multipart/form-data',
            )
            self.assertEqual(sub.status_code, 202, sub.json)
            iid = sub.json['id']
            self.app.extensions['grading_jobs'].drain()
            self.assertEqual(provider.call_count, 1)
            done = self.a.get(f'/api/practice/translation-image/{iid}').json
        self.assertEqual(done['state'], 'succeeded', done)
        self.assertEqual(done['kind'], 'summary')
        self.assertEqual(done['source_passage'], PASSAGE)
        self.assertEqual(len(done['items']), 1)
        item = done['items'][0]
        self.assertEqual(item['suggested_score_cents'], 800)
        self.assertIsNone(item['projection']['teacher_final_score_cents'])
        self.assertEqual(item['native']['ai_result']['prompt_version'], summary_bands.VERSION)
        self.assertEqual(len(item['native']['ai_result']['coverage']), 3)


if __name__ == '__main__':
    unittest.main()
