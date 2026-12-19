"""Offline boundary checks for the December grading audit."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import practice_direct as direct
import test_essay_bands as essay
import test_summary_bands as summary
from practice_image import page_prompt, validate_references, reference_for_number

ROOT=Path(__file__).resolve().parent

class IntegrityTests(unittest.TestCase):
    def test_runtime_templates_without_source_mount(self):
        docker=(ROOT/'Dockerfile').read_text()
        allow=(ROOT/'.dockerignore').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            for path in ROOT.glob('*.py'):
                if not path.name.startswith('test_'):
                    shutil.copy(path,tmp)
            for name in ('essay_prompt_teacher_v3.md','summary_prompt_shanghai_v1.md'):
                self.assertIn('!/'+name,allow.splitlines())
                self.assertTrue(any(line.startswith('COPY ') and name in line.split() for line in docker.splitlines()))
                shutil.copy(ROOT/name,tmp)
            subprocess.run([sys.executable,'-E','-c',"""
import practice_direct as d, practice_image as i
q=dict(kind='essay',points=25,context='Describe your school.',answer='',writing_config={})
assert d.prompt(q,d.definition(q),'My school is small.')
assert i.page_prompt('essay',25,q['context'])
"""],cwd=tmp,check=True)

    def test_short_essay_boundaries(self):
        d=direct.definition(essay.question())
        for count,total in [(59,15),(60,23),(119,24),(120,25)]:
            for pending in [True,False]:
                with self.subTest(count=count,pending=pending):
                    raw=essay.reply()
                    if pending:
                        raw['status']='uncertain'
                        raw['components']['content']['score']=None
                    r=direct.score(raw,d,'word '*count)
                    self.assertEqual(r['score'],None if pending else total)
                    self.assertEqual(r['components']['language'],10)
                    self.assertEqual(r['components']['organization'],5)
                    if pending:
                        self.assertFalse(r['can_adopt'])
                        self.assertIsNone(r['components'].get('content'))

    def test_word_budget_aliases_and_receipt_conflicts(self):
        for word,answer in [('insist','He insists.'),('follow','Following'),('try','Tried'),
                            ('write','Written'),('stop','stopped'),('despite','DESPITE!')]:
            q=dict(kind='sentence',scoring_mode='translation',points=5,source_text=f'原题（{word}）',answer='',variants='[]')
            old=direct.definition(q)
            for label in ('指定词使用','指定词运用','指定词汇运用'):
                d=direct.definition(q,label+'1分，语法2分，表达1分，内容1分')
                raw=dict(score_unit='percent',scores={k:100 for k in d['dimensions']},core_reversal=False,unreadable=False)
                r=direct.score(raw,d,answer)
                self.assertEqual(r['suggested_score'],5)
                self.assertEqual(r['component_max_scores'],dict(semantic=1,grammar=2,expression=1,completeness=1))
                self.assertEqual(direct.score(raw,old,answer)['component_max_scores']['semantic'],1.75)
                r=direct.score(raw,d,'Although it was cold, he walked to school.')
                self.assertIsNone(r['suggested_score_cents'])
                self.assertFalse(r['can_adopt'])
                self.assertIn(word,r['review_reason'])
                self.assertEqual(r['grammar_score'],2)
            with self.assertRaises(ValueError):
                direct.definition(q,'内容1分，语义2分，语法2分，表达1分，指定词1分')

    def test_copied_double_a_only(self):
        q=summary._question()
        d=direct.definition(q)
        raw=summary._valid_reply(status='copied',coverage=[],copying_checks=[])
        for item in raw['components'].values():
            item.update(score=5,band_id='A')
        r=direct.score(raw,d,summary._words(45),question=q)
        self.assertIsNone(r['score'])
        self.assertIn('copied',r['review_reason'])
        self.assertFalse(r['can_adopt'])
        raw['status']='normal'
        self.assertEqual(direct.score(raw,d,summary._words(45),question=q)['score'],10)

    def test_reordered_references_and_no_reference_prompt(self):
        text='7. Second\n3. First'
        validate_references(text,['3','7'])
        self.assertEqual(reference_for_number(text,'3',2),'First')
        with self.assertRaises(ValueError):
            reference_for_number('3. One\n3. Two','3',2)
        self.assertIn('未提供教师参考译文',page_prompt('translation',5,''))
        self.assertNotIn('第二张图片是教师参考答案',page_prompt('translation',5,''))

    def test_points_control_is_image_only_and_resyncs(self):
        js=(ROOT/'static/practice-samples.js').read_text(encoding='utf8')
        self.assertIn("if (mode !== 'image' || !tasks.length) { box.hidden = true",js)
        if shutil.which('node'):
            body=js[js.index('function syncQuestionPoints()'):js.index('function configure()')]
            subprocess.run(['node','-e',body+'''
const box={},find=()=>box,fields={kind:{value:'translation'},points:{value:'5'}};
const parseTranslationTasks=()=>[{num:1},{num:2}],customQuestionPoints={},numberText=String,e=String;
for (const value of ['text','image','text']) {
    global.mode=value;
    syncQuestionPoints();
    if (box.hidden !== (value==='text') || box.innerHTML.includes('data-qpoint') !== (value==='image')) process.exit(1);
}
'''],check=True)
        self.assertRegex(js,r'mode = value;\s*syncQuestionPoints\(\)')
        self.assertNotIn('换行填写" required></textarea></label>\';',js)
