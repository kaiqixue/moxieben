"""Anonymous samples use isolated SQLite and synthetic model replies."""
import csv
import io
import json
import os
import re
import unittest
from unittest.mock import patch

from PIL import Image

import settings
import test_practice_workspace as workspace
from scripts.practice_server import prompt_mock_open
import test_translation_image as image_fixture


class SampleTests(unittest.TestCase):
    post = workspace.PracticeTests.post
    endpoint = '/api/practice/sample-sets'

    def setUp(self):
        workspace.PracticeTests.setUp(self)
        self.app.config['PRACTICE_DIRECT_ENABLED'] = True
        provider = patch('settings.read_ai_review', return_value=dict(
            settings.AI_DEFAULTS, enabled=True, base_url='https://mock.invalid/v1',
            api_key='mock-only', model='sample-mock'))
        provider.start()
        self.addCleanup(provider.stop)

    def csrf(self, client):
        return {'X-CSRF-Token': re.search('name="csrf-token" content="([^"]+)"', client.get('/').text)[1]}

    def create_text(self, kind):
        response = self.post(self.endpoint, dict(
            kind=kind, requirements='Describe a school activity.',
            source_passage='Students learn science by growing vegetables in a school garden.' if kind == 'summary' else '',
            word_policy='lenient', teacher_prompt='Accept reasonable paraphrasing.',
            items=[dict(label=' =1+1', text='Students learn science by working in a garden.'),
                   dict(text='We grew vegetables and learned about plants together.')]))
        self.assertEqual(response.status_code, 202, response.json)
        return self.endpoint + '/' + str(response.json['set']['id'])

    def test_text_summary_essay_calibration_csv_and_isolation(self):
        with patch('settings._open', side_effect=prompt_mock_open) as model:
            for kind in ('summary', 'essay'):
                with self.subTest(kind=kind):
                    url = self.create_text(kind)
                    self.app.extensions['grading_jobs'].drain()
                    batch = self.a.get(url).json
                    self.assertEqual(batch['summary']['succeeded'], 2, batch)
                    for item, difference in zip(batch['items'], (100, 200)):
                        self.assertIsNone(item['projection']['teacher_final_score_cents'])
                        path = f"{url}/items/{item['id']}"
                        body = dict(teacher_ref_score=(item['suggested_score_cents']-difference)/100)
                        response = self.a.patch(path, json=body, headers=self.csrf(self.a))
                        self.assertEqual(response.status_code, 200, response.json)
                        self.assertEqual(self.b.patch(path, json=body, headers=self.csrf(self.b)).status_code, 404)
                    self.assertEqual(response.json['summary']['mae_cents'], 150)
                    self.assertEqual(response.json['summary']['mean_bias_cents'], 150)
                    self.assertEqual(self.b.get(url).status_code, 404)
                    self.assertEqual(self.b.get(url+'/export.csv').status_code, 404)
                    exported = self.a.get(url+'/export.csv').data
                    self.assertTrue(exported.startswith(b'\xef\xbb\xbf'))
                    rows = list(csv.reader(io.StringIO(exported.decode('utf-8-sig'))))
                    self.assertEqual(rows[1][0], "'=1+1")
                    self.assertEqual(len(rows), 3)
            self.assertEqual(model.call_count, 4)
        self.assertEqual(self.b.get(self.endpoint).json['sets'], [])

    def test_two_photos_use_one_request_each_and_no_formal_grades(self):
        def photo(color):
            stream = io.BytesIO()
            Image.new('RGB', (80,40), color).save(stream, 'PNG')
            stream.seek(0)
            return stream, 'sample.png'

        value = dict(items=image_fixture.reply()['items'][:1])
        with patch('settings._open', side_effect=lambda *a, **k: image_fixture.TranslationImageTests.provider(self, value)) as model:
            response = self.a.post(self.endpoint, headers=self.csrf(self.a), data=dict(
                kind='translation', source_text='尽管下雨，他仍然步行去学校。',
                reference_answers='Despite the rain, he chose to walk to school.',
                images=[photo('white'), photo('gray')]))
            self.assertEqual(response.status_code, 202, response.json)
            url = self.endpoint + '/' + str(response.json['set']['id'])
            self.app.extensions['grading_jobs'].drain()
            batch = self.a.get(url).json
            self.assertEqual(batch['summary']['succeeded'], 2, batch)
            self.assertEqual(batch['summary']['avg_score_cents'], 462)
            for item in batch['items']:
                self.assertIsNone(item['projection']['teacher_final_score_cents'])
                self.assertEqual(self.b.get(item['image_url']).status_code, 404)
            self.assertEqual(model.call_count, 2)

    def test_photo_batch_request_limit_allows_multiple_valid_ten_mb_files(self):
        def photo(seed):
            stream = io.BytesIO()
            pixels = bytearray(os.urandom(1200 * 1500 * 3))
            Image.frombytes('RGB', (1200, 1500), pixels).save(stream, 'PNG', compress_level=0)
            self.assertLess(len(stream.getvalue()), 10 * 1024 * 1024)
            stream.seek(0)
            return stream, f'{seed}.png'

        value = dict(items=image_fixture.reply()['items'][:1])
        with patch('settings._open', side_effect=lambda *a, **k: image_fixture.TranslationImageTests.provider(self, value)):
            response = self.a.post(self.endpoint, headers=self.csrf(self.a), data=dict(
                kind='translation', source_text='尽管下雨，他仍然步行去学校。',
                reference_answers='Despite the rain, he chose to walk to school.',
                images=[photo('large-a'), photo('large-b')]))
        self.assertGreater(int(response.request.headers.get('Content-Length', 0)),
                           self.app.config['MAX_CONTENT_LENGTH'])
        self.assertEqual(response.status_code, 202, response.get_data(as_text=True))

    def test_one_photo_with_multiple_recognized_samples_is_not_silently_counted_as_first(self):
        value = dict(items=image_fixture.reply()['items'][:2])
        with patch('settings._open', side_effect=lambda *a, **k: image_fixture.TranslationImageTests.provider(self, value)):
            response = self.a.post(self.endpoint, headers=self.csrf(self.a), data=dict(
                kind='translation', source_text='尽管下雨，他仍然步行去学校。',
                reference_answers='1. Despite the rain, he chose to walk to school.\n2. Despite the rain, he chose to walk to school.',
                images=[self._photo('sample.png')]))
            self.assertEqual(response.status_code, 202, response.json)
            url = self.endpoint + '/' + str(response.json['set']['id'])
            self.app.extensions['grading_jobs'].drain()
        item = self.a.get(url).json['items'][0]
        self.assertEqual(item['state'], 'failed')
        self.assertIsNone(item['suggested_score_cents'])
        self.assertIn('一份', item['error'])

    def _photo(self, filename):
        stream = io.BytesIO()
        Image.new('RGB', (80, 40), 'white').save(stream, 'PNG')
        stream.seek(0)
        return stream, filename

    def test_same_submission_key_never_enqueues_or_charges_twice(self):
        body=dict(request_key='same-anonymous-group',kind='essay',requirements='Describe a school activity.',
                  items=[dict(text='Our class planted a garden together.')])
        with patch('settings._open',side_effect=prompt_mock_open) as model:
            first=self.post(self.endpoint,body)
            self.assertEqual(first.status_code,202,first.json)
            self.app.extensions['grading_jobs'].drain()
            second=self.post(self.endpoint,body)
            self.app.extensions['grading_jobs'].drain()
            self.assertEqual(first.json['set']['id'],second.json['set']['id'])
            self.assertEqual(model.call_count,1)
            body['items'][0]['text']='A different answer.'
            self.assertEqual(self.post(self.endpoint,body).status_code,409)

    def test_photo_uses_shared_task_and_teacher_requirements_not_model_task(self):
        value=dict(items=image_fixture.reply()['items'][:1])
        with patch('settings._open',side_effect=lambda *a,**k:image_fixture.TranslationImageTests.provider(self,value)) as model:
            response=self.a.post(self.endpoint,headers=self.csrf(self.a),data=dict(
                request_key='same-shared-photo',kind='translation',source_text='他坚持每天读书。（insist）',
                teacher_prompt='本题必须使用 insist。',reference_answers='He insists on reading every day.',
                images=[self._photo('answer.png')]))
            self.assertEqual(response.status_code,202,response.json)
            self.app.extensions['grading_jobs'].drain()
            result=self.a.get(self.endpoint+'/'+str(response.json['set']['id'])).json
            item=result['items'][0]
            self.assertEqual(item['question']['source_text'],'他坚持每天读书。（insist）')
            self.assertIn('必须使用 insist',item['question']['translation_requirements'])
            sent=json.loads(model.call_args.args[0].data)['messages'][0]['content'][0]['text']
            self.assertIn('他坚持每天读书。（insist）',sent)
            self.assertIn('必须使用 insist',sent)

    def test_all_photo_kinds_preserve_teacher_prompt_in_saved_provider_prompt(self):
        instruction='Accept British spelling; do not deduct for word count.'
        with patch('settings._open') as model:
            for kind in ('summary','essay','translation'):
                with self.subTest(kind=kind):
                    response=self.a.post(self.endpoint,headers=self.csrf(self.a),data=dict(
                        kind=kind,teacher_prompt=instruction,requirements='Describe a school activity.',
                        source_passage='Students learn science by growing vegetables together.',
                        source_text='他喜欢阅读。',reference_answers='He enjoys reading.',
                        images=[self._photo(kind+'.png')]))
                    self.assertEqual(response.status_code,202,response.json)
                    iid=response.json['items'][0]['image_import_id']
                    with self.app.extensions['grading_jobs'].db() as db:
                        saved=json.loads(db.execute('SELECT result FROM practice_question_imports WHERE id=?',(iid,)).fetchone()[0])
                    self.assertIn(instruction,saved['requirements'])
                    self.assertIn(instruction,saved['prompt'])
            model.assert_not_called()

    def test_missing_inputs_invalid_reference_and_unknown_requests_do_not_retry(self):
        with patch('settings._open',side_effect=TimeoutError()) as model:
            for body in (dict(kind='essay',items=[]),dict(kind='translation',items=[dict(text='He reads.')]),
                         dict(kind='summary',items=[dict(text='A summary.')] )):
                self.assertEqual(self.post(self.endpoint,body).status_code,400)
            self.assertEqual(model.call_count,0)
            body=dict(request_key='unknown-no-retry',kind='essay',requirements='Describe your school.',items=[dict(text='Our school has a garden.')])
            response=self.post(self.endpoint,body)
            self.assertEqual(response.status_code,202,response.json)
            url=self.endpoint+'/'+str(response.json['set']['id'])
            self.app.extensions['grading_jobs'].drain()
            self.post(self.endpoint,body)
            for _ in range(3):
                result=self.a.get(url).json
                self.app.extensions['grading_jobs'].drain()
            self.assertEqual(model.call_count,1)
            self.assertEqual(result['summary']['succeeded'],0)
            self.assertEqual(result['summary']['pending'],0)
            item=result['items'][0]
            self.assertIsNone(item['suggested_score_cents'])
            self.assertEqual(self.a.patch(url+'/items/'+str(item['id']),json=dict(teacher_ref_score=26),headers=self.csrf(self.a)).status_code,400)
            self.assertEqual(self.a.patch(url+'/items/'+str(item['id']),json=dict(teacher_ref_score=0),headers=self.csrf(self.a)).status_code,200)
            cleared=self.a.patch(url+'/items/'+str(item['id']),json=dict(teacher_ref_score=None,label='Anonymous B'),headers=self.csrf(self.a))
            self.assertEqual(cleared.status_code,200,cleared.json)
            self.assertIsNone(cleared.json['items'][0]['teacher_ref_score_cents'])
            self.assertEqual(cleared.json['items'][0]['label'],'Anonymous B')

    def test_csrf_and_bad_photo_are_rejected_before_enqueue(self):
        with patch('settings._open') as model:
            denied=self.a.post(self.endpoint,json=dict(kind='essay',requirements='Write.',items=[dict(text='An answer.')]))
            self.assertEqual(denied.status_code,403)
            bad=self.a.post(self.endpoint,headers=self.csrf(self.a),data=dict(kind='essay',requirements='Describe a school activity.',images=[self._photo('good.png'),(io.BytesIO(b'not-a-png'),'bad.png')]))
            self.assertEqual(bad.status_code,400)
            self.assertEqual(self.a.get(self.endpoint).json['sets'],[])
            model.assert_not_called()
