"""Editable task-type material previews; no database writes or model requests."""
import io
import math
import re

from docx import Document
from word_import import (ANSWER, NUMBERED_LINE, ANSWER_HEADING, WRITING_KINDS, SECTION, explicit_points,
                         parse_task_word, parse_word, task_draft, word_paragraphs, writing_config)

TASK_TYPES = {'dictation', 'grammar', 'translation', 'summary_cloze', 'summary', 'essay', 'mixed'}
HEADINGS = {
    '单词与短语默写': 'dictation', '单词默写': 'dictation', '词汇默写': 'dictation', 'dictation': 'dictation',
    '语法填空': 'grammar', '语篇语法填空': 'grammar', '语法': 'grammar', 'grammar': 'grammar',
    '中译英': 'translation', '句子翻译': 'translation', '整句翻译': 'translation', 'translation': 'translation',
    '概要填空': 'summary_cloze', 'summary填空': 'summary_cloze', 'summary cloze': 'summary_cloze',
    '概要写作': 'summary', 'summary writing': 'summary',
    '应用文写作': 'essay', '应用文': 'essay', '作文': 'essay', 'guided writing': 'essay', 'essay': 'essay',
}
REFERENCE = re.compile(r'^(?:参考译文|参考答案|标准答案|参考范文|参考版本|范文|译文|答案|reference(?: answer| translation)?|sample answer)\s*[:：]\s*(.*)$', re.I)
SOURCE = re.compile(r'^(?:阅读材料|原文材料|原文|source passage|source material)\s*[:：]\s*(.*)$', re.I)
REQUIREMENTS = re.compile(r'^(?:写作要求|题目要求|作答要求|要求|题目|写作题目|requirements?|prompt)\s*[:：]\s*(.*)$', re.I)
TEMPLATE = re.compile(r'^(?:填空模板|cloze template)\s*[:：]\s*(.*)$', re.I)


def check_type(value):
    if not isinstance(value, str) or value not in TASK_TYPES:
        raise ValueError('请选择支持的作业类型。')
    return value


def validate_task_type(value, questions):
    check_type(value)
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError('题目格式不正确。')
        kind = 'translation' if question.get('scoring_mode') == 'translation' else question.get('kind')
        if kind == 'unclassified' or not kind:
            raise ValueError('请先为未分类题目选择题型。')
        allowed = {'word', 'phrase'} if value == 'dictation' else {value}
        if value != 'mixed' and kind not in allowed:
            raise ValueError('题目类型与所选入口不一致，请核对或选择综合试卷。')


def heading(line):
    clean = re.sub(r'^(?:[IVX\d一二三四五六七八九十]+[.．、]\s*)', '', line).strip().rstrip(':：')
    clean = re.sub(r'\s*[（(].*[)）]\s*$', '', clean).strip().casefold()
    return HEADINGS.get(clean)


def chunks(lines):
    """Only split explicit question numbering; writing requirements stay together."""
    groups, current = [], []
    for line in lines:
        match = NUMBERED_LINE.fullmatch(line)
        if match:
            if current:
                groups.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        groups.append(current)
    return groups


def fields(lines):
    output = dict(prompt=[], source=[], requirements=[], template=[], references=[])
    target = 'prompt'
    for line in lines:
        match = REFERENCE.fullmatch(line)
        if match:
            output['references'].append(match[1])
            target = 'reference'
            continue
        match = SOURCE.fullmatch(line)
        if match:
            target = 'source'
            output[target].append(match[1])
            continue
        match = REQUIREMENTS.fullmatch(line)
        if match:
            target = 'requirements'
            output[target].append(match[1])
            continue
        match = TEMPLATE.fullmatch(line)
        if match:
            target = 'template'
            output[target].append(match[1])
            continue
        if target == 'reference':
            output['references'][-1] += '\n' + line
        else:
            output[target].append(line)
    return {key: '\n'.join(value).strip() if key != 'references' else [v.strip() for v in value if v.strip()]
            for key, value in output.items()}


