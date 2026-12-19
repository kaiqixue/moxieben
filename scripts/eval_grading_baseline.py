"""Offline replay of stored scores. No model calls or application startup."""
import argparse
import hashlib
import json
import math
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from html import escape
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from grading import compare

DB = ROOT / 'teacher-data/dictation.sqlite3'
DEMO = ROOT / 'tests/fixtures/eval_baseline_demo.json'
REAL = 'real_local_db_readonly'


def matched(row, text):
    return compare(text, row['answer'], row.get('variants', []), kind='grammar')['matched']


def replay(db, sheet, row, auto):
    from answer_extraction import grammar_candidates, number_occurrences, refine_grammar_region
    from automatic_grading import machine_decision

    q = {k: row[k] for k in ('number', 'question_id', 'context', 'hint', 'answer', 'variants')}
    q['kind'] = 'grammar'
    pages = [dict(p, blocks=json.loads(p['blocks'])) for p in sheet.values()]
    source = auto.get('source')
    regions = auto.get('regions') or []
    if not regions or source == 'no_valid_answer':
        return dict(auto, uncertain=True), '缺少有效机器作答，保留待核对'
    targets = pages
    if source == 'region_supplementary_ocr':
        pid = regions[0]['page_id']
        run = db.execute("""SELECT result FROM ocr_runs WHERE page_id=? AND success=1
            AND json_extract(result,'$.source')='automatic_region_supplement' ORDER BY id DESC LIMIT 1""",
            (pid,)).fetchone()
        if (not run or pid not in sheet or any(r['page_id'] != pid for r in regions)
                or sum(number_occurrences(p).count(q['number']) for p in pages) != 1):
            return dict(auto, uncertain=True), '局部证据不足或题号重复'
        targets = [dict(sheet[pid], blocks=json.loads(run[0])['blocks'])]
    found = grammar_candidates([q], targets)
    if not found:
        return dict(auto, uncertain=True), '重提取未唯一定位，保留历史框'
    item = found[0]
    if source == 'region_supplementary_ocr':
        item['regions'] = [dict(r, block_ids=[]) for r in item['regions']]
        refine_grammar_region(q, pages, item)
    previous = {}
    for e in auto.get('recognition_evidence', []):
        previous = machine_decision(e, previous, q, e['source'])
    if auto.get('uncertain') and not auto.get('recognition_conflict'):
        previous['uncertain'] = True
    result = machine_decision(item, previous, q, source)
    reasons = dict(off_family_token='偏离提示词或功能词范围', invalid_characters='异常字符',
                   excess_words='多余词', rare_spelling='近似拼写', trailing_article='尾随冠词',
                   attached_ending='功能词尾部粘连风险', missing_hint_family='缺少提示词词族')
    notes = [auto.get('transcript', '')]
    if result['transcript'] != notes[0]:
        notes.append('重提取为 ' + result['transcript'])
    if result['recognition_conflict']:
        notes.append('多次转写冲突')
    elif auto.get('recognition_conflict'):
        notes.append('清洗后转写一致')
    notes.extend(reasons.get(k, k) for k in result.get('ocr_anomaly_reasons', []))
    if source == 'region_supplementary_ocr':
        notes.append('局部补识别')
    if 'shared_paragraph' in result:
        notes.append('本图多题段落，仅供定位' if result['shared_paragraph'] else '本图单题文本块')
    return result, ' · '.join(notes)


