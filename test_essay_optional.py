import json,unittest
from copy import deepcopy
from pathlib import Path
import essay_trial as essay
from test_mox_accept_wt import question,receipt,MISSING,FULL
HOLDOUT=json.loads((Path(__file__).parent/'tests/fixtures/essay_optional_holdout.json').read_text(encoding='utf-8'))['essay']

def optional_question(instructions=''):
    q=question();q['context']='Write an email to your friend about a school activity. You may also explain why you liked it.'
    q['writing_config']['requirements']=q['context'];q['writing_config']['key_points'][1]['text']='You may also explain why you liked it.'
    q['scoring_standard']['definition']=essay.definition(q,instructions);return q

def full_with_optional_missing():
    r=receipt(MISSING,missing=True);r['components']['content'].update(band_id='complete',deductions=[]);return r

class OptionalRequirementsTests(unittest.TestCase):
    def test_optional_missing_and_unknown_do_not_reduce_content_or_block_score(self):
        q=optional_question();r=full_with_optional_missing()
        for verdict in ('missing','unknown'):
            r['coverage'][1]['verdict']=verdict;got=essay.score(r,q,MISSING)
            self.assertEqual(got['score'],25);self.assertFalse(got['needs_teacher_review']);self.assertEqual(got['requirement_roles']['p2'],'optional')
        with self.assertRaisesRegex(ValueError,'选答'):essay.score(receipt(MISSING,missing=True),q,MISSING)
        r=full_with_optional_missing();r['coverage'].pop()
        self.assertEqual(essay.score(r,q,MISSING)['score'],25)
        r=full_with_optional_missing();r['coverage'][1].update(verdict='met',evidence='invented')
        got=essay.score(r,q,MISSING);self.assertEqual(got['score'],25);self.assertEqual(got['discarded_optional_feedback'],['p2'])
        self.assertEqual(essay.score(receipt(MISSING,missing=True),question(),MISSING)['score'],21)
        self.assertEqual(essay.score(receipt(FULL),q,FULL)['score'],25)
        self.assertEqual(essay.score(receipt(FULL),question(),FULL)['score'],25)
    def test_explicit_teacher_rules_win_and_conflicts_are_rejected(self):
        q=optional_question('[p2]: required');self.assertEqual(essay.score(receipt(MISSING,missing=True),q,MISSING)['score'],21)
        q=question();q['scoring_standard']['definition']=essay.definition(q,'p2: optional')
        self.assertEqual(essay.score(full_with_optional_missing(),q,MISSING)['score'],25)
        q=optional_question();q['writing_config']['key_points'][1]['text']='[required] You may also explain why you liked it.'
        q['scoring_standard']['definition']=essay.definition(q,'')
        self.assertEqual(essay.score(receipt(MISSING,missing=True),q,MISSING)['score'],21)
        with self.assertRaisesRegex(ValueError,'冲突'):optional_question('p2: optional\np2: required')
        with self.assertRaisesRegex(ValueError,'编号'):optional_question('[p99]: optional')
    def test_unclear_modality_is_not_guessed_from_keywords(self):
        for text in ('You may not omit the reason.','You might explain why you liked it.','Write about an activity and you may also explain why.','Explain why if appropriate.'):
            q=question();q['writing_config']['key_points'][1]['text']=text
            with self.subTest(text=text),self.assertRaisesRegex(ValueError,'不明确或混合要求'):essay.definition(q,'')
        q=question();q['writing_config']['key_points'][1]['text']='Describe an activity held in May.'
        d=essay.definition(q,'');self.assertEqual(essay.requirement_roles(q,d)['p2'],'required')
        q['writing_config']['key_points'][1]['text']='Explain why you might enjoy the club.'
        self.assertEqual(essay.requirement_roles(q,essay.definition(q,''))['p2'],'required')
    def test_frozen_reading_club_holdouts_same_text_and_added_reason(self):
        results=[]
        for name,has_reason,expected in [('required',False,21),('optional',False,25),('required',True,25),('optional',True,25)]:
            text=HOLDOUT['text'].replace('I enjoy it.',HOLDOUT['addition']) if has_reason else HOLDOUT['text']
            context=HOLDOUT[name];points=essay.task_points(context)
            q=dict(kind='essay',scoring_mode='strict',points=25,context=context,writing_config=dict(requirements=context,key_points=[dict(requirement_id='p'+str(i+1),text=t) for i,t in enumerate(points)]))
            q['scoring_standard']=dict(definition=essay.definition(q,''))
            raw=dict(components={k:dict(band_id='complete',reason='合成独立维度对照。',evidence=[text],deductions=[]) for k in essay.DIMENSIONS},coverage=[],feedback='合成读书会对照。',priority_action='具体说明活动与收获。',comments=[],review_reason='')
            for i,p in enumerate(q['writing_config']['key_points']):
                partial=name=='required' and not has_reason;missing=name=='optional' and not has_reason and i==1
                raw['coverage'].append(dict(requirement_id=p['requirement_id'],verdict='missing' if missing else 'partial' if partial else 'met',evidence='' if missing else text))
            if expected==21:raw['components']['content'].update(band_id='partial',deductions=[dict(root_cause_id='missing_reason',kind='task_omission',requirement_id='p1',quote='')])
            got=essay.score(raw,q,text);self.assertEqual(got['score'],expected);self.assertEqual(got['components']['language'],10);self.assertEqual(got['components']['organization'],5);results.append(got['score'])
        self.assertEqual(results,[21,25,25,25])
if __name__=='__main__':unittest.main()
