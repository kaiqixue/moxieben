"""Private saved-receipt replay, never a live client. No classroom data or keys."""
import argparse,io,json,os,sys,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=54883);args=p.parse_args()
if args.port in (5000,5045):raise SystemExit('Protected port')
from scripts import practice_server as server
cases=json.loads(Path(os.environ['PRACTICE_RECEIPT_REPLAY']).read_text(encoding='utf-8'))['cases']
metrics=Path(os.environ['PRACTICE_RUBRIC_METRICS']);counts=dict(standard=0,scoring=0,external=0);lock=threading.Lock()
def save():metrics.write_text(json.dumps(counts),encoding='utf-8')
save()
def mock(request,**kwargs):
    text=json.loads(request.data)['messages'][0]['content'][0]['text'];preparing='题目数据：' in text
    x=json.loads(text.split('题目数据：',1)[1] if preparing else text.split('\n数据：',1)[1]);case=next(c for c in cases if c['source']==x['source_text'])
    if not preparing and x['student_answer']!=case['student_answer']:raise AssertionError('Unexpected answer')
    with lock:counts['standard' if preparing else 'scoring']+=1;save()
    raw=case['standard_response' if preparing else 'scoring_response']
    return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=raw),finish_reason='stop')])).encode())
server.prompt_mock_open=mock
def guard(event,args):
    if event=='socket.connect':
        with lock:counts['external']+=1;save()
        raise PermissionError('No real model network during replay')
sys.addaudithook(guard)
import app as application
create=application.create_app
def checked_create(config=None):
    if not config or not config.get('PRACTICE_MOCK'):raise RuntimeError('Replay must use Mock config')
    instance=create(config)
    @instance.after_request
    def identify(response):response.headers['X-Practice-Replay']='question-real-receipts-mock';return response
    return instance
application.create_app=checked_create;server.main()