def database(path, *, phase2=False):
    pages = defaultdict(dict)
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute('BEGIN')
        for p in db.execute('SELECT id,submission_id,original,width,height,blocks,status,answer_layout FROM pages'):
            pages[p['submission_id']][p['id']] = p
        for r in db.execute("""SELECT r.*, q.number,q.answer,q.variants,q.points,q.context,q.hint FROM reviews r
                JOIN questions q ON q.id=r.question_id WHERE q.kind='grammar' AND r.confirmed=1
                ORDER BY r.submission_id,r.question_id"""):
            auto = json.loads(r['auto_result'] or '{}') or {}
            sheet = pages[r['submission_id']]
            regions = auto.get('regions') or []
            ids = {b['page_id'] for b in regions if b.get('page_id') in sheet} or set(sheet)
            if not ids:
                raise ValueError('已确认语法题缺少原图，无法去重')
            note = ''
            if phase2:
                auto, note = replay(db, sheet, r, auto)
                regions = auto.get('regions') or []
            areas = []
            for region in regions:
                p = sheet.get(region.get('page_id'))
                if p and region.get('box'):
                    x, y, right, bottom = region['box']
                    areas.append((right-x)*(bottom-y)/(p['width']*p['height']))
            item = dict(kind='grammar', id=f"G{r['submission_id']}-{r['number']}",
                        images=['uploads/' + sheet[i]['original'] for i in ids],
                        question_number=r['number'], answer=r['answer'], variants=json.loads(r['variants']),
                        transcript=auto.get('transcript', ''), review=auto.get('uncertain', False)
                        or 'transcript' not in auto, box_ratio=max(areas, default=0),
                        ambiguous_page=not regions and len(ids)>1)
            if phase2:
                item['note'] = f"{note} · 框 {item['box_ratio']:.1%}" if areas else note + ' · 无框'
                if 'shared_paragraph' in auto:
                    item['geometry'] = 'paragraph' if auto['shared_paragraph'] else 'single'
            score = r['score_override']
            item['teacher_correct'] = (score == r['points'] if score is not None else
                                       not r['confirmed_blank'] and matched(item, r['transcript']))
            yield item


def unique(rows, base):
    hashes, seen, samples, ids = {}, set(), [], set()
    for row in rows:
        paths = [row['image_path']] if row.get('image_path') else row.get('images', [])
        keys = set()
        for name in paths:
            path = (base / name).resolve()
            if not path.is_relative_to(base.resolve()):
                raise ValueError('图片须位于样本目录内')
            if path not in hashes:
                with path.open('rb') as f:
                    hashes[path] = hashlib.file_digest(f, 'sha256').hexdigest()
            keys.add((hashes[path], row.get('question_number')))
        if keys & seen:
            continue
        seen.update(keys)
        if row['id'] in ids:
            raise ValueError('样本 id 重复')
        ids.add(row['id'])
        samples.append(row)
    return samples, dict(raw_count=len(rows), sample_count=len(samples), unique_images=len(set(hashes.values())),
                         image_files=len(hashes), ambiguous_pages=sum(bool(r.get('ambiguous_page')) for r in rows))


def avg(values):
    return mean(values) if values else None


def grammar(rows):
    errors, large, cases = [], [], {}
    recognition = scoring = labeled = 0
    for r in rows:
        if type(r['teacher_correct']) is not bool:
            raise ValueError('teacher_correct 需为布尔值')
        big = r.get('box_ratio', 0) > .15
        large.append(big)
        status = '待核对'
        if not r.get('review'):
            wrong = matched(r, r['transcript']) != r['teacher_correct']
            errors.append(wrong)
            status = '出分错误' if wrong else '一致'
            if r.get('human_transcript') is not None:
                labeled += 1
                if wrong:
                    if matched(r, r['human_transcript']) == r['teacher_correct']:
                        recognition += 1
                        status = '识图错'
                    else:
                        scoring += 1
                        status = '评分错'
        if r.get('question_number') is not None:
            status = f"第 {r['question_number']} 题 · {status}"
        cases[r['id']] = status + (' · 大框' if big else '') + (' · 教师判对' if r['teacher_correct'] else ' · 教师判错')
        if r.get('note'):
            cases[r['id']] += ' · ' + r['note']
    return dict(auto_count=len(errors), coverage=len(errors)/len(rows), error_count=sum(errors),
                error_rate=avg(errors), review_rate=(len(rows)-len(errors))/len(rows),
                large_box_rate=avg(large), labeled=labeled, recognition_errors=recognition if labeled else None,
                scoring_errors=scoring if labeled else None), cases


