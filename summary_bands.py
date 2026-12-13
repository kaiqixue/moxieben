"""Shanghai High School Summary Writing (10-pt: content 5 + language 5, A-F bands)."""
import hashlib
import json
import re
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from scoring_quotes import resolve_quote
from writing_grading import word_count

VERSION = 'practice-summary-shanghai-v1'
PROMPT_REVISION = 'summary-shanghai-20261210-v1'
BAND_IDS = ('F', 'E', 'D', 'C', 'B', 'A')
BAND_LABELS = dict(A='A档', B='B档', C='C档', D='D档', E='E档', F='F档')

# Verbatim 2026 Shanghai Senior 3 First Mock rubric anchor descriptions (F -> A).
DESCRIPTIONS = {
    'content': [
        '完全未作答或作答与本题无关。',
        '几乎不能概括文章的主旨大意，未涉及文中有意义的相关信息。',
        '未能准确概括文章主旨大意，遗漏较多主要信息或留有过多细节信息。',
        '能概括文章主旨大意，但遗漏部分主要信息。',
        '能准确概括文章主旨大意，但遗漏个别主要信息。',
        '能准确、全面地概括文章主旨大意，并涵盖主要信息。',
    ],
    'language': [
        '完全未作答或作答与本题无关。',
        '几乎不能用自己的语言连贯、正确地表述。',
        '基本能用自己的语言表述，但连贯性较差，且严重语言错误较多。',
        '基本能用自己的语言连贯、正确地表述，但连贯性较差，且有少量不影响表意的语言错误。',
        '能用自己的语言较连贯、正确地表述，但有个别语言错误。',
        '能用自己的语言连贯、正确地表述。',
    ],
}

RULES = [
    '上海概要写作默认10分制：内容5分、语言（含连贯性与独立表达）5分，采用A–F六档，档内以0.5分步进微调，禁止逐错机械倒扣。',
    '内容只评价主旨与核心要点覆盖、逻辑准确性及去冗余程度；不得奖励原文未提及的个人观点、情感升华或拓展。',
    '语言综合评价独立改写（Paraphrasing）、句间连贯性与语法词汇准确性；专有名词和核心术语保留不算抄袭，大面积机械照抄原文应降入低档。',
    '字数由程序精确统计并按本题冻结的超词策略统一调整，模型只给调整前的原分，不重复扣字数分。',
    '模型输出的建议分永不写入教师最终成绩；教师可直接调整最终分并留痕。',
]

WORD_POLICIES = {
    'lenient': dict(mode='lenient', label='宽松练习（超词仅提醒，不扣分）', near_over=5, near_penalty_cents=0, far_penalty_cents=0),
    'standard': dict(mode='standard', label='常规模拟（超1–5词扣0.5分，超6词及以上扣1分）', near_over=5, near_penalty_cents=50, far_penalty_cents=100),
    'strict': dict(mode='strict', label='严苛考场（超1–10词扣1分，超11词及以上扣2分）', near_over=10, near_penalty_cents=100, far_penalty_cents=200),
}


def word_policy(q, instructions=''):
    """Determine summary word limit and over-limit penalty preset from question + teacher instructions."""
    from writing_grading import config
    cfg = config(q.get('writing_config'), 'summary')
    word_max = cfg.get('word_max') or 60
    source_text = '\n'.join(part for part in (q.get('context', ''), cfg.get('requirements', ''), instructions or '') if part)
    for m in re.finditer(r'(?:no\s+more\s+than|at\s+most|不超过|至多|限)\s*(\d{1,4})\s*(?:words?\b|词)', source_text, re.I):
        n = int(m.group(1))
        if 10 <= n <= 1000:
            word_max = n
    mode = 'standard'
    if re.search(r'宽松练习|不按字数扣分|不扣字数|仅提醒不扣分|lenient', source_text, re.I):
        mode = 'lenient'
    elif re.search(r'严苛考场|严格扣分|strict', source_text, re.I):
        mode = 'strict'
    elif re.search(r'常规模拟|standard', source_text, re.I):
        mode = 'standard'
    policy = dict(WORD_POLICIES[mode], word_max=word_max)
    return policy


