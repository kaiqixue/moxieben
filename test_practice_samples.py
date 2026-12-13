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

    def test_contradiction_keeps_translation_budget_and_blocks_adoption(self):
        body=dict(kind='translation',points=5,source_text='尽管下雨，他去学校。（despite）',
                  teacher_prompt='指定词使用1分，语法2分，表达1分，内容1分',
                  items=[dict(text='Although it was raining, he went to school.')])
        grading=image_fixture.reply()['items'][0]['grading']
        grading['scores']['grammar']=100
        with patch('settings._open',side_effect=lambda *a,**k:image_fixture.TranslationImageTests.provider(self,grading)):
            response=self.post(self.endpoint,body)
            self.assertEqual(response.status_code,202,response.json)
            self.app.extensions['grading_jobs'].drain()
            item=self.a.get(self.endpoint+'/'+str(response.json['set']['id'])).json['items'][0]
        self.assertIsNone(item['suggested_score_cents'])
        self.assertIn('despite',item['error'])
        result=item['native']['ai_result']
        self.assertFalse(result['can_adopt'])
        self.assertEqual(result['component_max_scores']['grammar'],2)
        self.assertEqual(result['grammar_score'],2)

    def test_number_alignment_and_optional_reference(self):
        source='1. 尽管下雨，他去学校。（despite）\n2. 尽管下雨，他去学校。（despite）\n3. 尽管下雨，他去学校。（despite）'
        for nums, problem in [([1],'缺题'),([1,2],'缺题'),([1,1,3],'重复题号'),([1,2,9],'未知题号'),
                              ([1,2,3,4],'未知题号'),([3,1,2],'')]:
            with self.subTest(nums=nums):
                value=dict(items=[dict(image_fixture.reply()['items'][0],number=n) for n in nums])
                with patch('settings._open',side_effect=lambda *a,**k:image_fixture.TranslationImageTests.provider(self,value)):
                    response=self.a.post(self.endpoint,headers=self.csrf(self.a),data=dict(
                        kind='translation',source_text=source,points='5',images=[self._photo('test.png')]))
                    self.assertEqual(response.status_code,202,response.json)
                    self.app.extensions['grading_jobs'].drain()
                    batch=self.a.get(self.endpoint+'/'+str(response.json['set']['id'])).json
                item=batch['items'][0]
                self.assertEqual(item['state'],'failed' if problem else 'succeeded',item['error'])
                self.assertIn(problem,item['error'])
                self.assertEqual(item['suggested_score_cents'],None if problem else 1410)
                self.assertEqual([s['suggested_score_cents'] for s in item['sub_items']],
                                 [470 if n<=3 and nums.count(n)==1 else None for n in nums])
                self.assertEqual(batch['summary']['succeeded'],int(not problem))

    def test_text_uniform_max_and_reference_alignment_before_enqueue(self):
        source='1. 他来了。\n2. 他走了。'
        body=dict(kind='translation',points=5,source_text=source,items=[dict(text='1. He came.\n2. He left.')])
        with patch('settings._open') as model:
            for ref in ['1. He came.', '1. A\n1. B','1. A\n3. B','1. A\n2. ', 'A\nB']:
                self.assertEqual(self.post(self.endpoint,dict(body,reference=ref)).status_code,400)
                response=self.a.post(self.endpoint,headers=self.csrf(self.a),data=dict(
                    kind='translation',source_text=source,reference_answers=ref,images=[self._photo('test.png')]))
                self.assertEqual(response.status_code,400)
            response=self.post(self.endpoint,body)
            self.assertEqual(response.status_code,202,response.json)
            self.assertEqual(response.json['set']['question_numbers'],[])
            self.assertEqual(response.json['set']['points'],5)
            model.assert_not_called()

    def test_multi_question_translation_photos_split_tasks_support_per_question_points_and_csv(self):
        items_reply = [
            dict(
                number='1', kind='translation',
                source_text='1.她步她父亲的后尘，在一家秘密营销机构工作。（follow）',
                reference_answer='She works in an undercover marketing agency, following in her father’s footsteps.',
                student_answer='She follows her father’s footsteps and works in a secret marketing agency.',
                status='readable',
                grading=dict(score_unit='percent', scores=dict(semantic=80, grammar=80, completeness=100, expression=80),
                             reasons=dict(semantic='语义较准', grammar='基本正确', completeness='使用指定词', expression='较自然'),
                             core_reversal=False, unreadable=False, feedback='第1题较好', priority_action='注意搭配', comments=[]),
            ),
            dict(
                number='2', kind='translation',
                source_text='2.根据内部消息，他们的价格比竞争者的要优惠。（compare）',
                reference_answer='According to inside information, their prices compare favorably with those of their competitors.',
                student_answer='According to inside information, their prices compare well with competitors.',
                status='readable',
                grading=dict(score_unit='percent', scores=dict(semantic=100, grammar=100, completeness=100, expression=100),
                             reasons=dict(semantic='准确', grammar='正确', completeness='使用指定词', expression='自然'),
                             core_reversal=False, unreadable=False, feedback='第2题优秀', priority_action='保持', comments=[]),
            ),
            dict(
                number='3', kind='translation',
                source_text='3.玛丽在农历新年那天被叫去见那个制片人，当即签订了合同。（spot）',
                reference_answer='Mary was called to see the producer on the Lunar New Year’s Day and signed the contract on the spot.',
                student_answer='Mary met the producer on Lunar New Year and signed the contract on the spot.',
                status='readable',
                grading=dict(score_unit='percent', scores=dict(semantic=75, grammar=75, completeness=100, expression=75),
                             reasons=dict(semantic='漏掉被叫去', grammar='基本正确', completeness='使用指定词', expression='自然'),
                             core_reversal=False, unreadable=False, feedback='第3题漏细节', priority_action='补全被动语态', comments=[]),
            ),
        ]
        source_text = (
            '1.她步她父亲的后尘，在一家秘密营销机构工作。（follow）\n\n'
            '2.根据内部消息，他们的价格比竞争者的要优惠。（compare）\n\n'
            '3.玛丽在农历新年那天被叫去见那个制片人，当即签订了合同。（spot）'
        )
        reference_answers = (
            '1. She works in an undercover marketing agency, following in her father’s footsteps.\n'
            '2. According to inside information, their prices compare favorably with those of their competitors.\n'
            '3. Mary was called to see the producer on the Lunar New Year’s Day and signed the contract on the spot.'
        )
        with patch('settings._open', side_effect=lambda *a, **k: image_fixture.TranslationImageTests.provider(self, dict(items=items_reply))) as model:
            response = self.a.post(self.endpoint, headers=self.csrf(self.a), data=dict(
                kind='translation',
                points='5',
                source_text=source_text,
                reference_answers=reference_answers,
                question_points_json=json.dumps({'1': 3, '2': 3, '3': 4}),
                images=[self._photo('student1.png')],
            ))
            self.assertEqual(response.status_code, 202, response.json)
            url = self.endpoint + '/' + str(response.json['set']['id'])
            self.app.extensions['grading_jobs'].drain()
            batch = self.a.get(url).json
            self.assertEqual(model.call_count, 1)
        self.assertEqual(batch['set']['points'], 10.0)
        self.assertEqual(batch['set']['question_points'], {'1': 300, '2': 300, '3': 400})
        self.assertEqual(batch['summary']['succeeded'], 1, batch)
        item = batch['items'][0]
        self.assertEqual(item['state'], 'succeeded', item)
        self.assertEqual(len(item['sub_items']), 3)
        self.assertEqual([s['max_points_cents'] for s in item['sub_items']], [300, 300, 400])
        self.assertEqual(item['suggested_score_cents'], sum(s['suggested_score_cents'] for s in item['sub_items']))
        self.assertEqual(len(batch['summary']['question_stats']), 3)
        self.assertIsNone(item['sub_items'][0]['projection']['teacher_final_score_cents'])
        # Teacher reference score validates against total 10 points
        ok = self.a.patch(f"{url}/items/{item['id']}", json=dict(teacher_ref_score=9.5), headers=self.csrf(self.a))
        self.assertEqual(ok.status_code, 200, ok.json)
        self.assertEqual(self.a.patch(f"{url}/items/{item['id']}", json=dict(teacher_ref_score=10.5), headers=self.csrf(self.a)).status_code, 400)
        # CSV includes per-question columns
        rows = list(csv.reader(io.StringIO(self.a.get(url + '/export.csv').data.decode('utf-8-sig'))))
        self.assertEqual(rows[0][:8], ['样本编号', '题型', '状态', 'AI总建议分', '总满分', '第1题', '第2题', '第3题'])
        self.assertEqual(rows[1][4], '10.0')

    def test_local_recompute_scores_saved_raw_response_without_calling_model(self):
        items_reply = [
            dict(
                number='1', kind='translation',
                source_text='1.她步她父亲的后尘。（follow）',
                reference_answer='She follows in her father’s footsteps.',
                student_answer='She follows her father’s footsteps.',
                status='readable',
                grading=dict(score_unit='percent', scores=dict(semantic=100, grammar=100, completeness=100, expression=100),
                             reasons=dict(semantic='准', grammar='对', completeness='用词对', expression='自然'),
                             core_reversal=False, unreadable=False, feedback='很好', priority_action='保持', comments=[]),
            ),
            dict(
                number='2', kind='translation',
                source_text='2.价格比竞争者优惠。（compare）',
                reference_answer='Their prices compare favorably with competitors.',
                student_answer='Their prices compare well with competitors.',
                status='readable',
                grading=dict(score_unit='percent', scores=dict(semantic=100, grammar=100, completeness=100, expression=100),
                             reasons=dict(semantic='准', grammar='对', completeness='用词对', expression='自然'),
                             core_reversal=False, unreadable=False, feedback='很好', priority_action='保持', comments=[]),
            ),
        ]
        source_text = '1.她步她父亲的后尘。（follow）\n2.价格比竞争者优惠。（compare）'
        reference_answers = '1. She follows in her father’s footsteps.\n2. Their prices compare favorably with competitors.'
        with patch('settings._open', side_effect=lambda *a, **k: image_fixture.TranslationImageTests.provider(self, dict(items=items_reply))):
            res = self.a.post(self.endpoint, headers=self.csrf(self.a), data=dict(
                kind='translation', points='5', source_text=source_text, reference_answers=reference_answers,
                images=[self._photo('legacy.png')],
            ))
            self.assertEqual(res.status_code, 202, res.json)
            sid = res.json['set']['id']
            iid = res.json['items'][0]['image_import_id']
            self.app.extensions['grading_jobs'].drain()
        # Simulate legacy broken state where raw_response is saved but items failed with multiple-word error
        with self.app.extensions['grading_jobs'].db() as conn:
            row_data = json.loads(conn.execute('SELECT result FROM practice_question_imports WHERE id=?', (iid,)).fetchone()[0])
            row_data['items'] = [
                dict(number='1', kind='translation', error='检测到多个指定词，请核对题目要求后评分', suggested_score_cents=None),
                dict(number='2', kind='translation', error='检测到多个指定词，请核对题目要求后评分', suggested_score_cents=None),
            ]
            conn.execute('UPDATE practice_question_imports SET result=? WHERE id=?', (json.dumps(row_data), iid))
        before = self.a.get(f'{self.endpoint}/{sid}').json
        self.assertEqual(before['items'][0]['state'], 'failed')
        self.assertEqual(before['summary']['recomputable_count'], 1)
        with patch('settings._open') as model:
            recomp = self.a.post(f'{self.endpoint}/{sid}/recompute', headers=self.csrf(self.a))
            self.assertEqual(recomp.status_code, 202, recomp.json)
            self.assertEqual(recomp.json['requeued'], 1)
            self.app.extensions['grading_jobs'].drain()
            model.assert_not_called()
        after = self.a.get(f'{self.endpoint}/{sid}').json
        self.assertEqual(after['items'][0]['state'], 'succeeded', after)
        self.assertEqual(after['items'][0]['suggested_score_cents'], 1000)
        self.assertEqual(after['summary']['recomputable_count'], 0)
