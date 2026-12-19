import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts import eval_grading_baseline as baseline


class BaselineTests(unittest.TestCase):
    def test_original_hash_preserves_distinct_questions(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            for name in ('a.jpg', 'b.jpg'):
                (base/name).write_bytes(b'same original')
            rows = [dict(id=str(i), image_path=name, question_number=n)
                    for i, (name, n) in enumerate([('a.jpg', 1), ('b.jpg', 1), ('b.jpg', 2)])]
            chosen, counts = baseline.unique(rows, base)
            self.assertEqual([r['id'] for r in chosen], ['0', '2'])
            self.assertEqual((counts['raw_count'], counts['unique_images'], counts['sample_count']), (3, 1, 2))

    def test_grammar_attribution(self):
        rows = [dict(id=str(i), transcript='cat', human_transcript=value, answer='color',
                     teacher_correct=True, review=i==2, box_ratio=ratio)
                for i, (value, ratio) in enumerate([('Colour', .15), ('cat', .16), ('cat', 0)])]
        stats, _ = baseline.grammar(rows)
        self.assertEqual((stats['recognition_errors'], stats['scoring_errors']), (1, 1))
        self.assertEqual(stats['coverage'], 2/3)
        self.assertEqual(stats['large_box_rate'], 1/3)
        self.assertEqual(stats['error_rate'], 1)

    def test_signed_and_absolute_errors(self):
        groups = baseline.dataset(baseline.DEMO, False)
        stats = groups['synthetic_demo / essay / image']['metrics']
        self.assertEqual((stats['mid_bias'], stats['mid_mae']), (0, 2))
        self.assertEqual((stats['high_bias'], stats['low_bias']), (-5, 6))
        self.assertEqual((stats['mae'], stats['max_error'], stats['severe_rate']), (3.75, 6, .5))
        self.assertEqual((stats['band_agreement'], stats['repeat_range']), (.5, 7/3))
        self.assertEqual(groups['synthetic_demo / translation / image']['metrics']['review_rate'], .25)
        self.assertEqual(groups['synthetic_demo / translation / text']['metrics']['coverage'], 1)

    def test_cli_compare_and_escape(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            cmd = [sys.executable, baseline.__file__, '--out', folder]
            for args in [[], ['--candidate']]:
                subprocess.run([*cmd, '--samples', baseline.DEMO, *args], check=True)
            first, second = out/'baseline.json', out/'candidate.json'
            data = json.loads(first.read_text(encoding='utf8'))
            self.assertTrue(all(g['source']=='synthetic_demo' for g in data.values()))
            self.assertNotIn('<script>', baseline.report(data).lower())
            list(data.values())[0]['cases']['t1'] = '<script>'
            first.write_text(json.dumps(data), encoding='utf8')
            subprocess.run([*cmd, '--compare', first, second], check=True)
            html = (out/'report.html').read_text(encoding='utf8')
            self.assertIn('Δ -', html)
            self.assertIn('<th>改前</th><th>改后</th>', html)
            self.assertIn('&lt;script&gt;', html)
            self.assertNotIn('https://', html)

