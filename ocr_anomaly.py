"""Conservative review flags for short English OCR. No spelling correction or scoring."""
import json
import re
from functools import lru_cache

from grading import compare, normalize_for_kind

KINDS = {'word', 'phrase', 'grammar'}
LABEL = '识别存疑 / 需对照原图'

def _edit_distance(a, b):
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = curr
    return prev[-1]

ENGLISH_FUNCTION_WORDS = frozenset({
    'a', 'an', 'the',
    'in', 'on', 'at', 'to', 'for', 'of', 'with', 'without', 'by', 'from', 'into', 'onto',
    'out', 'off', 'up', 'down', 'over', 'under', 'above', 'below', 'between', 'among',
    'through', 'throughout', 'across', 'along', 'around', 'about', 'after', 'before',
    'during', 'since', 'until', 'till', 'against', 'toward', 'towards', 'within', 'beyond',
    'beside', 'besides', 'behind', 'near', 'past', 'per', 'like', 'unlike', 'except',
    'despite', 'via', 'as', 'than',
    'and', 'or', 'but', 'nor', 'so', 'yet', 'if', 'unless', 'whether', 'that', 'which',
    'who', 'whom', 'whose', 'what', 'whatever', 'whoever', 'whichever', 'when', 'whenever',
    'where', 'wherever', 'why', 'how', 'however', 'because', 'although', 'though', 'while',
    'whereas', 'once', 'lest', 'either', 'neither', 'both', 'not', 'only', 'also', 'still',
    'then', 'thus', 'therefore', 'otherwise',
    'i', 'me', 'my', 'mine', 'myself', 'you', 'your', 'yours', 'yourself', 'yourselves',
    'he', 'him', 'his', 'himself', 'she', 'her', 'hers', 'herself', 'it', 'its', 'itself',
    'we', 'us', 'our', 'ours', 'ourselves', 'they', 'them', 'their', 'theirs', 'themselves',
    'this', 'these', 'those', 'one', 'ones', 'all', 'some', 'any', 'no', 'none', 'each',
    'every', 'many', 'much', 'more', 'most', 'few', 'little', 'less', 'least', 'other',
    'others', 'another', 'such', 'same', 'own', 'there', 'here',
    'be', 'am', 'is', 'are', 'was', 'were', 'been', 'being', 'do', 'does', 'did', 'done',
    'have', 'has', 'had', 'will', 'would', 'shall', 'should', 'can', 'could', 'may',
    'might', 'must', 'ought', 'need', 'dare', 'used',
})


ENGLISH_FUNCTION_WORDS |= frozenset("""
    never always often sometimes usually already just again ever well very too quite really even
    almost soon nearly rather hardly seldom recently finally probably certainly especially
    far ago away back now later long today tomorrow instead apart together alone
    cannot enough else upon alongside underneath inside outside round next plus minus
""".split())

IRREGULAR = {}
for _group in """
be am is are was were been being
have has had having
do does did done doing
go goes went gone going
bring brought
teach taught
write wrote written
think thought
good better best
well better best
bad worse worst
many more most
much more most
little less least
far farther farthest further furthest
child children
person people
man men
woman women
foot feet
tooth teeth
mouse mice
goose geese
ox oxen
leaf leaves
life lives
knife knives
see saw seen
come came
become became
take took taken
get got gotten
make made
give gave given
say said
tell told
know knew known
find found
feel felt
meet met
read read
leave left
keep kept
hold held
sleep slept
sell sold
pay paid
hear heard
sit sat
stand stood
eat ate eaten
drink drank drunk
run ran
begin began begun
break broke broken
choose chose chosen
speak spoke spoken
drive drove driven
ride rode ridden
rise rose risen
fly flew flown
fall fell fallen
buy bought
catch caught
fight fought
build built
send sent
spend spent
lose lost
win won
grow grew grown
draw drew drawn
understand understood
wear wore worn
swim swam swum
lie lay lain lying
lay laid
show showed shown
learn learnt learned
lead led
mean meant
shake shook shaken
forget forgot forgotten
throw threw thrown
hide hid hidden
sing sang sung
ring rang rung
wake woke woken
deal dealt
feed fed
seek sought
lend lent
steal stole stolen
cost cost
bear bore born borne
""".strip().splitlines():
    _forms = _group.split()
    for _form in _forms:
        IRREGULAR.setdefault(_form, set()).update(_forms)

