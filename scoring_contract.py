"""Read-only score-v2-1 projections and lossless adapters for existing engine records.

This module has no database, network, scoring, standard-publishing or input-hash logic.
The caller must authorize the submission and question before passing native records.
"""
from copy import deepcopy
from decimal import Decimal, DecimalException, Inexact, localcontext
import json
import re

SCHEMA_VERSION = 'score-v2-1'
KINDS = ('translation', 'summary_cloze', 'summary', 'essay')
TRANSLATION_DIMENSIONS = ('semantic', 'completeness', 'grammar', 'expression')
EXECUTION_STATES = ('not_requested', 'requesting', 'succeeded', 'failed', 'unknown')
APPLICABILITIES = (None, 'blocked', 'valid', 'needs_review', 'stale')
SOURCE_TYPES = ('student_answer', 'question_prompt', 'reference_translation',
                'reading_material', 'cloze_template', 'slot_answer')
REASON_CODES = frozenset((
    'legacy_projection_partial', 'legacy_standard_missing', 'legacy_input_hash_missing',
    'legacy_input_hash_partial', 'legacy_attempt_missing', 'legacy_state_missing',
    'legacy_model_missing', 'legacy_prompt_missing', 'legacy_components_missing',
    'legacy_snapshot_verified_by_hash', 'legacy_record_invalid',
    'score_type_invalid', 'score_precision_exceeded', 'score_out_of_range',
    'component_total_mismatch', 'evidence_snapshot_missing', 'evidence_span_invalid',
    'evidence_quote_mismatch', 'evidence_ambiguous', 'teacher_confirmation_missing',
    'teacher_confirmation_conflict', 'result_stale', 'model_result_anomaly',
    'input_blocked', 'unknown_outcome', 'record_identity_mismatch',
    'contract_invalid', 'projection_roundtrip_mismatch',
    'input_hash_mismatch', 'duplicate_error_root', 'slot_mapping_uncertain', 'slot_blank',
    'model_uncertain', 'standard_unpublished', 'input_unverified',
))
# Display text is intentionally separate from machine-readable reason identifiers.
REASON_MESSAGES_ZH = {
    'legacy_projection_partial': '旧记录的评分元数据尚不完整。',
    'legacy_standard_missing': '旧记录缺少统一标准身份。',
    'legacy_input_hash_missing': '旧记录缺少输入指纹。',
    'legacy_input_hash_partial': '现有指纹遵循原引擎范围。',
    'legacy_attempt_missing': '缺少可引用的尝试记录。',
    'legacy_state_missing': '旧记录未明确记录执行结果。',
    'legacy_model_missing': '旧记录未报告模型标识。',
    'legacy_prompt_missing': '旧记录未报告提示词版本。',
    'legacy_components_missing': '原记录缺少完整分项。',
    'legacy_snapshot_verified_by_hash': '引用由原引擎指纹核对的当前文字。',
    'legacy_record_invalid': '旧记录格式无法完整解析。',
    'score_type_invalid': '分数类型或数字格式无效。',
    'score_precision_exceeded': '分数不能精确表示为百分之一分。',
    'score_out_of_range': '分数超出允许范围。',
    'component_total_mismatch': '分项与总分不一致。',
    'evidence_snapshot_missing': '缺少引用所需的原始快照。',
    'evidence_span_invalid': '引用坐标无效。',
    'evidence_quote_mismatch': '引文与快照不一致。',
    'evidence_ambiguous': '旧引文存在多个位置。',
    'teacher_confirmation_missing': '缺少教师确认依据。',
    'teacher_confirmation_conflict': '确认记录与当前教师分不一致。',
    'result_stale': '建议依据已经变化。',
    'model_result_anomaly': '该结果需要教师判断。',
    'input_blocked': '评分输入尚待核对。',
    'unknown_outcome': '服务调用完成情况未知。',
    'record_identity_mismatch': '评分记录不属于当前答卷和题目。',
    'contract_invalid': '统一评分结构无效。',
    'projection_roundtrip_mismatch': '统一投影无法无损还原原始结果。',
    'input_hash_mismatch': '记录指纹与冻结输入不一致。',
    'duplicate_error_root': '同一错误根因出现多个判断，需要教师复核。',
    'slot_mapping_uncertain': '空位对应关系或评分无法确认。',
    'slot_blank': '教师已逐空核对为空白。',
    'model_uncertain': '模型明确报告无法确定。',
    'standard_unpublished': '尚无教师审核发布的有效标准。',
    'input_unverified': '本题文字或空位尚未核对。',
}
REQUIRED_FIELDS = (
    'schema_version', 'submission_id', 'question_id', 'kind', 'attempt_id',
    'scoring_standard_id', 'scoring_standard_version', 'prompt_version',
    'model_identifier', 'input_hash', 'execution_state', 'applicability',
    'review_status', 'reason_codes', 'suggested_score_cents', 'component_scores_cents',
    'evidence', 'teacher_final_score_cents', 'teacher_revision', 'confirmed_evaluation_ref',
)
_FATAL_RESULT_REASONS = frozenset((
    'score_type_invalid', 'score_precision_exceeded', 'score_out_of_range',
    'component_total_mismatch', 'evidence_snapshot_missing', 'evidence_span_invalid',
    'evidence_quote_mismatch', 'evidence_ambiguous', 'legacy_record_invalid',
    'input_hash_mismatch',
))


