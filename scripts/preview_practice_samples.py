"""Reuse the synthetic practice server, recording Mock calls for UI acceptance."""
import json
from pathlib import Path
import sys
from threading import Lock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts import practice_server

if '--live' in sys.argv:
    raise ValueError('This preview supports synthetic Mock calls only.')

args=sys.argv[1:]
if '--data-dir' not in args:
    raise ValueError('An explicit isolated --data-dir is required.')
directory=Path(args[args.index('--data-dir')+1]).resolve()
counter=directory/'mock-calls.json'
original=practice_server.prompt_mock_open
lock=Lock()

def counted(request,**kwargs):
    with lock:
        value=json.loads(counter.read_text()) if counter.exists() else dict(mock_calls=0,external_calls=0)
        value['mock_calls']+=1
        counter.write_text(json.dumps(value),encoding='utf-8')
    return original(request,**kwargs)

practice_server.prompt_mock_open=counted
practice_server.main()