def _build_bands(dim, maximum):
    """Build contiguous A-F score bands covering [0, maximum] with F=0 and E..A equal fifths."""
    if maximum < 250 or maximum % 50:
        raise ValueError('上海概要分档标准以0.5分计分，请使用10分（内容5+语言5）或可按半分划分的满分')
    cuts = [0] + [maximum * p // 100 for p in (20, 40, 60, 80, 100)]
    bands = [dict(id='F', min_score_cents=0, max_score_cents=0, description=DESCRIPTIONS[dim][0])]
    for idx, bid in enumerate(('E', 'D', 'C', 'B', 'A'), start=1):
        lo = cuts[idx - 1] + 1
        hi = cuts[idx]
        bands.append(dict(id=bid, min_score_cents=lo, max_score_cents=hi, description=DESCRIPTIONS[dim][idx]))
    return bands


def configure(d, q, instructions=''):
    total = d['total_score_cents']
    if total < 500 or total % 100:
        raise ValueError('上海概要分档标准以内容/语言各占一半且0.5分步进计分，请使用10分等整数满分')
    content_budget = total // 2
    language_budget = total - content_budget
    if content_budget % 50 or language_budget % 50:
        raise ValueError('上海概要内容与语言预算须为0.5分整数倍')
    d['dimensions'] = dict(content=content_budget, language=language_budget)
    d['score_bands'] = {dim: _build_bands(dim, budget) for dim, budget in d['dimensions'].items()}
    policy = word_policy(q, instructions)
    instruction = Path(__file__).with_name('summary_prompt_shanghai_v1.md').read_text(encoding='utf8')
    d['source_metadata'].update(
        source_version=VERSION,
        notes=f'shanghai-summary-af-20261210;prompt={PROMPT_REVISION};word_mode={policy["mode"]}',
        scope='上海高中英语概要写作课堂试行细则（参照2026一模A–F六档框架，具体超词与抄写尺度支持教师调整）',
    )
    d['policy'].update(
        task_prompt=q.get('context', '') or 'Summarize the main idea and main points in no more than 60 words.',
        requirements=instructions or '',
        special_cases=deepcopy(RULES),
        word_max=policy['word_max'],
        word_count_penalty_enabled=policy['mode'] != 'lenient',
        summary_word_policy=policy,
        summary_prompt_template=dict(
            revision=PROMPT_REVISION,
            text=instruction,
            sha256=hashlib.sha256(instruction.encode()).hexdigest(),
        ),
    )
    return d


def band_score_ranges(d):
    out = {}
    for dim, bands in d['score_bands'].items():
        dim_ranges = {}
        for b in reversed(bands):
            lo, hi = b['min_score_cents'], b['max_score_cents']
            allowed = [c / 100 for c in range(0, hi + 1, 50) if lo <= c <= hi]
            if allowed:
                span = f'{allowed[0]:g}' if len(allowed) == 1 else f'{allowed[0]:g}–{allowed[-1]:g}'
                dim_ranges[b['id']] = f'{span}（允许：' + '/'.join(f'{x:g}' for x in allowed) + '）'
        out[dim] = dim_ranges
    return out


def _word_tokens(text):
    return [(m.group(0).lower(), m.start(), m.end()) for m in re.finditer(r"[A-Za-z]+(?:['’\-][A-Za-z]+)*|\d+(?:[.,]\d+)*", text or '')]


def find_overlap_clues(source_passage, student_text, min_words=4):
    """Deterministic pre-scan of contiguous >=min_words overlaps; clues only, never auto-penalizes."""
    src_tokens = _word_tokens(source_passage)
    stu_tokens = _word_tokens(student_text)
    if len(src_tokens) < min_words or len(stu_tokens) < min_words:
        return [], 0.0
    src_words = [t[0] for t in src_tokens]
    stu_words = [t[0] for t in stu_tokens]
    index = {}
    for i in range(len(src_words) - min_words + 1):
        key = tuple(src_words[i:i + min_words])
        index.setdefault(key, []).append(i)
    clues = []
    covered = set()
    i = 0
    while i <= len(stu_words) - min_words:
        key = tuple(stu_words[i:i + min_words])
        starts = index.get(key)
        if not starts:
            i += 1
            continue
        best_len = min_words
        best_src = starts[0]
        for s_idx in starts:
            length = min_words
            while i + length < len(stu_words) and s_idx + length < len(src_words) and stu_words[i + length] == src_words[s_idx + length]:
                length += 1
            if length > best_len:
                best_len = length
                best_src = s_idx
        for k in range(i, i + best_len):
            covered.add(k)
        stu_quote = student_text[stu_tokens[i][1]:stu_tokens[i + best_len - 1][2]]
        src_quote = source_passage[src_tokens[best_src][1]:src_tokens[best_src + best_len - 1][2]]
        clues.append(dict(student_quote=stu_quote, source_quote=src_quote, word_length=best_len))
        i += best_len
    ratio = round(len(covered) / len(stu_words), 4) if stu_words else 0.0
    return clues[:12], ratio


def prompt(q, d, text):
    from writing_grading import config
    cfg = config(q.get('writing_config'), 'summary')
    source_passage = cfg.get('source_passage', '')
    key_points = cfg.get('key_points', [])
    template = d['policy'].get('summary_prompt_template')
    instruction = template['text'] if template else Path(__file__).with_name('summary_prompt_shanghai_v1.md').read_text(encoding='utf8')
    revision = template['revision'] if template else PROMPT_REVISION + '-legacy-unfrozen'
    policy = d['policy'].get('summary_word_policy') or dict(WORD_POLICIES['standard'], word_max=d['policy'].get('word_max') or 60)
    clues, overlap_ratio = find_overlap_clues(source_passage, text)
    payload = dict(
        question_type='summary',
        task=d['policy'].get('task_prompt', ''),
        reading_material=source_passage,
        key_points=key_points,
        reference_summary=q.get('answer', ''),
        teacher_requirements=d['policy'].get('requirements', ''),
        rubric_version=VERSION,
        prompt_revision=revision,
        rules=d['policy'].get('special_cases', RULES),
        budgets={k: v / 100 for k, v in d['dimensions'].items()},
        band_score_ranges=band_score_ranges(d),
        bands=d['score_bands'],
        word_count=word_count(text),
        word_max=policy['word_max'],
        word_policy_mode=policy['mode'],
        overlap_clues=clues,
        raw_overlap_ratio=overlap_ratio,
        student_answer=text,
    )
    return instruction + '\n数据：' + json.dumps(payload, ensure_ascii=False)


def _anchor_optional_quote(quote, text):
    if not isinstance(quote, str) or not quote.strip():
        return None
    try:
        a, b, resolved = resolve_quote(quote, text, whitespace=True)
        return dict(quote=resolved, start=a, end=b)
    except ValueError:
        return None


def score(value, d, text, *, question=None):
    from writing_grading import config
    if not isinstance(value, dict):
        raise ValueError('概要分档回复结构无效')
    if not isinstance(value.get('components'), dict) or set(value['components']) != set(d['dimensions']):
        raise ValueError('概要分档结果缺少内容或语言')
    status = value.get('status', 'normal')
    if status not in ('normal', 'off_topic', 'copied', 'unreadable', 'uncertain'):
        raise ValueError('概要特殊情形无效')

    cfg = config(question.get('writing_config'), 'summary') if question else dict(source_passage='', key_points=[])
    source_passage = cfg.get('source_passage', '')
    configured_points = cfg.get('key_points', [])
    clues, overlap_ratio = find_overlap_clues(source_passage, text)

    scores = {}
    reviews = {}
    pending = {}
    for dim in ('content', 'language'):
        budget = d['dimensions'][dim]
        item = value['components'][dim]
        if not isinstance(item, dict) or not isinstance(item.get('reason'), str) or not item['reason'].strip():
            raise ValueError('概要分档缺少理由')
        n = item.get('score')
        if n is None and status == 'uncertain':
            scores[dim] = None
            pending[dim] = item['reason']
            continue
        if type(n) not in (int, float) or not Decimal(str(n)).is_finite() or not 0 <= n <= budget / 100 or Decimal(str(n)) * 2 % 1:
            raise ValueError('概要分数必须在预算内且为0.5分单位')
        band = next((b for b in d['score_bands'][dim] if b['id'] == item.get('band_id')), None)
        if not band or not band['min_score_cents'] <= round(n * 100) <= band['max_score_cents']:
            raise ValueError('概要分数与所选档位不一致')
        scores[dim] = n
        reviews[dim] = dict(score_cents=round(n * 100), band_id=item['band_id'], reason=item['reason'].strip())

    # Validate key-point coverage (strict when teacher supplied key_points; flexible extraction when omitted).
    raw_coverage = value.get('coverage')
    if not isinstance(raw_coverage, list) or len(raw_coverage) > 20:
        raise ValueError('概要要点覆盖结构无效')
    coverage = []
    if configured_points:
        expected_ids = {p['requirement_id']: p['text'] for p in configured_points}
        seen_ids = set()
        for entry in raw_coverage:
            if not isinstance(entry, dict):
                raise ValueError('概要要点覆盖项无效')
            rid = entry.get('requirement_id')
            verdict = entry.get('verdict')
            if rid not in expected_ids or rid in seen_ids or verdict not in ('met', 'partial', 'missing', 'unknown'):
                raise ValueError('概要要点编号或判定无效')
            seen_ids.add(rid)
            ev = entry.get('evidence') if isinstance(entry.get('evidence'), str) else ''
            located = _anchor_optional_quote(ev, text) if ev.strip() else None
            coverage.append(dict(
                requirement_id=rid,
                requirement=expected_ids[rid],
                verdict=verdict,
                evidence=located['quote'] if located else ev.strip(),
                start=located['start'] if located else None,
                end=located['end'] if located else None,
                explanation=entry.get('explanation', '').strip() if isinstance(entry.get('explanation'), str) else '',
            ))
        if seen_ids != set(expected_ids):
            raise ValueError('概要要点覆盖不完整')
    else:
        for i, entry in enumerate(raw_coverage):
            if not isinstance(entry, dict):
                continue
            verdict = entry.get('verdict')
            req = entry.get('requirement')
            if verdict not in ('met', 'partial', 'missing', 'unknown') or not isinstance(req, str) or not req.strip():
                continue
            ev = entry.get('evidence') if isinstance(entry.get('evidence'), str) else ''
            located = _anchor_optional_quote(ev, text) if ev.strip() else None
            coverage.append(dict(
                requirement_id=str(entry.get('requirement_id') or f'kp{i + 1}'),
                requirement=req.strip(),
                verdict=verdict,
                evidence=located['quote'] if located else ev.strip(),
                start=located['start'] if located else None,
                end=located['end'] if located else None,
                explanation=entry.get('explanation', '').strip() if isinstance(entry.get('explanation'), str) else '',
            ))

    # Optional copying checks & faithfulness issues (non-blocking if an individual optional quote fails anchoring).
    copying_checks = []
    for item in value.get('copying_checks') if isinstance(value.get('copying_checks'), list) else []:
        if not isinstance(item, dict):
            continue
        cls = item.get('classification')
        if cls not in ('acceptable_term', 'partial_lifting', 'sentence_lifting'):
            continue
        sq = item.get('student_quote') if isinstance(item.get('student_quote'), str) else ''
        located = _anchor_optional_quote(sq, text)
        copying_checks.append(dict(
            student_quote=located['quote'] if located else sq.strip(),
            start=located['start'] if located else None,
            end=located['end'] if located else None,
            source_quote=item.get('source_quote', '').strip() if isinstance(item.get('source_quote'), str) else '',
            classification=cls,
            paraphrase_suggestion=item.get('paraphrase_suggestion', '').strip() if isinstance(item.get('paraphrase_suggestion'), str) else '',
            explanation=item.get('explanation', '').strip() if isinstance(item.get('explanation'), str) else '',
        ))

    faithfulness_issues = []
    for item in value.get('faithfulness_issues') if isinstance(value.get('faithfulness_issues'), list) else []:
        if not isinstance(item, dict):
            continue
        kind = item.get('kind')
        exp = item.get('explanation')
        if kind not in ('extraneous_info', 'minor_detail', 'distortion') or not isinstance(exp, str) or not exp.strip():
            continue
        qtext = item.get('quote') if isinstance(item.get('quote'), str) else ''
        located = _anchor_optional_quote(qtext, text)
        faithfulness_issues.append(dict(
            kind=kind,
            quote=located['quote'] if located else qtext.strip(),
            start=located['start'] if located else None,
            end=located['end'] if located else None,
            explanation=exp.strip(),
        ))

    # Optional sentence-level comments (strictly anchored to student text for inline highlight/apply).
    errors = []
    discarded = 0
    seen_edits = set()
    for item in value.get('comments') if isinstance(value.get('comments'), list) else []:
        if not isinstance(item, dict):
            discarded += 1
            continue
        located = _anchor_optional_quote(item.get('quote'), text)
        exp = item.get('explanation')
        sug = item.get('suggestion')
        if not located or not isinstance(exp, str) or not isinstance(sug, str):
            discarded += 1
            continue
        edited = text[:located['start']] + sug + text[located['end']:]
        if edited in seen_edits:
            continue
        seen_edits.add(edited)
        err = dict(
            id=f'comment_{len(errors)}',
            quote=located['quote'],
            start=located['start'],
            end=located['end'],
            explanation=exp.strip(),
            suggestion=sug.strip(),
        )
        if isinstance(item.get('advanced'), str) and item['advanced'].strip():
            err['advanced'] = item['advanced'].strip()
        errors.append(err)

    feedback = value.get('feedback')
    if not isinstance(feedback, str) or not feedback.strip():
        raise ValueError('概要评分缺少中文总评')
    priority = value.get('priority_action')
    next_steps = [priority.strip()] if isinstance(priority, str) and priority.strip() else []
    compression_tip = value.get('compression_tip', '').strip() if isinstance(value.get('compression_tip'), str) else ''
    sample_summary = value.get('sample_summary', '').strip() if isinstance(value.get('sample_summary'), str) else ''

    if status in ('uncertain', 'unreadable'):
        pending['overall'] = feedback
    if any(c['verdict'] == 'unknown' for c in coverage):
        pending['content'] = '部分核心要点无法可靠判定，请教师核对。'

    if status == 'copied' and all(scores.get(k) == maximum / 100 and
                                  value['components'][k].get('band_id') == 'A'
                                  for k, maximum in d['dimensions'].items()):
        pending['overall'] = '回执标为照抄（copied），却给出内容和语言双 A 满分，请教师核对原文与作答。'

    count = word_count(text)
    policy = d['policy'].get('summary_word_policy') or dict(WORD_POLICIES['standard'], word_max=d['policy'].get('word_max') or 60)
    word_max = policy['word_max']
    template = d['policy'].get('summary_prompt_template')

    result = dict(
        errors=errors,
        discarded_annotations=discarded,
        coverage=coverage,
        copying_checks=copying_checks,
        overlap_clues=clues,
        copying_ratio=overlap_ratio,
        faithfulness_issues=faithfulness_issues,
        compression_tip=compression_tip,
        sample_summary=sample_summary,
        feedback=feedback.strip(),
        strengths=[],
        next_steps=next_steps,
        component_reviews=reviews,
        component_max_scores={k: v / 100 for k, v in d['dimensions'].items()},
        word_count=count,
        word_max=word_max,
        word_range=[None, word_max],
        word_policy_mode=policy['mode'],
        word_policy_label=policy.get('label', ''),
        word_count_penalty_enabled=policy['mode'] != 'lenient',
        total_adjustment_cents=0,
        total_adjustments=[],
        prompt_version=VERSION,
        prompt_revision=template['revision'] if template else 'legacy-unfrozen',
        template_binding='frozen' if template else 'legacy-unfrozen',
        rubric_scope=d['source_metadata'].get('scope', ''),
        scoring_mode='direct',
        can_adopt=not pending,
        needs_teacher_review=bool(pending),
        partial_result=bool(pending),
        pending_dimensions=pending,
        review_reason='；'.join(pending.values()) if pending else None,
        risk_flags=['model_uncertain'] if pending else [],
    )

    if pending:
        comps = {k: (None if k in pending else scores.get(k)) for k in d['dimensions']}
        for dim in pending:
            if dim in reviews:
                reviews[dim] = dict(score_cents=None, band_id=None, reason=pending[dim])
        result.update(score=None, components=comps, base_score_cents=None)
        return result

    base = sum(round(scores[k] * 100) for k in d['dimensions'])
    net = base
    over = count - word_max
    if over > 0:
        penalty = policy['near_penalty_cents'] if over <= policy['near_over'] else policy['far_penalty_cents']
        if penalty > 0:
            amount = min(net, penalty)
            net -= amount
            result['total_adjustments'].append(dict(
                rule='summary_word_limit',
                delta_cents=-amount,
                reason=f'{count}词，超出{word_max}词上限（超{over}词，按{policy["mode"]}规则调整）',
            ))
        else:
            result['total_adjustments'].append(dict(
                rule='summary_word_limit_notice',
                delta_cents=0,
                reason=f'{count}词，超出{word_max}词上限（超{over}词；宽松模式仅提醒，不扣分）',
            ))

    result.update(
        score=net / 100,
        components={k: scores[k] for k in d['dimensions']},
        base_score_cents=base,
        total_adjustment_cents=net - base,
    )
    return result