def question_from(lines, kind, title, index, default_points=1):
    match = NUMBERED_LINE.fullmatch(lines[0]) if lines else None
    paper_number = int(match[1] or match[2]) if match else index
    content = [match[3], *lines[1:]] if match else lines
    data = fields(content)
    references = data['references']
    points = explicit_points('\n'.join(content), explicit_points(title, default_points))
    q = dict(number=index, kind=kind, answer=references[0] if references else '', variants=references[1:],
             points=points, context=data['prompt'], hint='', paper_section=kind, paper_number=str(paper_number))
    q['import_number'] = paper_number
    q['import_kind'] = kind
    if kind == 'dictation':
        answer = q['answer'] or (data['prompt'] if not re.search(r'[\u3400-\u9fff]', data['prompt']) else '')
        q.update(kind='phrase' if len(answer.split()) > 1 else 'word', answer=answer,
                 context=data['prompt'] if data['prompt'] != answer else '')
    elif kind == 'translation':
        original = re.sub(r'^(?:中文原题|中文原文|中文|题干)\s*[:：]\s*', '', data['prompt']).strip()
        q.update(kind='sentence', scoring_mode='translation', source_text=data['source'] or original,
                 translation_requirements=data['requirements'])
        # Preserve the Chinese worksheet anchor used by existing answer extraction.
        if not data['source']:
            q['context']=q['source_text']
    elif kind in WRITING_KINDS:
        requirements = data['requirements'] or data['prompt']
        q['context'] = requirements or data['source']
        if kind == 'summary_cloze' and data['template']:
            q['context'] = data['template']
        q['writing_config'] = writing_config(requirements, data['source'])
    else:
        q['kind'] = 'unclassified'
        q['source_text'] = data['source'] or data['prompt']
    return q


def merge_answers(questions, paragraphs):
    current_kind = None
    records, body = {}, []
    for line in paragraphs:
        clean = line.strip()
        if not clean:
            continue
        kind = heading(clean)
        if kind:
            current_kind = kind
            continue
        if ANSWER_HEADING.fullmatch(clean) or SECTION.fullmatch(clean):
            continue
        body.append(clean)
        inline = list(ANSWER.finditer(clean))
        if len(inline) >= 2:
            for m in inline:
                key = (current_kind, int(m[1] or m[2]))
                val = ' '.join(m[3].split())
                if not val:
                    continue
                if key in records:
                    raise ValueError('参考答案存在重复题号，请增加明确分组或核对后手动填写。')
                records[key] = val
            continue
        match = NUMBERED_LINE.fullmatch(clean)
        if match:
            key = (current_kind, int(match[1] or match[2]))
            if key in records:
                raise ValueError('参考答案存在重复题号，请增加明确分组或核对后手动填写。')
            records[key] = match[3]
        elif records:
            last = next(reversed(records))
            records[last] += '\n' + clean
    if not records and len(questions) == 1 and body:
        if questions[0]['answer'] and questions[0]['answer'] != '\n'.join(body):
            raise ValueError('试题内参考答案与独立答案文件冲突，请核对后保留一份。')
        questions[0]['answer'] = '\n'.join(body)
        return []
    used = set()
    for q in questions:
        number = q.get('import_number', q['number'])
        exact = (q.get('import_kind'), number)
        generic = (None, number)
        if exact in records:
            answer = records[exact]
            used.add(exact)
        elif generic in records:
            if sum(other.get('import_number', other['number']) == number for other in questions) != 1:
                raise ValueError('不同题型有相同原题号，参考答案须增加题型标题，不能自动猜配。')
            answer = records[generic]
            used.add(generic)
        else:
            continue
        if q['answer'] and q['answer'] != answer:
            raise ValueError('试题内参考答案与独立答案文件冲突，请核对后保留一份。')
        q['answer'] = answer
    if (body and not records) or (records and not used):
        q_nums = '、'.join(str(q.get('import_number', q['number'])) for q in questions[:15])
        a_nums = '、'.join(str(k[1]) for k in list(records)[:15])
        detail = f'（已识别题目题号：{q_nums or "无"}；答案题号：{a_nums or "未识别出编号"}）'
        raise ValueError(f'有参考答案未匹配到题目{detail}，请核对题型分组与原题号。')
    extra = [k[1] for k in records if k not in used]
    if extra:
        return [f'答案区存在未匹配到题目的题号：{"、".join(map(str, extra))}（已忽略，请在预览表中核对是否漏题）。']
    return []


def adapt_ai_draft(draft, task_type, translation_context=False):
    """Keep literal indexed AI imports; opt into semantic grading only explicitly."""
    check_type(task_type)
    for q in draft['questions']:
        if q['kind'] == 'sentence' and (task_type == 'translation' or translation_context):
            if not re.search(r'[\u3400-\u9fff]', q.get('context', '')):
                if task_type == 'translation':
                    raise ValueError('中译英需要可核对的中文原题，请补充中文原文后导入。')
                continue
            q.update(scoring_mode='translation', source_text=q['context'], translation_requirements='')
    validate_task_type(task_type, draft['questions'])
    draft['warnings'] = [w for w in draft.get('warnings', []) if '翻译目前沿用严格匹配规则' not in w]
    draft['warnings'].append('已按入口保留题型，请核对原题、参考答案、分值及评分标准后创建。')
    draft.update(task_type=task_type, requires_confirmation=True, unclassified_count=0)
    return draft


