import hashlib,json,unittest
from copy import deepcopy
from pathlib import Path
import practice_direct as direct

CASES=json.loads((Path(__file__).parent/'tests/fixtures/essay_public_v3_selected.json').read_text(encoding='utf-8'))

def essay_basis_definition(q,instructions=''):
    d=direct.draft_for_question(q);d['standard_type']='teacher_custom'
    d['source_metadata']=dict(source_version=direct.ESSAY_VERSION,scope='普通课堂直接AI建议，非官方考试档位；教师点击授权，未逐项人工审核')
    d['policy'].update(requirements=instructions,task_prompt=q.get('context',''),subcriteria=direct.content_requirements(q,instructions),special_cases=['意义优先，接受合理改写；同一根因不重复扣分。','内容遗漏只影响内容或语义，不作为独立语言/组织错误。','区分真正错误和可选润色，英美拼写差异不扣分。'])
    d['score_bands']={k:[dict(id='classroom_range',min_score_cents=0,max_score_cents=v,description='课堂建议连续分值预算，结合任务完成和实际质量评价，非官方档位。')] for k,v in d['dimensions'].items()}
    return direct.validate_for_publish(d)

def question():
    return dict(CASES[0]['question'],writing_config={})

def response(d,missing=False,grammar=False):
    rows=[]
    for p in d['policy']['subcriteria']:
        last=p['text'].lower().startswith('ask ')
        rows.append(dict(requirement_id=p['requirement_id'],verdict='missing' if missing and last else 'met',kind='omission' if missing and last else 'none',deduction=2 if missing and last else 0,evidence='' if missing and last else [],reason='构造：没有提出具体询问。' if missing and last else '构造：交际内容可辨认，未要求照抄题面。'))
    return dict(scores=dict(language=8 if grammar else 10,organization=5),reasons=dict(language='独立语法错误。' if grammar else '语言正确。',organization='邮件形式得体。'),content_assessment=rows,feedback='构造对照，不是真实模型或教师评分。',priority_action='补具体问题。' if missing else '保留准确表达。')