def accepted(q):
    variants = q.get('variants') or []
    if isinstance(variants, str):
        variants = json.loads(variants)
    return [v for v in [q.get('answer'), *variants] if v]

def _hint(q):
    explicit = (q.get('hint') or '').strip()
    if explicit:
        return explicit.lower()
    context = q.get('context') or ''
    blank = r'[_＿]{2,}\s*[（(]\s*([a-zA-Z -]+?)\s*[)）]'
    number = re.escape(str(q.get('number', '')))
    match = re.search(r'[（(]\s*'+number+r'\s*[)）]\s*'+blank, context)
    if match:
        return match[1].lower()
    hints = re.findall(blank, context)
    return hints[0].lower() if len(hints)==1 and not re.search(r'[（(]\s*\d+\s*[)）]', context) else ''

@lru_cache(maxsize=1024)
def _family(root):
    forms = {root, *IRREGULAR.get(root, ())}
    forms.update(root+s for s in ('s','es','ed','ing','er','est','ly','ness','ment','ion','able'))
    if root.endswith('e'):
        forms.update(root[:-1]+s for s in ('ing','ed','er','est','able','ion'))
    if root.endswith('y'):
        forms.update(root[:-1]+s for s in ('ies','ied','ier','iest','ily','iness'))
    if re.search(r'[^aeiou][aeiou][^aeiouwxy]$', root):
        forms.update(root+root[-1]+s for s in ('ed','ing','er','est'))
    return frozenset(forms)

def machine_unmatched(q):
    return (q.get('kind') in KINDS and not q.get('matched') and not q.get('confirmed')
            and not q.get('teacher_edited') and not q.get('confirmed_blank')
            and q.get('score_override') is None and bool((q.get('transcript') or '').strip()))

def single_spelling_edit(text, answer):
    """One insertion, deletion, substitution or adjacent swap, with the same initial."""
    if not (re.fullmatch('[A-Za-z]+', text) and re.fullmatch('[A-Za-z]+', answer)):
        return False
    a, b = text.lower(), answer.lower()
    if a[0] != b[0] or a == b or abs(len(a) - len(b)) > 1:
        return False
    i = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    if len(a) != len(b):
        return a[i + 1:] == b[i:] if len(a) > len(b) else a[i:] == b[i + 1:]
    return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])

def detect_ocr_anomaly(transcript, question, *, peer_counts=None):
    kind = question.get('kind')
    text = normalize_for_kind(transcript or '',kind)
    answers = accepted(question)
    clear = dict(is_ood=False, reasons=[], severity='none')
    if kind not in KINDS or not text or (answers and compare(text,answers[0],answers[1:],kind=kind)['matched']):
        return clear
    words = text.lower().split()
    reasons = []
    if not re.fullmatch(r"[a-zA-Z]+(?:['’\-][a-zA-Z]+)*(?: [a-zA-Z]+(?:['’\-][a-zA-Z]+)*)*",text):
        reasons.append('invalid_characters')
    if answers and len(words) >= max(len(a.split()) for a in answers)+2:
        reasons.append('excess_words')
    roots = re.findall('[a-z]+',_hint(question)) if kind=='grammar' else []
    reference = set(re.findall('[a-z]+',' '.join(answers).lower()))
    typo = False
    if roots:
        family = set(reference - ENGLISH_FUNCTION_WORDS)
        for root in roots:
            family.update(_family(root))
        if len(roots) == 1 and sum(w in _family(roots[0]) for w in words) > 1:
            reasons.append('multiple_inflections')
        found = False
        for token in words:
            if token in family:
                found = True
            elif token in ENGLISH_FUNCTION_WORDS:
                continue
            elif len(token)<=2 or any(root.startswith(token) for root in roots):
                reasons.append('garbled_fragment')
            elif len(token)>=4 and any(len(root)>=4 and abs(len(root)-len(token))<=2
                    and not root.endswith(token) and _edit_distance(token,root)<=2
                    for root in [*roots, *(reference-ENGLISH_FUNCTION_WORDS)]):
                found = typo = True
            else:
                reasons.append('off_family_token')
        if found and len(words) > 1 and words[-1] in ('a', 'an', 'the') and words[-1] not in reference:
            reasons.append('trailing_article')
        if not found and not reasons:
            reasons.append('missing_hint_family')
    elif kind=='grammar' and reference and reference <= ENGLISH_FUNCTION_WORDS:
        # A short attached ending can turn one function word into another (with/in).
        if len(words) == 1 and words[0] in ENGLISH_FUNCTION_WORDS and any(
                len(w) >= 4 and words[0].startswith(w) and 0 < len(words[0])-len(w) <= 2
                for w in reference):
            reasons.append('attached_ending')
        if any(w not in ENGLISH_FUNCTION_WORDS for w in words):
            # A misspelt function word (e.g. "unti") still needs review even without AI.
            if single_spelling_edit(transcript, question['answer']):
                return dict(is_ood=True, reasons=['rare_spelling'], severity='medium')
            reasons.append('off_family_token')
    if reasons:
        return dict(is_ood=True,reasons=list(dict.fromkeys(reasons)),severity='high')
    if (typo and peer_counts is not None and peer_counts.get(text.lower())==1
            and not question.get('confirmed') and not question.get('teacher_edited')):
        return dict(is_ood=True,reasons=['rare_spelling'],severity='medium')
    if typo:
        return dict(is_ood=False,reasons=['possible_spelling'],severity='none')
    return clear

