"""Image response recovery stays local and never invents scoring fields."""
import json
import unittest
from unittest.mock import patch
import practice_image
import settings
from test_translation_image import TranslationImageTests, reply


class ImageProtocolTests(unittest.TestCase):
    setUp = TranslationImageTests.setUp
    post = TranslationImageTests.post
    upload = TranslationImageTests.upload
    provider = TranslationImageTests.provider

    def test_only_unambiguous_wrappers_and_extra_closing_brace_are_recovered(self):
        value = reply()
        raw = json.dumps(value)
        malformed = raw[:-2] + '}' + raw[-2:]
        for text, expected in ((raw, []), ('```json\n'+raw+'\n```', ['json_code_fence']),
                               (malformed, ['extra_closing_brace'])):
            with self.subTest(expected=expected):
                parsed, changes = practice_image.parse_page_response(text)
                self.assertEqual(parsed, value)
                self.assertEqual(changes, expected)
        for text in (raw[:-4], raw+' trailing prose', '{"items":[],"items":[]}',
                     '{"items": [{"score": NaN}]}', raw.replace('"items":', '"other":', 1)):
            with self.subTest(rejected=text[:25]), self.assertRaises(ValueError):
                practice_image.parse_page_response(text)
        with self.assertRaises(practice_image.ImageResponseShapeError):
            practice_image.parse_page_response('{"result": []}')

    def test_only_the_reported_string_defects_change(self):
        value = reply()
        value['items'][0]['student_answer'] = "I'm\nhere\r\n\\' \"ok\""
        raw = json.dumps(value).replace("I'm", "I\\'m").replace(r'\n', '\n')
        self.assertEqual(practice_image.parse_page_response(raw),
                         (value, ['invalid_apostrophe_escape'] + ['unescaped_string_newline']*2))
        for bad in (r'\q', '\t', '\x00'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                practice_image.parse_page_response(raw.replace('here', bad))

    def test_missing_quote_only_at_end_of_comment_suggestion(self):
        value = reply()
        value['items'][0]['grading']['comments'] = [
            dict(quote='walk', explanation='verb', suggestion='use "walks".')]*2
        raw = json.dumps(value, indent=2).replace('."\n', '.\n')
        self.assertEqual(practice_image.parse_page_response(raw),
                         (value, ['missing_suggestion_quote']*2))
        for bad in (raw.replace('"suggestion"', '"student_answer"'), raw[:-20],
                    raw.replace('"comments"', '"other"')):
            with self.assertRaises(ValueError):
                practice_image.parse_page_response(bad)

    def test_reasons_boundary_preserves_present_and_absent_fields(self):
        value = reply()
        last = value['items'][-1]['grading']
        for key in ('core_reversal', 'unreadable', 'feedback'):
            del last[key]
        raw = json.dumps(value).replace('}, "core_reversal"', ', "core_reversal"')
        raw = raw.replace('}, "priority_action"', ', "priority_action"')
        self.assertEqual(practice_image.parse_page_response(raw),
                         (value, ['missing_reasons_closing_brace']*3))
        for bad in (raw[:-4], raw+' trailing prose', raw.replace('"reasons"', '"other"'),
                    raw.replace('"core_reversal"', '"unknown"'),
                    raw.replace('"scores":', '"core_reversal": true, "scores":', 1)):
            with self.assertRaises(ValueError):
                practice_image.parse_page_response(bad)

    def test_item_brace_requires_complete_grading_and_page_suffix(self):
        value = reply()
        raw = json.dumps(value)
        broken = raw[:-3] + raw[-2:]
        self.assertEqual(practice_image.parse_page_response(broken),
                         (value, ['missing_item_closing_brace']))
        for bad in (broken[:-1], broken.replace('"comments"', '"other"'),
                    raw[:-2] + '}}]}', broken.replace('"items"', '"other"')):
            with self.assertRaises(ValueError):
                practice_image.parse_page_response(bad)

    def test_duplicate_exception_is_local_to_identical_item_status(self):
        value = reply()
        raw = json.dumps(value)
        status = '"status": "readable", '
        same = raw.replace(status, status*2, 1)
        self.assertEqual(practice_image.parse_page_response(same),
                         (value, ['duplicate_identical_item_status']))
        for bad in (same.replace('readable', 'unreadable', 1),
                    same.replace('"items":', '"items": [], "items":'),
                    same.replace('"grammar": 80', '"grammar": 80, "grammar": 80'),
                    '{"items":[{"grading":{'+status*2+'"grading":{}}}]}',
                    *(same.replace('"grammar": 80', '"grammar": '+n)
                      for n in ('NaN', 'Infinity', '-Infinity', '1e999'))):
            with self.assertRaises(ValueError):
                practice_image.parse_page_response(bad)

    def test_failed_receipt_can_recheck_locally_without_provider_or_formal_score(self):
        self.app.config['PRACTICE_DIRECT_ENABLED'] = True
        with patch('settings.read_ai_review', return_value=dict(settings.AI_DEFAULTS, enabled=True,
                   api_key='synthetic-key', base_url='https://mock.invalid', model='mock-image')), \
             patch('settings._chat', return_value='{"items":[') as model:
            response = self.upload()
            self.app.extensions['grading_jobs'].drain()
            iid = response.json['id']
            out = self.a.get('/api/practice/translation-image/'+str(iid)).json
            self.assertEqual(out['state'], 'failed')
            self.assertEqual(out['error_code'], 'image_response_json_invalid')
            self.assertTrue(out['can_recheck'])
            raw = json.dumps(reply())
            malformed = (raw[:-2]+'}'+raw[-2:]).replace('}, "core_reversal"', ', "core_reversal"', 1)
            with self.app.extensions['grading_jobs'].db() as db:
                data = json.loads(db.execute('select result from practice_question_imports where id=?', (iid,)).fetchone()[0])
                data['raw_response'] = malformed
                db.execute('update practice_question_imports set result=? where id=?', (json.dumps(data), iid))
            url = '/api/practice/translation-image/'+str(iid)+'/recheck'
            self.assertEqual(self.post(url, {}).status_code, 202)
            self.app.extensions['grading_jobs'].drain()
            out = self.a.get('/api/practice/translation-image/'+str(iid)).json
            self.assertEqual([u['suggested_score_cents'] for u in out['items']], [470]*3)
            self.assertIsNone(out['error'])
            self.assertEqual(out['response_normalizations'], ['missing_reasons_closing_brace', 'extra_closing_brace'])
            for item in out['items']:
                p = self.a.get('/api/practice/'+str(item['practice_id'])).json
                self.assertIsNone(p['projection']['teacher_final_score_cents'])
            self.post(url, {})
            self.a.get('/api/practice/translation-image/'+str(iid))
            self.app.extensions['grading_jobs'].drain()
            self.assertEqual(model.call_count, 1)
            self.assertEqual(self.post(url, {}, client=self.b).status_code, 404)
            with self.app.extensions['grading_jobs'].db() as db:
                saved = json.loads(db.execute('select result from practice_question_imports where id=?', (iid,)).fetchone()[0])
                self.assertEqual(saved['raw_response'], malformed)


if __name__ == '__main__':
    unittest.main()