def writing(rows, mode):
    errors, severe, bands, spreads, cases = [], [], [], [], {}
    strata = {'high': [], 'mid': [], 'low': []}
    for r in rows:
        pred = r[mode]
        scores = pred.get('scores', [])
        teacher, full = r['teacher_score'], r['max_score']
        if not full > 0 or not math.isfinite(full) or any(not 0 <= s <= full for s in [teacher, *scores]):
            raise ValueError('分数越界')
        status = '人工复核'
        if scores and not pred.get('review'):
            delta = scores[0] - teacher
            errors.append(abs(delta))
            severe.append(abs(delta) >= .2 * full)
            strata['high' if teacher/full >= .8 else 'mid' if teacher/full >= .6 else 'low'].append(delta)
            if r.get('teacher_band') is not None and pred.get('band') is not None:
                bands.append(pred['band'] == r['teacher_band'])
            if len(scores)>1:
                spreads.append(max(scores)-min(scores))
            status = f'自动 {scores[0]} · 偏差 {delta:+g}' + (' · 严重' if severe[-1] else '')
        detail = f"{r.get('note','')} · 教师 {teacher}/{full} · {status}"
        if len(scores)>1:
            detail += ' · 多次评分 ' + ' / '.join(map(str, scores))
        if r.get('teacher_band') is not None and pred.get('band') is not None:
            detail += f" · 教师档 {r['teacher_band']} / 预测档 {pred['band']}"
        cases[r['id']] = detail
    stats = dict(auto_count=len(errors), coverage=len(errors)/len(rows),
                 review_rate=(len(rows)-len(errors))/len(rows), mae=avg(errors),
                 max_error=max(errors, default=None), severe_rate=avg(severe),
                 band_agreement=avg(bands), repeat_range=avg(spreads))
    for key, values in strata.items():
        stats[key+'_count'] = len(values)
        stats[key+'_bias'] = avg(values)
        stats[key+'_mae'] = avg(list(map(abs, values)))
    return stats, cases


def evaluate(rows, base, source):
    groups = {}
    for kind in ('grammar', 'translation', 'essay'):
        subset = [r for r in rows if r['kind']==kind]
        samples, counts = unique(subset, base)
        for mode in (['image'] if kind=='grammar' else ['image','text']):
            selected = samples if kind=='grammar' else [r for r in samples if mode in r]
            if selected:
                stats, cases = grammar(selected) if kind=='grammar' else writing(selected, mode)
                groups[f'{source} / {kind} / {mode}'] = dict(source=source, cases=cases,
                    metrics={**counts, 'mode_count':len(selected), **stats})
                if kind == 'grammar' and any('geometry' in r for r in selected):
                    groups[f'{source} / {kind} / {mode}']['geometry'] = {
                        k: [r['id'] for r in selected if r.get('geometry') == k]
                        for k in ('single', 'paragraph')}
    if not groups or any(r['kind'] not in ('grammar','translation','essay') for r in rows):
        raise ValueError('样本为空或题型无效')
    return groups