def preview_paragraphs(paragraphs, task_type, filename, answers=None, raw=None, default_points=1):
    check_type(task_type)
    if task_type == 'grammar' and raw:
        draft = parse_word(raw, filename, answers_paragraphs=answers, allow_missing_answers=True)
        return adapt_ai_draft(draft, task_type, False)
    if task_type == 'mixed' and raw and (any(SECTION.fullmatch(p) for p in paragraphs) or not any(heading(p) for p in paragraphs)):
        try:
            draft = parse_task_word(raw, filename)
        except ValueError:
            draft = None
        if draft:
            merge_warnings = merge_answers(draft['questions'], answers) if answers else []
            adapted = adapt_ai_draft(draft, task_type, any(heading(p) == 'translation' or p == '翻译' for p in paragraphs))
            adapted['warnings'].extend(merge_warnings)
            return adapted
    boundary = next((i for i, p in enumerate(paragraphs) if ANSWER_HEADING.fullmatch(p)), None)
    internal_answers = paragraphs[boundary+1:] if boundary is not None else []
    paragraphs = paragraphs[:boundary] if boundary is not None else paragraphs
    sections, current = [], None
    for line in paragraphs:
        kind = heading(line)
        if kind:
            if task_type != 'mixed' and kind != task_type:
                raise ValueError('文档题型与所选入口不同，请核对或选择综合试卷。')
            current = dict(kind=kind, title=line, lines=[])
            sections.append(current)
        elif current is not None:
            current['lines'].append(line)
    if not sections:
        sections = [dict(kind=task_type if task_type != 'mixed' else 'unclassified', title='', lines=paragraphs)]
    questions = []
    for section in sections:
        batches = [section['lines']] if section['kind'] in WRITING_KINDS else chunks(section['lines'])
        for batch in batches:
            if batch and any(batch):
                questions.append(question_from(batch, section['kind'], section['title'], len(questions) + 1, default_points))
    merge_warnings = []
    if internal_answers:
        merge_warnings.extend(merge_answers(questions, internal_answers))
    if answers:
        merge_warnings.extend(merge_answers(questions, answers))
    for q in questions:
        if q.get('import_kind') == 'dictation':
            q['kind'] = 'phrase' if len(q['answer'].split()) > 1 else 'word'
        q.pop('import_number', None)
        q.pop('import_kind', None)
        if len(q['context']) > 10000 or len(q['answer']) > 4000 or any(len(v) > 4000 for v in q['variants']):
            raise ValueError('单题材料过长，请拆分试题或调整段落。')
    # Printable prompts must never include labelled reference-answer blocks.
    prompt_lines, in_reference = [], False
    for line in paragraphs:
        if REFERENCE.fullmatch(line):
            in_reference = True
        elif heading(line) or NUMBERED_LINE.fullmatch(line) or SOURCE.fullmatch(line) or REQUIREMENTS.fullmatch(line) or TEMPLATE.fullmatch(line):
            in_reference = False
        if not in_reference:
            prompt_lines.append(line)
    draft = task_draft(filename, questions, '\n\n'.join(prompt_lines))
    draft['warnings'] = ['仅为预览草稿，尚未保存；请核对题型、原题、参考答案、材料及分值。',
                         f'未明确标注的题目分值按当前默认 {default_points:g} 分，请核对；题目明确分值优先，AI 建议不代替教师最终成绩。',
                         *merge_warnings]
    count = sum(q['kind'] == 'unclassified' for q in questions)
    if count:
        draft['warnings'].append(f'有 {count} 道题无法可靠分类，请手动选择题型后创建。')
    missing = [str(q['number']) for q in questions if not q['answer'] and q['kind'] not in WRITING_KINDS]
    if missing:
        draft['warnings'].append('以下题目缺少参考答案，请补充：' + '、'.join(missing))
    draft.update(task_type=task_type, requires_confirmation=True, unclassified_count=count)
    return draft


def preview_word(raw, filename, task_type, answers_raw=None):
    return preview_paragraphs(word_paragraphs(raw), task_type, filename,
                              word_paragraphs(answers_raw) if answers_raw else None, raw)


def preview_text(text, task_type, answers_text='', name='粘贴题目', *, default_points=1):
    check_type(task_type)
    if type(default_points) not in (int,float) or not 0<default_points<=1000 or not math.isfinite(default_points) or abs(default_points*100-round(default_points*100))>1e-7:
        raise ValueError('默认每题分值须在 0.01—1000 范围内，最多两位小数。')
    if not isinstance(text, str) or not text.strip() or len(text) > 200000:
        raise ValueError('请粘贴 1—200000 个字符的题目文字。')
    if not isinstance(answers_text, str) or len(answers_text) > 200000:
        raise ValueError('参考答案文字过长或格式不正确。')
    paragraphs = [line.strip() for line in text.splitlines() if line.strip()]
    document = Document()
    for line in paragraphs:
        document.add_paragraph(line)
    data = io.BytesIO()
    document.save(data)
    return preview_paragraphs(paragraphs, task_type, str(name)[:120] + '.txt',
                              [line.strip() for line in answers_text.splitlines() if line.strip()], data.getvalue(),default_points)
