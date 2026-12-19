"""Mock-only page harness with unchanged SCORE06 candidate anchors."""
import argparse,io,json,os,sys,threading
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=5088);args=p.parse_args()
if args.port in (5000,5045):raise SystemExit('Protected port')
from scripts import practice_server as server
from test_practice_question_rubric import ANCHORS,anchor_response
counts=dict(standard=0,scoring=0,external=0);lock=threading.Lock();metrics=Path(os.environ['PRACTICE_RUBRIC_METRICS'])
def save():metrics.write_text(json.dumps(counts),encoding='utf-8')
save();original=server.prompt_mock_open
def response(value):return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(value,ensure_ascii=False)),finish_reason='stop')])).encode())
def mock(request,**kwargs):
    text=json.loads(request.data)['messages'][0]['content'][0]['text'];preparing='题目数据：' in text
    with lock:counts['standard' if preparing else 'scoring']+=1;save()
    q=ANCHORS['standard']['question'];definition=ANCHORS['standard']['definition']
    if preparing:
        data=json.loads(text.split('题目数据：',1)[1])
        if data.get('source_text')==q['source_text']:return response(dict(criteria=definition['policy']['criteria'],summary='SCORE06自有合成候选标准回放，非教师标定。',conflicts=[]))
    else:
        data=json.loads(text.split('\n数据：',1)[1])
        if data.get('source_text')==q['source_text'] and len(data['standard']['policy']['criteria'])==3:
            case=next(c for c in ANCHORS['cases'] if c['student_answer']==data['student_answer']);return response(anchor_response(case))
    return original(request,**kwargs)
server.prompt_mock_open=mock
def guard(event,args):
    if event=='socket.connect':
        with lock:counts['external']+=1;save()
        raise PermissionError('Mock only: no external transport')
sys.addaudithook(guard)
import app as application
create=application.create_app
def checked_create(config=None):
    if not config or not config.get('PRACTICE_MOCK') or config.get('SESSION_COOKIE_NAME')!='moxieben_practice_mock':raise RuntimeError('Mock harness refuses live configuration')
    instance=create(config)
    @instance.after_request
    def identify(response):
        response.headers['X-Practice-Replay']='question-rubric-mock'
        return response
    print('Mock source:',ROOT,'server:',server.__file__,flush=True)
    return instance
application.create_app=checked_create
server.main()
