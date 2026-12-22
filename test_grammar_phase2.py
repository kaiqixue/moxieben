import json
import unittest
from unittest.mock import Mock

from scripts.eval_grading_baseline import replay

from answer_extraction import refine_grammar_region
from automatic_grading import machine_decision
from grading import compare
from ocr_anomaly import reread_blocker


class GrammarPhase2Tests(unittest.TestCase):
    def test_single_read_risks_do_not_rewrite_answers(self):
        for actual, answer in [('where','when'),('they','when'),('the included','included'),
                               ('recognize','recognized')]:
            q = dict(kind='grammar',number=2,answer=answer,context='time (2) ____ they left')
            d = machine_decision(dict(transcript=actual), {}, q, 'existing_ocr')
            self.assertTrue(d['uncertain'],actual)
            self.assertEqual(d['transcript'],actual)
            q['variants']=[actual]
            self.assertFalse(machine_decision(dict(transcript=actual), {}, q, 'existing_ocr')['uncertain'])

    def test_region_only_function_word_mismatch_needs_review(self):
        q = dict(kind='grammar', answer='until', variants=['till'])
        def decision(text, **kwargs):
            return machine_decision(dict(transcript=text), {}, q, 'region_supplementary_ocr', **kwargs)
        self.assertTrue(decision('with')['uncertain'])
        self.assertFalse(decision('until')['uncertain'])
        self.assertFalse(decision('till')['uncertain'])
        self.assertFalse(decision('with', check_anomaly=False)['uncertain'])
        self.assertFalse(machine_decision(dict(transcript='with'), {}, q, 'existing_ocr')['uncertain'])

    def setUp(self):
        self.q = dict(kind='grammar', question_id=1, number=5, hint='adopt',
                      answer='have adopted', context='(5) ____ (adopt) the word diversity')
        self.block = dict(id=1, text='(5) adopts (adopt) the word diversity', box=[200, 300, 550, 340])
        self.page = dict(id=7, status='done', width=1000, height=1200, blocks=[self.block])
        self.region = dict(page_id=7, box=[50, 100, 950, 800], block_ids=[])

    def test_line_and_correction_margin_on_all_rotations(self):
        item = dict(regions=[self.region, self.region.copy()])
        refine_grammar_region(self.q, [self.page], item)
        self.assertEqual(item['regions'], [dict(self.region, box=[180, 280, 570, 360])])
        self.assertFalse(item['shared_paragraph'])
        self.assertEqual(self.block['box'], [200, 300, 550, 340])

    def test_garbled_answer_with_intact_hint_keeps_paragraph_for_manual_use(self):
        self.block['text'] = '(5) (ad)adopts (adopt) the word diversity (6) ___'
        item = dict(regions=[self.region])
        refine_grammar_region(self.q, [self.page], item)
        self.assertTrue(item['shared_paragraph'])
        self.assertEqual(item['regions'][0]['box'], [180, 280, 570, 360])

    def test_duplicate_marker_missing_context_or_partial_crop_cannot_shrink(self):
        for pages in [[self.page, dict(self.page, id=8)],
                      [dict(self.page, blocks=[dict(self.block, text='(5) only')])],
                      [dict(self.page, blocks=[dict(self.block, box=[35, 300, 550, 340])])]]:
            item = dict(regions=[self.region])
            refine_grammar_region(self.q, pages, item)
            self.assertNotIn('shared_paragraph', item)
            self.assertEqual(item['regions'][0]['box'], [50, 100, 950, 800])

    def test_suspect_readings_never_receive_credit_or_confirm_each_other(self):
        for hint, answer, text in [
                ('adopt', 'have adopted', 'adopt a'), ('', 'with', 'within'),
                ('incorporate', 'incorporated', 'in corporate'), ('', 'until', 'unfil'),
                ('favor', 'is favored', 'favored is a kind of code'), ('', 'until', 'lunch'),
                ('', 'why', 'hu'), ('make', 'making', 'maturity'),
                ('incorporate', 'incorporated', 'in the 1990s'),
                ('favor', 'is favored', 'foster favored'), ('', 'until', 'anti'),
                ('make', 'making', 'makes making'), ('make', 'making', 'makes make')]:
            with self.subTest(text=text):
                q = dict(kind='grammar', hint=hint, answer=answer)
                self.assertFalse(compare(text, answer, [], kind='grammar')['matched'])
                result = machine_decision(dict(transcript=text), {}, q, 'existing_ocr')
                self.assertTrue(result['uncertain'])
                self.assertTrue(reread_blocker(q, dict(status='readable', transcript=text)))

    def test_replay_uses_machine_blocks_and_ignores_teacher_text_and_score(self):
        db = Mock()
        crop = dict(self.block, box=self.region['box'], text='(5) adopt a (adopt) the word diversity')
        db.execute.return_value.fetchone.return_value = (json.dumps(dict(blocks=[crop])),)
        sheet = {7: dict(self.page, blocks=json.dumps([self.block]))}
        auto = dict(source='region_supplementary_ocr', regions=[self.region], transcript='adopt a')
        row = dict(self.q, variants='[]', transcript='have adopted', score_override=1)
        result, _ = replay(db, sheet, row, auto)
        self.assertTrue(result['uncertain'])
        self.assertEqual(result['transcript'], 'adopt a')
        self.assertEqual(result['regions'][0]['box'], [180, 280, 570, 360])
        self.assertEqual(replay(db, sheet, dict(row, transcript='', score_override=0), auto)[0], result)

    def test_strict_inflections_and_spelling(self):
        for text in ['adopts', 'have been adopting', 'have adopteD', 'have adoptd']:
            self.assertFalse(compare(text, self.q['answer'], [], kind='grammar')['matched'])
        self.assertFalse(machine_decision(dict(transcript='adopts'), {}, self.q, 'existing_ocr')['uncertain'])
        self.assertFalse(machine_decision(dict(transcript='within'), {},
                         dict(kind='grammar', answer='with', variants=['within']), 'existing_ocr')['uncertain'])

    def test_only_accepted_leading_case_and_edge_punctuation_agree(self):
        for answer, first, second, conflict in [('why', 'Why', 'why.', False),
                ('What', 'What', 'what', True), ('until', 'unfil', 'until', True),
                ('making', 'making', 'making.', False), ('why', 'whY', 'why', True)]:
            q = dict(kind='grammar', answer=answer)
            prior = machine_decision(dict(transcript=first), {}, q, 'existing_ocr')
            result = machine_decision(dict(transcript=second), prior, q, 'region_supplementary_ocr')
            self.assertEqual(result['uncertain'], conflict)
            self.assertEqual(len(result['recognition_evidence']), 2)
