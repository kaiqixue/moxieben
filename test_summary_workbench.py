"""End-to-end workbench verification for summary and summary_cloze (offline Mock)."""
import unittest
from unittest.mock import patch

import settings
from scripts.practice_server import prompt_mock_open
import test_practice_workspace as base


class SummaryWorkbenchTests(unittest.TestCase):
    setUp = base.PracticeTests.setUp
    post = base.PracticeTests.post
    def _configure_mock_ai(self):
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

    def test_summary_full_workbench_pipeline_scores_coverage_and_preserves_null_formal_grade(self):
        self.app.config['PRACTICE_DIRECT_ENABLED'] = True
        created = self.post(
            '/api/practice',
            dict(
                request_key='summary-wb-01',
                kind='summary',
                points=10,
                source_passage=(
                    'Students improved their school garden together. '
                    'They learned that small actions could improve their community. '
                    'The project also helped them become more confident.'
                ),
                requirements='Summarize the passage in no more than 60 words.',
                key_points=['改善学校花园', '通过团队合作完成', '小行动改善社区', '建立自信'],
            ),
        ).json
        root = f"/api/practice/{created['id']}"
        saved = self.post(
            root + '/text',
            dict(
                transcript='Working together on their school garden, students learned that small actions benefit the community and gained confidence.',
                verified=True,
                revision=created['revision'],
            ),
        ).json
        with self._configure_mock_ai(), patch('settings._open', side_effect=prompt_mock_open) as provider:
            req = self.post(
                root + '/standard-requests',
                dict(request_key='summary-std-01', revision=saved['revision']),
            )
            self.assertEqual(req.status_code, 202, req.json)
            self.app.extensions['grading_jobs'].drain()
            ready = self.a.get(root).json
            self.assertEqual(ready['standard_request']['state'], 'succeeded', ready['standard_request'])
            accepted = self.post(
                root + '/accept-standard',
                dict(
                    request_id=ready['standard_request']['id'],
                    revision=ready['revision'],
                    acknowledged=True,
                    authorization_mode='automatic_trial',
                ),
            )
            self.assertEqual(accepted.status_code, 200, accepted.json)
            graded = self.post(
                root + '/grade',
                dict(request_key='summary-grade-01', mode='regrade_unconfirmed', standard_mode='generated'),
            )
            self.assertEqual(graded.status_code, 202, graded.json)
            self.app.extensions['grading_jobs'].drain()
            out = self.a.get(root).json
            self.assertEqual(out['projection']['suggested_score_cents'], 1000, out.get('validation_failure'))
            self.assertIsNone(out['projection']['teacher_final_score_cents'])
            ai = out['native']['ai_result']
            self.assertEqual(len(ai['coverage']), 4)
            self.assertTrue(all(c['verdict'] == 'met' for c in ai['coverage']))
            self.assertEqual(set(ai['component_reviews']), {'content', 'expression', 'language', 'organization'})
            self.assertEqual(provider.call_count, 2)

    def test_summary_cloze_full_workbench_pipeline_scores_each_slot_independently(self):
        self.app.config['PRACTICE_DIRECT_ENABLED'] = True
        created = self.post(
            '/api/practice',
            dict(
                request_key='cloze-wb-01',
                kind='summary_cloze',
                points=4,
                source_passage='Students worked together to improve their school garden and gained confidence.',
                template='The students {{s1}} together to improve the garden and {{s2}} confidence.',
                requirements='Complete each blank.',
                reference='worked',
            ),
        ).json
        root = f"/api/practice/{created['id']}"
        saved = self.post(
            root + '/text',
            dict(
                transcript='s1: worked\ns2: gained',
                verified=True,
                revision=created['revision'],
                slot_answers=dict(s1='worked', s2='gained'),
            ),
        ).json
        with self._configure_mock_ai(), patch('settings._open', side_effect=prompt_mock_open) as provider:
            req = self.post(
                root + '/standard-requests',
                dict(request_key='cloze-std-01', revision=saved['revision']),
            )
            self.assertEqual(req.status_code, 202, req.json)
            self.app.extensions['grading_jobs'].drain()
            ready = self.a.get(root).json
            self.assertEqual(ready['standard_request']['state'], 'succeeded', ready['standard_request'])
            accepted = self.post(
                root + '/accept-standard',
                dict(
                    request_id=ready['standard_request']['id'],
                    revision=ready['revision'],
                    acknowledged=True,
                    authorization_mode='automatic_trial',
                ),
            )
            self.assertEqual(accepted.status_code, 200, accepted.json)
            confirmed_slots = self.post(
                root + '/text',
                dict(
                    transcript='s1: worked\ns2: gained',
                    verified=True,
                    revision=accepted.json['revision'],
                    slot_answers=dict(s1='worked', s2='gained'),
                ),
            )
            self.assertEqual(confirmed_slots.status_code, 200, confirmed_slots.json)
            graded = self.post(
                root + '/grade',
                dict(request_key='cloze-grade-01', mode='regrade_unconfirmed', standard_mode='generated'),
            )
            self.assertEqual(graded.status_code, 202, graded.json)
            self.app.extensions['grading_jobs'].drain()
            out = self.a.get(root).json
            self.assertEqual(out['projection']['suggested_score_cents'], 400, out.get('validation_failure'))
            self.assertIsNone(out['projection']['teacher_final_score_cents'])
            slots = out['native']['ai_result']['slot_results']
            self.assertEqual([s['slot_id'] for s in slots], ['s1', 's2'])
            self.assertTrue(all(s['verdict'] == 'correct' for s in slots))
            self.assertEqual(provider.call_count, 2)


if __name__ == '__main__':
    unittest.main()