class EssayAtomicTests(unittest.TestCase):
    def test_reference_is_optional_and_does_not_change_program_scoring(self):
        text=CASES[0]['student_answer'];scores=[]
        for reference in ('', 'A different sample with different examples and wording.'):
            q=question();q['answer']=reference;d=essay_basis_definition(q)
            self.assertIn('不因为措辞、例子或结构与范文不同扣分',direct.prompt(q,d,text))
            scores.append((direct.score(response(d),d,text)['score'],direct.score(response(d,missing=True),d,text)['score'],direct.score(response(d,grammar=True),d,text)['components']['language']))
        self.assertEqual(scores,[(25,23,8),(25,23,8)])

    def test_explicit_tasks_are_atomic_and_context_is_not_restatement_requirement(self):
        d=essay_basis_definition(question());points=d['policy']['subcriteria']
        self.assertEqual([p['text'].rstrip('.') for p in points[1:]],[
            "Share Sandy's excitement",'say whether you would rather go to the first-evening rock concert or relax at home','decline mountain climbing and say why','ask Sandy a question'])
        self.assertEqual(points[0]['scoring_dimension'],'context')
        self.assertEqual(sum(p['scoring_dimension']=='content' for p in points),4)
        raw=response(d);raw['content_assessment']=raw['content_assessment'][1:]
        self.assertEqual(direct.score(raw,d,CASES[0]['student_answer'])['score'],25)
        raw['content_assessment'].pop()
        with self.assertRaises(ValueError):direct.score(raw,d,CASES[0]['student_answer'])
        raw=response(d);raw['content_assessment'][0].update(verdict='missing',kind='omission',deduction=1,reason='构造：未重复收件人姓名和停留时长。')
        self.assertEqual(direct.score(raw,d,CASES[0]['student_answer'])['score'],25)
        self.assertEqual(direct.score(response(d,missing=True),d,CASES[0]['student_answer'])['score'],23)
        self.assertEqual(direct.score(response(d,grammar=True),d,CASES[0]['student_answer'])['components']['content'],10)
        raw['content_assessment'][0].update(verdict='partial',kind='inaccuracy',deduction=1,evidence='I will stay for two weeks.',reason='构造：明确歪曲停留时长，而非没复述。')
        self.assertEqual(direct.score(raw,d,CASES[0]['student_answer']+' I will stay for two weeks.')['score'],24)
        q=question();q['context']+=' Include a polite greeting and closing.';d=essay_basis_definition(q);raw=response(d)
        raw['content_assessment'][0].update(verdict='missing',kind='omission',deduction=1)
        raw['content_assessment'][-1].update(verdict='missing',kind='omission',deduction=1)
        raw['scores']['organization']=4
        self.assertEqual(direct.score(raw,d,CASES[0]['student_answer'])['components'],dict(content=10,language=10,organization=4))

    def test_indirect_question_and_paraphrase_do_not_require_formula_words(self):
        text="Hi friend,\nI'm happy about the visit too.\nThe concert sounds fun, so count me in.\nClimbing isn't for me because heights frighten me.\nPlease tell me how your family is doing.\nSee you,\nA"
        d=essay_basis_definition(question());raw=response(d)
        quotes=["I'm happy about the visit too.",'The concert sounds fun, so count me in.',"Climbing isn't for me because heights frighten me.",'Please tell me how your family is doing.']
        for p,quote in zip(raw['content_assessment'][1:],quotes):p['evidence']=[quote]
        result=direct.score(raw,d,text);self.assertEqual(result['score'],25)
        self.assertEqual(len(result['content_evidence']),4)
        for word in ('rather','Sandy','one-week','?'):self.assertNotIn(word,text)

    def test_explicit_teacher_points_and_optional_scope_are_preserved(self):
        q=question();q['writing_config']=dict(key_points=[dict(requirement_id='teacher_duration',text='State how long you will stay.')])
        d=essay_basis_definition(q);self.assertEqual(d['policy']['subcriteria'][0]['requirement_id'],'teacher_duration')
        self.assertEqual(d['policy']['subcriteria'][0]['scoring_dimension'],'content')
        q=question();q['context']='Write an email about a visit. You may explain why; include a date.'
        with self.assertRaises(ValueError):essay_basis_definition(q)

    def test_multi_literal_evidence_and_only_contiguous_whitespace_are_accepted(self):
        d=essay_basis_definition(question());raw=response(d);point=raw['content_assessment'][2]
        point.update(verdict='partial',kind='underdeveloped',deduction=1,evidence=['Of course I can go.',"I don't mind about rock."],reason='构造：两条可定位的片段支持局部判断。')
        r=direct.score(raw,d,CASES[0]['student_answer']);self.assertEqual(r['score'],24)
        self.assertEqual(len(r['content_evidence'][point['requirement_id']]),2)
        point['evidence']=['Hi my dearest friend, I’m excited about that as you.']
        self.assertEqual(direct.score(raw,d,CASES[0]['student_answer'])['score'],24)
        for bad in (['Of course I can go.','invented quote'],["Of course I can go. ... I don't mind about rock."]):
            point['evidence']=bad;r=direct.score(raw,d,CASES[0]['student_answer'])
            self.assertIsNone(r['score']);self.assertFalse(r['can_adopt'])
        point.update(verdict='met',kind='none',deduction=0,evidence=['invented quote'])
        r=direct.score(raw,d,CASES[0]['student_answer'])
        self.assertEqual(r['score'],25);self.assertNotIn(point['requirement_id'],r['content_evidence'])
        self.assertTrue(r['content_hidden_evidence']) # Invalid optional citation is never treated as verified proof.

    def test_old_semantically_wrong_receipt_is_not_refitted_with_new_ids(self):
        c=CASES[0];r=direct.score(c['raw_response'],c['standard'],c['student_answer'])
        self.assertIsNone(r['score']);self.assertEqual(r['components']['language'],6)
        with self.assertRaises(ValueError):direct.score(c['raw_response'],essay_basis_definition(question()),c['student_answer'])
        c=CASES[1];self.assertEqual(direct.score(c['raw_response'],c['standard'],c['student_answer'])['score'],23)

    def test_prompt_covers_meaning_questions_and_unrequired_fixed_forms(self):
        q=question();p=direct.prompt(q,essay_basis_definition(q),CASES[0]['student_answer'])
        for marker in ('间接询问','不要求固定比较句式','情境','片段数组'):self.assertIn(marker,p)
        self.assertIn('未重复',p)

if __name__=='__main__':unittest.main()
