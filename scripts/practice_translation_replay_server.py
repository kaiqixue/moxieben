"""Private local trial receipt replay. Mock only, protected service ports forbidden."""
import argparse,io,json,os,sys,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
args=argparse.ArgumentParser();args.add_argument('--port',type=int,default=5087);opts=args.parse_args()
if opts.port in (5000,5045):raise SystemExit('Protected service port')
from scripts import practice_server as server
import translation_grading as tr
cases=json.loads(Path(os.environ['PRACTICE_TRANSLATION_REPLAYS']).read_text(encoding='utf-8'))
metrics=Path(os.environ['PRACTICE_REPLAY_METRICS']);counts=dict(scoring=0,standard=0,external=0);lock=threading.Lock()
def save():metrics.write_text(json.dumps(counts),encoding='utf-8')
save()
def mock(request,**kwargs):
    prompt=json.loads(request.data)['messages'][0]['content'][0]['text']
    if '\n数据：' not in prompt:
        with lock:counts['standard']+=1;save()
        raise AssertionError('Translation quick path must not generate rules')
    x=json.loads(prompt.split('\n数据：',1)[1]);case=next(c for c in cases if c['context']['question']['source_text']==x['source_text'])
    if case['context']['student_answer']!=x['student_answer']:raise AssertionError('Answer mapping changed')
    with lock:counts['scoring']+=1;save()
    return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=case['raw_response']),finish_reason='stop')])).encode())
server.prompt_mock_open=mock
parse=tr.score_v2_response;seen=set()
def historical(value,definition,answer,source):
    # Test-only old-coordinate failures, so the page exercises saved-receipt repair.
    if source in [c['context']['question']['source_text'] for c in cases[-2:]] and source not in seen:
        seen.add(source);raise ValueError('historical strict coordinate rejection')
    return parse(value,definition,answer,source)
tr.score_v2_response=historical
def guard(event,args):
    if event=='socket.connect':
        with lock:counts['external']+=1;save()
        raise PermissionError('Replay has no external provider access')
sys.addaudithook(guard);server.main()
