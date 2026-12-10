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
            malformed = raw[:-2]+'}'+raw[-2:]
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
            self.assertEqual(out['response_normalizations'], ['extra_closing_brace'])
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