def phase4_replay():
    import practice_direct
    import writing_grading

    anchor = dict(label='中档', score=17, text='We shared our books at the fair. I enjoyed meeting new readers.',
                  reason='叙事清晰，细节不足。')
    # 同一题、同一转录，两组手工构造的分项回执。第二次只改变语言分。
    samples = [
        ('high', 23, 130, (7, 7, 4), (9, 9, 4), 'normal'),
        ('mid', 17, 119, (8, 8, 4), (8, 7, 4), 'normal'),
        ('low', 10, 55, (6, 9, 4), (5, 8, 3), 'normal'),
        ('review', 15, 125, (6, 6, 3), (6, 6, 3), 'unreadable'),
    ]
    groups = {}
    for mode, papers in [('without_anchors', []), ('with_anchors', [anchor])]:
        q = dict(kind='essay', scoring_mode='strict', points=25, context='Describe a book fair.',
                 answer='', writing_config=dict(anchor_papers=papers) if papers else {})
        d = practice_direct.definition(q)
        q['scoring_standard'] = dict(definition=d)
        rows, triggers = [], {}
        for ident, teacher, count, plain, anchored, status in samples:
            words = ('We shared books and met new readers at the fair. ' * 14).split()[:count]
            if ident == 'mid':
                words[1] = 'sh�red'
            text = ' '.join(words)
            payload = json.loads(writing_grading.prompt_v2(q, d, text).rsplit('\n数据：', 1)[1])
            if payload.get('anchor_papers', []) != papers or payload['student_answer'] != text:
                raise ValueError('作文重放输入与提示词不一致')
            content, language, organization = anchored if papers else plain
            scores = []
            for offset in (0, -.5):
                components = {}
                for dim, score in dict(content=content, language=language+offset, organization=organization).items():
                    band = next(b for b in d['score_bands'][dim] if b['min_score_cents']<=score*100<=b['max_score_cents'])
                    components[dim] = dict(score=score, band_id=band['id'], reason='合成分档依据', issues=[])
                if ident == 'mid':
                    components['language']['issues'].append(dict(kind='grammar', quote='sh�red',
                        explanation='核实动词拼写', correction='shared'))
                reply = dict(components=components, status=status, feedback='合成评语', priority_action='检查原文')
                result = writing_grading.score_v2_response(reply, q, text)
                if not offset:
                    triggers[ident] = [p['rule'] for p in result['image_check_points']]
                if result['score'] is not None:
                    scores.append(result['score'])
            rows.append(dict(id=ident, teacher_score=teacher, max_score=25, text=dict(scores=scores),
                             note='原图核对 '+('、'.join(triggers[ident]) or '无')))
        stats, cases = writing(rows, 'text')
        stats.update(mode_count=len(rows), image_check_cases=sum(map(bool, triggers.values())),
                     image_check_points=sum(map(len, triggers.values())))
        groups[mode] = dict(source='synthetic_demo', metrics=stats, cases=cases, image_check_rules=triggers)
    return groups


def phase3_replay():
    """Construct receipts independently of the demo's labels and candidate scores."""
    import practice_direct as direct
    import translation_grading as grading
    from practice_prompt import quick_definition

    rows = {r['id']: r for r in json.loads(DEMO.read_text(encoding='utf8'))['samples']
            if r['kind']=='translation'}
    receipts = {}
    for ident, source, answer, grammar in [
            ('t1', '她喜欢阅读。', 'Reading is something she enjoys.', 100),
            ('t2', '她昨天回家了。', 'She goes home yesterday.', 25),
            ('t4', '他昨天去上学了。', 'He walks to school yesterday.', 25)]:
        q = dict(scoring_mode='translation', kind='sentence', source_text=source, points=10, answer='')
        definition = direct.definition(q)
        raw = dict(score_unit='percent', scores=dict(semantic=100, grammar=grammar, expression=100),
                   reasons=dict(semantic='equivalent', expression='自然',
                                grammar='正确' if grammar==100 else '[root=tense] 过去时间误用现在时'),
                   core_reversal=False, unreadable=False)
        receipts[ident] = (definition, answer, raw)

    source = '如果明天下雨，我们就留在家里。'
    answer = 'We will stay home.'
    definition = quick_definition(dict(scoring_mode='translation', source_text=source, points=10), '')
    raw = dict(semantic_units=[dict(unit_id='meaning', verdict='partial', level='partial',
                root_cause_id='condition', evidence=dict(quote=answer,start=0,end=len(answer)), explanation='遗漏条件')],
               language_errors=[dict(error_id='e1',root_cause_id='condition',error_type='omission',
                severity='major',student_quote='',start=0,end=0,source_quote='如果明天下雨',source_start=0,
                source_end=6,explanation='遗漏条件',suggestion='If it rains tomorrow,',related_semantic_unit='meaning')],
               acceptable_variants=[],overall_feedback='补全条件',uncertainty=[],needs_teacher_review=False)
    receipts['t3'] = (definition, answer, raw)
    if rows.keys()!=receipts.keys():
        raise ValueError('合成翻译样本与协议回放不匹配')
    for ident, (definition, answer, raw) in receipts.items():
        result = grading.score_v2_response(raw, definition, answer, definition['policy']['source_text'])
        score = result['suggested_score']
        rows[ident]['text'] = dict(scores=[] if score is None else [score], review=not result['can_adopt'])
        rows[ident]['note'] += ' · ' + definition['source_metadata']['source_version']
        del rows[ident]['image']
    groups = evaluate(list(rows.values()), DEMO.parent, 'synthetic_demo')
    group = groups['synthetic_demo / translation / text']
    group['phase3'] = True
    group['receipts'] = {key:dict(standard=d,student_answer=text,response=raw)
                         for key,(d,text,raw) in receipts.items()}
    return groups


