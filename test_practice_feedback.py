"""Tests for teacher score adjustment and context-bound paper feedback channel."""
import unittest
from unittest.mock import patch

import settings
from scripts.practice_server import prompt_mock_open
import test_practice_workspace as base

PASSAGE = (
    'People instinctively avoid interactions they expect to be awkward. '
    'However, habitual avoidance reinforces pessimism and costs valuable chance encounters. '
    'Remembering polite exits and keeping honest bookkeeping help break this habit.'
)


class PracticeFeedbackTests(unittest.TestCase):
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

    def _create_scored_summary(self):
        self.app.config['PRACTICE_DIRECT_ENABLED'] = True
        created = self.post(
            '/api/practice',
            dict(
                request_key='fb-summary-1',
                kind='summary',
                points=10,
                source_passage=PASSAGE,
                requirements='Summarize in no more than 60 words.',
                key_points=[],
            ),
        ).json
        pid = created['id']
        root = f'/api/practice/{pid}'
        self.post(
            root + '/text',
            dict(
                transcript='People avoid awkward chats with strangers, which reinforces pessimism and wastes good chances. Polite exits and honest tracking help.',
                verified=True,
                revision=created['revision'],
            ),
        )
        with patch('settings._open', side_effect=prompt_mock_open):
            self.post(root + '/grade', dict(request_key='fb-grade-1', standard_mode='direct'))
            self.app.extensions['grading_jobs'].drain()
        return self.a.get(root).json

    def test_teacher_adjust_and_feedback_snapshot_paper_context_and_tenant_isolation(self):
        with self._mock_ai():
            scored = self._create_scored_summary()
            pid = scored['id']
            self.assertEqual(scored['projection']['suggested_score_cents'], 800)
            self.assertIsNone(scored['projection']['teacher_final_score_cents'])

            # 1. Teacher adjusts score via /comparison (AI score stays 800, formal grade remains None).
            adjusted = self.post(
                f'/api/practice/{pid}/comparison',
                dict(score=8.5, reason='学生对 honest bookkeeping 转述准确，内容加 0.5 分', revision=scored['revision']),
            )
            self.assertEqual(adjusted.status_code, 200, adjusted.json)
            self.assertEqual(adjusted.json['comparison']['score_cents'], 850)
            self.assertEqual(adjusted.json['projection']['suggested_score_cents'], 800)
            self.assertIsNone(adjusted.json['projection']['teacher_final_score_cents'])

            # 2. Submit feedback without explicit teacher_score -> inherits comparison 850 + full paper snapshot.
            fb = self.post(
                f'/api/practice/{pid}/feedback',
                dict(category='score_bias', message='这道崇明一模卷第 2 句转述很好，AI 内容偏低 0.5 分。'),
            )
            self.assertEqual(fb.status_code, 201, fb.json)
            rec = fb.json['feedback']
            self.assertEqual(rec['practice_id'], pid)
            self.assertEqual(rec['category'], 'score_bias')
            self.assertEqual(rec['teacher_score_cents'], 850)
            ctx = rec['context']
            self.assertEqual(ctx['practice_id'], pid)
            self.assertEqual(ctx['kind'], 'summary')
            self.assertEqual(ctx['ai_score_cents'], 800)
            self.assertEqual(ctx['teacher_score_cents'], 850)
            self.assertEqual(ctx['prompt_version'], 'practice-summary-shanghai-v1')
            self.assertEqual(ctx['model'], 'synthetic-preview')
            self.assertIn('People avoid awkward chats', ctx['transcript'])
            self.assertIn('honest bookkeeping', ctx['question']['writing_config'])

            # 3. List feedback for owner A (all + filtered by practice_id).
            listing = self.a.get('/api/practice/feedback').json
            self.assertEqual(len(listing['items']), 1)
            self.assertEqual(listing['items'][0]['id'], rec['id'])
            filtered = self.a.get(f'/api/practice/feedback?practice_id={pid}').json
            self.assertEqual(len(filtered['items']), 1)

            # 4. Tenant isolation: teacher B cannot post to A's session or read A's feedback.
            b_post = self.post(
                f'/api/practice/{pid}/feedback',
                dict(category='other', message='unauthorized'),
                client=self.b,
            )
            self.assertEqual(b_post.status_code, 404)
            b_list = self.b.get('/api/practice/feedback').json
            self.assertEqual(b_list['items'], [])

    def test_feedback_validation_rejects_bad_category_empty_message_and_out_of_range_score(self):
        with self._mock_ai():
            scored = self._create_scored_summary()
            pid = scored['id']
            bad_cat = self.post(f'/api/practice/{pid}/feedback', dict(category='unknown_cat', message='hi'))
            self.assertEqual(bad_cat.status_code, 400)
            empty_msg = self.post(f'/api/practice/{pid}/feedback', dict(category='other', message='   '))
            self.assertEqual(empty_msg.status_code, 400)
            bad_score = self.post(f'/api/practice/{pid}/feedback', dict(category='score_bias', message='too high', teacher_score=12))
            self.assertEqual(bad_score.status_code, 400)


if __name__ == '__main__':
    unittest.main()
