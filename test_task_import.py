"""Synthetic task-type import and creation; no model calls or real databases."""
from contextlib import closing
import importlib.util
import io
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from docx import Document

SAMPLES = {
    'dictation': '1. apple\n2. go to school',
    'translation': '中译英（5分）\n1. 尽管天气很冷，他还是决定步行去学校。\n参考译文：Despite the cold weather, he decided to walk to school.',
    'summary_cloze': '概要填空（2分）\n阅读材料：Students worked together in the garden.\n写作要求：Complete: The students {{s1}} together.\n参考答案：worked',
    'summary': '概要写作（10分）\n阅读材料：Students improved the garden together and gained confidence.\n写作要求：Summarize the passage in no more than 60 words.\n参考范文：The garden project built teamwork and confidence.',
    'essay': '应用文写作（25分）\n写作要求：Write an email about a school activity and explain why you enjoyed it.\n参考范文：Dear Sam, I enjoyed our school fair because we worked together. Best, Alex',
}
MIXED = '\n\n'.join(('单词与短语默写\n1. apple', SAMPLES['translation'], SAMPLES['summary_cloze'], SAMPLES['summary'], SAMPLES['essay']))


def docx(text):
    document = Document()
    for line in text.splitlines():
        document.add_paragraph(line)
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


class TaskMaterialTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec('task_import'), 'Task-type material adapter must exist')
        import task_import
        self.adapter = task_import

    def test_pasted_translation_accepts_chinese_question_label(self):
        draft=self.adapter.preview_text('中文原题：他喜欢阅读。'+chr(10)+'参考译文：He enjoys reading.','translation')
        self.assertEqual(draft['questions'][0]['source_text'],'他喜欢阅读。')

    def test_translation_retains_worksheet_anchor_without_inventing_reference(self):
        text='1.她步她父亲的后尘，在一家秘密营销机构工作。（follow）\n2.根据内部消息，他们的价格比竞争者的要优惠。（compare）'
        draft=self.adapter.preview_text(text,'translation')
        self.assertEqual(len(draft['questions']),2)
        for q in draft['questions']:
            self.assertEqual(q['context'],q['source_text'])
            self.assertEqual(q['answer'],'')
        self.assertIn('（follow）',draft['questions'][0]['source_text'])

    def test_explicit_question_points_override_section_and_fallback(self):
        draft=self.adapter.preview_text('中译英（5分）\n1. 他喜欢阅读。（4分）\n2. 她喜欢画画。','translation',default_points=6)
        self.assertEqual([q['points'] for q in draft['questions']],[4,5])
        draft=self.adapter.preview_text('1. 他喜欢阅读。\n2. 她喜欢画画。','translation',default_points=5)
        self.assertEqual([q['points'] for q in draft['questions']],[5,5])
        self.assertTrue(any('5 分' in w for w in draft['warnings']))
        for bad in (True,0,-1,1001,0.001,'5',None,float('nan'),float('inf')):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                self.adapter.preview_text('1. 他喜欢阅读。','translation',default_points=bad)

    def test_each_single_type_produces_real_engine_fields(self):
        for kind, text in SAMPLES.items():
            with self.subTest(kind=kind):
                draft = self.adapter.preview_text(text, kind)
                self.assertTrue(draft['requires_confirmation'])
                self.assertEqual(draft['task_type'], kind)
                self.assertEqual(draft['unclassified_count'], 0)
                q = draft['questions'][0]
                if kind == 'translation':
                    self.assertEqual(q['scoring_mode'], 'translation')
                    self.assertEqual(q['kind'], 'sentence')
                    self.assertIn('尽管', q['source_text'])
                    self.assertEqual(q['points'], 5)
                    self.assertIn('Despite', q['answer'])
                    self.assertNotIn(q['answer'], draft['passage'], 'Reference answers must not leak into printable prompt')
                elif kind == 'dictation':
                    self.assertEqual([q['kind'] for q in draft['questions']], ['word', 'phrase'])
                else:
                    self.assertEqual(q['kind'], kind)
                    self.assertTrue(q['writing_config']['requirements'])
                    if kind != 'essay':
                        self.assertIn('Students', q['writing_config']['source_passage'])

    def test_mixed_types_remain_distinct_with_unique_internal_numbers(self):
        draft = self.adapter.preview_text(MIXED, 'mixed')
        self.assertEqual(len(draft['questions']), 5)
        self.assertEqual([q['number'] for q in draft['questions']], [1, 2, 3, 4, 5])
        self.assertEqual([q['kind'] for q in draft['questions']], ['word', 'sentence', 'summary_cloze', 'summary', 'essay'])
        self.assertEqual(draft['questions'][1]['scoring_mode'], 'translation')
        self.assertEqual(draft['questions'][3]['writing_config']['word_max'], 60)

    def test_summary_cloze_preserves_explicit_multiline_template_separately_from_directions(self):
        template = 'The students {{s1}} together.\nThey {{s2}} confidence.'
        text = ('概要填空（4分）\n阅读材料：The students worked together and gained confidence.\n'
                '作答要求：Complete each blank in no more than 60 words.\n'
                '填空模板：' + template + '\n参考答案：worked; gained')
        for draft in (self.adapter.preview_text(text, 'summary_cloze'),
                      self.adapter.preview_word(docx(text), 'practice.docx', 'summary_cloze')):
            q, = draft['questions']
            self.assertEqual(q['context'], template)
            self.assertEqual(q['writing_config']['requirements'], 'Complete each blank in no more than 60 words.')
            self.assertEqual(q['writing_config']['source_passage'], 'The students worked together and gained confidence.')
            self.assertEqual(q['answer'], 'worked; gained')
            self.assertNotIn(q['answer'], draft['passage'])

    def test_unknown_mixed_text_requires_teacher_classification_not_a_guessed_type(self):
        draft = self.adapter.preview_text('1. Explain this sentence.\n2. An unfamiliar task.', 'mixed')
        self.assertGreater(draft['unclassified_count'], 0)
        self.assertTrue(all(q['kind'] == 'unclassified' for q in draft['questions']))

    def test_separate_translation_answers_match_without_losing_chinese(self):
        draft = self.adapter.preview_text('1. 他喜欢阅读。\n2. 她每天步行上学。', 'translation',
                                          answers_text='1. He enjoys reading.\n2. She walks to school every day.')
        self.assertEqual([q['answer'] for q in draft['questions']], ['He enjoys reading.', 'She walks to school every day.'])
        self.assertEqual(draft['questions'][0]['source_text'], '他喜欢阅读。')
        with self.assertRaises(ValueError):
            self.adapter.preview_text('1. 他喜欢阅读。', 'translation', answers_text='1. One\n1. Two')

    def test_input_limits_and_type_mismatch_are_not_silently_converted(self):
        for value in ('', 'a' * 200001):
            with self.assertRaises(ValueError):
                self.adapter.preview_text(value, 'essay')
        with self.assertRaises(ValueError):
            self.adapter.preview_text(SAMPLES['summary'], 'essay')
        with self.assertRaises(ValueError):
            self.adapter.preview_text('apple', 'unknown')

    def test_final_answer_block_and_ambiguous_answers(self):
        draft = self.adapter.preview_text('中译英\n1. 他喜欢阅读。\n答案\n1. He enjoys reading.', 'translation')
        self.assertEqual(len(draft['questions']), 1)
        self.assertEqual(draft['questions'][0]['answer'], 'He enjoys reading.')
        with self.assertRaises(ValueError):
            self.adapter.preview_text('1. 他喜欢阅读。', 'translation', answers_text='2. Wrong number')
        with self.assertRaises(ValueError):
            self.adapter.preview_text('1. 他喜欢阅读。\n参考译文：He enjoys reading.', 'translation', answers_text='He hates reading.')

    def test_dictation_chinese_prompts_with_separate_answers(self):
        draft = self.adapter.preview_text('1. 苹果\n2. 去学校', 'dictation', answers_text='1. apple\n2. go to school')
        self.assertEqual([q['answer'] for q in draft['questions']], ['apple', 'go to school'])
        self.assertEqual(draft['questions'][0]['context'], '苹果')
        self.assertEqual(draft['questions'][1]['kind'], 'phrase')

    def test_ai_translation_adaptation_keeps_literal_source_and_requires_chinese(self):
        from task_import import adapt_ai_draft
        draft = {'questions': [dict(kind='sentence',context='他喜欢阅读。',answer='He enjoys reading.')], 'warnings': []}
        result = adapt_ai_draft(draft, 'translation')
        self.assertEqual(result['questions'][0]['scoring_mode'], 'translation')
        self.assertEqual(result['questions'][0]['source_text'], '他喜欢阅读。')
        with self.assertRaises(ValueError):
            adapt_ai_draft({'questions':[dict(kind='sentence',context='Explain this sentence.')], 'warnings': []}, 'translation')