class ContractError(ValueError):
    def __init__(self, code):
        if code not in REASON_CODES:
            raise ValueError('Unregistered scoring reason')
        self.code = code
        super().__init__(code)


def points_to_cents(value, max_points=None):
    """Convert legacy points exactly. Decimal trailing zeroes are accepted."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise ContractError('score_type_invalid')
    try:
        number = Decimal(str(value))
        if not number.is_finite():
            raise ContractError('score_type_invalid')
        if number < 0:
            raise ContractError('score_out_of_range')
        if max_points is not None and number > cents_to_points(points_to_cents(max_points)):
            raise ContractError('score_out_of_range')
        with localcontext() as context:
            context.prec = max(28, len(number.as_tuple().digits) + 2)
            context.traps[Inexact] = True
            scaled = number * 100
        if scaled != scaled.to_integral_value():
            raise ContractError('score_precision_exceeded')
        result = int(scaled)
    except Inexact:
        raise ContractError('score_precision_exceeded') from None
    except (DecimalException, OverflowError, ValueError) as exc:
        if isinstance(exc, ContractError):
            raise
        raise ContractError('score_type_invalid') from None
    if max_points is not None and result > points_to_cents(max_points):
        raise ContractError('score_out_of_range')
    return result


def cents_to_points(value, max_points=None):
    """Return Decimal points, leaving JSON/legacy transport to the native route."""
    if value is None:
        return None
    if type(value) is not int:
        raise ContractError('score_type_invalid')
    if value < 0 or (max_points is not None and value > points_to_cents(max_points)):
        raise ContractError('score_out_of_range')
    number = Decimal(value)
    with localcontext() as context:
        context.prec = max(28, len(number.as_tuple().digits) + 2)
        context.traps[Inexact] = True
        return number / 100


def _add(reasons, code):
    if code not in REASON_CODES:
        raise ContractError('contract_invalid')
    if code not in reasons:
        reasons.append(code)


def requested_schema(arguments):
    versions = [arguments[name] for name in ('schema_version', 'contract_version') if name in arguments]
    if any(version != SCHEMA_VERSION for version in versions):
        raise ContractError('contract_invalid')
    return bool(versions)


def _object(value, reasons):
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, TypeError):
        pass
    _add(reasons, 'legacy_record_invalid')
    return {}


def anchor_quote(quote, text, start, end):
    """Resolve only an explicitly unspecified, unique quote; never repair bad supplied offsets."""
    if start is None and end is None:
        if not isinstance(text,str) or not isinstance(quote,str) or not quote:
            raise ContractError('evidence_span_invalid')
        start=text.find(quote)
        if start<0:raise ContractError('evidence_quote_mismatch')
        if text.find(quote,start+1)>=0:raise ContractError('evidence_ambiguous')
        end=start+len(quote)
    return start,end


def validate_evidence(item, snapshots):
    """Validate exact Unicode code-point offsets, without changing newlines."""
    if not isinstance(item, dict) or item.get('source_type') not in SOURCE_TYPES:
        raise ContractError('evidence_span_invalid')
    if not isinstance(item.get('evidence_id'), str) or not item['evidence_id']:
        raise ContractError('evidence_span_invalid')
    if not isinstance(snapshots, dict) or not isinstance(item.get('snapshot_ref'), str):
        raise ContractError('evidence_snapshot_missing')
    text = snapshots.get(item.get('snapshot_ref'))
    if not isinstance(text, str):
        raise ContractError('evidence_snapshot_missing')
    start, end = item.get('start'), item.get('end')
    if type(start) is not int or type(end) is not int or not 0 <= start <= end <= len(text):
        raise ContractError('evidence_span_invalid')
    if not isinstance(item.get('quote'), str) or text[start:end] != item['quote']:
        raise ContractError('evidence_quote_mismatch')
    if start == end and not (item.get('error_type') == 'omission'
                             and item['source_type'] == 'student_answer'
                             and item.get('source_evidence_id')):
        raise ContractError('evidence_span_invalid')
    if item['source_type'] == 'slot_answer' and not item.get('slot_id'):
        raise ContractError('evidence_span_invalid')


def _score(value, maximum, reasons):
    try:
        return points_to_cents(value, maximum)
    except ContractError as exc:
        _add(reasons, exc.code)
        return None


def _total_adjustment(result,kind,reasons):
    if 'total_adjustment_cents' not in result:return 0
    value=result['total_adjustment_cents'];entries=result.get('total_adjustments')
    essay_ok=kind=='essay' and result.get('prompt_version')=='practice-essay-bands-v2'
    summary_ok=kind=='summary' and result.get('prompt_version')=='practice-summary-shanghai-v1'
    allowed_rules=('word_count','special_cap') if essay_ok else ('summary_word_limit','summary_word_limit_notice')
    valid=((essay_ok or summary_ok)
        and type(value) is int and value<=0 and isinstance(entries,list) and len(entries)<=2
        and all(isinstance(e,dict) and e.get('rule') in allowed_rules
            and type(e.get('delta_cents')) is int and e['delta_cents']<=0 and isinstance(e.get('reason'),str) for e in entries))
    if not valid or len({e['rule'] for e in entries})!=len(entries) or sum(e['delta_cents'] for e in entries)!=value:
        _add(reasons,'component_total_mismatch');return 0
    return value


def _scores(result, kind, maximum, reasons, budgets=None):
    total = _score(result.get('suggested_score' if kind == 'translation' else 'score'), maximum, reasons)
    dimensions = tuple(budgets) if budgets is not None else TRANSLATION_DIMENSIONS if kind == 'translation' else (
        ('content', 'language', 'organization') if kind == 'essay' else ('content', 'language'))
    native = {key: result.get(key + '_score') for key in dimensions} if kind == 'translation' else result.get('components')
    if not isinstance(native, dict) or set(native) != set(dimensions) or any(native[k] is None for k in dimensions):
        _add(reasons, 'legacy_components_missing')
        return total, None
    components = {key: _score(native[key], cents_to_points(budgets[key]) if budgets is not None else maximum, reasons) for key in dimensions}
    if any(value is None for value in components.values()):
        return None, None
    adjustment=_total_adjustment(result,kind,reasons)
    if total is not None and sum(components.values())+adjustment != total:
        _add(reasons, 'component_total_mismatch')
        return None, None
    return total, components if total is not None else None


def result_for_storage(kind, result, maximum):
    """Validate the shared numeric write mapping and preserve the native result.

    Engine-specific criteria, coverage and errors remain authoritative and intact.
    A projection may be partial, but newly written numeric values must be exact.
    """
    if result is None:
        return None
    reasons = []
    if kind not in KINDS or not isinstance(result, dict):
        raise ContractError('contract_invalid')
    _scores(result, kind, maximum, reasons)
    for code in reasons:
        if code in _FATAL_RESULT_REASONS:
            raise ContractError(code)
    return deepcopy(result)


def _emit(projected, snapshots, evidence_id, source_type, ref, quote, start=None, end=None, **extra):
    if start is None and end is None:
        text = snapshots.get(ref)
        if not isinstance(text, str):
            _add(projected['reason_codes'], 'evidence_snapshot_missing')
            return
        if not isinstance(quote, str) or not quote:
            _add(projected['reason_codes'], 'evidence_span_invalid')
            return
        start = text.find(quote)
        if start < 0:
            _add(projected['reason_codes'], 'evidence_quote_mismatch')
            return
        if text.find(quote, start + 1) >= 0:
            _add(projected['reason_codes'], 'evidence_ambiguous')
            return
        end = start + len(quote)
    item = dict(evidence_id=evidence_id, source_type=source_type, snapshot_ref=ref,
                start=start, end=end, quote=quote, **extra)
    try:
        validate_evidence(item, snapshots)
    except ContractError as exc:
        _add(projected['reason_codes'], exc.code)
    else:
        if any(existing['evidence_id'] == evidence_id for existing in projected['evidence']):
            _add(projected['reason_codes'], 'evidence_span_invalid')
            return
        projected['evidence'].append(item)


def _evidence(projected, result, snapshots, kind):
    errors = result.get('errors', [])
    if not isinstance(errors, list):
        _add(projected['reason_codes'], 'evidence_span_invalid')
        return
    for index, error in enumerate(errors):
        if not isinstance(error, dict):
            _add(projected['reason_codes'], 'evidence_span_invalid')
            continue
        key = str(error.get('id', index))
        extra = dict(error_type=error.get('error_type', error.get('type')),
                     reason=error.get('explanation'), suggestion=error.get('suggested_correction', error.get('suggestion')))
        if kind == 'translation':
            locations = error.get('segments', [])
            if not isinstance(locations, list):
                _add(projected['reason_codes'], 'evidence_span_invalid')
                continue
            if any(name in error for name in ('start', 'end', 'student_segment')):
                locations = [error] + locations
            if not locations:
                _add(projected['reason_codes'], 'evidence_span_invalid')
                continue
            for part, location in enumerate(locations):
                if not isinstance(location, dict):
                    _add(projected['reason_codes'], 'evidence_span_invalid')
                    continue
                source_id = f'error:{key}:{part}:source'
                omission = extra['error_type'] == 'omission'
                needs_source = extra['error_type'] in ('semantic', 'mistranslation', 'omission', 'completeness', 'logic')
                if needs_source and (location.get('source_start') is None or location.get('source_end') is None):
                    _add(projected['reason_codes'], 'evidence_span_invalid')
                    continue
                if location.get('start') is None or location.get('end') is None:
                    _add(projected['reason_codes'], 'evidence_span_invalid')
                    continue
                if needs_source or location.get('original_segment'):
                    _emit(projected, snapshots, source_id, 'question_prompt', 'question_prompt',
                          location.get('original_segment'), location.get('source_start'), location.get('source_end'))
                if omission and not any(e['evidence_id'] == source_id for e in projected['evidence']):
                    continue
                anchors = dict(source_evidence_id=source_id) if omission else {}
                _emit(projected, snapshots, f'error:{key}:{part}:student', 'student_answer', 'student_answer',
                      location.get('student_segment'), location.get('start'), location.get('end'), **extra, **anchors)
        else:
            _emit(projected, snapshots, f'error:{key}', 'student_answer', 'student_answer',
                  error.get('quote'), error.get('start'), error.get('end'), **extra)
    if kind != 'translation':
        coverage = result.get('coverage', [])
        if not isinstance(coverage, list):
            _add(projected['reason_codes'], 'evidence_span_invalid')
            return
        for index, item in enumerate(coverage):
            if not isinstance(item, dict):
                _add(projected['reason_codes'], 'evidence_span_invalid')
                continue
            if result.get('prompt_version') == 'practice-summary-shanghai-v1':
                if item.get('start') is not None and item.get('end') is not None and item.get('evidence'):
                    _emit(projected, snapshots, f'coverage:{index}', 'student_answer', 'student_answer',
                          item.get('evidence'), item.get('start'), item.get('end'),
                          requirement_id=item.get('requirement_id'), reason=item.get('requirement'))
            elif item.get('evidence') or item.get('verdict') in ('met', 'partial'):
                _emit(projected, snapshots, f'coverage:{index}', 'student_answer', 'student_answer',
                      item.get('evidence'), item.get('start'), item.get('end'),
                      requirement_id=item.get('requirement_id'), reason=item.get('requirement'))


def _complete_evidence(projected, result, snapshots, context):
    criteria={c['id']:c for c in context['scoring_standard'].get('policy',{}).get('criteria',[])}
    for index, unit in enumerate(result.get('semantic_units',[])):
        item=unit.get('evidence')
        if item is None:continue
        extra={}
        if unit.get('verdict')=='omission':
            span=criteria.get(unit['unit_id'],{}).get('source_span')
            if not span:
                _add(projected['reason_codes'],'evidence_snapshot_missing');continue
            source_id=f'semantic:{index}:source'
            _emit(projected,snapshots,source_id,'question_prompt','question_prompt',span['text'],span['start'],span['end'])
            extra['source_evidence_id']=source_id
        _emit(projected,snapshots,f'semantic:{index}:student','student_answer','student_answer',
              item.get('quote'),item.get('start'),item.get('end'),requirement_id=unit['unit_id'],**extra)
    for dimension, items in (result.get('component_evidence') or {}).items():
        for index, item in enumerate(items):
            _emit(projected, snapshots, f'component:{dimension}:{index}', 'student_answer', 'student_answer',
                  item.get('quote'), item.get('start'), item.get('end'))
    for index, observation in enumerate(result.get('observations', [])):
        for field, source in (('student_evidence', 'student_answer'), ('source_evidence', 'reading_material')):
            item = observation.get(field)
            if item is not None:
                _emit(projected, snapshots, f'observation:{index}:{source}', source, source,
                      item.get('quote'), item.get('start'), item.get('end'))
    for slot in result.get('slot_results', []):
        for item in slot.get('evidence', []):
            try:
                validate_evidence(item, snapshots)
            except ContractError as error:
                _add(projected['reason_codes'], error.code)
            else:
                if any(e['evidence_id'] == item['evidence_id'] for e in projected['evidence']):
                    _add(projected['reason_codes'], 'evidence_span_invalid')
                else:
                    projected['evidence'].append(deepcopy(item))


def matching_confirmation(events, review, engine):
    """Find the audit event whose confirmed state still matches the current review."""
    if not review.get('confirmed'):
        return None
    actions = ('translation_adopt', 'translation_manual') if engine == 'translation' else (
        'writing_teacher_adopt', 'writing_teacher_manual')
    for event in events:
        value = _object(event.get('snapshot'), [])
        after = value.get('after' if engine == 'translation' else 'review_after')
        if value.get('action') not in actions or not isinstance(after, dict):
            continue
        fields = ('confirmed', 'score_override', 'transcript', 'confirmed_blank')
        if after.get('confirmed') and all(after.get(k) == review.get(k) for k in fields):
            return event
    return None


def _teacher(projected, review, confirmation, kind, maximum):
    if not review.get('confirmed'):
        return
    engine = 'translation' if kind == 'translation' else 'writing'
    if not confirmation or not matching_confirmation([confirmation], review, engine):
        _add(projected['reason_codes'], 'teacher_confirmation_missing')
        return
    value = _object(confirmation.get('snapshot'), projected['reason_codes'])
    after = value['after' if engine == 'translation' else 'review_after']
    score = _score(after.get('score_override'), maximum, projected['reason_codes'])
    if score is None:
        _add(projected['reason_codes'], 'teacher_confirmation_conflict')
        return
    if kind == 'translation':
        metadata = _object(after.get('translation_meta'), projected['reason_codes'])
        if 'final_score' in metadata and _score(metadata['final_score'], maximum, projected['reason_codes']) != score:
            _add(projected['reason_codes'], 'teacher_confirmation_conflict')
            return
        components = metadata.get('final_components')
        if isinstance(components, dict) and set(components) == set(TRANSLATION_DIMENSIONS):
            converted = {k: _score(v, maximum, projected['reason_codes']) for k, v in components.items()}
            if all(v is not None for v in converted.values()) and sum(converted.values()) == score:
                projected['teacher_component_scores_cents'] = converted
            else:
                _add(projected['reason_codes'], 'teacher_confirmation_conflict')
        if 'final_errors' in metadata and confirmation.get('id') is not None:
            projected['confirmed_evaluation_ref'] = f"tr-event:{confirmation['id']}"
    else:
        components=value.get('teacher_components_cents')
        budgets=projected.get('scoring_dimensions')
        if components is not None:
            if (isinstance(components,dict) and budgets and set(components)==set(budgets)
                    and all(type(v) is int and 0<=v<=budgets[k] for k,v in components.items())
                    and sum(components.values())==score):
                projected['teacher_component_scores_cents']=deepcopy(components)
            else:_add(projected['reason_codes'],'teacher_confirmation_conflict')
        if value.get('confirmed_evaluation') and value.get('ai_event_id') and confirmation.get('id') is not None:
            projected['confirmed_evaluation_ref']=f"wr-event:{confirmation['id']}"
    projected['review_status'] = 'confirmed'
    projected['teacher_final_score_cents'] = score


def _project(engine, question, review, *, run=None, event=None, request_event=None,
             view=None, confirmation=None, requesting=False, revision=None, current_input_hash=None):
    if engine not in ('translation', 'writing') or any(
            not isinstance(value, dict) for value in (question, review)):
        raise ContractError('contract_invalid')
    if any(value is not None and not isinstance(value, dict)
           for value in (run, event, request_event, view, confirmation)):
        raise ContractError('contract_invalid')
    native = dict(engine=engine, question=deepcopy(question), review=deepcopy(review),
                  run=deepcopy(run), event=deepcopy(event), request_event=deepcopy(request_event),
                  view=deepcopy(view), confirmation=deepcopy(confirmation), requesting=requesting,
                  revision=revision, current_input_hash=current_input_hash)
    reasons = []
    kind = 'translation' if engine == 'translation' else question.get('kind')
    if kind not in KINDS or question.get('id') != review.get('question_id'):
        raise ContractError('record_identity_mismatch')
    record = (run if engine == 'translation' else (event or request_event)) or {}
    for referenced in (record, request_event or {}, confirmation or {}):
        for field in ('submission_id', 'question_id'):
            if referenced.get(field) is not None and referenced[field] != review.get(field):
                raise ContractError('record_identity_mismatch')
    data = _object(record.get('result_json') if engine == 'translation' else record.get('snapshot'), reasons)
    metadata = _object(record.get('provider_metadata'), reasons) if engine == 'translation' else data
    result = data if engine == 'translation' else _object(data.get('result'), reasons)
    view = view or {}
    if engine == 'translation':
        state = record.get('state')
        state = 'not_requested' if state == 'queued' else state
        attempt = f"tr:{record['id']}" if record.get('id') is not None else None
        snapshot = _object(record.get('input_snapshot'), reasons)
        frozen_question = _object(snapshot.get('question'), reasons)
        snapshots = {k: v for k, v in {
            'student_answer': record.get('answer_snapshot'),
            'question_prompt': frozen_question.get('source_text'),
            'reference_translation': frozen_question.get('answer'),
        }.items() if isinstance(v, str)}
        fingerprint = record.get('input_hash')
        prompt = result.get('prompt_version', metadata.get('prompt_version'))
        model = result.get('model_name', metadata.get('model_name'))
    else:
        request_data = _object((request_event or {}).get('snapshot'), reasons)
        snapshot = _object(request_data.get('input_snapshot'), reasons)
        fingerprint = data.get('input_hash')
        request_id = data.get('request_id') or request_data.get('request_id')
        attempt = f"wr:{request_id}" if request_id else None
        if attempt is None and record.get('id') is not None:
            attempt = f"wr-event:{record['id']}"
        meta = _object(data.get('scoring_contract'), reasons)
        state = meta.get('execution_state')
        if data.get('action') == 'writing_ai_request':
            state = 'requesting' if requesting else 'unknown'
        elif state is None:
            if (data.get('action') == 'writing_ai_result' and 'error' in data
                  and data['error'] is None and isinstance(data.get('result'), dict) and 'score' in data['result']):
                state = 'succeeded'
            elif record:
                state = 'unknown'
        if not snapshot and current_input_hash and fingerprint == current_input_hash:
            snapshot = dict(question=question, answer_snapshot=review.get('transcript'))
            _add(reasons, 'legacy_snapshot_verified_by_hash')
        qsnapshot = _object(snapshot.get('question'), reasons)
        frozen_question = qsnapshot
        configuration = qsnapshot.get('writing_config', {})
        configuration = _object(configuration, reasons)
        snapshots = {k: v for k, v in {
            'student_answer': snapshot.get('answer_snapshot'),
            'question_prompt': qsnapshot.get('context'),
            'reading_material': configuration.get('source_passage'),
            'cloze_template': qsnapshot.get('context') if kind == 'summary_cloze' else None,
        }.items() if isinstance(v, str)}
        prompt = data.get('prompt_version', result.get('prompt_version'))
        model = data.get('model')
    context = _object(metadata.get('scoring_context') or
                      (request_data.get('scoring_context') if engine == 'writing' else None), reasons)
    from scoring_snapshot import VERSION as SNAPSHOT_VERSION, fingerprint as complete_hash
    complete = context.get('snapshot_version') in ('score-master-02', SNAPSHOT_VERSION)
    budgets = None
    if complete:
        if fingerprint != complete_hash(context):
            _add(reasons, 'input_hash_mismatch')
        if context.get('question_type') != kind or context.get('question', {}).get('id') != question.get('id'):
            raise ContractError('record_identity_mismatch')
        if engine == 'writing' and data.get('request_id') and request_data.get('request_id') and data['request_id'] != request_data['request_id']:
            raise ContractError('record_identity_mismatch')
        budgets = context['scoring_standard']['dimensions']
        prompt, model = context.get('prompt_version'), context.get('model_identifier')
        if metadata.get('score_attempt_id'):
            attempt = 'sc:' + metadata['score_attempt_id']
        if isinstance(context.get('slot_answers'), dict):
            snapshots.update({'slot:' + sid: text for sid, text in context['slot_answers'].items() if isinstance(text, str)})
    for field in ('id', 'task_id'):
        if frozen_question.get(field) is not None and frozen_question[field] != question.get(field):
            raise ContractError('record_identity_mismatch')
    if not record:
        state = 'not_requested'
    if state not in EXECUTION_STATES:
        state = 'unknown'
        _add(reasons, 'legacy_state_missing')
    if state == 'unknown':
        _add(reasons, 'unknown_outcome')
    maximum = _score(question.get('points'), None, reasons)
    projected = dict.fromkeys(REQUIRED_FIELDS)
    projected.update(schema_version=SCHEMA_VERSION, submission_id=review.get('submission_id'),
                     question_id=review.get('question_id'), kind=kind, attempt_id=attempt,
                     scoring_standard_id=None, scoring_standard_version=None,
                     prompt_version=prompt if prompt and prompt != 'unreported' else None,
                     model_identifier=model if model and model != 'unreported' else None,
                     input_hash=fingerprint if isinstance(fingerprint,str) and re.fullmatch('[0-9a-fA-F]{64}',fingerprint) else None,
                     execution_state=state, review_status='pending', reason_codes=reasons,
                     evidence=[], teacher_revision=(str(review['translation_revision']) if engine == 'translation'
                     and review.get('translation_revision') is not None else revision),
                     max_points_cents=maximum, teacher_component_scores_cents=None, scoring_dimensions=budgets,
                     legacy=native, snapshots=snapshots,
                     original_record_ref=dict(engine=engine,record_id=record.get('id')))
    if complete:
        projected.update(scoring_standard_id=context.get('scoring_standard_id'),
                         scoring_standard_version=context.get('scoring_standard_version'))
    else:
        _add(reasons, 'legacy_standard_missing')
        _add(reasons, 'legacy_projection_partial')
    for field, code in (('attempt_id','legacy_attempt_missing'),('input_hash','legacy_input_hash_missing'),
                        ('prompt_version','legacy_prompt_missing'),('model_identifier','legacy_model_missing')):
        if projected[field] is None:
            _add(reasons, code)
    if projected['input_hash'] and not complete:
        _add(reasons, 'legacy_input_hash_partial')
    native_version = result.get('rubric_version', metadata.get('rubric_version'))
    if not complete and type(native_version) is int and native_version > 0:
        projected['scoring_standard_version'] = native_version
    score, components = None, None
    if state == 'succeeded' or result:
        score, components = _scores(result, kind, question.get('points'), reasons, budgets)
        _evidence(projected, result, snapshots, kind)
        if complete:
            _complete_evidence(projected, result, snapshots, context)
            for code in result.get('risk_flags', []):
                if code in REASON_CODES:
                    _add(reasons, code)
    if view.get('stale') or (view.get('latest_attempt') or {}).get('stale') or view.get('ai_state') == 'stale':
        projected['applicability'] = 'stale'
        _add(reasons, 'result_stale')
    elif view.get('status') == 'blocked_ocr':
        projected['applicability'] = 'blocked'
        _add(reasons, 'input_blocked')
    elif state == 'succeeded':
        coverage = result.get('coverage', [])
        unknown_coverage = isinstance(coverage, list) and any(
            isinstance(item, dict) and item.get('verdict') == 'unknown' for item in coverage)
        anomaly = (result.get('can_adopt') is False or result.get('risk_flags')
                   or result.get('confidence_level') in ('low', 'unknown') or unknown_coverage)
        if anomaly or score is None or _FATAL_RESULT_REASONS.intersection(reasons):
            projected['applicability'] = 'needs_review'
            _add(reasons, 'model_result_anomaly')
        else:
            projected['applicability'] = 'valid'
            projected['suggested_score_cents'] = score
            projected['component_scores_cents'] = components
            if result.get('prompt_version') in ('practice-essay-bands-v2','practice-summary-shanghai-v1'):projected['total_adjustment_cents']=_total_adjustment(result,kind,reasons)
    _teacher(projected, review, confirmation, kind, question.get('points'))
    _validate_shape(projected)
    return projected


def project_translation(question, review, *, run=None, view=None, confirmation=None):
    return _project('translation', question, review, run=run, view=view, confirmation=confirmation)


def project_writing(question, review, *, event=None, request_event=None, view=None,
                    confirmation=None, requesting=False, revision=None, current_input_hash=None):
    return _project('writing', question, review, event=event, request_event=request_event,
                    view=view, confirmation=confirmation, requesting=requesting,
                    revision=revision, current_input_hash=current_input_hash)


def _validate_shape(value):
    if not isinstance(value, dict) or any(field not in value for field in REQUIRED_FIELDS):
        raise ContractError('contract_invalid')
    if (value['schema_version'] != SCHEMA_VERSION or value['kind'] not in KINDS
            or value['execution_state'] not in EXECUTION_STATES
            or value['applicability'] not in APPLICABILITIES
            or value['review_status'] not in ('pending', 'confirmed')):
        raise ContractError('contract_invalid')
    for field in ('submission_id', 'question_id'):
        if type(value[field]) is not int or value[field] < 1:
            raise ContractError('record_identity_mismatch')
    for field in ('attempt_id', 'scoring_standard_id', 'prompt_version', 'model_identifier',
                  'input_hash', 'teacher_revision', 'confirmed_evaluation_ref'):
        if value[field] is not None and not isinstance(value[field], str):
            raise ContractError('contract_invalid')
    if value['input_hash'] is not None and not re.fullmatch('[0-9a-fA-F]{64}', value['input_hash']):
        raise ContractError('contract_invalid')
    version = value['scoring_standard_version']
    if version is not None and (type(version) is not int or version < 1):
        raise ContractError('contract_invalid')
    reasons = value['reason_codes']
    if not isinstance(reasons, list) or any(not isinstance(c, str) or c not in REASON_CODES for c in reasons):
        raise ContractError('contract_invalid')
    if len(reasons) != len(set(reasons)):
        raise ContractError('contract_invalid')
    maximum = value.get('max_points_cents')
    if maximum is not None and (type(maximum) is not int or maximum < 0):
        raise ContractError('score_out_of_range')
    for key in ('suggested_score_cents', 'teacher_final_score_cents'):
        score = value[key]
        if score is not None and (type(score) is not int or score < 0
                                  or (maximum is not None and score > maximum)):
            raise ContractError('score_out_of_range')
    if value['suggested_score_cents'] is not None and (
            value['execution_state'] != 'succeeded' or value['applicability'] != 'valid'):
        raise ContractError('contract_invalid')
    if value['teacher_final_score_cents'] is not None and value['review_status'] != 'confirmed':
        raise ContractError('teacher_confirmation_missing')
    budgets = value.get('scoring_dimensions')
    if budgets is not None and (not isinstance(budgets, dict) or not budgets or
            any(type(v) is not int or v < 0 for v in budgets.values()) or sum(budgets.values()) != maximum):
        raise ContractError('contract_invalid')
    dimensions = tuple(budgets) if budgets is not None else TRANSLATION_DIMENSIONS if value['kind'] == 'translation' else (
        ('content', 'language', 'organization') if value['kind'] == 'essay' else ('content', 'language'))
    for components, total in (('component_scores_cents', 'suggested_score_cents'),
                              ('teacher_component_scores_cents', 'teacher_final_score_cents')):
        mapping = value.get(components)
        adjustment=value.get('total_adjustment_cents',0) if components=='component_scores_cents' else 0
        if type(adjustment) is not int or adjustment>0:raise ContractError('component_total_mismatch')
        if mapping is not None and (not isinstance(mapping, dict) or set(mapping) != set(dimensions)
                or value[total] is None or any(type(v) is not int or v < 0 for v in mapping.values())
                or sum(mapping.values())+adjustment != value[total]):
            raise ContractError('component_total_mismatch')
        if mapping is not None and budgets is not None and any(mapping[k] > budgets[k] for k in mapping):
            raise ContractError('score_out_of_range')
    evidence = value['evidence']
    if not isinstance(evidence, list):
        raise ContractError('evidence_span_invalid')
    by_id = {}
    for item in evidence:
        validate_evidence(item, value.get('snapshots', {}))
        if item['evidence_id'] in by_id:
            raise ContractError('evidence_span_invalid')
        by_id[item['evidence_id']] = item
    for item in evidence:
        if item['start'] == item['end']:
            source = by_id.get(item.get('source_evidence_id'))
            if not source or source['source_type'] != 'question_prompt' or source['start'] == source['end']:
                raise ContractError('evidence_snapshot_missing')
    return value


def validate_projection(value):
    """Validate structure and rederive the projection from its native provenance."""
    _validate_shape(value)
    legacy = value.get('legacy', {})
    try:
        expected = _project(**legacy)
    except (TypeError, KeyError):
        raise ContractError('projection_roundtrip_mismatch') from None
    fields = tuple(REQUIRED_FIELDS) + ('teacher_component_scores_cents', 'max_points_cents', 'snapshots', 'scoring_dimensions','total_adjustment_cents')
    if any(value.get(field) != expected.get(field) for field in fields):
        raise ContractError('projection_roundtrip_mismatch')
    return value


def projection_to_legacy(value):
    """Return the untouched native DTO only after proving lossless conversion."""
    validate_projection(value)
    return deepcopy(value['legacy']['view'])