def dataset(path, candidate):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if data['source'] not in ('synthetic_demo', 'anonymized'):
        raise ValueError('JSON 来源须为 synthetic_demo 或 anonymized')
    rows = data['samples']
    if candidate:
        rows = [dict(r, **r.get('candidate', {})) for r in rows]
    return evaluate(rows, path.parent, data['source'])


LABELS = dict(image_check_cases='首评提示篇数', image_check_points='首评原图核对提示数', raw_count='原始记录', sample_count='去重样本', unique_images='唯一原图', image_files='原图文件',
              ambiguous_pages='多页未定位记录', mode_count='本路径样本', auto_count='自动出分', coverage='自动出分覆盖率',
              review_rate='人工复核 / 待核对率', error_count='自动出分错误', error_rate='自动出分错误率',
              large_box_rate='大框比例', labeled='有人工转写的自动项', recognition_errors='识图错', scoring_errors='评分错',
              mae='平均绝对误差 MAE', max_error='单篇最大偏差', severe_rate='严重误差比例',
              band_agreement='档位一致率', repeat_range='重复评分平均极差')
for key, name in [('high','高'), ('mid','中'), ('low','低')]:
    LABELS.update({key+'_count':name+'分样本', key+'_bias':name+'分平均偏差', key+'_mae':name+'分 MAE'})


def display(key, value, delta=False):
    if value is None:
        return '—'
    rate = key.endswith('_rate') or key in ('coverage', 'band_agreement')
    sign = '+' if delta and value>0 else ''
    if rate:
        return sign + f'{value*100:.2f}' + (' 个百分点' if delta else '%')
    return sign + f'{value:.3f}'.rstrip('0').rstrip('.')


