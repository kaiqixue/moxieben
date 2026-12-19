"""Offline browser rehearsal using authorized synthetic live receipts. Never --live."""
import io,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import practice_server as preview
from scripts.check_score_master import mock_body

WRITING='--writing-recheck' in sys.argv
if WRITING:sys.argv.remove('--writing-recheck')
SECOND=WRITING or '--second-round' in sys.argv
if '--second-round' in sys.argv:sys.argv.remove('--second-round')
CASES=json.loads((ROOT/('tests/fixtures/practice_live_retest_20261204.json' if SECOND else 'tests/fixtures/practice_live_regressions_20261204.json')).read_text(encoding='utf-8'))['cases']
WRITING_CASE=json.loads((ROOT/'tests/fixtures/practice_writing_live_receipt_20261204.json').read_text(encoding='utf-8')) if WRITING else None
original=preview.prompt_mock_open
def replay(request,**kwargs):
    from practice_prompt import WRITING_VERSION
    text=json.loads(request.data)['messages'][0]['content'][0]['text']
    if text.startswith('为高中英语课堂试批准备评分标准，版本：'+WRITING_VERSION):
        data=json.loads(text.split('题目数据：',1)[1])
        if SECOND or data['teacher_prompt']=='合成：模拟规则准备冲突':
            raw=next(c['raw_response'] for c in CASES if c['kind']=='essay')
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=raw))])).encode())
        return original(request,**kwargs)
    if '数据：' in text:
        data=json.loads(text.split('数据：',1)[1])
        if WRITING and data.get('student_answer')==WRITING_CASE['student_answer']:
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=WRITING_CASE['raw_response']))])).encode())
        for c in CASES:
            if data.get('student_answer')!=c['student_answer']:continue
            if c['kind']=='translation':
                if data.get('source_text')!=c['question']['source_text']:continue
                raw=c['raw_response']
            else:
                value=mock_body(text);value['components']['language']['score_cents']=900
                value['errors']=[dict(error_id='subject_verb',root_cause_id='we_was',quote='We was',start=None,end=None,type='grammar',explanation='主语We应使用were。',suggestion='We were')]
                value['feedback']='邮件完成活动、原因和邀请；把We was改为We were。'
                raw=json.dumps(value,ensure_ascii=False)
            return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=raw))])).encode())
    return original(request,**kwargs)

if __name__=='__main__':
    if '--live' in sys.argv:raise SystemExit('Live model calls are forbidden in this rehearsal')
    if '--port' not in sys.argv:sys.argv+=['--port','5050']
    preview.BASE=(ROOT/('outputs/practice-workspace-20261203/writing-recheck-replay' if WRITING else 'outputs/practice-workspace-20261203/live-fix-replay2' if SECOND else 'outputs/practice-workspace-20261203/live-fix-replay')).resolve()
    preview.prompt_mock_open=replay
    preview.main()