def single_read_risk(text, question):
    """Flag a plausible misread, never substitute the reference answer."""
    answers = accepted(question)
    if not answers or compare(text, answers[0], answers[1:], kind='grammar')['matched']:
        return
    word, target = text.lower(), answers[0].lower()
    if word == target:
        return
    number = re.escape(str(question.get('number') or ''))
    following = re.search(r'[（(]\s*'+number+r'\s*[)）]\s*_{2,}\s*([a-z]+)\b',
                          question.get('context') or '', re.I)
    if following and following[1].lower() == word:
        return '识别文字与空格后的印刷词相同，请核对是否串入题干。'
    if word in {'a '+target, 'an '+target, 'the '+target}:
        return '答案前多出冠词，请核对是否有划掉的文字。'
    if len(word) >= 8 and word.isalpha() and target in (word+'d', word+'ed'):
        return '长词末尾可能被截断，请核对过去式或分词词尾。'
    if word in {'why','where','when','what','which'} and target in {'why','where','when','what','which'}:
        return '仅有一次识别，疑问词容易混读，请核对手写答案。'


def flag_decision(decision, report):
    if not decision.get('uncertain') and report['reasons'] == ['rare_spelling']:
        decision['spelling_review'] = True
    decision.update(uncertain=True, ocr_anomaly_reasons=report['reasons'],
                    reason=f"疑似 OCR 识别异常（{decision['transcript']}），待视觉复读或人工核对。")

def close_to_answer(transcript,q,*,borderline=False):
    """Proximity requests a second reading. It does not itself establish an anomaly."""
    text = normalize_for_kind(transcript or '',q['kind']).lower()
    if not text:
        return False
    compact = text.replace(' ','')
    for answer in accepted(q):
        target = normalize_for_kind(answer,q['kind']).lower()
        limit = 1 if borderline else 2 if len(target)>=4 else 1 if len(target)>=3 else 0
        if compact==target.replace(' ',''):
            return True
        if abs(len(text)-len(target))<=limit and _edit_distance(text,target)<=limit:
            return True
        if borderline and abs(len(compact)-len(target.replace(' ','')))<=1 and _edit_distance(compact,target.replace(' ',''))<=1:
            return True
    return False

def reread_blocker(q, item, *, error_code=None, missing=False):
    """A veto wins over evidence agreement, including two identical bad readings."""
    if error_code is not None or item.get('error_code') is not None:
        return '视觉复读失败或超时，请对照原图确认。'
    if missing:
        return '视觉复读未返回本题，请对照原图确认。'
    text = item.get('transcript') or ''
    if item.get('status')!='readable' or not text.strip():
        return 'AI 视觉复读发现涂改或字迹难辨，请对照原图确认。'
    answers = accepted(q)
    if not answers:
        return '没有可核验的评分依据，请对照原图确认。'
    if compare(text,answers[0],answers[1:],kind=q['kind'])['matched']:
        return None
    if close_to_answer(text,q,borderline=True):
        return f'AI 视觉复读为「{text}」，与标准答案仅差 1 字或空格，请对照原图确认。'
    if detect_ocr_anomaly(text,q)['is_ood']:
        return f'AI 视觉复读为「{text}」，仍疑似 OCR 识别异常，请对照原图确认。'
    return None