def report(before, after=None):
    comparing = after is not None
    title = '改前 vs 改后 · Δ 为改后减改前' if comparing else '离线评分基线'
    out = ["""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>离线评分评测</title>
<style>
body{max-width:1080px;margin:auto;padding:4%;background:#f4f6fa;color:#17304b;font:16px/1.65 system-ui}
h1,h2{line-height:1.3}section{margin:36px 0;border-top:3px solid #04766d}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:10px}
article,table,aside{background:white;border-radius:10px;padding:14px}strong{display:block;font-size:21px}
small,b{color:#006960}table{width:100%;text-align:left;border-collapse:collapse}td,th{padding:9px;border-bottom:1px solid #dae4ef}
summary{cursor:pointer;font-weight:bold;padding:16px 0}code,td,h2{overflow-wrap:anywhere}aside{border-left:5px solid #cf7415}
</style><body>""", f'<h1>{title}</h1>', """<aside>仅回放已有记录。real_local_db_readonly 为本地已确认语法题，存在复核选择偏差，不能外推全量准确率。
synthetic_demo 为合成演示，不代表生产效果。— 表示无可用数据。</aside>
<p>按原图 SHA-256 去重，同图不同题号保留，同题取首条。多页未定位时用全部候选页判重。
语法依据已保存的机器转写、待核对标志及当前答案重算，对照教师最终判定。大框指任一框超过页面 15%，无框计入分母。
有人工转写时，改用人工文本后能纠正的出分错误归为识图错，其余归为评分错。</p>
<p>覆盖率及复核率按各路径全部样本计算。误差只计自动项首评分，偏差为自动分减教师分。
绝对误差达到满分 20% 为严重。教师得分率 ≥80% 为高分，60% 至不足 80% 为中分，其余为低分。
各段同时看有符号偏差和 MAE。档位仅计双方有标注的样本，波动取多次评分最高与最低之差的均值。</p>"""]
    for name in dict.fromkeys([*before, *(after or {})]):
        a, b = before.get(name, {}), (after or {}).get(name, {})
        left, right = a.get('cases', {}), b.get('cases', {})
        source, kind, mode = name.split(' / ')
        heading = {'grammar':'语法填空','translation':'翻译','essay':'作文'}[kind]
        path = '原图 → 出分' if mode=='image' else '人工校对文本 → 出分'
        out.append(f'<section><h2>{heading} · {path}</h2><p><b>{escape(source)}</b></p>')
        if b.get('phase4'):
            out.append('<aside>阶段 4 · 改前为无标杆卷，改后为有标杆卷。相同合成转录，每篇每组重放两次预设回执。'
                       '未调用模型或 OCR。分数差异与波动由模拟回执产生，不能推断标杆卷的真实效果。'
                       '原图核对按首评统计，含待复核样本。</aside>')
        if b.get('phase3'):
            out.append('<aside>阶段 3 · synthetic_demo。仅对照合成翻译文本。基线只有分数，没有原始回执。'
                       '本次按样本说明构造输入和响应，重放百分制与逐单元协议，未调用模型或识图。'
                       't4 假定涂改已核对。差值不能归因为模型改善，未生成预测档位或重复评分。</aside>')
        if b.get('replay'):
            out.append('<aside>阶段 2 使用历史整页及局部 OCR 块重提取，按当前规则重算，教师判分仅作对照。'
                       '未调用模型。包含基线保存后已有规则的收益。段落框变小不代表已精确到单空。'
                       '转待核对不等于改判正确，请同时看覆盖率和错误数。翻译、作文演示数据保持不变。</aside>')
            for key, label in [('single', '本图单题文本块'), ('paragraph', '本图多题段落，禁止直接作为单空自动复读')]:
                ids = b.get('geometry', {}).get(key, [])
                if ids:
                    out.append(f'<p><b>{label}（{len(ids)}）</b>　{escape("、".join(ids))}</p>')
            if left.keys() == right.keys():
                for label, old, new in [('仍为大框', '大框', '大框'), ('出分错误转待核对', '出分错误', '待核对'),
                                       ('原先一致转待核对', '一致', '待核对'), ('待核对转自动一致', '待核对', '一致')]:
                    ids = [i for i in left if old in left[i] and new in right[i].split(' · ')[1:3]]
                    if ids:
                        out.append(f'<p><b>{label}（{len(ids)}）</b>　{escape("、".join(ids))}</p>')
        if comparing and left.keys()!=right.keys():
            out.append('<aside>两侧样本 ID 不完全一致，差值可能受样本变化影响。</aside>')
        out.append('<div class="grid">')
        for k, label in LABELS.items():
            x, y = a.get('metrics', {}), b.get('metrics', {})
            if k not in x and k not in y:
                continue
            v,w = x.get(k),y.get(k)
            line = display(k,v)
            if comparing:
                diff = w-v if v is not None and w is not None else None
                line += f' → {display(k,w)}<br><small>Δ {display(k,diff,True)}</small>'
            out.append(f'<article>{label}<strong>{line}</strong></article>')
        out.append('</div><details open><summary>错例与难例 · 含对照样本</summary><table><tr><th>样本</th>')
        out.append('<th>改前</th><th>改后</th></tr>' if comparing else '<th>基线</th></tr>')
        for ident in sorted(left.keys() | right.keys(), key=lambda i: ('一致' in left.get(i,''),i)):
            out.append(f'<tr><td>{escape(ident)}</td><td>{escape(left.get(ident,"—"))}</td>')
            if comparing:
                out.append(f'<td>{escape(right.get(ident,"—"))}</td>')
            out.append('</tr>')
        out.append('</table></details></section>')
    out.append("""<h2>接入脱敏样本</h2><p>复制 tests/fixtures/eval_baseline_demo.json，真实脱敏集将 source 改为 anonymized。
保留稳定 id，替换教师分、满分和两条路径的离线评分。scores 首项为主评分，空数组或 review 为 true 表示复核。
图片用 image_path（相对 JSON 所在目录），同图多题填 question_number。语法填 answer、transcript、teacher_correct（布尔），可选 variants、human_transcript、review、box_ratio。
请勿在 id 或 note 中填写个人信息。</p>
<code>python scripts/eval_grading_baseline.py --samples set.json</code>
<p>用 --candidate 读取每条的 candidate 字段覆盖同名路径，生成 candidate.json。也可用另一份同 ID 数据生成结果。
对比时运行 <code>python scripts/eval_grading_baseline.py --compare outputs/eval-baseline/baseline.json outputs/eval-baseline/candidate.json</code>。</p></body></html>""")
    return '\n'.join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, help='只读语法库，单独指定时不含演示集')
    parser.add_argument('--samples', type=Path, help='脱敏或演示 JSON，单独指定时不读取数据库')
    parser.add_argument('--candidate', action='store_true')
    parser.add_argument('--phase4', action='store_true', help='离线重放合成作文分档与标杆卷对照')
    parser.add_argument('--phase3', action='store_true', help='离线重放合成翻译协议并生成文本对比报告')
    parser.add_argument('--phase2', action='store_true', help='仅重放本地语法机器证据，另存 phase2-candidate.json')
    parser.add_argument('--compare', nargs=2, type=Path)
    parser.add_argument('--out', type=Path, default=ROOT/'outputs/eval-baseline')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.phase4:
        if args.phase2 or args.phase3 or args.compare or args.samples or args.candidate or args.db:
            parser.error('--phase4 仅与 --out 配合使用')
        groups = phase4_replay()
        key = 'synthetic_demo / essay / text'
        html = report({key:groups['without_anchors']}, {key:dict(groups['with_anchors'], phase4=True)})
        path = args.out/'phase4-candidate.json'
        path.write_text(json.dumps(groups, ensure_ascii=False, indent=2), encoding='utf8')
        folder = args.out/'phase4-compare'
        folder.mkdir(exist_ok=True)
        (folder/'report.html').write_text(html, encoding='utf8')
        print(path, folder/'report.html')
        return
    if args.phase3:
        if args.phase2 or args.compare or args.samples or args.candidate or args.db:
            parser.error('--phase3 仅与 --out 配合使用')
        baseline = json.loads((ROOT/'outputs/eval-baseline/baseline.json').read_text(encoding='utf8'))
        groups = phase3_replay()
        html = report({key:baseline[key] for key in groups}, groups)
        path = args.out/'phase3-candidate.json'
        path.write_text(json.dumps(groups,ensure_ascii=False,indent=2),encoding='utf8')
        folder = args.out/'phase3-compare'
        folder.mkdir(exist_ok=True)
        (folder/'report.html').write_text(html,encoding='utf8')
        print(path, folder/'report.html')
        return
    if args.phase2:
        if args.compare or args.samples or args.candidate:
            parser.error('--phase2 仅与 --db 和 --out 配合使用')
        db = args.db or DB
        groups = evaluate(list(database(db, phase2=True)), db.parent, REAL)
        if not args.db:
            groups.update(dataset(DEMO, False))
        groups[f'{REAL} / grammar / image']['replay'] = True
        path = args.out/'phase2-candidate.json'
        path.write_text(json.dumps(groups, ensure_ascii=False, indent=2), encoding='utf8')
        print(path)
        return
    if args.compare:
        html = report(*(json.loads(path.read_text(encoding='utf8')) for path in args.compare))
    else:
        groups = {}
        if args.db or (not args.samples and DB.exists()):
            db = args.db or DB
            groups.update(evaluate(list(database(db)), db.parent, REAL))
        if args.samples or not args.db:
            groups.update(dataset(args.samples or DEMO, args.candidate))
        filename = 'candidate.json' if args.candidate else 'baseline.json'
        (args.out/filename).write_text(json.dumps(groups, ensure_ascii=False, indent=2), encoding='utf8')
        html = report(groups)
    path = args.out/'report.html'
    path.write_text(html, encoding='utf8')
    print(path)


if __name__ == '__main__':
    main()

