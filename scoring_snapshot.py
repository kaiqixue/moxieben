"""Complete scoring inputs. Keys and transport credentials never enter this snapshot."""
import hashlib
import json

VERSION='score-05-live-01-prompt-hash'


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def build(question,review,standard,model,*,prompt_version,ocr_revision=None):
    config=question.get('writing_config') or {}
    if isinstance(config,str):
        config=json.loads(config)
    if 'anchor_papers' in config:
        from copy import deepcopy
        config=deepcopy(config)
    slot_input=review.get('score_v2_input') or {}
    if isinstance(slot_input,str):
        slot_input=json.loads(slot_input)
    question=dict(question)
    if isinstance(question.get('variants'),str):
        question['variants']=json.loads(question['variants'])
    kind='translation' if question.get('scoring_mode')=='translation' else question.get('kind')
    definition=standard['definition']
    if kind=='translation':
        from practice_direct import with_deduction_evidence
        definition=with_deduction_evidence(definition)
    from settings import text_scoring_options
    result=dict(snapshot_version=VERSION,
        question={name:question.get(name) for name in (
            'id','task_id','number','kind','scoring_mode','context','source_text','answer',
            'variants','translation_requirements','points')},
        question_type=kind,student_answer=review.get('transcript',''),
        reference_translation=question.get('answer',''),reading_material=config.get('source_passage',''),
        requirements=dict(question=config.get('requirements',''),
                          translation=question.get('translation_requirements',''),
                          standard=definition.get('policy',{}).get('requirements','')),
        key_points=config.get('key_points',[]),writing_config=config,
        slot_answers=slot_input.get('slot_answers'),template_revision=slot_input.get('template_revision'),
        slots_verified=slot_input.get('slots_verified') is True,
        verification=dict(teacher_edited=bool(review.get('teacher_edited')),
                          confirmed_blank=bool(review.get('confirmed_blank')),
                          regions=review.get('regions'),machine_text=review.get('machine_text')),
        ocr_revision=ocr_revision,scoring_standard_id=standard['scoring_standard_id'],
        scoring_standard_version=standard['version'],scoring_standard=definition,
        prompt_version=prompt_version,model_identifier=model.get('model'),
        model_parameters=dict(base_url=model.get('base_url'),max_tokens=4000 if kind=='translation' else 8192,timeout_seconds=60 if kind=='translation' else 90,**text_scoring_options(model)),
        total_score_cents=definition['total_score_cents'])

    # Only current, actually renderable prompts get a hash; never invent legacy prompt history.
    import translation_grading,writing_grading
    engine=translation_grading if kind=='translation' else writing_grading
    result['prompt_hash']=None
    if prompt_version==engine.V2_PROMPT_VERSION:
        if kind=='translation':
            prompt=engine.prompt_v2(question,definition,result['student_answer'])
        else:
            prompt=engine.prompt_v2(dict(question,writing_config=config),definition,
                                   result['student_answer'],result['slot_answers'])
        result['prompt_hash']=hashlib.sha256(prompt.encode('utf-8')).hexdigest()
        if kind=='translation' and definition.get('source_metadata',{}).get('deduction_evidence_version'):
            result['rendered_prompt']=prompt
        if kind=='essay' and definition.get('policy',{}).get('essay_prompt_template'):
            result['rendered_prompt']=prompt
            template=definition['policy'].get('essay_prompt_template')
            result['prompt_revision']=template['revision'] if template else 'legacy-unfrozen'
        if kind=='summary' and definition.get('policy',{}).get('summary_prompt_template'):
            result['rendered_prompt']=prompt
            template=definition['policy'].get('summary_prompt_template')
            result['prompt_revision']=template['revision'] if template else 'legacy-unfrozen'
    return result