class TaskMaterialRoutes(unittest.TestCase):
    def setUp(self):
        from app import create_app
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.app = create_app(dict(TESTING=True, DATA_DIR=self.directory.name, CSRF_TOKEN='synthetic-token', GRADING_JOBS_AUTOSTART=False))
        self.client = self.app.test_client()
        self.headers = {'X-CSRF-Token': 'synthetic-token'}
        deny = patch('settings._chat', side_effect=AssertionError('Live calls forbidden'))
        deny.start()
        self.addCleanup(deny.stop)

    def test_all_six_previews_create_nothing_then_persist_correct_types(self):
        for kind, value in {**SAMPLES, 'mixed': MIXED}.items():
            response = self.client.post('/api/tasks/import-text', json=dict(task_type=kind, text=value), headers=self.headers)
            self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
            draft = response.json
            before = len(self.client.get('/api/tasks').json['tasks'])
            missing_review = self.client.post('/api/tasks', json=dict(name='Synthetic', task_type=kind,
                source_name=draft['source_name'], questions=draft['questions']), headers=self.headers)
            self.assertEqual(missing_review.status_code, 400)
            self.assertEqual(len(self.client.get('/api/tasks').json['tasks']), before)
            created = self.client.post('/api/tasks', json=dict(name='Synthetic ' + kind, task_type=kind,
                material_reviewed=True, source_name=draft['source_name'], passage=draft['passage'],
                instructions=draft['instructions'], questions=draft['questions']), headers=self.headers)
            self.assertEqual(created.status_code, 201, created.get_data(as_text=True))
            saved = self.client.get('/api/tasks/' + str(created.json['id'])).json
            self.assertEqual(saved['questions'][0]['kind'], draft['questions'][0]['kind'])
            if kind == 'translation':
                self.assertEqual(saved['questions'][0]['scoring_mode'], 'translation')
                self.assertEqual(saved['questions'][0]['source_text'], draft['questions'][0]['source_text'])
            if kind in ('summary', 'summary_cloze'):
                self.assertEqual(saved['questions'][0]['writing_config']['source_passage'], draft['questions'][0]['writing_config']['source_passage'])

    def test_text_preview_uses_selected_points_without_creating_or_inventing_answers(self):
        url='/api/tasks/import-text'
        result=self.client.post(url,json=dict(task_type='translation',text='1. 他喜欢阅读。',default_points=5),headers=self.headers)
        self.assertEqual(result.status_code,200,result.json)
        self.assertEqual(result.json['questions'][0]['points'],5)
        self.assertEqual(result.json['questions'][0]['answer'],'')
        self.assertEqual(self.client.get('/api/tasks').json['tasks'],[])
        for bad in (0,'five',True):
            self.assertEqual(self.client.post(url,json=dict(task_type='translation',text='1. 他喜欢阅读。',default_points=bad),headers=self.headers).status_code,400)

    def test_word_file_with_separate_answers_uses_the_same_preview_contract(self):
        response = self.client.post('/api/tasks/import-word', data={
            'task_type': 'translation', 'file': (io.BytesIO(docx('1. 他喜欢阅读。')), 'question.docx'),
            'answers_file': (io.BytesIO(docx('1. He enjoys reading.')), 'answers.docx')}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(response.json['questions'][0]['answer'], 'He enjoys reading.')
        self.assertEqual(self.client.get('/api/tasks').json['tasks'], [])

    def test_ai_preview_translation_uses_existing_client_and_rejects_ignored_answer_file(self):
        import json
        raw = docx('中译英\n1. 他喜欢阅读。\n参考译文\n1. He enjoys reading.')
        config = dict(base_url='https://fake.invalid', model='fake', api_key='synthetic-only')
        item = dict(kind='sentence', section='B', number=1, prompt=[1], answer=[3])
        with patch('settings.read_ai_review', return_value=config), patch('settings._chat', return_value=json.dumps({'questions':[item]})) as model:
            response = self.client.post('/api/tasks/import-word', data={'mode':'ai','task_type':'translation',
                'file':(io.BytesIO(raw),'synthetic.docx')}, headers=self.headers)
        self.assertEqual(response.status_code, 200, response.json)
        self.assertEqual(response.json['questions'][0]['scoring_mode'], 'translation')
        model.assert_called_once()
        response = self.client.post('/api/tasks/import-word', data={'mode':'ai','task_type':'translation',
            'file':(io.BytesIO(raw),'synthetic.docx'), 'answers_file':(io.BytesIO(raw),'answers.docx')}, headers=self.headers)
        self.assertEqual(response.status_code, 400)

    def test_bad_payload_missing_csrf_and_forged_type_are_rejected(self):
        response = self.client.post('/api/tasks/import-text', json=dict(task_type='essay', text='hello'))
        self.assertEqual(response.status_code, 403)
        for body in (dict(task_type='other', text='hello'), dict(task_type='essay', text=[]), dict(task_type='mixed', text='a' * 200001)):
            self.assertEqual(self.client.post('/api/tasks/import-text', json=body, headers=self.headers).status_code, 400)
        response = self.client.post('/api/tasks', json=dict(name='Fake', task_type='translation',
            questions=[dict(number=1, kind='essay', answer='', points=25)]), headers=self.headers)
        self.assertEqual(response.status_code, 400)

    def test_grammar_cloze_word_with_section_b_and_horizontal_answers_imports_in_grammar_and_mixed(self):
        grammar_doc = (
            'Grammar 每题一分，共十分，区分大小写，不区别的全部扣除。\n'
            'Section B\n'
            'Standing Out and Fitting In\n'
            'It is the time in a young person’s life (1) ____________ they face pressures '
            'and fit in (2) ____________ both peers and society. '
            'The group (3) ____________ (favor) over the individual.\n'
            '答案：\n'
            'Section B\n'
            '1. when    2. with    3. is favored'
        )
        for task_type in ('grammar', 'mixed'):
            with self.subTest(task_type=task_type):
                res = self.client.post('/api/tasks/import-word', data={
                    'task_type': task_type,
                    'file': (io.BytesIO(docx(grammar_doc)), '测试Grammar1.docx'),
                }, headers=self.headers)
                self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
                qs = res.json['questions']
                self.assertEqual(len(qs), 3)
                self.assertEqual([q['kind'] for q in qs], ['grammar', 'grammar', 'grammar'])
                self.assertEqual([q['answer'] for q in qs], ['when', 'with', 'is favored'])
                self.assertEqual(qs[2]['hint'], 'favor')
                self.assertEqual([q['points'] for q in qs], [1, 1, 1])
                created = self.client.post('/api/tasks', json=dict(
                    name='测试Grammar1', task_type=task_type, material_reviewed=True,
                    source_name=res.json['source_name'], passage=res.json['passage'],
                    instructions=res.json['instructions'], questions=qs,
                ), headers=self.headers)
                self.assertEqual(created.status_code, 201, created.get_data(as_text=True))

    def test_grammar_cloze_word_with_separate_answers_file(self):
        prompt_doc = 'Grammar 每题一分。\nSection B\nHe waited (1) ________ it stopped and kept (2) ________ (make) progress.'
        ans_doc = '1. until   2. making'
        res = self.client.post('/api/tasks/import-word', data={
            'task_type': 'grammar',
            'file': (io.BytesIO(docx(prompt_doc)), 'grammar_q.docx'),
            'answers_file': (io.BytesIO(docx(ans_doc)), 'grammar_a.docx'),
        }, headers=self.headers)
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        self.assertEqual([q['answer'] for q in res.json['questions']], ['until', 'making'])

    def test_underlined_spaces_and_wrapped_blank_formats_without_answer_section(self):
        doc = Document()
        doc.add_paragraph('Grammar 每题 1 分')
        p = doc.add_paragraph()
        p.add_run('It is the time (21)')
        r = p.add_run('      ')
        r.underline = True
        p.add_run(' they work hard ___22___ (adopt) new ideas and ___(23)___ progress.')
        buf = io.BytesIO()
        doc.save(buf)
        res = self.client.post('/api/tasks/import-word', data={
            'task_type': 'grammar',
            'file': (io.BytesIO(buf.getvalue()), 'blanks.docx'),
        }, headers=self.headers)
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        qs = res.json['questions']
        self.assertEqual([q['number'] for q in qs], [21, 22, 23])
        self.assertEqual(qs[1]['hint'], 'adopt')
        self.assertTrue(any('答案' in w for w in res.json['warnings']))

    def test_horizontal_answers_and_extra_unmatched_answers_warn_instead_of_blocking(self):
        draft = self.client.post('/api/tasks/import-text', json=dict(
            task_type='dictation',
            text='1. 苹果\n2. 去学校\n答案：\nSection B\n1. apple    2. go to school    3. extra item',
        ), headers=self.headers)
        self.assertEqual(draft.status_code, 200, draft.get_data(as_text=True))
        self.assertEqual([q['answer'] for q in draft.json['questions']], ['apple', 'go to school'])
        self.assertTrue(any('3' in w for w in draft.json['warnings']))

    def test_mixed_word_combines_grammar_cloze_and_writing_in_one_document(self):
        hybrid = (
            'Section B\n'
            'Students work hard (1) ________ they want to learn (2) ________ (build) skills.\n'
            'Guided Writing\n'
            'Write an email of 120-150 words about your school club.\n'
            '答案：\n'
            '1. because    2. to build'
        )
        res = self.client.post('/api/tasks/import-word', data={
            'task_type': 'mixed',
            'file': (io.BytesIO(docx(hybrid)), 'hybrid.docx'),
        }, headers=self.headers)
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        self.assertEqual([q['kind'] for q in res.json['questions']], ['grammar', 'grammar', 'essay'])
        self.assertEqual(res.json['questions'][0]['answer'], 'because')
        self.assertEqual(res.json['questions'][1]['answer'], 'to build')

    def test_ai_split_supports_shared_horizontal_answer_line_and_blocks_hallucination(self):
        import json
        raw = docx('Grammar\nHe waited (1) ____ and kept (2) ____.\n答案：\n1. until   2. making')
        config = dict(base_url='https://fake.invalid', model='fake', api_key='synthetic-only')
        valid_reply = {'questions': [
            dict(kind='grammar', section='B', number=1, prompt=[1], answer=[3], answer_text='until'),
            dict(kind='grammar', section='B', number=2, prompt=[1], answer=[3], answer_text='making'),
        ]}
        with patch('settings.read_ai_review', return_value=config), patch('settings._chat', return_value=json.dumps(valid_reply)):
            ok = self.client.post('/api/tasks/import-word', data={
                'mode': 'ai', 'task_type': 'grammar', 'file': (io.BytesIO(raw), 'g.docx'),
            }, headers=self.headers)
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        self.assertEqual([q['answer'] for q in ok.json['questions']], ['until', 'making'])

        hallucinated = {'questions': [
            dict(kind='grammar', section='B', number=1, prompt=[1], answer=[3], answer_text='invented_word'),
        ]}
        with patch('settings.read_ai_review', return_value=config), patch('settings._chat', return_value=json.dumps(hallucinated)):
            bad = self.client.post('/api/tasks/import-word', data={
                'mode': 'ai', 'task_type': 'grammar', 'file': (io.BytesIO(raw), 'g.docx'),
            }, headers=self.headers)
        self.assertEqual(bad.status_code, 400)
